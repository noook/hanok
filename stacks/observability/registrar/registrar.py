#!/usr/bin/env python3
"""
The registrar: a project advertises its Grafana dashboards and datasources with
Docker labels, the way a Traefik route is advertised (docs/adr/0010).

A container that carries

    observability.project=<name>      lowercase letters, digits, dashes
    observability.monitoring=<path>   a folder inside that container

is picked up within a minute, with nothing to add in this repository. The folder
holds

    dashboards/*.json     Grafana dashboard JSON, each with a `uid`
    datasources/*.json    the body of Grafana's POST /api/datasources, each with a `uid`;
                          ${NAME} is replaced by the container's own environment variable
                          NAME, so a password stays in the project's .env and never in a label

Dashboards go into the Grafana folder named after the project ("Dotori").

How it works: it lists the labelled containers and reads their folder and environment
through the read-only Docker proxy (a tar of that one folder, never the host's files),
then writes to Grafana's HTTP API as admin. It repeats every INTERVAL seconds and only
writes what is missing or changed, so a restart of Grafana, of a project or of the
registrar heals itself.

It never deletes: a dashboard of a project that went away stays until someone removes it
in Grafana. Alert rules are not handled yet (see the ADR).
"""

import base64
import hashlib
import io
import json
import os
import re
import sys
import tarfile
import time
import urllib.error
import urllib.parse
import urllib.request

LABEL_PROJECT = "observability.project"
LABEL_FOLDER = "observability.monitoring"
PROJECT_NAME = re.compile(r"^[a-z][a-z0-9-]{0,39}$")
ARCHIVED = re.compile(r"^[^/]+/(dashboards|datasources)/([^/]+\.json)$")
VARIABLE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
MAX_FILE = 2_000_000
MAX_FILES = 100
HEARTBEAT = "/tmp/heartbeat"


class Skip(Exception):
    """This project cannot be registered right now; the message says why."""


def log(message: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} {message}", flush=True)


def http(method: str, url: str, body=None, headers=None, timeout: int = 20):
    data = None
    sent = dict(headers or {})
    if body is not None:
        data = json.dumps(body).encode()
        sent["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, method=method, headers=sent)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


class Docker:
    def __init__(self, url: str):
        self.url = url.rstrip("/")

    def labelled(self) -> list[dict]:
        filters = urllib.parse.quote(json.dumps({"label": [LABEL_PROJECT]}))
        status, body = http("GET", f"{self.url}/containers/json?filters={filters}")
        if status != 200:
            raise RuntimeError(f"Docker answered {status} listing containers")
        return json.loads(body)

    def environment(self, container_id: str) -> dict:
        status, body = http("GET", f"{self.url}/containers/{container_id}/json")
        if status != 200:
            raise Skip(f"Docker answered {status} inspecting the container")
        pairs = (json.loads(body).get("Config") or {}).get("Env") or []
        return dict(pair.split("=", 1) for pair in pairs if "=" in pair)

    def folder(self, container_id: str, path: str) -> dict:
        """{'dashboards/x.json': bytes, 'datasources/y.json': bytes} from the labelled folder."""
        query = urllib.parse.quote(path)
        status, body = http("GET", f"{self.url}/containers/{container_id}/archive?path={query}", timeout=30)
        if status != 200:
            raise Skip(f"no folder {path} in the container (Docker answered {status})")
        files = {}
        with tarfile.open(fileobj=io.BytesIO(body)) as archive:
            for member in archive:
                found = ARCHIVED.match(member.name)
                if not member.isfile() or not found:
                    continue  # links, other folders and other file types are ignored
                if member.size > MAX_FILE or len(files) >= MAX_FILES:
                    raise Skip(f"{member.name} is too big or there are too many files")
                stream = archive.extractfile(member)
                if stream is not None:
                    files[f"{found.group(1)}/{found.group(2)}"] = stream.read()
        return files


class Grafana:
    def __init__(self, url: str, password: str):
        self.url = url.rstrip("/")
        token = base64.b64encode(f"admin:{password}".encode()).decode()
        self.headers = {"Authorization": f"Basic {token}"}

    def call(self, method: str, path: str, body=None):
        status, raw = http(method, f"{self.url}{path}", body, self.headers)
        if status == 401:
            raise RuntimeError(
                "Grafana refused the admin login: GRAFANA_ADMIN_PASSWORD is not the password stored in "
                "Grafana's database (the variable only applies when Grafana creates its database)")
        try:
            data = json.loads(raw) if raw else None
        except ValueError:
            data = None
        return status, data


def digest(*parts) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:16]


def substitute(value, env: dict):
    """Replace ${NAME} in every string of a datasource, from the container's environment."""
    if isinstance(value, str):
        def pick(match):
            if match.group(1) not in env:
                raise Skip(f"${{{match.group(1)}}} is not in the container's environment")
            return env[match.group(1)]
        return VARIABLE.sub(pick, value)
    if isinstance(value, dict):
        return {key: substitute(item, env) for key, item in value.items()}
    if isinstance(value, list):
        return [substitute(item, env) for item in value]
    return value


def parse(files: dict, env: dict):
    datasources, dashboards = [], []
    for name, raw in sorted(files.items()):
        try:
            content = json.loads(raw)
        except ValueError as error:
            raise Skip(f"{name} is not JSON ({error})")
        if not isinstance(content, dict) or not content.get("uid"):
            raise Skip(f"{name} needs a uid")
        if name.startswith("datasources/"):
            datasources.append((name, substitute(content, env)))
        else:
            dashboards.append((name, content))
    return datasources, dashboards


