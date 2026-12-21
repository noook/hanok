"""Tests for registrar.py against a fake Docker API and a fake Grafana.

    python3 stacks/observability/registrar/test_registrar.py
"""

import base64
import io
import json
import re
import sys
import tarfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import registrar  # noqa: E402

PASSWORD = "s3cret"


def serve(handler_class):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_class)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def tar_of(root: str, files: dict, extra=None) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        for name, content in files.items():
            info = tarfile.TarInfo(f"{root}/{name}")
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))
        for info in extra or []:
            archive.addfile(info)
    return buffer.getvalue()


class FakeDocker:
    def __init__(self):
        self.containers = {}  # id -> {"name", "labels", "env", "files", "root"}

    def handler(outer):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

            def reply(self, status, body: bytes):
                self.send_response(status)
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                url = urlparse(self.path)
                if url.path == "/containers/json":
                    wanted = json.loads(parse_qs(url.query)["filters"][0])["label"][0]
                    rows = [{"Id": cid, "Names": ["/" + c["name"]], "Labels": c["labels"]}
                            for cid, c in outer.containers.items() if wanted in c["labels"]]
                    return self.reply(200, json.dumps(rows).encode())
                found = re.match(r"^/containers/(\w+)/(json|archive)$", url.path)
                if not found or found.group(1) not in outer.containers:
                    return self.reply(404, b"{}")
                container = outer.containers[found.group(1)]
                if found.group(2) == "json":
                    env = [f"{k}={v}" for k, v in container["env"].items()]
                    return self.reply(200, json.dumps({"Config": {"Env": env}}).encode())
                path = parse_qs(url.query)["path"][0]
                if path != container["path"]:
                    return self.reply(404, b"{}")
                return self.reply(200, tar_of(path.strip("/").split("/")[-1], container["files"], container.get("extra")))
        return Handler


class FakeGrafana:
    def __init__(self):
        self.reset()

    def reset(self):
        self.folders, self.datasources, self.dashboards = {}, {}, {}
        self.writes = []

    def handler(outer):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

            def reply(self, status, body):
                payload = json.dumps(body).encode()
                self.send_response(status)
                self.end_headers()
                self.wfile.write(payload)

            def authorised(self):
                expected = "Basic " + base64.b64encode(f"admin:{PASSWORD}".encode()).decode()
                return self.headers.get("Authorization") == expected

            def body(self):
                return json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")

            def do_GET(self):
                if not self.authorised():
                    return self.reply(401, {"message": "no"})
                path = urlparse(self.path).path
                if m := re.match(r"^/api/folders/([\w-]+)$", path):
                    uid = m.group(1)
                    return self.reply(200, {"uid": uid}) if uid in outer.folders else self.reply(404, {})
                if m := re.match(r"^/api/datasources/uid/([\w-]+)/health$", path):
                    return self.reply(200, {"status": "OK"})
                if m := re.match(r"^/api/datasources/uid/([\w-]+)$", path):
                    return self.reply(200, outer.datasources[m.group(1)]) if m.group(1) in outer.datasources else self.reply(404, {})
                if m := re.match(r"^/api/dashboards/uid/([\w-]+)/versions$", path):
                    return self.reply(200, {"continueToken": "", "versions": outer.dashboards[m.group(1)]["versions"]})
                if m := re.match(r"^/api/dashboards/uid/([\w-]+)$", path):
                    item = outer.dashboards.get(m.group(1))
                    if not item:
                        return self.reply(404, {})
                    return self.reply(200, {"dashboard": item["dashboard"], "meta": {"folderUid": item["folderUid"]}})
                self.reply(404, {})

            def do_POST(self):
                if not self.authorised():
                    return self.reply(401, {})
                path, data = urlparse(self.path).path, self.body()
                outer.writes.append(("POST", path))
                if path == "/api/folders":
                    outer.folders[data["uid"]] = data["title"]
                    return self.reply(200, data)
                if path == "/api/datasources":
                    outer.datasources[data["uid"]] = data
                    return self.reply(200, {"message": "Datasource added"})
                if path == "/api/dashboards/db":
                    uid = data["dashboard"]["uid"]
                    versions = outer.dashboards.get(uid, {}).get("versions", [])
                    # Like Grafana 13: the first version's message is always "Initial save".
                    message = data["message"] if versions else "Initial save"
                    versions = versions + [{"version": len(versions) + 1, "message": message}]
                    outer.dashboards[uid] = {"dashboard": data["dashboard"], "folderUid": data["folderUid"],
                                             "versions": versions, "overwrite": data["overwrite"]}
                    return self.reply(200, {"status": "success"})
                self.reply(404, {})

            def do_PUT(self):
                if not self.authorised():
                    return self.reply(401, {})
                path, data = urlparse(self.path).path, self.body()
                outer.writes.append(("PUT", path))
                if m := re.match(r"^/api/datasources/uid/([\w-]+)$", path):
                    outer.datasources[m.group(1)] = data
                    return self.reply(200, {"message": "Datasource updated"})
                self.reply(404, {})
        return Handler


