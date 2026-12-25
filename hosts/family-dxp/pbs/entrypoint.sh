#!/bin/sh
# Starts the two halves of Proxmox Backup Server, what systemd does on a normal install: the privileged API as root,
# then the web page and backup traffic (port 8007) as the `backup` user. If one dies, the container stops and Docker
# starts it again.
set -eu
bin=/usr/lib/x86_64-linux-gnu/proxmox-backup
install -d -m 700 -o backup -g backup /etc/proxmox-backup
install -d -m 755 -o backup -g backup /run/proxmox-backup /var/lib/proxmox-backup /var/log/proxmox-backup /datastore

"$bin/proxmox-backup-api" &
api=$!
until [ -s /etc/proxmox-backup/authkey.pub ] && [ -s /etc/proxmox-backup/proxy.pem ]; do
  kill -0 "$api" || exit 1
  sleep 1
done
setpriv --reuid backup --regid backup --init-groups "$bin/proxmox-backup-proxy" &
proxy=$!

trap 'kill "$proxy" "$api" 2>/dev/null; wait; exit 0' TERM INT
while kill -0 "$api" 2>/dev/null && kill -0 "$proxy" 2>/dev/null; do sleep 5 & wait $! || true; done
echo "a Proxmox Backup Server process stopped" >&2
exit 1
