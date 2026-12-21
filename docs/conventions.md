# Conventions

## Exposure

| Who should reach it | How | What the stack does |
|---|---|---|
| Anyone (a public site) | Cloudflare tunnel, then Traefik | joins the external `proxy` network; labels `traefik.enable=true`, `traefik.docker.network=proxy`, a router with `entrypoints=web` and a literal-backtick `Host()` rule. TLS ends at Cloudflare, so no `tls` label. The tunnel already sends `*.nook.sh` to Traefik: no DNS or tunnel change per service. |
| Only my devices | a Tailscale sidecar | a `tailscale/tailscale` container with `TS_HOSTNAME=<service>`, a tag, and a serve config (`stacks/<stack>/tailscale/<service>.json`) proxying to the service. Userspace mode (`TS_USERSPACE=true`): no `/dev/net/tun`, no capabilities. Funnel always off. |
| Nobody from outside | nothing | no `ports:` entry, or `127.0.0.1:<port>` only, for an SSH tunnel. |

A service is never published on the host's LAN address.

## Monitoring a project

A project joins the external `observability` network and uses some of these:

| Want | Do |
|---|---|
| Its container logs in Loki | nothing: every container is collected, labelled `compose_project`, `compose_service`, `container` |
| Keep a container's logs out (it prints secrets, or it is noisy) | label `observability.logs: "false"` |
| Prometheus metrics it serves | labels `observability.scrape: "true"`, `observability.port: "<port>"`, optionally `observability.path: "/metrics"`; the container must be on the `observability` network |
| OpenTelemetry (metrics, traces, logs) | `OTEL_EXPORTER_OTLP_ENDPOINT=http://lgtm:4318` |
| Dashboards and datasources | label one of its containers `observability.project: <name>` and `observability.monitoring: <folder in the container>`, and mount the folder there (read-only). The folder holds `dashboards/*.json` and `datasources/*.json`; a datasource password is written `${VAR}` and comes from that container's environment. The `registrar` writes them into Grafana within a minute, dashboards into a folder named after the project, capitalised. A database Grafana must reach joins the `observability` network under an alias (`dotori-postgres`). Nothing to change in this repository ([ADR 0010](adr/0010-projects-advertise-their-dashboards-with-labels.md)). Nothing is ever deleted: remove an old dashboard in Grafana. |
| Alert rules | keep them in the project's repo in `provisioning/alert-rules.yaml` (or `alert-rules/*.yaml`) and add one read-only mount of that folder at `/projects/<name>` to `stacks/observability/compose.yaml`. Alert rules should name the project's Grafana folder. |
| Jump between a trace and its logs | write JSON log lines with a `trace_id` field and send them over OTLP: Loki shows a "Trace" link on the line, and Tempo's "Logs for this span" finds the lines of the same `service.name` (`grafana/provisioning/trace-log-links.yaml`) |
| Alerts delivered | nothing: the homelab owns the contact point (Telegram) and the notification policy; alerts are grouped by folder |

Datasource uids in dashboards and rules: `prometheus`, `loki`, `tempo`.

## A project's tailnet rules

A project that needs machines of its own on the tailnet brings `.hanok/tailnet.hujson` in its repository: `tagOwners`, `grants` and `tests`, only for the tags named after it (`tag:<repository>-*`), and installs the `hanok-tailnet` GitHub App on its repository. hanok's workflow adds it at the next hourly run. The rules a fragment must follow, and what it cannot do: `docs/tailscale-policy.md`, ADR 0007.

## Naming

- A stack, its directory and its Compose project are named after the project, not the technology: `obsidian-livesync`, not `couchdb`.
- Every compose file starts with `name: <stack>`, so the project name (and its volume names) does not depend on the directory.
- Images are pinned to an exact version. Renovate opens a pull request for each update.

## Secrets

- `stacks/<stack>/secrets.enc.env`, encrypted with SOPS for the age keys in `.sops.yaml` (my Mac and docker-host). Edit with `sops stacks/<stack>/secrets.enc.env`.
- Every key a stack reads is listed, without values, in `stacks/<stack>/.env.example`.
- Plain `.env` files are for local tests only and are gitignored.
- GitHub Actions secrets of hanok, for the tailnet policy workflow: `HANOK_APP_KEY` (the hanok-tailnet App), `TS_OAUTH_ID` / `TS_OAUTH_SECRET` (applies the policy), `TAILNET_GROUPS` (who is in each household, `docs/tailscale-policy.md`). Their readable copies are in Bitwarden.
- The repo is meant to become public: no plain secret, no personal email, no tailnet name in committed files (they come from secrets or `${TS_CERT_DOMAIN}`).

