#!/usr/local/bin/python3
#
# NAME
#     certbot-renew.py - initialize or renew the certbot certificate
#
# Invoked by the certbot-renew shell wrapper, which sources the environment,
# cds into APKG_PKG_DIR, and has already checked CERTBOT_RELOAD and the
# "active" flag before calling this script.
#
# COMMAND LINE
#
#   Any extra arguments are forwarded to the underlying `certbot` command
#   (e.g. --force-renewal).
#
# On first run (no ${APKG_CFG_DIR}/last_run yet), this requests a brand-new
# certificate (the former certbot-init). On subsequent runs, it renews the
# existing certificate (the former certbot-renew).

import os
import shutil
import subprocess
import sys

APKG_PKG_DIR   = os.environ.get('APKG_PKG_DIR') or '/usr/local/AppCentral/cappysan-certbot'
APKG_CFG_DIR   = os.environ.get('APKG_CFG_DIR') or '/share/Configuration/certbot'
WHAT           = os.environ.get('WHAT') or 'Certbot'

os.environ.setdefault('PATH', '/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin')

CERTBOT_BIN     = os.path.join(APKG_PKG_DIR, 'letsencrypt', 'bin', 'certbot')
LAST_RUN_FILE   = os.path.join(APKG_CFG_DIR, 'last_run')
DOMAINS_FILE    = os.path.join(APKG_CFG_DIR, 'domains.conf')
PROVIDER_FILE   = os.path.join(APKG_CFG_DIR, 'provider.conf')
CMDLINE_FILE    = os.path.join(APKG_CFG_DIR, 'cmdline.conf')
LETSENCRYPT_DIR = os.path.join(APKG_CFG_DIR, 'letsencrypt')
CERTBOT_LOG     = '/tmp/certbot.log'
START_HOOK      = os.path.join(APKG_PKG_DIR, 'CONTROL', 'start-hook.sh')
ZIP_FILE        = os.path.join(APKG_CFG_DIR, 'certificates.zip')
ZIP_HOOK        = os.path.join(LETSENCRYPT_DIR, 'renewal-hooks', 'post', '01-zip')
DOWNLOAD_HOOK   = os.path.join(LETSENCRYPT_DIR, 'renewal-hooks', 'post', '05-download')

EXTRA_ARGS = sys.argv[1:]


def log(message):
    sys.stderr.write(message + '\n')
    try:
        subprocess.run(
            ['syslog', '--log', '0', '--level', '0', '--user', 'SYSTEM', '--event', message],
            check=False
        )
    except Exception:
        pass


def read_file(path):
    with open(path) as f:
        return f.read()


def read_required(path):
    """Read a required config file. Returns None (and logs) if it can't be read or is empty."""
    try:
        content = read_file(path).strip()
    except Exception as e:
        log(f'[{WHAT}] Requesting new certificate: Failure. Could not read {path}: {e}')
        return None
    if not content:
        log(f'[{WHAT}] Requesting new certificate: Failure. {path} is empty.')
        return None
    return content


def write_last_run():
    with open(LAST_RUN_FILE, 'w') as f:
        subprocess.run(['date'], stdout=f, check=False)


def run(cmd):
    """Run certbot, mirroring stdout+stderr to our own stderr and to the log file."""
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False)
    output = proc.stdout or ''
    sys.stderr.write(output)
    try:
        with open(CERTBOT_LOG, 'w') as f:
            f.write(output)
    except Exception:
        pass
    return proc.returncode == 0, output


