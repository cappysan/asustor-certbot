#!/usr/bin/env sh
# SPDX-License-Identifier: MIT
#
# ------------------------------------------------------------------------------
# Save variables
APKG_PKG_DIR=/usr/local/AppCentral/${APKG_PKG_NAME}
APKG_PKG_SHORT_VER="${APKG_PKG_VER%-*}"
export APKG_PKG_VER APKG_PKG_SHORT_VER
env | grep APKG | grep -v APKG_PKG_STATUS \
  | grep -v " " | sort > ${APKG_PKG_DIR}/.env.install
# ------------------------------------------------------------------------------

cd ${APKG_PKG_DIR:-/nonexistent} || exit 1
if test -f ${APKG_PKG_DIR}/env; then
  . ${APKG_PKG_DIR}/env
fi

# Permissions
# ===========
# Ensure permissions are limited to root user for the application folder.
chown -R root:root ${APKG_PKG_DIR}


# Install
# =======
# First, install pipx in the package folder, it is reused to install the DNS
# provider plugin when renewing the certificate
#
logger "[${WHAT}] Installing pipx..."
pip3 install --target ${APKG_PKG_DIR}/pipx --force-reinstall --no-warn-script-location --progress-bar off --root-user-action=ignore --upgrade pipx || exit 1

# Install certbot
export PYTHONPATH="${APKG_PKG_DIR}/pipx"
export PIPX_HOME=${APKG_PKG_DIR}/letsencrypt
export PIPX_BIN_DIR=${PIPX_HOME}/bin

logger "[${WHAT}] Installing certbot..."
/usr/local/bin/python3 -m pipx install -f certbot==${APKG_PKG_VER%-*} || exit 1
unset PYTHONPATH


# Crontab
# =======
logger "[${WHAT}] Installing crontab..."
(crontab -l ; echo "0 */8 * * * ${APKG_PKG_DIR}/CONTROL/start-stop.sh reload") | sort | uniq | crontab -


# Restart
# =======
# Force a restart to generate a certificate if possible.
${APKG_PKG_DIR}/CONTROL/start-stop.sh force-restart

logger "[${WHAT}] Application installed."

# ------------------------------------------------------------------------------
exit 0
