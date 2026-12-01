#!/usr/local/bin/python3
# SPDX-License-Identifier: MIT
"""Install the certbot certificate in the ADM Certificate Manager, as an import does.

The certificate is kept in /usr/builtin/etc/certificate/ssl/<uuid>/ with an entry
in certificate.json. The uuid is saved in /usr/etc/cappysan.conf:

    [CERTBOT]
    certificate = 7a3e9eb8-30a2-4249-946a-b848419b8d0d

The certificate is never set as default. When the user sets it as default in the
Certificate Manager, each renewal also replaces the default certificate files.

Usage: adm-certificate.py install LINEAGE   install or update the certificate of
                                             the folder (eg: /etc/letsencrypt/live/x)
       adm-certificate.py is-default        exit 0 when it is the default certificate
       adm-certificate.py is-installed      exit 0 when it is in the Certificate Manager
"""
import json
import os
import re
import ssl
import subprocess
import sys
import time
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import settings  # noqa: E402

CERT_DIR  = '/usr/builtin/etc/certificate'
CERT_JSON = os.path.join(CERT_DIR, 'certificate.json')
OPENSSL   = '/usr/builtin/bin/openssl'
NAME      = 'certbot'
ISSUER    = 'Certbot'
DOMAIN    = 'Certbot'
UUID_KEY  = 'certificate'


def read(path):
    with open(path) as f:
        return f.read()


def write(path, content, mode=None):
    """Write in place: an existing file keeps its permissions, as the Certificate Manager does."""
    with open(path, 'w') as f:
        f.write(content)
    if mode is not None:
        os.chmod(path, mode)


def load_json():
    with open(CERT_JSON) as f:
        return json.load(f)


def save_json(data):
    tmp = CERT_JSON + '.tmp'
    with open(tmp, 'w') as f:
        # Same format as the Certificate Manager
        json.dump(data, f, indent=2, separators=(',', ':'))
    os.chmod(tmp, os.stat(CERT_JSON).st_mode & 0o7777)
    os.replace(tmp, CERT_JSON)


def get_uuid():
    return settings.load().get(settings.SECTION, UUID_KEY, fallback='').strip()


def set_uuid(value):
    cp = settings.load()
    if not cp.has_section(settings.SECTION):
        cp.add_section(settings.SECTION)
    cp.set(settings.SECTION, UUID_KEY, value)
    settings.save(cp)


def find_entry(data, cert_id):
    for entry in data.get('cert_list', []):
        if cert_id and entry.get('id') == cert_id:
            return entry
    return None


def cert_info(path):
    """Domain names, issuer, expiry date and key type of the certificate."""
    out = subprocess.run([OPENSSL, 'x509', '-in', path, '-noout', '-issuer', '-enddate', '-text'],
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=True).stdout
    issuer = re.search(r'^issuer=.*?CN\s*=\s*([^,/\n]+)', out, re.M)
    enddate = re.search(r'^notAfter=(.+)$', out, re.M)
    san = re.search(r'X509v3 Subject Alternative Name:.*\n\s*(.+)', out)
    names = [re.sub(r'^[A-Za-z ]+:', '', n.strip()) for n in san.group(1).split(',')] if san else []
    return {
        'alt_name':    ', '.join(names),
        'issuer':      issuer.group(1).strip() if issuer else '',
        'valid_time':  int(ssl.cert_time_to_seconds(enddate.group(1).strip())) if enddate else 0,
        'key_type':    1 if 'id-ecPublicKey' in out else 0,
    }


def is_installed():
    return find_entry(load_json(), get_uuid()) is not None


def is_default():
    entry = find_entry(load_json(), get_uuid())
    return bool(entry and entry.get('default'))


def install(lineage):
    fullchain = read(os.path.join(lineage, 'fullchain.pem'))
    privkey   = read(os.path.join(lineage, 'privkey.pem'))
    chain     = read(os.path.join(lineage, 'chain.pem'))
    if not fullchain.endswith('\n'):
        fullchain += '\n'
    pem  = fullchain + '\n' + privkey
    info = cert_info(os.path.join(lineage, 'cert.pem'))
    now  = int(time.time())

    data  = load_json()
    entry = find_entry(data, get_uuid())
    if entry is None:
        entry = {
            'id':               str(uuid.uuid4()),
            'alt_name':         '',
            'default':          False,
            'name':             NAME,
            'domain_name':      DOMAIN,
            'issuer_name':      '',
            'type':             1,
            'key_type':         0,
            'valid_time':       0,
            'valid_time_week':  0,
            'valid_time_daily': 0,
            'update_time':      1,
        }
        data.setdefault('cert_list', []).append(entry)
        set_uuid(entry['id'])

    # Certificate folder, same permissions as an import
    folder = os.path.join(CERT_DIR, 'ssl', entry['id'])
    os.makedirs(folder, exist_ok=True)
    os.chmod(folder, 0o700)
    write(os.path.join(folder, 'ssl.crt'), fullchain, 0o001)
    write(os.path.join(folder, 'ssl.key'), privkey, 0o001)
    write(os.path.join(folder, 'ssl.pem'), pem, 0o001)

    # Staging certificate: show its issuer, eg: "Certbot - (STAGING) ..."
    issuer = ISSUER
    if '(STAGING)' in info['issuer']:
        issuer = ISSUER + ' - ' + info['issuer']

    # The name is only set for a new entry, it can be changed in the Certificate Manager
    entry.update({
        'alt_name':         info['alt_name'],
        'domain_name':      DOMAIN,
        'issuer_name':      issuer,
        'key_type':         info['key_type'],
        'valid_time':       info['valid_time'],
        'valid_time_week':  now,
        'valid_time_daily': now,
    })
    save_json(data)

    # Default certificate: replace the files used by the services
    if entry.get('default'):
        write(os.path.join(CERT_DIR, 'ssl.crt'), fullchain)
        write(os.path.join(CERT_DIR, 'ssl.key'), privkey)
        write(os.path.join(CERT_DIR, 'ssl.pem'), pem)
        write(os.path.join(CERT_DIR, 'chain.crt'), chain)
        return 'default'
    return 'installed'


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == 'install':
        print(install(sys.argv[2]))
    elif sys.argv[1:] == ['is-default']:
        sys.exit(0 if is_default() else 1)
    elif sys.argv[1:] == ['is-installed']:
        sys.exit(0 if is_installed() else 1)
    else:
        sys.stderr.write(__doc__)
        sys.exit(2)