def init_certificate():
    """Request a brand-new certificate)."""
    log(f'[{WHAT}] Initializing certbot certificates...')

    os.makedirs(LETSENCRYPT_DIR, exist_ok=True)
    if os.path.islink('/etc/letsencrypt') or os.path.exists('/etc/letsencrypt'):
        if os.path.isdir('/etc/letsencrypt') and not os.path.islink('/etc/letsencrypt'):
            shutil.rmtree('/etc/letsencrypt', ignore_errors=True)
        else:
            try:
                os.remove('/etc/letsencrypt')
            except Exception:
                pass
    os.symlink(LETSENCRYPT_DIR, '/etc/letsencrypt')

    # Error logging is done by read_required
    domains = read_required(DOMAINS_FILE)
    if not domains:
        return False

    provider = read_required(PROVIDER_FILE)
    if not provider:
        return False

    provider_creds = f'/share/Configuration/certbot/{provider}.conf'
    if not os.path.isfile(provider_creds):
        provider_creds = os.path.join(APKG_CFG_DIR, 'credentials.conf')
    extra_args = []
    if os.path.isfile(CMDLINE_FILE):
        try:
            extra_args = read_file(CMDLINE_FILE).strip().split()
        except Exception as e:
            log(f'[{WHAT}] Requesting new certificate: Failure. Could not read {CMDLINE_FILE}: {e}')
            return False

    # Don't add the DNS plugin arguments if the extra arguments already
    # contain them (eg: the default command line was copied from the UI).
    commandline = ['--preferred-profile', 'shortlived']
    if not any(arg.startswith('--dns-') for arg in extra_args):
        commandline += [f'--dns-{provider}', f'--dns-{provider}-credentials', provider_creds]
    commandline += extra_args

    try:
        subprocess.run([START_HOOK], check=False)
    except Exception:
        pass

    log(f'[{WHAT}] Requesting new certificate...')
    cmd = [
        CERTBOT_BIN, 'certonly', *EXTRA_ARGS,
        '--deploy-hook', f'run-parts {LETSENCRYPT_DIR}/renewal-hooks/deploy/',
        '-n', '--register-unsafely-without-email', '--agree-tos', *commandline,
        '-d', domains,
    ]
    ok, output = run(cmd)

    if ok:
        if 'Error determining' in output:
            log(f'[{WHAT}] Requesting new certificate: Failure. Wrong credentials?')
            return False
        elif 'no action taken.' in output:
            log(f'[{WHAT}] Requesting new certificate: Certificate not due for renewal.')
        elif 'unexpected error' in output:
            log(f'[{WHAT}] Requesting new certificate: Certificate generation error.')
            return False
        else:
            log(f'[{WHAT}] Requesting new certificate: Renewal success.')
            write_last_run()
    else:
        log(f'[{WHAT}] Requesting new certificate: Failure')

    refresh_download()
    return ok


def refresh_download():
    """Create certificates.zip if missing, and refresh the secure download link."""
    hooks = [DOWNLOAD_HOOK] if os.path.isfile(ZIP_FILE) else [ZIP_HOOK, DOWNLOAD_HOOK]
    for hook in hooks:
        if os.path.isfile(hook):
            try:
                subprocess.run([hook], check=False)
            except Exception:
                pass


def renew_certificate():
    """Renew an existing certificate (former certbot-renew)."""
    log(f'[{WHAT}] Requesting certificate renewal...')
    cmd = [
        CERTBOT_BIN, 'renew', '--no-random-sleep-on-renew', *EXTRA_ARGS,
        '--pre-hook',  f'run-parts {LETSENCRYPT_DIR}/renewal-hooks/pre/',
        '--post-hook', f'run-parts {LETSENCRYPT_DIR}/renewal-hooks/post/',
    ]
    ok, output = run(cmd)

    if ok:
        if 'Certificate not yet due for renewal' in output:
            log(f'[{WHAT}] Renewing certificate: Pass. Certificate not due for renewal.')
        elif 'too many requests' in output:
            log(f'[{WHAT}] Renewing certificate: Failure. Too many requests.')
        elif 'No renewals were attempted.' in output:
            log(f'[{WHAT}] Renewing certificate: Pass. No renewals were attempted.')
        else:
            log(f'[{WHAT}] Renewing certificate: Success.')
            write_last_run()
    else:
        log(f'[{WHAT}] Renewing certificate: Failure')

    refresh_download()
    return ok


def main():
    if not os.path.isfile(LAST_RUN_FILE):
        sys.stderr.write(f'{LAST_RUN_FILE} does not exist, running init\n')
        ok = init_certificate()
    else:
        sys.stderr.write(f'{LAST_RUN_FILE} exists, running renew\n')
        ok = renew_certificate()

    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
