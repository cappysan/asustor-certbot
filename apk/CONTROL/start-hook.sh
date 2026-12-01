#!/usr/bin/env sh
# SPDX-License-Identifier: MIT
#
# ------------------------------------------------------------------------------
. /usr/local/AppCentral/cappysan-certbot/.env.install
cd ${APKG_PKG_DIR:-/nonexistent} || exit 1
if test -f ${APKG_PKG_DIR}/env; then
  . ${APKG_PKG_DIR}/env
fi


# Data
# ====
# The Let's Encrypt data is kept on the volume of the package, outside of the
# package folder, so it survives upgrades and re-installs.
DATA_DIR=$(/usr/local/bin/python3 ${APKG_PKG_DIR}/CONTROL/settings.py data-dir 2>&1) || { logger "[${WHAT}] Error: ${DATA_DIR}"; exit 1; }
mkdir -p "${DATA_DIR}/letsencrypt"
chmod 700 "${DATA_DIR}"

# certbot uses /etc/letsencrypt
if test -L /etc/letsencrypt; then
  ln -sf -T "${DATA_DIR}/letsencrypt" /etc/letsencrypt
elif test -e /etc/letsencrypt; then
  logger "[${WHAT}] Error: /etc/letsencrypt exists and is not a link to ${DATA_DIR}/letsencrypt."
  exit 1
else
  ln -s -T "${DATA_DIR}/letsencrypt" /etc/letsencrypt
fi


# Settings
# ========
/usr/local/bin/python3 ${APKG_PKG_DIR}/CONTROL/settings.py secure


# Logrotate
# =========
cp -f ${APKG_PKG_DIR}/logrotate.d/* /etc/logrotate.d/


# Renewal Hooks
# =============
# run-parts only runs executable files.
find "${APKG_PKG_DIR}/renewal-hooks" -type f ! -name '.*' -exec chmod 755 {} \;

exit 0
