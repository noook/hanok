# The Proxmox host and its guests are in git

The first host was set up by hand over years. When it had to be replaced (four cores, always busy), nobody could say what was on it. The new one, `tteokbokki`, starts from this repo.

**Decision.**

- **Proxmox VE, installed from an answer file** (`hosts/tteokbokki/answer.toml.example`). NixOS with Incus was compared: it describes a host better, but has no equal to Proxmox's backups, and its web page is an extra.
- **A VM for anything with Docker or code I didn't write, a container for the rest.** A container shares the host's kernel; ADR 0004 made this choice for CI, this extends it to `docker-host` and the agents. Cost: a VM holds its memory even when idle.
- **`guests.yaml` lists every guest**, and an Ansible playbook makes the host match: it creates what is missing, changes what differs, and never deletes, shrinks or restarts. OpenTofu does the same job with a state file to store and protect; for six guests on one host, a small module that reads the live configuration is less to look after.
- **The firewall is files in git**, one per guest, put in place by `firewall.sh`. It restores the old rules by itself if the new ones lock me out, and it can pull back what was clicked in the web page.
- **Every guest is closed by default.** Nothing comes in but SSH from my machines and what a rule names. Guests that run code I didn't write reach the internet and nothing at home.

**Consequences.**

- A change made in the web page is a difference with git, visible with `--check --diff` and `firewall.sh diff`. It is not forbidden, it has to be brought back.
- Home Assistant installs and updates itself: only its size, address and firewall rules are here.
- The host has 32 GB, its maximum. The playbook refuses a list of guests that leaves less than 2 GB to the host.
