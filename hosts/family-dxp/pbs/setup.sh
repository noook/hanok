#!/bin/sh
# Settings of the backup server, run once inside it (safe to run again): docker compose exec pbs /setup.sh
#
# - datastore `main`, cleaned by the server itself: old backups are pruned and checked here, never by Proxmox
# - admin@pbs, the login for the web page (asks for a password)
# - pve@pbs with the token the Proxmox host uses. Its role, DatastoreBackup, adds and reads backups and cannot delete
#   any: someone who takes over the server at home cannot destroy the copies.
set -eu
m() { proxmox-backup-manager "$@"; }
has() { m "$@" --output-format json; }

has datastore list | grep -q '"name":"main"' || m datastore create main /datastore --gc-schedule 'sat 05:00'
has prune-job list | grep -q '"id":"main"' || m prune-job create main --store main --schedule '04:30' \
  --keep-last 3 --keep-daily 7 --keep-weekly 4 --keep-monthly 3
has verify-job list | grep -q '"id":"main"' || m verify-job create main --store main --schedule 'sun 05:00' \
  --ignore-verified true --outdated-after 30

if ! has user list | grep -q '"userid":"admin@pbs"'; then
  printf 'Password for admin@pbs (web page), 12 characters or more: '
  [ -t 0 ] && stty -echo; read -r password; [ -t 0 ] && stty echo; echo
  m user create admin@pbs --password "$password"
  m acl update / Admin --auth-id admin@pbs
fi
if ! has user list | grep -q '"userid":"pve@pbs"'; then
  m user create pve@pbs
  m acl update /datastore/main DatastoreBackup --auth-id pve@pbs
  echo "Token for the Proxmox host. The value is shown once: save it in Bitwarden, \"PBS token, tteokbokki\"."
  m user generate-token pve@pbs tteokbokki
  m acl update /datastore/main DatastoreBackup --auth-id 'pve@pbs!tteokbokki'
fi
echo "Fingerprint, for the Proxmox host:"
m cert info | grep -i fingerprint
