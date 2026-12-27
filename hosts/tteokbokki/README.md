# tteokbokki, the Proxmox host

A Minisforum NAB9S (i9-13900HK, 32 GB, one NVMe) with Proxmox VE 9.3. It replaces `tartiflette`. Why it is described here: ADR 0011. Commands run on the Mac, in this folder, unless they say otherwise.

| File | What |
|---|---|
| `answer.toml.example` | answers for the installer |
| `guests.yaml` | every guest: size, address, start order |
| `playbook.yaml`, `inventory.yaml`, `library/` | Ansible: makes the host match git |
| `firewall/`, `firewall.sh` | the firewall rules, and the script that puts them in place |

## Install

1. `cp answer.toml.example answer.toml` and fill it in. The two addresses to find on the machine: the network card's MAC (BIOS) and the SSD's model.
2. Put the public keys that may log in, one per line, in `authorized_keys` (gitignored).
3. Build the USB image with Proxmox's own tool. It is a Debian program, so on the Mac it runs in a container:

   ```bash
   docker run --rm -it --platform linux/amd64 -v "$PWD":/w -w /w debian:13 bash -c '
     apt-get update -q && apt-get install -yq ca-certificates curl xorriso >/dev/null
     curl -fsSo /usr/share/keyrings/proxmox-archive-keyring.gpg https://enterprise.proxmox.com/debian/proxmox-archive-keyring-trixie.gpg
     echo "deb [signed-by=/usr/share/keyrings/proxmox-archive-keyring.gpg] http://download.proxmox.com/debian/pve trixie pve-no-subscription" >/etc/apt/sources.list.d/pve.list
     apt-get update -q && apt-get install -yq proxmox-auto-install-assistant >/dev/null
     curl -fO https://enterprise.proxmox.com/iso/proxmox-ve_9.3-1.iso
     echo "cc4fc97b9ac3a5712ad5b665195753571923a18e11f5c2ebb113fdc29a50bd36  proxmox-ve_9.3-1.iso" | sha256sum -c
     proxmox-auto-install-assistant validate-answer answer.toml
     proxmox-auto-install-assistant prepare-iso proxmox-ve_9.3-1.iso --fetch-from iso --answer-file answer.toml --output tteokbokki.iso'
   ```

   Write `tteokbokki.iso` to a USB stick (balenaEtcher). It contains the hash of the root password: erase the stick afterwards.
4. Start the machine on the stick. **It erases the SSD named in the answer file without asking**, installs, and restarts. Remove the stick then.
5. `ansible-playbook -i inventory.yaml playbook.yaml --check --diff`, read it, then without `--check`.
6. `./firewall.sh apply`
7. In the web page (`https://192.168.93.11:8006`, `root`): Datacenter > Permissions > Two Factor, add a 6-digit code for `root@pam`.
8. On the host: `tailscale up --advertise-tags=tag:hypervisor --accept-dns=false --accept-routes=false`. This is the way in when `home-gateway` is down.

## Guests

`guests.yaml` is the list. The playbook reads what the host has and corrects the difference. So:

| To | Do |
|---|---|
| see if someone clicked something | `ansible-playbook … --check --diff`: every line shown differs from git |
| give a guest more disk | raise `disk`, run. Applied live; Debian grows its filesystem at the next start |
| more memory or threads | raise it, run, then restart that guest. The playbook lists who waits for a restart |
| add a guest | add an entry and `firewall/<number>.<name>.fw`, run both |
| rebuild a guest from nothing | delete it in the web page (untick "Protection" first), run, then its own setup |
| remove a guest | delete it in the web page, and here. The playbook never deletes |

What is inside a guest is not here: `docker-host` has the stacks, `hosts/hanok-ci` and `hosts/hermes-dev` have their `setup.sh`.

## Firewall

One file per guest, in Proxmox's own format, so a rule reads the same here and in the web page.

```bash
./firewall.sh diff      # what differs
./firewall.sh apply     # git -> host
./firewall.sh pull      # host -> git, after clicking in the page
```

Run it from a machine in the `management` list of `firewall/cluster.fw`: the Mac on its reserved address, or anything that arrives through `home-gateway`. From anywhere else it refuses to stay, because the new rules shut that machine out.

`apply` cannot lock me out for more than two minutes: the old rules come back on their own unless a new SSH connection and the web page both answer. It also refuses a file with a line Proxmox does not understand; Proxmox alone would skip that line and carry on.

Tested on 25 December 2026 on an emulated Proxmox 9.3: rules applied from a listed address stay, from an unlisted one the old rules came back within 144 seconds of the start, and a line with a typo is refused. The rules of `hanok-ci` and `docker-host` were tried on two small containers: the internet and the router's DNS answer, while Proxmox, another private network and the other guest do not, and they do once the rules are off. Not tried: the rules of the other guests, Tailscale, IPv6. Check again on the real machine, from inside `hanok-ci`.

`pull` loses the comments that stand on their own line in a file edited in the page: Proxmox rewrites the file. Look at `git diff` and put them back.

## Backups

ADR 0012. The server side is `hosts/family-dxp/pbs`. On this host, once:

```bash
pvesm add pbs nas --server <family-backup 100.x address> --datastore main \
  --username 'pve@pbs!tteokbokki' --password "$(read -rsp 'token: ' t; echo "$t")" \
  --fingerprint <printed by the server's setup.sh> --encryption-key autogen
cat /etc/pve/priv/storage/nas.enc     # into Bitwarden, "backup key, tteokbokki". Without it no backup can be read
pvesh create /cluster/backup --id nightly --schedule '02:30' --storage nas --all 1 --mode snapshot --notification-mode notification-system
```

The number of copies is decided on the server, so the job keeps everything.

**Knowing that it ran.** On healthchecks.io (free), a check "homelab backup": period 1 day, grace 6 hours. In Datacenter > Notifications, add two webhook targets, `backup-ok` (`<ping URL>`) and `backup-failed` (`<ping URL>/fail`), method POST, body `{{ url-encode title }}`. Then two matchers on `field exact:type=vzdump`: severity `info` to the first, `warning,error` to the second. A night without a message is an alarm too, which is the point.

**Restoring.** Datacenter > nas > the backup > Restore. Give it another number, untick "Start after restore" and remove its network card before starting: two copies of the same guest on the network fight. For one file: "File Restore" on the same page.

Once a quarter, restore the smallest guest that way and look inside.

## Heat

The cupboard has little air. With the door closed and every thread busy for an hour:

```bash
apt install -y stress-ng && stress-ng --cpu 0 --timeout 1h & watch -n5 sensors
```

Under 85 °C: leave `power_limit: 0` in `inventory.yaml`. Above: set 35, run the playbook with `--tags host`, test again.
