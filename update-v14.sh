#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
[[ $EUID == 0 ]]
D=/opt/iptv-manager; DB=/var/lib/iptv/channels.db
[[ -f "$D/relay.py" && -f "$DB" ]]
grep -q 'IPTV Manager Pro V1.3' "$D/app.py" || { echo 'V1.3 requise'; exit 1; }
"$D/.venv/bin/python" -m py_compile app.py relay.py advanced.py
B=$(mktemp -d /root/iptv-v13-XXXXXXXX)
systemctl stop iptv-manager
trap 'systemctl start iptv-manager || true' EXIT
cp -a "$D/app.py" "$D/relay.py" /etc/iptv-manager.env "$B/"
"$D/.venv/bin/python" - "$DB" "$B/channels.db" <<'PY'
import sqlite3,sys
with sqlite3.connect(sys.argv[1]) as s, sqlite3.connect(sys.argv[2]) as d: s.backup(d)
PY
chmod 600 "$B/channels.db"
echo "Sauvegarde : $B"
if install -m 644 app.py relay.py advanced.py "$D/" && systemctl start iptv-manager && (for i in {1..30}; do curl -fsS http://127.0.0.1:8000/health && exit 0; sleep 1; done; exit 1); then
 trap - EXIT; echo ' V1.4 preview installée'
else
 systemctl stop iptv-manager || true
 cp -a "$B/app.py" "$B/relay.py" "$D/"
 exit 1
fi