## Using the CI runner

Private repositories can run their GitHub Actions jobs on `hanok-ci`, a VM on the homelab (ADR 0004), instead of paying for hosted minutes. Never a public repository.

1. Register the repository on the VM: `docs/runbooks/ci-runner.md`, "Register a repository".
2. In every job: `runs-on: ${{ vars.CI_RUNNER || 'ubuntu-latest' }}`. Set the repository variable `CI_RUNNER` to `hanok-ci` to use the VM; unset it to fall back to GitHub's runners.
3. Service containers publish on the VM itself, shared with every other job. Never a fixed host port (`5432:5432`): use `- 5432` and read the port Docker picked from `${{ job.services.<service>.ports['5432'] }}`, in a step (that context is not available in a job's `env`).
4. Nothing on the VM reaches the LAN or the tailnet. A job that needs a homelab service cannot run there.
5. The VM is not GitHub's hosted image: it only has Docker, git, curl, jq and `gh`. A step that calls another tool directly needs a setup action (`actions/setup-node`…) or a line in `hosts/hanok-ci/setup.sh`. The first Release on the VM failed this way (`gh: command not found`).


### Preferring a faster runner when it is on

A machine that is only sometimes on (an extra runner with the labels `hanok-ci,t1`, `docs/runbooks/ci-runner-wsl.md`) is chosen per run by the reusable workflow `.github/workflows/pick-runner.yml`. GitHub gives a job to any idle runner whose labels match, in no set order, so a label shared by both groups cannot express "this one first".

1. Create a fine-grained token on the repository's owner with read access to the repository's **Administration** (it lists the runners; the default token cannot) and store it as the repository secret `RUNNERS_TOKEN`.
2. Add a job that calls the workflow, and give each real job one slot of its answer, slowest job first:

   ```yaml
   jobs:
     pick:
       uses: noook/hanok/.github/workflows/pick-runner.yml@v3
       permissions:
         actions: write # starts runner-watch.yml
       with:
         fallback: ${{ vars.CI_RUNNER || 'ubuntu-latest' }}
         job-count: 2 # as many as the parallel jobs of the workflow
       secrets:
         RUNNERS_TOKEN: ${{ secrets.RUNNERS_TOKEN }}
     integration:
       needs: pick
       runs-on: ${{ fromJSON(needs.pick.outputs.runners)[0] }}
     unit:
       needs: pick
       runs-on: ${{ fromJSON(needs.pick.outputs.runners)[1] }}
   ```

   A workflow with one job reads `needs.pick.outputs.runner` (slot 0) and can leave `job-count` out.
3. Add `.github/workflows/runner-watch.yml` to the repository: the caller written at the top of hanok's `.github/workflows/runner-watch.yml` (`workflow_dispatch`, one watcher at a time, `actions: write`). `pick` starts it on the default branch whenever it gives a job to `t1`.
4. A workflow that another one calls (`uses: ./.github/workflows/ci.yml`) needs `secrets: inherit` on that call, or the token does not reach `pick`, and must grant `actions: write` to that call: a called workflow never gets more than its caller grants.
5. Each job gets `t1` as long as there is an online `t1` runner for it, busy or idle: a busy one takes the job when it finishes, and on that machine waiting is faster than running on `hanok-ci`. Only the jobs beyond the number of online `t1` runners get the fallback (a partial load), the last slots first; with the extra machine off, every job gets the fallback. Without the secret, or when GitHub's API fails, every job gets the fallback and a warning: it never fails a run. The job summary says how the jobs were split.
6. If the machine goes away (power off, crash, sleep) while a job waits for `t1` or runs there, the watcher cancels that run once the job has looked stuck for 90 seconds and runs it again, all jobs; the new `pick` sends them to the fallback. It skips a run that a newer one of the same branch superseded, and stops after the third attempt (a machine that keeps flapping). A job queued while `t1` runners are online but busy is left to wait.
7. `pick` and the watcher run on `hanok-vm`, a label only the VM's runners carry (`hosts/hanok-ci/add-repo.sh`), so they never die with the `t1` machine, which also carries `hanok-ci`. With a fallback other than `hanok-ci` they run on the fallback (input `control` to choose).
8. `v1` (one label for every job, `t1` only when `min-idle` runners are idle) and `v2` (no watcher, runs on `hanok-ci`) stay for callers not moved yet. The step scripts must work with jq 1.6 to 1.8 (1.8 changed how `as` binds: parenthesise `(… as $x | …)`; 1.6 rejects `$label`).
9. A `pick` job takes a runner for a few seconds. Give it the same `if` as the jobs that follow, so a skipped workflow (a draft pull request) does not start it.