DASHBOARD = {"uid": "dotori", "title": "Dotori", "panels": [], "id": 7}
DATASOURCE = {"uid": "dotori", "name": "dotori", "type": "grafana-postgresql-datasource",
              "url": "dotori-postgres:5432", "secureJsonData": {"password": "${GRAFANA_DB_PASSWORD}"}}


def files(dashboard=DASHBOARD, datasource=DATASOURCE):
    return {"dashboards/dotori.json": json.dumps(dashboard).encode(),
            "datasources/dotori.json": json.dumps(datasource).encode()}


class RegistrarTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.docker, cls.grafana = FakeDocker(), FakeGrafana()
        cls.docker_server = serve(cls.docker.handler())
        cls.grafana_server = serve(cls.grafana.handler())

    @classmethod
    def tearDownClass(cls):
        cls.docker_server.shutdown()
        cls.grafana_server.shutdown()

    def setUp(self):
        self.docker.containers = {"abc1": {
            "name": "dotori-postgres-1", "path": "/monitoring", "files": files(),
            "labels": {"observability.project": "dotori", "observability.monitoring": "/monitoring"},
            "env": {"GRAFANA_DB_PASSWORD": "pw-1"}}}
        self.grafana.reset()
        self.registrar = registrar.Registrar(
            registrar.Docker(f"http://127.0.0.1:{self.docker_server.server_port}"),
            registrar.Grafana(f"http://127.0.0.1:{self.grafana_server.server_port}", PASSWORD))

    def sync(self):
        self.grafana.writes.clear()
        self.registrar.sync()

    def test_first_sync_registers_everything(self):
        self.sync()
        self.assertEqual(self.grafana.folders, {"project-dotori": "Dotori"})
        stored = self.grafana.datasources["dotori"]
        self.assertEqual(stored["secureJsonData"]["password"], "pw-1")  # taken from the container's env
        self.assertEqual(stored["url"], "dotori-postgres:5432")
        item = self.grafana.dashboards["dotori"]
        self.assertEqual(item["folderUid"], "project-dotori")
        self.assertTrue(item["overwrite"])
        self.assertIsNone(item["dashboard"]["id"])  # a dashboard's id belongs to one Grafana

    def test_a_wrong_admin_password_writes_nothing_and_says_why(self):
        wrong = registrar.Registrar(self.registrar.docker, registrar.Grafana(self.registrar.grafana.url, "not-it"))
        with self.assertRaisesRegex(RuntimeError, "GRAFANA_ADMIN_PASSWORD"):
            wrong.grafana.call("GET", "/api/folders/x")
        wrong.sync()  # a project's failure is logged, never raised
        self.assertEqual((self.grafana.datasources, self.grafana.dashboards, self.grafana.folders), ({}, {}, {}))

    def test_second_sync_writes_nothing(self):
        self.sync()
        self.sync()
        self.assertEqual(self.grafana.writes, [])

    def test_a_restarted_registrar_rewrites_an_untouched_dashboard_at_most_once(self):
        self.sync()
        self.registrar = registrar.Registrar(self.registrar.docker, self.registrar.grafana)
        self.sync()
        self.assertLessEqual(self.grafana.writes.count(("POST", "/api/dashboards/db")), 1)
        self.sync()
        self.assertEqual(self.grafana.writes, [])

    def test_changed_dashboard_is_written_once(self):
        self.sync()
        self.docker.containers["abc1"]["files"] = files(dashboard={**DASHBOARD, "title": "Dotori v2"})
        self.sync()
        self.assertEqual(self.grafana.writes, [("POST", "/api/dashboards/db")])
        self.sync()
        self.assertEqual(self.grafana.writes, [])
        self.assertEqual(len(self.grafana.dashboards["dotori"]["versions"]), 2)

    def test_changed_password_updates_the_datasource(self):
        self.sync()
        self.docker.containers["abc1"]["env"]["GRAFANA_DB_PASSWORD"] = "pw-2"
        self.sync()
        self.assertEqual(self.grafana.writes, [("PUT", "/api/datasources/uid/dotori")])
        self.assertEqual(self.grafana.datasources["dotori"]["secureJsonData"]["password"], "pw-2")

    def test_a_wiped_grafana_is_filled_again(self):
        self.sync()
        self.grafana.reset()
        self.sync()
        self.assertIn("dotori", self.grafana.datasources)
        self.assertIn("dotori", self.grafana.dashboards)
        self.assertIn("project-dotori", self.grafana.folders)

    def test_unresolved_variable_registers_nothing_of_that_project(self):
        del self.docker.containers["abc1"]["env"]["GRAFANA_DB_PASSWORD"]
        self.sync()
        self.assertEqual((self.grafana.datasources, self.grafana.dashboards, self.grafana.folders), ({}, {}, {}))

    def test_one_broken_project_does_not_stop_another(self):
        self.docker.containers["bad1"] = {
            "name": "other-1", "path": "/m", "files": {"dashboards/x.json": b"{not json"},
            "labels": {"observability.project": "other", "observability.monitoring": "/m"}, "env": {}}
        self.sync()
        self.assertIn("dotori", self.grafana.dashboards)
        self.assertNotIn("project-other", self.grafana.folders)

    def test_invalid_labels_are_ignored(self):
        self.docker.containers["abc1"]["labels"]["observability.project"] = "Bad Name"
        self.sync()
        self.assertEqual(self.grafana.writes, [])
        self.docker.containers["abc1"]["labels"] = {"observability.project": "dotori", "observability.monitoring": "../etc"}
        self.sync()
        self.assertEqual(self.grafana.writes, [])

    def test_a_missing_uid_is_refused(self):
        self.docker.containers["abc1"]["files"] = files(dashboard={"title": "no uid"})
        self.sync()
        self.assertEqual(self.grafana.writes, [])

    def test_links_and_other_files_in_the_folder_are_ignored(self):
        link = tarfile.TarInfo("monitoring/dashboards/evil.json")
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
        self.docker.containers["abc1"]["extra"] = [link]
        self.docker.containers["abc1"]["files"]["notes.txt"] = b"hello"
        self.docker.containers["abc1"]["files"]["dashboards/readme.md"] = b"hello"
        self.sync()
        self.assertEqual(list(self.grafana.dashboards), ["dotori"])

    def test_two_containers_of_one_project_use_the_first_by_name(self):
        self.docker.containers["zzz9"] = {**self.docker.containers["abc1"], "name": "dotori-zzz-1",
                                          "files": files(dashboard={**DASHBOARD, "title": "from zzz"})}
        self.sync()
        self.assertEqual(self.grafana.dashboards["dotori"]["dashboard"]["title"], "Dotori")


if __name__ == "__main__":
    unittest.main(verbosity=2)
