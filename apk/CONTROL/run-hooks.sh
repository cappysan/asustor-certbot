#!/usr/bin/env sh
# SPDX-License-Identifier: MIT
#
# NAME
#      run-hooks.sh - run the certbot hooks: run-hooks.sh {pre|deploy|post}
#
# Runs the hooks of this package, renewal-hooks/<type>/, then the hooks of the
# other packages, registered in /usr/etc/cappysan.conf, section [CERTBOT],
# keys <type>.<package>. The deploy hooks of the other packages only run when the
# certbot certificate is the default certificate.
#
. /usr/local/AppCentral/cappysan-certbot/.env.install
cd ${APKG_PKG_DIR:-/nonexistent} || exit 1
. ${APKG_PKG_DIR}/env

case "$1" in
  pre|deploy|post) ;;
  *) echo "usage: $0 {pre|deploy|post}"; exit 1 ;;
esac

DATA_DIR=$(/usr/local/bin/python3 ${APKG_PKG_DIR}/CONTROL/settings.py data-dir 2>&1) || { logger "[${WHAT}] Error: ${DATA_DIR}"; exit 1; }
export DATA_DIR

# Package hooks
if test -d "${APKG_PKG_DIR}/renewal-hooks/$1"; then
  find "${APKG_PKG_DIR}/renewal-hooks/$1" -type f ! -name '.*' -exec chmod 755 {} \;
  run-parts "${APKG_PKG_DIR}/renewal-hooks/$1"
fi

# Hooks of the other packages. They restart services: on deploy, only when the
# certbot certificate is the default certificate
if test "x$1" = "xdeploy" && ! /usr/local/bin/python3 ${APKG_PKG_DIR}/CONTROL/adm-certificate.py is-default; then
  logger "[${WHAT}] Skipping the deploy hooks of the other packages, the certificate is not the default certificate"
  exit 0
fi
/usr/local/bin/python3 ${APKG_PKG_DIR}/CONTROL/settings.py hooks "$1" | while read -r as_hook; do
  if test -x "${as_hook}"; then
    "${as_hook}" || logger "[${WHAT}] Hook failed: ${as_hook}"
  elif test -n "${as_hook}"; then
    logger "[${WHAT}] Skipping hook, not an executable file: ${as_hook}"
  fi
done

exit 0