class Registrar:
    def __init__(self, docker: Docker, grafana: Grafana):
        self.docker, self.grafana = docker, grafana
        self.written = {}  # (kind, project, uid) -> digest of what this process last wrote

    def sync(self) -> None:
        chosen = {}
        for container in sorted(self.docker.labelled(), key=lambda c: c["Names"][0]):
            labels = container.get("Labels") or {}
            project, folder = labels.get(LABEL_PROJECT, ""), labels.get(LABEL_FOLDER, "")
            if not PROJECT_NAME.match(project):
                log(f"ignored {container['Names'][0]}: {LABEL_PROJECT}={project!r} is not a valid name")
            elif not folder.startswith("/") or ".." in folder.split("/"):
                log(f"ignored {container['Names'][0]}: {LABEL_FOLDER} must be an absolute path")
            elif project not in chosen:
                chosen[project] = (container, folder)
        for project, (container, folder) in chosen.items():
            try:
                self.register(project, container["Id"], folder)
            except Skip as why:
                log(f"{project}: skipped, {why}")
            except Exception as error:  # one project's trouble never stops the others
                log(f"{project}: failed, {type(error).__name__}: {error}")

    def register(self, project: str, container_id: str, folder: str) -> None:
        datasources, dashboards = parse(
            self.docker.folder(container_id, folder), self.docker.environment(container_id))
        folder_uid = f"project-{project}"
        for name, datasource in datasources:
            self.put_datasource(project, name, datasource)
        if dashboards:
            self.ensure_folder(folder_uid, project[:1].upper() + project[1:])
        for name, dashboard in dashboards:
            self.put_dashboard(project, name, dashboard, folder_uid)

    def ensure_folder(self, uid: str, title: str) -> None:
        status, _ = self.grafana.call("GET", f"/api/folders/{uid}")
        if status == 404:
            status, answer = self.grafana.call("POST", "/api/folders", {"uid": uid, "title": title})
            if status not in (200, 201):
                raise RuntimeError(f"Grafana refused the folder {title!r}: {status} {answer}")
            log(f"folder {title} created")
        elif status != 200:
            raise RuntimeError(f"Grafana answered {status} for the folder {uid}")

    def put_datasource(self, project: str, name: str, datasource: dict) -> None:
        uid = datasource["uid"]
        fingerprint = digest(datasource)
        status, _ = self.grafana.call("GET", f"/api/datasources/uid/{uid}")
        if status == 200 and self.written.get(("datasource", project, uid)) == fingerprint:
            return
        if status == 404:
            status, answer = self.grafana.call("POST", "/api/datasources", datasource)
            verb = "created"
        elif status == 200:
            status, answer = self.grafana.call("PUT", f"/api/datasources/uid/{uid}", datasource)
            verb = "updated"
        else:
            raise RuntimeError(f"Grafana answered {status} for the datasource {uid}")
        if status not in (200, 201):
            raise RuntimeError(f"Grafana refused {name}: {status} {answer}")
        self.written[("datasource", project, uid)] = fingerprint
        health, report = self.grafana.call("GET", f"/api/datasources/uid/{uid}/health")
        outcome = "reachable" if health == 200 else f"NOT reachable ({(report or {}).get('message', health)})"
        log(f"{project}: datasource {uid} {verb}, {outcome}")

    def put_dashboard(self, project: str, name: str, dashboard: dict, folder_uid: str) -> None:
        uid = dashboard["uid"]
        dashboard = {**dashboard, "id": None}
        fingerprint = digest(dashboard, folder_uid)
        status, current = self.grafana.call("GET", f"/api/dashboards/uid/{uid}")
        if status == 200 and (current or {}).get("meta", {}).get("folderUid") == folder_uid:
            # Already there. Same as what this process wrote last, or as what a previous one wrote
            # (Grafana keeps the message of every version; its first version always says "Initial save").
            if self.written.get(("dashboard", project, uid)) == fingerprint \
                    or self.latest_message(uid) == f"registrar {fingerprint}":
                self.written[("dashboard", project, uid)] = fingerprint
                return
        status, answer = self.grafana.call("POST", "/api/dashboards/db", {
            "dashboard": dashboard, "folderUid": folder_uid, "overwrite": True, "message": f"registrar {fingerprint}"})
        if status != 200:
            raise RuntimeError(f"Grafana refused {name}: {status} {answer}")
        self.written[("dashboard", project, uid)] = fingerprint
        log(f"{project}: dashboard {dashboard.get('title', uid)} written")

    def latest_message(self, uid: str):
        status, answer = self.grafana.call("GET", f"/api/dashboards/uid/{uid}/versions?limit=5")
        if status != 200:
            return None
        versions = answer.get("versions", []) if isinstance(answer, dict) else (answer or [])
        if not versions:
            return None
        return max(versions, key=lambda v: v.get("version", 0)).get("message")


def main() -> None:
    interval = int(os.environ.get("INTERVAL", "30"))
    registrar = Registrar(
        Docker(os.environ.get("DOCKER_URL", "http://docker-proxy:2375")),
        Grafana(os.environ.get("GRAFANA_URL", "http://lgtm:3000"), os.environ["GRAFANA_ADMIN_PASSWORD"]))
    log(f"registrar started, every {interval} s")
    while True:
        try:
            registrar.sync()
        except Exception as error:
            log(f"sync failed, {type(error).__name__}: {error}")
        open(HEARTBEAT, "w").close()
        time.sleep(interval)


if __name__ == "__main__":
    sys.exit(main())
