#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
[[ $EUID == 0 ]]
D=/opt/iptv-manager
B=$(mktemp -d /root/iptv-v12-XXXXXXXX)
DB=/var/lib/iptv/channels.db
[[ -f "$DB" && -f "$D/app.py" ]]
"$D/.venv/bin/python" -m py_compile app.py
apt-get update
apt-get install -y proxychains4 ffmpeg
"$D/.venv/bin/python" -m py_compile relay.py
systemctl stop iptv-manager
trap 'systemctl start iptv-manager || true' EXIT
cp -a "$D/app.py" /etc/iptv-manager.env "$B/"
"$D/.venv/bin/python" - "$DB" "$B/channels.db" <<'PY'
import sqlite3,sys
with sqlite3.connect(sys.argv[1]) as src, sqlite3.connect(sys.argv[2]) as dst:
 src.backup(dst)
PY
chmod 600 "$B/channels.db"
chmod 600 "$DB"
install -m 644 relay.py "$D/relay.py"
echo "Sauvegarde : $B"
if install -m 644 app.py "$D/app.py" && systemctl start iptv-manager && (for i in {1..30}; do if curl -fsS http://127.0.0.1:8000/health; then exit 0; fi; sleep 1; done; exit 1); then
 trap - EXIT
 echo ' V1.3 installée'
else
 systemctl stop iptv-manager || true
 cp -a "$B/app.py" "$D/app.py"
 echo 'Code V1.2 restauré (tables supplémentaires compatibles).'
 exit 1
fi
