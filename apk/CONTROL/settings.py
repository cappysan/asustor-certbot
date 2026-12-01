#!/usr/local/bin/python3
# SPDX-License-Identifier: MIT
"""Certbot settings of the ADM application, stored in /usr/etc/cappysan.conf.

The file is shared with the other Cappysan packages, only the [CERTBOT] section is
changed:

    [CERTBOT]
    domains = *.example.com
    provider = ovh
    cmdline =
    staging = false
    dns_endpoint = ovh-eu
    dns_application_key = ...
    dns_application_secret = ...
    dns_consumer_key = ...
    deploy.pi-hole = /usr/local/AppCentral/cappysan-pi-hole/CONTROL/certbot-deploy.sh

staging is a hidden option, not shown in the ADM application: true uses the
Let's Encrypt staging server, which issues test certificates.

The dns_* keys are the credentials of the provider, without its name. Only the
keys of the current provider are kept. For each certbot run, they are written as
dns_<provider>_* to a temporary credentials file, shredded after the run.

The deploy.*, pre.* and post.* keys are the certbot hooks of the other packages.
They are run after the hooks of this package.

The Let's Encrypt data is kept in /volumeX/.@cappysan-certbot, on the volume where
the package is installed, so it survives upgrades and re-installs. It is never
removed.

Usage: settings.py data-dir            print the certbot data folder
       settings.py get KEY             print one setting
       settings.py hooks TYPE          print the hooks of the other packages
       settings.py secure              chmod 600 the settings file
"""
import configparser
import os
import re
import sys

CONF_FILE   = '/usr/etc/cappysan.conf'
SECTION     = 'CERTBOT'
PKG_DIR     = '/usr/local/AppCentral/cappysan-certbot'
KEYS        = ('domains', 'provider', 'cmdline', 'staging')
DEFAULTS    = {'staging': 'false'}
HOOK_TYPES  = ('pre', 'deploy', 'post')
# Credential keys of each provider, saved as dns_<key>
PROVIDER_KEYS = {
    'ovh': ('endpoint', 'application_key', 'application_secret', 'consumer_key'),
}


def secure():
    """The file holds passwords: readable by root only."""
    try:
        os.chmod(CONF_FILE, 0o600)
    except Exception:
        pass


def load():
    secure()
    cp = configparser.RawConfigParser()
    cp.optionxform = str
    try:
        cp.read(CONF_FILE)
    except Exception:
        pass
    return cp


def save(cp):
    os.makedirs(os.path.dirname(CONF_FILE), exist_ok=True)
    tmp = CONF_FILE + '.certbot.tmp'
    with open(tmp, 'w') as f:
        cp.write(f)
    os.chmod(tmp, 0o600)
    os.replace(tmp, CONF_FILE)


def is_setting(key):
    return key in KEYS or key.startswith('dns_')


def get_all():
    """The settings, with the defaults for the missing ones. Hooks are excluded."""
    values = dict(DEFAULTS)
    cp = load()
    if cp.has_section(SECTION):
        for key, value in cp.items(SECTION):
            if is_setting(key):
                values[key] = value
    return values


def get(key):
    return get_all().get(key, '')


def set_values(updates):
    """Change some settings, the hooks and the other sections of the file are kept.
    An empty dns_* value removes the key."""
    cp = load()
    if not cp.has_section(SECTION):
        cp.add_section(SECTION)
    for key, value in updates.items():
        if not is_setting(key):
            continue
        if key.startswith('dns_') and value == '':
            cp.remove_option(SECTION, key)
        else:
            cp.set(SECTION, key, value)
    save(cp)


def set_credentials(provider, values):
    """Save the provider and its credentials. The dns_* keys that are not used by
    the provider are removed. An empty secret is left unchanged, if the provider
    is the same."""
    cp = load()
    if not cp.has_section(SECTION):
        cp.add_section(SECTION)
    same = cp.has_option(SECTION, 'provider') and cp.get(SECTION, 'provider') == provider
    keys = PROVIDER_KEYS.get(provider, ())
    for key, _value in cp.items(SECTION):
        if key.startswith('dns_') and (not same or key[4:] not in keys):
            cp.remove_option(SECTION, key)
    cp.set(SECTION, 'provider', provider)
    for name in keys:
        key   = 'dns_' + name
        value = values.get(name, '')
        if value == '' and same and name.endswith('secret'):
            continue
        if value == '':
            cp.remove_option(SECTION, key)
        else:
            cp.set(SECTION, key, value)
    save(cp)


def hooks(kind):
    """Hooks of the other packages, eg: deploy.pi-hole = /path/to/script"""
    cp = load()
    if not cp.has_section(SECTION):
        return []
    prefix = kind + '.'
    return [value for key, value in sorted(cp.items(SECTION)) if key.startswith(prefix) and value.strip()]


def staging():
    return get('staging').strip().lower() in ('true', '1', 'yes', 'on')


def credentials_content():
    """Certbot credentials file of the provider: dns_<key> saved as dns_<provider>_<key>."""
    values   = get_all()
    provider = values.get('provider', '')
    lines    = []
    for name in PROVIDER_KEYS.get(provider, ()):
        if values.get('dns_' + name):
            lines.append('dns_%s_%s = %s' % (provider, name, values['dns_' + name]))
    return '\n'.join(lines) + '\n'


def data_dir():
    """/volumeX/.@cappysan-certbot, on the volume of the package:
    /usr/local/AppCentral/cappysan-certbot -> /volumeX/.@plugins/AppCentral/cappysan-certbot"""
    real   = os.path.realpath(PKG_DIR)
    volume = real.split('/')[1]
    if not re.match(r'^volume[0-9]+$', volume):
        raise RuntimeError('The package is not installed on a volume: ' + real)
    return '/%s/.@cappysan-certbot' % volume


if __name__ == '__main__':
    if sys.argv[1:] == ['data-dir']:
        try:
            print(data_dir())
        except RuntimeError as e:
            sys.stderr.write(str(e) + '\n')
            sys.exit(1)
    elif sys.argv[1:] == ['secure']:
        secure()
    elif len(sys.argv) == 3 and sys.argv[1] == 'get':
        print(get(sys.argv[2]))
    elif len(sys.argv) == 3 and sys.argv[1] == 'hooks' and sys.argv[2] in HOOK_TYPES:
        print('\n'.join(hooks(sys.argv[2])))
    else:
        sys.stderr.write(__doc__)
        sys.exit(1)
