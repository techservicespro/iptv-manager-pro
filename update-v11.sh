#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
[[ $EUID == 0 ]]
D=/opt/iptv-manager
B=/root/iptv-v10-$(date +%Y%m%d-%H%M%S)
mkdir -m 700 "$B"
"$D/.venv/bin/python" -m py_compile app.py
systemctl stop iptv-manager
cp -a "$D/app.py" /etc/iptv-manager.env /var/lib/iptv/channels.db "$B/"
install -m 644 app.py "$D/app.py"
if ! systemctl start iptv-manager || ! (for i in {1..15}; do curl -fsS http://127.0.0.1:8000/health && exit 0; sleep 1; done; exit 1); then
 systemctl stop iptv-manager
 cp "$B/app.py" "$D/app.py"
 systemctl start iptv-manager
 echo "Retour au code précédent. Sauvegarde : $B"; exit 1
fi
echo "Sauvegarde V1.0 : $B"
