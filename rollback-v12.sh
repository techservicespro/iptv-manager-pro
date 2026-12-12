#!/bin/bash
set -euo pipefail
[[ $EUID == 0 && $# == 1 ]]
B=$1
[[ "$B" == /root/iptv-v11-* && -f "$B/app.py" ]]
systemctl stop iptv-manager
trap 'systemctl start iptv-manager' EXIT
cp -a "$B/app.py" /opt/iptv-manager/app.py
# Keep database and credentials; V1.1 ignores additional tables.
