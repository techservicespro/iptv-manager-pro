#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
read -rp 'Nom DNS public (ex: iptv.example.com): ' DOMAIN
[[ "$DOMAIN" =~ ^[a-zA-Z0-9][a-zA-Z0-9.-]+$ ]] || exit 1
apt-get update
apt-get install -y python3-venv caddy ffmpeg openssl
id iptv >/dev/null 2>&1 || useradd --system --home /var/lib/iptv --shell /usr/sbin/nologin iptv
install -d -m 755 /opt/iptv-manager
install -d -o iptv -g iptv -m 700 /var/lib/iptv
install -m 644 app.py requirements.txt /opt/iptv-manager/
python3 -m venv /opt/iptv-manager/.venv
/opt/iptv-manager/.venv/bin/pip install -r requirements.txt
if [ ! -f /etc/iptv-manager.env ]; then
 umask 077
 printf 'BASE_URL=https://%s\nADMIN_PASSWORD=%s\nPLAYLIST_TOKEN=%s\nDB=/var/lib/iptv/channels.db\n' "$DOMAIN" "$(openssl rand -hex 16)" "$(openssl rand -hex 24)" > /etc/iptv-manager.env
fi
cat > /etc/systemd/system/iptv-manager.service <<'UNIT'
[Unit]
After=network-online.target
[Service]
User=iptv
Group=iptv
EnvironmentFile=/etc/iptv-manager.env
WorkingDirectory=/var/lib/iptv
Environment=PATH=/opt/iptv-manager/.venv/bin:/usr/bin:/bin
ExecStart=/opt/iptv-manager/.venv/bin/uvicorn app:app --app-dir /opt/iptv-manager --host 127.0.0.1 --port 8000 --no-access-log
Restart=on-failure
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ReadWritePaths=/var/lib/iptv
[Install]
WantedBy=multi-user.target
UNIT
printf '%s {\n reverse_proxy 127.0.0.1:8000\n}\n' "$DOMAIN" > /etc/caddy/Caddyfile
systemctl daemon-reload
systemctl enable --now iptv-manager caddy
systemctl restart iptv-manager caddy
cat /etc/iptv-manager.env
