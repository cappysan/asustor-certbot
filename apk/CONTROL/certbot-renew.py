#!/usr/local/bin/python3
#
# NAME
#     certbot-renew.py - initialize or renew the certbot certificate
#
# Invoked by the certbot-renew shell wrapper, which sources the environment,
# cds into APKG_PKG_DIR, and has already checked the "active" flag before
# calling this script.
#
# COMMAND LINE
#
#   Any extra arguments are forwarded to the underlying `certbot` command
#   (e.g. --force-renewal).
#
# On first run (no last_run in the data folder yet), this requests a brand-new
# certificate (the former certbot-init). On subsequent runs, it renews the
# existing certificate (the former certbot-renew).

import os
import shutil
import subprocess
import sys
import tempfile

APKG_PKG_DIR   = os.environ.get('APKG_PKG_DIR') or '/usr/local/AppCentral/cappysan-certbot'
WHAT           = os.environ.get('WHAT') or 'Certbot'

sys.path.insert(0, os.path.join(APKG_PKG_DIR, 'CONTROL'))
import settings  # noqa: E402

try:
    DATA_DIR = settings.data_dir()
except RuntimeError as e:
    sys.stderr.write(f'[{WHAT}] Error: {e}\n')
    sys.exit(1)
os.environ['DATA_DIR'] = DATA_DIR

os.environ.setdefault('PATH', '/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin')

CERTBOT_BIN     = os.path.join(APKG_PKG_DIR, 'letsencrypt', 'bin', 'certbot')
LAST_RUN_FILE   = os.path.join(DATA_DIR, 'last_run')
LETSENCRYPT_DIR = os.path.join(DATA_DIR, 'letsencrypt')
CERTBOT_LOG     = '/tmp/certbot.log'
START_HOOK      = os.path.join(APKG_PKG_DIR, 'CONTROL', 'start-hook.sh')
ZIP_FILE        = os.path.join(DATA_DIR, 'certificates.zip')
ZIP_HOOK        = os.path.join(APKG_PKG_DIR, 'renewal-hooks', 'post', '01-zip')
DOWNLOAD_HOOK   = os.path.join(APKG_PKG_DIR, 'renewal-hooks', 'post', '05-download')
RUN_HOOKS       = os.path.join(APKG_PKG_DIR, 'CONTROL', 'run-hooks.sh')
ADM_CERTIFICATE = os.path.join(APKG_PKG_DIR, 'CONTROL', 'adm-certificate.py')
PIPX_DIR        = os.path.join(APKG_PKG_DIR, 'pipx')
PIPX_HOME       = os.path.join(APKG_PKG_DIR, 'letsencrypt')
CERTBOT_PYTHON  = os.path.join(PIPX_HOME, 'venvs', 'certbot', 'bin', 'python')
PYTHON          = '/usr/local/bin/python3'

EXTRA_ARGS = sys.argv[1:]

# Hidden option: [CERTBOT] staging = true, test certificates from the staging server
if settings.staging():
    EXTRA_ARGS = ['--staging'] + EXTRA_ARGS


def log(message):
    sys.stderr.write(message + '\n')
    try:
        subprocess.run(
            ['syslog', '--log', '0', '--level', '0', '--user', 'SYSTEM', '--event', message],
            check=False
        )
    except Exception:
        pass


def read_required(key):
    """Read a required setting. Returns None (and logs) if it is empty."""
    content = settings.get(key).strip()
    if not content:
        log(f'[{WHAT}] Requesting new certificate: Failure. The {key} setting is empty.')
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


# Temporary credentials file of the current run, shredded after the run
CREDENTIALS_FILE = None


def dns_args(extra_args):
    """DNS plugin arguments, with the temporary credentials file. Not added if the
    extra arguments already contain them."""
    provider = settings.get('provider').strip()
    if any(arg.startswith('--dns-') for arg in extra_args):
        return []
    return [f'--dns-{provider}', f'--dns-{provider}-credentials', CREDENTIALS_FILE]


def write_credentials():
    """Credentials of the provider in a temporary file, readable by root only."""
    fd, path = tempfile.mkstemp(prefix='certbot-', suffix='.ini')
    with os.fdopen(fd, 'w') as f:
        f.write(settings.credentials_content())
    os.chmod(path, 0o600)
    return path


def shred(path):
    """Remove the file with shred -u, or rm if shred is not available."""
    if not path or not os.path.exists(path):
        return
    if shutil.which('shred') and subprocess.run(['shred', '-u', path], check=False).returncode == 0:
        return
    os.remove(path)


