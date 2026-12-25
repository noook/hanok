# Homelable, the map of the homelab

`https://homelable.<tailnet>.ts.net`, my devices only. It holds two canvases (the infrastructure, and who reaches what on the tailnet), the inventory of devices and their notes. It is a picture to read, not the source of truth: hanok decides, the map follows.

It started in November 2026 as a local preview of the pull request that added the Tailscale import (Pouzor/homelable#627). That is part of 4.0.0, so this stack runs the official images.

## Install

1. Tag: `tag:homelable` is in `tailscale/policy.hujson`. Merge, and wait for the "Tailscale policy" run.
2. Auth key: Tailscale console > Settings > Keys, Reusable off, Pre-approved on, tag `tag:homelable`.
3. Password: choose one, save it in Bitwarden ("Homelable", user `neil`), and make its hash on docker-host:

   ```bash
   docker run --rm -it python:3.13-slim sh -c 'pip install -q bcrypt && python -c "import bcrypt,getpass; print(bcrypt.hashpw(getpass.getpass().encode(), bcrypt.gensalt()).decode())"'
   ```

4. Secrets, on the Mac: `sops stacks/homelable/secrets.enc.env`, with the names of `.env.example`. Put the hash between single quotes.
5. On docker-host: `cd /opt/hanok && git pull && scripts/up.sh homelable --profile tailnet`

Check: the address opens, and signs in.

## Bring the first map in

Once, before drawing anything in the new one. The new version converts the old database by itself and keeps a copy of it (`homelab.db.back-4.0.0`). Tested on 25 December 2026: 2 canvases, 226 nodes and 99 links before and after.

On the agent host:

```bash
docker exec homelable-pr627-backend-1 python -c "import sqlite3; s=sqlite3.connect('file:/app/data/homelab.db?mode=ro',uri=True); d=sqlite3.connect('/app/data/export.db'); s.backup(d)"
docker cp homelable-pr627-backend-1:/app/data/export.db ~/homelab.db
```

Copy `homelab.db` to docker-host (through the Mac, `scp`), then there:

```bash
docker compose -p homelable stop backend
docker run --rm -v homelable_data:/data -v "$PWD":/in:ro alpine sh -c 'rm -f /data/homelab.db-*; cp /in/homelab.db /data/homelab.db'
docker compose -p homelable start backend && rm homelab.db
```

Check: both canvases are there. Then remove the preview on the agent host: `docker compose -p homelable-pr627 down -v`, and its folder.

## Keep it true

| What | Who | When |
|---|---|---|
| Tailnet devices, tags, routes | the Tailscale import (Settings), automatic | daily |
| Proxmox host and guests | the Proxmox import, automatic | daily |
| Containers on docker-host, lines between services | an agent, from the compose files and the policy | after a change in hanok |
| A new physical device, cables, rooms | me | when it happens |

Both imports only read: an OAuth client with `devices:core:read` and `routes:read`, and a Proxmox token with the role `PVEAuditor`. Homelable is on docker-host, whose firewall closes the home network: the Proxmox import needs the line `OUT ACCEPT -dest <Proxmox host> -p tcp -dport 8006` in `hosts/tteokbokki/firewall/110.docker-host.fw`, above `GROUP internet-only`, and the matching `IN ACCEPT -source docker-host -p tcp -dport 8006` in `host.fw`. It opens the Proxmox login page to a machine that serves the internet, so I leave the import off until I miss it, and an agent updates the guests from `guests.yaml` instead. The same goes for "Scan Network": from docker-host it finds nothing, on purpose.

## Update

Change both image versions in `compose.yaml` (Renovate opens the pull request), read the changelog for "migration", then `scripts/up.sh homelable --profile tailnet`. It copies its database before converting it.
