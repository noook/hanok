#!/usr/bin/env bash
# The Proxmox firewall, kept in git. Rules live in firewall/: cluster.fw (shared), host.fw (the host itself) and one
# <number>.<name>.fw per guest. Run from the Mac:
#
#   ./firewall.sh diff     what differs between the host and git
#   ./firewall.sh apply    git -> host. The old rules come back by themselves if I lose access
#   ./firewall.sh pull     host -> git, after clicking in the web page: then read `git diff` and commit
set -euo pipefail
shopt -s nullglob
cd "$(dirname "$0")"
host="${PVE_HOST:-root@192.168.93.11}"
page="${PVE_PAGE:-https://${host#*@}:8006}"
# ControlPath=none: always a new connection. An open one survives new rules, so it would prove nothing.
# shellcheck disable=SC2086 # PVE_SSH holds several options
remote() { ssh -o ConnectTimeout=8 -o ControlPath=none ${PVE_SSH:-} "$host" "$@"; }

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
mkdir "$tmp/live" "$tmp/git"
# On the host a guest's file is only its number.
for f in firewall/*.fw; do
  n="$(basename "$f")"
  case "$n" in [0-9]*) n="${n%%.*}.fw" ;; esac
  cp "$f" "$tmp/git/$n"
done
fetch() {
  remote 'd=$(mktemp -d); cp /etc/pve/firewall/*.fw /etc/pve/local/host.fw "$d" 2>/dev/null; tar cf - -C "$d" .; rm -r "$d"' |
    tar xf - -C "$tmp/live"
}
differs() { ! diff -ruN "$tmp/live" "$tmp/git" >"$tmp/diff"; }

case "${1:-}" in
diff)
  fetch
  if differs; then sed "s|$tmp/live/|host: |; s|$tmp/git/|git:  |" "$tmp/diff"; exit 1; fi
  echo "The host has exactly the rules of git."
  ;;
pull)
  fetch
  for f in "$tmp"/live/*.fw; do
    n="$(basename "$f")"
    known=(firewall/"${n%.fw}".*.fw)
    cp "$f" "${known[0]:-firewall/$n}"
  done
  git --no-pager diff --stat -- firewall
  git status --short -- firewall
  ;;
apply)
  fetch
  if ! differs; then echo "Nothing to change."; exit 0; fi
  sed "s|$tmp/live/|host: |; s|$tmp/git/|git:  |" "$tmp/diff"
  if [ "${2:-}" != "--yes" ]; then read -rp "Apply this? [y/N] " answer; [ "$answer" = y ] || exit 1; fi

  # On the host: keep the old rules, start the two-minute timer that restores them, then put the new ones.
  tar cf - -C "$tmp/git" . | remote 'set -e
    d=/root/hanok-firewall; rm -rf $d; mkdir -p $d/new $d/old/guests; tar xf - -C $d/new
    cp /etc/pve/firewall/*.fw $d/old/guests/ 2>/dev/null || true
    cp /etc/pve/local/host.fw $d/old/ 2>/dev/null || true
    cat >$d/restore.sh <<"R"
#!/bin/sh
rm -f /etc/pve/firewall/*.fw /etc/pve/local/host.fw
cp /root/hanok-firewall/old/guests/*.fw /etc/pve/firewall/ 2>/dev/null
cp /root/hanok-firewall/old/host.fw /etc/pve/local/host.fw 2>/dev/null
logger -t hanok-firewall "old rules restored"
R
    chmod +x $d/restore.sh
    systemctl stop hanok-firewall-restore.timer 2>/dev/null || true
    systemd-run --quiet --collect --unit hanok-firewall-restore --on-active=120 --timer-property=AccuracySec=1s $d/restore.sh
    mkdir -p /etc/pve/firewall; rm -f /etc/pve/firewall/*.fw
    for f in $d/new/*.fw; do case $f in */host.fw) cp $f /etc/pve/local/host.fw ;; *) cp $f /etc/pve/firewall/ ;; esac; done
    # Proxmox skips a rule it cannot read and carries on: that would be a hole nobody sees, so any complaint stops here.
    if pve-firewall compile 2>&1 >/dev/null | grep -vE "^(trying to acquire lock.*| OK)?\$" >&2; then $d/restore.sh; echo "Refused: Proxmox does not understand the lines above. Old rules restored." >&2; exit 1; fi'

  printf 'Applied. Checking that I can still get in'
  for _ in 1 2 3 4 5; do printf .; sleep 3; done; echo
  if remote true && curl -sk --max-time 8 -o /dev/null "$page"; then
    remote 'systemctl stop hanok-firewall-restore.timer'
    echo "SSH and the Proxmox page answer. The new rules stay."
  else
    echo "No answer. Do nothing: the old rules come back within two minutes." >&2
    exit 1
  fi
  ;;
*) sed -n '2,8s/^# \{0,1\}//p' "$0"; exit 64 ;;
esac
