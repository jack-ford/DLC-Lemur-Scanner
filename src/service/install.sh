#!/bin/sh
# Installs the Lemur Scanner as a systemd service that starts on boot.
# Run on the Pi from anywhere: sh src/service/install.sh
set -e

REPO="$(cd "$(dirname "$0")/../.." && pwd)"
USER_NAME="${SUDO_USER:-$(id -un)}"
UNIT=/etc/systemd/system/lemur-scanner.service

if [ ! -x "$REPO/.venv/bin/python" ]; then
    echo "No venv at $REPO/.venv. Create it first: python3 -m venv --system-site-packages .venv" >&2
    exit 1
fi

sed -e "s|@REPO@|$REPO|g" -e "s|@USER@|$USER_NAME|g" \
    "$REPO/src/service/lemur-scanner.service" | sudo tee "$UNIT" > /dev/null

sudo systemctl daemon-reload
sudo systemctl enable --now lemur-scanner.service

echo "Installed. Running as $USER_NAME from $REPO."
echo "Status: systemctl status lemur-scanner   Logs: journalctl -u lemur-scanner -f"
