# One backup server, on the family's NAS

No guest of the homelab was backed up. Two designs were written first: scripts that copy data out of each guest with restic, and a backup server at home copied every night to a second one. Both work, and both are more than one person wants to look after.

**Decision.** Proxmox's own backup job sends every guest, every night, to **one Proxmox Backup Server in a container on the family's NAS**, over Tailscale (`hosts/family-dxp/pbs`). One job, one place, one page to look at.

It covers the four things that can go wrong:

| What happens | Why this is enough |
|---|---|
| The server or its SSD dies | the copies are on other disks, in RAID 1 |
| Theft, fire, flood | they are in another town |
| A bad update, a deleted file | 7 days, 4 weeks, 3 months of history; one file or a whole guest can be restored |
| Someone takes over the Proxmox host | its token adds backups and cannot delete them. The NAS removes the old ones |

- **Encrypted before leaving.** The NAS's administrators can delete the copies, not read them. The key is on the host and in Bitwarden: without it the backups are worthless.
- **The image is built here from Proxmox's packages.** The usual community image calls itself unmaintained.
- **Silence is an alarm.** Proxmox reports each result to healthchecks.io, which warns when a night passes without news (`hosts/tteokbokki/README.md`, "Backups").

**Accepted.** A restore comes over the family's internet line: hours for the biggest guest, not minutes. The night's window is short enough for a homelab, where a day of data can be lost. If restores prove too slow, a second line in the same job sends a copy to an SSD in the server's free bay.
