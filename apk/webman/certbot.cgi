#!/usr/local/bin/python3
# Certbot CGI

import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from urllib.parse import parse_qs

REQUEST_METHOD = os.environ.get('REQUEST_METHOD', '')
QUERY_STRING   = os.environ.get('QUERY_STRING', '')
CONTENT_LENGTH = os.environ.get('CONTENT_LENGTH', '')
APKG_CFG_DIR   = os.environ.get('APKG_CFG_DIR', '')

CFG_DIR      = APKG_CFG_DIR or '/share/Configuration/certbot'
CERT_FILE    = '/usr/builtin/etc/certificate/ssl.crt'
TOKEN_FILE   = '/usr/local/AppCentral/cappysan-certbot/random'
CONTROL_DIR  = '/usr/local/AppCentral/cappysan-certbot/CONTROL'
CERTBOT_BIN  = '/usr/local/AppCentral/cappysan-certbot/letsencrypt/bin/certbot'
OPENSSL_BIN  = '/usr/builtin/bin/openssl'

# ovh-us: https://support.us.ovhcloud.com/hc/en-us/articles/360018130839
# Note: certbot's OVH provider (lexicon) uses https://api.ovhcloud.com/1.0
OVH_ENDPOINTS = {
    'ovh-eu': 'https://eu.api.ovh.com/1.0',
    'ovh-ca': 'https://ca.api.ovh.com/1.0',
    'ovh-us': 'https://api.us.ovhcloud.com/1.0',
}

PSL_URL      = 'https://publicsuffix.org/list/public_suffix_list.dat'
PSL_CACHE    = os.path.join(CFG_DIR, '.cache', 'public_suffix_list.dat')


def get_params():
    body = ''
    if REQUEST_METHOD == 'POST' and CONTENT_LENGTH:
        try:
            length = int(CONTENT_LENGTH)
        except ValueError:
            length = 0
        if length > 0:
            body = sys.stdin.read(length)

    params = {}
    for source in (QUERY_STRING, body):
        if not source:
            continue
        for key, values in parse_qs(source, keep_blank_values=True).items():
            if values:
                params[key] = values[0]
    return params


def param(params, key, default=''):
    return params.get(key, default)


def respond(data):
    print('Content-Type: application/json\r\n\r\n' + json.dumps(data), end='', flush=True)


def read_file(path, default=''):
    try:
        with open(path) as f:
            return f.read()
    except Exception:
        return default


def read_creds(path, key):
    try:
        with open(path) as f:
            for line in f:
                m = re.match(r'^\s*' + re.escape(key) + r'\s*=\s*(.+)', line)
                if m:
                    return m.group(1).strip()
    except Exception:
        pass
    return ''


def is_bare_wildcard(domain):
    return re.match(r'^\*\.?$', domain) is not None


def split_domains(value):
    return [d for d in re.split(r'[\s,]+', value or '') if d]


# --- Public suffix list ------------------------------------------------------