def init_certificate():
    """Request a brand-new certificate)."""
    log(f'[{WHAT}] Initializing certbot certificates...')

    # /etc/letsencrypt is linked to LETSENCRYPT_DIR by the start hook
    os.makedirs(LETSENCRYPT_DIR, exist_ok=True)

    # Error logging is done by read_required
    domains = read_required('domains')
    if not domains:
        return False

    provider = read_required('provider')
    if not provider:
        return False

    extra_args = settings.get('cmdline').strip().split()

    commandline = ['--preferred-profile', 'shortlived']
    commandline += dns_args(extra_args)
    commandline += extra_args

    try:
        subprocess.run([START_HOOK], check=False)
    except Exception:
        pass

    log(f'[{WHAT}] Requesting new certificate...')
    cmd = [
        CERTBOT_BIN, 'certonly', *EXTRA_ARGS,
        '--pre-hook',    f'{RUN_HOOKS} pre',
        '--deploy-hook', f'{RUN_HOOKS} deploy',
        '--post-hook',   f'{RUN_HOOKS} post',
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
        *dns_args(settings.get('cmdline').strip().split()),
        '--pre-hook',    f'{RUN_HOOKS} pre',
        '--deploy-hook', f'{RUN_HOOKS} deploy',
        '--post-hook',   f'{RUN_HOOKS} post',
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


def certbot_version():
    proc = subprocess.run([CERTBOT_BIN, '--version'], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False)
    parts = (proc.stdout or '').split()
    return parts[-1] if parts else ''


def plugin_version(package):
    """Version of a package in the certbot environment, '' if not installed."""
    proc = subprocess.run(
        [CERTBOT_PYTHON, '-c', 'import importlib.metadata as m, sys; print(m.version(sys.argv[1]))', package],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, check=False
    )
    return (proc.stdout or '').strip() if proc.returncode == 0 else ''


def ensure_plugin():
    """Install the DNS plugin of the provider, same version as certbot, if needed."""
    provider = settings.get('provider').strip()
    if not provider:
        log(f'[{WHAT}] No DNS provider is selected.')
        return False

    package = f'certbot-dns-{provider}'
    version = certbot_version()
    if not version:
        log(f'[{WHAT}] Could not get the certbot version.')
        return False
    if plugin_version(package) == version:
        return True

    env = dict(os.environ, PYTHONPATH=PIPX_DIR, PIPX_HOME=PIPX_HOME, PIPX_BIN_DIR=os.path.join(PIPX_HOME, 'bin'))

    # pipx is kept in the package folder: update it first
    log(f'[{WHAT}] Updating pipx...')
    proc = subprocess.run(
        [PYTHON, '-m', 'pip', 'install', '--target', PIPX_DIR, '--upgrade', '--no-warn-script-location',
         '--progress-bar', 'off', '--root-user-action=ignore', 'pipx'],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False
    )
    sys.stderr.write(proc.stdout or '')
    if proc.returncode != 0:
        log(f'[{WHAT}] Updating pipx: Failure.')
        return False

    log(f'[{WHAT}] Installing {package}=={version}...')
    proc = subprocess.run(
        [PYTHON, '-m', 'pipx', 'inject', '-f', 'certbot', f'{package}=={version}'],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False, env=env
    )
    sys.stderr.write(proc.stdout or '')
    if proc.returncode != 0:
        log(f'[{WHAT}] Installing {package}=={version}: Failure.')
        return False
    return True


def adm_installed():
    """The certbot certificate is in the ADM Certificate Manager."""
    return subprocess.run([PYTHON, ADM_CERTIFICATE, 'is-installed'], check=False).returncode == 0


def delete_certificates():
    """Delete the certbot certificates, so that a new one is requested."""
    live = os.path.join(LETSENCRYPT_DIR, 'live')
    names = sorted(n for n in os.listdir(live) if os.path.isdir(os.path.join(live, n))) if os.path.isdir(live) else []
    for name in names:
        log(f'[{WHAT}] Deleting certificate {name}...')
        run([CERTBOT_BIN, 'delete', '-n', '--cert-name', name])
    if os.path.isfile(LAST_RUN_FILE):
        os.remove(LAST_RUN_FILE)


def main():
    global CREDENTIALS_FILE

    if not ensure_plugin():
        return 1

    # The certificate was deleted in the Certificate Manager: request a new one,
    # from the staging or the production server according to the settings
    if os.path.isfile(LAST_RUN_FILE) and not adm_installed():
        log(f'[{WHAT}] The certificate is not in the Certificate Manager, requesting a new certificate...')
        delete_certificates()

    CREDENTIALS_FILE = write_credentials()
    try:
        if not os.path.isfile(LAST_RUN_FILE):
            sys.stderr.write(f'{LAST_RUN_FILE} does not exist, running init\n')
            ok = init_certificate()
        else:
            sys.stderr.write(f'{LAST_RUN_FILE} exists, running renew\n')
            ok = renew_certificate()
    finally:
        shred(CREDENTIALS_FILE)

    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
