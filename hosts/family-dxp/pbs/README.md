# The homelab's backups, on the NAS

Proxmox Backup Server in a container, reached only through its own Tailscale device (`tag:backup`, port 8007), and only by the Proxmox host. Why here and why one: ADR 0012.

It needs little: 30 MB of memory at rest, capped at 1.5 GB. Backups are encrypted at home, so nothing here can be read on the NAS.

## Install (on the NAS, over SSH)

1. Tailnet: `tag:backup` and `tag:hypervisor` are in `tailscale/policy.hujson`. Merge, wait for the "Tailscale policy" run, then create a single-use key tagged `tag:backup`.
2. Copy this folder to the NAS's docker folder. `cp .env.example .env && chmod 600 .env`, fill it in. `DATASTORE` is a new, empty folder on Pool 1.
3. `sudo docker compose up -d --build` (about 5 minutes the first time)
4. `sudo docker compose exec pbs /setup.sh`: choose a password for the web page. It prints a token and a fingerprint. Both go in Bitwarden, "PBS token, tteokbokki".
5. In the Tailscale console, note the 100.x address of `<site>-backup`.

Check, on the Proxmox host: `curl -sk -o /dev/null -w '%{http_code}\n' https://<100.x>:8007/` prints `200`. Then `hosts/tteokbokki/README.md`, "Backups".

The web page is at `https://<site>-backup:8007` from my devices, login `admin@pbs`, realm "Proxmox Backup authentication server". The browser warns about the certificate: it is the server's own.

## Every day, without anyone

02:30 the Proxmox host sends what changed. 04:30 old copies are removed (3 last, 7 days, 4 weeks, 3 months). Saturday, their space is freed. Sunday, copies not checked for a month are read again in full.

## Update

Twice a year, or when Proxmox VE changes version. Newest version number: `http://download.proxmox.com/debian/pbs/dists/trixie/pbs-no-subscription/binary-amd64/Packages`. Change it twice in `compose.yaml`, then `sudo docker compose up -d --build`.

## If the NAS dies

The homelab still runs; only its history is gone. Install this again anywhere, point the Proxmox host at it, and the next night makes a full copy.
