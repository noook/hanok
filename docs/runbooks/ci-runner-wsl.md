# An extra CI runner on a Windows PC (WSL2)

An optional second pool of runners, on a PC that is only on for this when I turn it on. It registers with the labels `hanok-ci,t1`: with the PC off the runners are offline and every job goes to `hanok-ci`; with it on, `pick-runner.yml` prefers `t1` (`docs/conventions.md`, "Preferring a faster runner when it is on"). It does not follow the isolation of ADR 0004: it is a Debian under WSL2 that can reach my LAN, for private repositories only, so keep it for a short time or put it on its own network.

## Set up

On Windows, with virtualization on in the firmware, from an admin PowerShell: `wsl --install -d Debian`, reboot, pick a user. Then `%USERPROFILE%\.wslconfig`:

```
[wsl2]
memory=24GB
```

Run `wsl --shutdown`, open Debian and:

```bash
# systemd, and no access to the Windows disks or Windows programs from jobs
sudo tee /etc/wsl.conf <<'CONF'
[boot]
systemd=true
[automount]
enabled=false
[interop]
enabled=false
CONF
```

`wsl --shutdown` again, then in Debian:

```bash
curl -fsSL https://get.docker.com | sudo sh
sudo apt install -y git jq gh libatomic1
sudo usermod -aG docker $USER      # then close and reopen the terminal
gh auth login                      # needs the `repo` scope
```

`libatomic1` is not in WSL's minimal Debian and Node 26 links against it: without it every `actions/setup-node` step ends with `exit code 127`.

Register the runners (the token comes from the API, no browser needed). The same loop with `i=1`..`6`:

```bash
V=$(gh api repos/actions/runner/releases/latest --jq .tag_name | tr -d v)
curl -fsSL -o ~/runner.tar.gz https://github.com/actions/runner/releases/download/v$V/actions-runner-linux-x64-$V.tar.gz
for i in 1 2 3 4 5 6; do
  mkdir -p ~/runner-$i && cd ~/runner-$i && tar xzf ~/runner.tar.gz
  ./config.sh --unattended --url https://github.com/<owner>/<repo> \
    --token "$(gh api -X POST repos/<owner>/<repo>/actions/runners/registration-token --jq .token)" \
    --name t1-wsl-$i --labels hanok-ci,t1 --work _work
  sudo ./svc.sh install
  cd ~
done
for u in $(systemctl list-unit-files 'actions.runner.*' --no-legend | awk '{print $1}'); do sudo systemctl disable --now $u; done
```

The last line leaves the services off when WSL starts, so the runners run only when asked: `sudo systemctl start $(systemctl list-unit-files 'actions.runner.*' --no-legend | awk '{print $1}')`. List the units by name: a glob in `systemctl start` only matches units that are already loaded.

## Check

The runners are Idle on the repository's Runners page after they start, and Offline after `wsl --shutdown`. Switching the PC off with runs in progress is safe: a job waiting for `t1` or running there when it goes away (power off, crash, sleep, `wsl --shutdown`) is caught by `runner-watch.yml`, which cancels its run and runs it again about two minutes later; the new attempt goes to `hanok-ci`. Letting the runs finish first only saves that restart. A run whose jobs show a `t1-wsl-*` runner name used them.

## Gaps against `hanok-ci`

The Proxmox VM has packages a minimal Debian lacks. A job that fails with `127` or `command not found` on a `t1-wsl-*` runner needs a package: install it with apt and add it here.
