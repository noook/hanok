# Projects advertise their dashboards and datasources with labels

ADR 0003 mounted each project's `dashboards/` and `alert-rules/` folder into Grafana: one mount per project in `stacks/observability/compose.yaml`, with the project's checkout path on docker-host in it. Adding dotori would have meant another line here and its database password in this repository's secrets, so that Grafana could read its Postgres. More projects will come.

**Decision.** A project advertises itself, the way a Traefik route is advertised. One of its containers carries two labels:

```yaml
labels:
  observability.project: dotori             # lowercase letters, digits, dashes
  observability.monitoring: /monitoring     # a folder inside that container
```

The folder holds `dashboards/*.json` (Grafana dashboard JSON) and `datasources/*.json` (the body of Grafana's `POST /api/datasources`), each with a `uid`. In a datasource, `${NAME}` is replaced by the environment variable `NAME` of that same container, so a password stays in the project's own `.env`.

The `registrar` service (`stacks/observability/registrar/`) lists the labelled containers through the Docker proxy Alloy already uses (read-only), reads their environment and a tar of that one folder, and writes to Grafana's HTTP API as admin, every 30 seconds. It writes only what is missing or changed, so a restart of Grafana, of the project or of the registrar heals itself. Dashboards go into a Grafana folder named after the project. A database or service Grafana must reach joins the `observability` network under an alias.

**Why not the others.**

- *One mount per project (ADR 0003):* a line and a path in this repository per project, and datasource passwords in its secrets.
- *The dashboard or the password in a label:* labels show in `docker inspect`, and a dashboard is too big for one.
- *A Grafana token handed to each project, which pushes at deploy time:* Grafana's open-source edition has no scoped roles, so every project would hold an admin token, and the push is one more step to forget. The registrar keeps the admin password inside this stack.
- *Files provisioned from a shared folder:* Grafana reads datasources and rules only at start.

**Consequences.**

- A new project changes nothing here. Its own repository carries the labels and the folder.
- The registrar never deletes. A dashboard of a project that went away stays until someone removes it in Grafana.
- A change made in Grafana's page stays until the file changes or the registrar restarts, then the file wins.
- Whoever can set labels on a container of docker-host can create dashboards and datasources in Grafana, as with Traefik routes.
- Alert rules are not handled: they still use the mounts of ADR 0003. They can follow the same pattern (`alert-rules/*.json` through Grafana's provisioning API) when a project other than Plouf needs them. Plouf keeps its mount for now.
- Tests: `python3 stacks/observability/registrar/test_registrar.py` (a fake Docker and a fake Grafana). The first run against the real `otel-lgtm` image registered dotori's dashboard and its Postgres datasource, and the datasource health check passed.
