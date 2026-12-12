#!/bin/bash
set -euo pipefail
[[ $EUID == 0 ]]
B=${1:?Chemin sauvegarde requis}; D=/opt/iptv-manager
[[ -f "$B/app.py" && -f "$B/relay.py" ]]
systemctl stop iptv-manager
trap 'systemctl start iptv-manager' EXIT
cp -a "$B/app.py" "$B/relay.py" "$D/"
echo 'Code V1.3 restauré. Base conservée. Le jeton principal V1.3 issu du fichier env redevient actif : le renouveler avant exposition publique.'