def load_psl():
    """Load the ICANN section of the public suffix list, downloaded and cached on first use."""
    if not os.path.isfile(PSL_CACHE):
        try:
            with urllib.request.urlopen(PSL_URL, timeout=5) as r:
                data = r.read()
            os.makedirs(os.path.dirname(PSL_CACHE), exist_ok=True)
            tmp = PSL_CACHE + '.tmp'
            with open(tmp, 'wb') as f:
                f.write(data)
            os.replace(tmp, PSL_CACHE)
        except Exception:
            return None

    rules = set()
    in_icann = False
    try:
        with open(PSL_CACHE, encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if '===BEGIN ICANN DOMAINS===' in line:
                    in_icann = True
                elif '===END ICANN DOMAINS===' in line:
                    break
                elif in_icann and line and not line.startswith('//'):
                    labels = []
                    for label in line.split()[0].lower().split('.'):
                        label = label.lstrip('!') if not labels else label
                        try:
                            labels.append(label if label in ('*', '') else label.encode('idna').decode('ascii'))
                        except Exception:
                            labels.append(label)
                    rule = '.'.join(labels)
                    rules.add('!' + rule if line.startswith('!') else rule)
    except Exception:
        return None
    return rules or None


def registered_domain(domain, rules):
    """Return the domain without its subdomains (eg: a.b.example.co.uk -> example.co.uk)."""
    labels = domain.lower().rstrip('.').split('.')
    if len(labels) < 2 or not all(labels):
        return None

    if rules is None:
        # Public suffix list unavailable: assume a single-label suffix
        return '.'.join(labels[-2:])

    # Find the public suffix length, per https://github.com/publicsuffix/list/wiki/Format
    suffix_len = 1
    for i in range(len(labels)):
        candidate = labels[i:]
        name = '.'.join(candidate)
        wildcard = '.'.join(['*'] + candidate[1:])
        if '!' + name in rules:
            suffix_len = len(candidate) - 1
            break
        if name in rules or wildcard in rules:
            suffix_len = len(candidate)
            break

    if len(labels) <= suffix_len:
        return None
    return '.'.join(labels[-(suffix_len + 1):])


def get_zones(params):
    domains = split_domains(param(params, 'domains'))
    if any(is_bare_wildcard(d) for d in domains):
        return {'success': False, 'error_msg': '"*" is not a valid domain'}

    rules = load_psl()
    zones = []
    subdomains = []
    for domain in domains:
        name = re.sub(r'^\*\.', '', domain).lower().rstrip('.')
        zone = registered_domain(name, rules)
        if not zone or not re.match(r'^[a-z0-9.-]+$', zone):
            continue
        if zone not in zones:
            zones.append(zone)

        # certbot looks for a zone named after each parent of the domain,
        # longest first, until it finds the real zone. eg: for
        # *.a.b.example.com it tries a.b.example.com, b.example.com, then
        # example.com. Each lookup that is not the real zone must be allowed,
        # so that OVH answers 404 and not 403.
        labels = name.split('.')
        for i in range(len(labels) - len(zone.split('.'))):
            sub = '.'.join(labels[i:])
            if sub not in subdomains and re.match(r'^[a-z0-9.-]+$', sub):
                subdomains.append(sub)
    return {'success': True, 'zones': zones, 'subdomains': subdomains, 'psl': rules is not None}


def get_token():
    return read_file(TOKEN_FILE, '').strip()


def get_certbot_certificates():
    env = dict(os.environ)
    env.setdefault('PATH', '/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin')
    try:
        proc = subprocess.run(
            [CERTBOT_BIN, 'certificates'],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False, env=env
        )
        return proc.stdout or ''
    except Exception as e:
        return f'Error running certbot certificates: {e}'


def get_certificate():
    proc = subprocess.run(
        [OPENSSL_BIN, 'x509', '-in', CERT_FILE, '-noout', '-subject', '-issuer', '-dates'],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False
    )
    raw = proc.stdout or ''

    def find(pattern):
        m = re.search(pattern, raw)
        return m.group(1).strip() if m else ''

    cn          = find(r'CN\s*=\s*([^,/\n]+)')
    not_before  = find(r'notBefore=(.+)')
    not_after   = find(r'notAfter=(.+)')
    issuer_line = find(r'issuer=(.+)')
    m2          = re.search(r'CN\s*=\s*([^,/\n]+)', issuer_line)
    issuer      = m2.group(1).strip() if m2 else issuer_line

    return {
        'success':              True,
        'issuer':                issuer,
        'cn':                    cn,
        'not_before':            not_before,
        'not_after':             not_after,
        'token':                 get_token(),
        'certbot_certificates':  get_certbot_certificates(),
    }


def get_settings():
    domains  = read_file(os.path.join(CFG_DIR, 'domains.conf')).strip()
    provider = read_file(os.path.join(CFG_DIR, 'provider.conf')).strip() or 'ovh'
    cmdline  = read_file(os.path.join(CFG_DIR, 'cmdline.conf')).strip()

    provider_conf = os.path.join(CFG_DIR, f'{provider}.conf')
    creds_file    = provider_conf if os.path.isfile(provider_conf) else os.path.join(CFG_DIR, 'credentials.conf')
    default_cmdline = f'--dns-{provider} --dns-{provider}-credentials {creds_file}'

    result = {
        'success':         True,
        'domains':         domains,
        'provider':        provider,
        'cmdline':         cmdline,
        'default_cmdline': default_cmdline,
        'token':           get_token(),
    }

    if provider == 'ovh':
        result['ovh_endpoint']           = read_creds(creds_file, 'dns_ovh_endpoint') or 'ovh-eu'
        result['ovh_application_key']    = read_creds(creds_file, 'dns_ovh_application_key')
        # Never send the secret back to the browser, only whether it is set
        result['ovh_application_secret_set'] = bool(read_creds(creds_file, 'dns_ovh_application_secret'))
        result['ovh_consumer_key']       = read_creds(creds_file, 'dns_ovh_consumer_key')

    return result


def set_settings(params):
    domains                = param(params, 'domains')
    provider               = param(params, 'provider')
    cmdline                = param(params, 'cmdline')
    ovh_endpoint           = param(params, 'ovh_endpoint') or 'ovh-eu'
    ovh_application_key    = param(params, 'ovh_application_key')
    ovh_application_secret = param(params, 'ovh_application_secret')
    ovh_consumer_key       = param(params, 'ovh_consumer_key')

    if any(is_bare_wildcard(d) for d in split_domains(domains)):
        return {'success': False, 'error_msg': '"*" is not a valid domain'}

    os.makedirs(CFG_DIR, exist_ok=True)

    domains_normalized = domains.replace(' ', ',')
    with open(os.path.join(CFG_DIR, 'domains.conf'), 'w') as f:
        f.write(domains_normalized + '\n')

    with open(os.path.join(CFG_DIR, 'provider.conf'), 'w') as f:
        f.write(provider + '\n')

    # cmdline.conf: write if non-empty, remove if empty
    cmdline_path = os.path.join(CFG_DIR, 'cmdline.conf')
    if cmdline:
        with open(cmdline_path, 'w') as f:
            f.write(cmdline + '\n')
    elif os.path.exists(cmdline_path):
        os.remove(cmdline_path)

    # Write provider credentials to <provider>.conf
    if provider == 'ovh':
        ovh_conf = os.path.join(CFG_DIR, 'ovh.conf')
        # An empty secret means "unchanged": keep the current one
        if not ovh_application_secret and os.path.isfile(ovh_conf):
            ovh_application_secret = read_creds(ovh_conf, 'dns_ovh_application_secret')
        with open(ovh_conf, 'w') as f:
            f.write('# OVH API credentials used by Certbot\n')
            f.write(f'dns_ovh_endpoint = {ovh_endpoint}\n')
            f.write(f'dns_ovh_application_key = {ovh_application_key}\n')
            f.write(f'dns_ovh_application_secret = {ovh_application_secret}\n')
            f.write(f'dns_ovh_consumer_key = {ovh_consumer_key}\n')
        os.chmod(ovh_conf, 0o600)

    return {'success': True}


# --- OVH pre-check ----------------------------------------------------------

def ovh_get(endpoint, app_key, app_secret, consumer_key, path):
    """Signed GET request to the OVH API. Returns (status, decoded json or text)."""
    base = OVH_ENDPOINTS[endpoint]
    with urllib.request.urlopen(base + '/auth/time', timeout=10) as r:
        timestamp = r.read().decode().strip()

    url = base + path
    signature = '$1$' + hashlib.sha1('+'.join([app_secret, consumer_key, 'GET', url, '', timestamp]).encode()).hexdigest()
    req = urllib.request.Request(url, headers={
        'X-Ovh-Application': app_key,
        'X-Ovh-Consumer':    consumer_key,
        'X-Ovh-Timestamp':   timestamp,
        'X-Ovh-Signature':   signature,
    })
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            status, body = r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        status, body = e.code, e.read().decode(errors='replace')
    try:
        return status, json.loads(body)
    except ValueError:
        return status, body


def check_ovh():
    """Verify the OVH credentials with GET /domain/zone/ before running certbot."""
    provider_conf = os.path.join(CFG_DIR, 'ovh.conf')
    creds_file    = provider_conf if os.path.isfile(provider_conf) else os.path.join(CFG_DIR, 'credentials.conf')

    endpoint     = read_creds(creds_file, 'dns_ovh_endpoint') or 'ovh-eu'
    app_key      = read_creds(creds_file, 'dns_ovh_application_key')
    app_secret   = read_creds(creds_file, 'dns_ovh_application_secret')
    consumer_key = read_creds(creds_file, 'dns_ovh_consumer_key')

    if endpoint not in OVH_ENDPOINTS:
        return f'Unknown OVH endpoint: {endpoint}'
    if not (app_key and app_secret and consumer_key):
        return 'OVH credentials are incomplete: application key, application secret and consumer key are required.'

    try:
        status, body = ovh_get(endpoint, app_key, app_secret, consumer_key, '/domain/zone/')
    except Exception as e:
        return f'Could not reach the OVH API ({endpoint}): {e}'

    message = body.get('message', '') if isinstance(body, dict) else str(body).strip()
    if status in (401, 403):
        return f'OVH API refused the credentials (HTTP {status}): {message}'
    if status != 200 or not isinstance(body, list):
        return f'OVH API error (HTTP {status}): {message}'

    # Every configured domain must belong to a zone of this OVH account
    domains = split_domains(read_file(os.path.join(CFG_DIR, 'domains.conf')))
    zones = get_zones({'domains': ','.join(domains)}).get('zones', [])
    missing = [z for z in zones if z not in body]
    if missing:
        available = ', '.join(body) or 'none'
        return f'DNS zone not found in this OVH account: {", ".join(missing)}. Zones available: {available}.'
    return None


def renew():
    if read_file(os.path.join(CFG_DIR, 'provider.conf')).strip() == 'ovh':
        error = check_ovh()
        if error:
            return {'success': False, 'error_msg': error}

    try:
        proc = subprocess.run(
            [os.path.join(CONTROL_DIR, 'certbot-renew')],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
    except Exception as e:
        return {'success': False, 'error_msg': str(e)}
    if proc.returncode != 0:
        return {'success': False, 'error_msg': f'certbot-renew exited with code {proc.returncode}'}
    return {'success': True}


PARAMS = get_params()
ACT    = param(PARAMS, 'act')
TAB    = param(PARAMS, 'tab')

if ACT == 'get':
    if TAB == 'certificate':
        respond(get_certificate())
    elif TAB == 'settings':
        respond(get_settings())
    else:
        respond({'success': True})

elif ACT == 'set':
    if TAB == 'settings':
        respond(set_settings(PARAMS))
    else:
        respond({'success': True})

elif ACT == 'renew':
    respond(renew())

elif ACT == 'zones':
    respond(get_zones(PARAMS))

else:
    respond({'success': False, 'error_code': 400, 'error_msg': 'Unknown action'})
