"""Who may use the lab's services (the security audit of 2026-12-09).

The services have no logins: the learner's browser holds their tokens. So each one answers only the host
names the lab is reached by (against DNS rebinding), accepts sockets and changes only from the lab's own
pages (a browser names the page in Origin), and takes JSON only when it says it is JSON (which another
site's page can't send without a CORS preflight). Elasticsearch is reached through the gateway, which
refuses web pages. These tests drive the real handlers and read the real configuration.
"""

import base64
import importlib.util
import json
import os
import re
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("LOG_DIR", tempfile.mkdtemp(prefix="request-guards-"))
sys.path.insert(0, str(ROOT / "learning-service"))
sys.path.insert(0, str(ROOT / "learning-service" / "engine"))


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


telemetry = load_module("guards_telemetry", ROOT / "telemetry/service.py")
learning = load_module("guards_learning", ROOT / "learning-service/server.py")
controller = load_module("guards_controller", ROOT / "scenario-controller/controller.py")
microservice = load_module("guards_microservice", ROOT / "microservice/service.py")
FOREIGN = "https://attacker.example"


class Serving:
    """A module's real handler on an ephemeral port."""

    def __init__(self, handler):
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def request(self, path, method="GET", body=None, headers=None):
        data = None if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode())
        request = Request(f"http://127.0.0.1:{self.port}{path}", data=data, method=method, headers=headers or {})
        try:
            with urlopen(request, timeout=10) as response:
                return response.status
        except HTTPError as error:
            return error.code

    def upgrade(self, path, headers=None):
        """Open a WebSocket; returns the handshake's status code and the open socket."""
        connection = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        lines = {"Host": f"127.0.0.1:{self.port}", "Upgrade": "websocket", "Connection": "Upgrade",
                 "Sec-WebSocket-Key": base64.b64encode(os.urandom(16)).decode(), "Sec-WebSocket-Version": "13", **(headers or {})}
        connection.sendall((f"GET {path} HTTP/1.1\r\n" + "".join(f"{key}: {value}\r\n" for key, value in lines.items()) + "\r\n").encode())
        response = b""
        while b"\r\n\r\n" not in response:
            chunk = connection.recv(1)
            if not chunk:
                break
            response += chunk
        return int(response.split(b" ", 2)[1]), connection


def masked_frame(payload, opcode=1):
    data = payload.encode()
    mask = os.urandom(4)
    header = bytes([0x80 | opcode]) + (bytes([0x80 | len(data)]) if len(data) < 126 else bytes([0x80 | 126]) + struct.pack("!H", len(data)))
    return header + mask + bytes(value ^ mask[index % 4] for index, value in enumerate(data))


class TelemetrySocketTests(unittest.TestCase):
    def setUp(self):
        self.service = Serving(telemetry.Handler)

    def tearDown(self):
        self.service.close()

    def test_only_the_launchers_own_pages_can_open_the_telemetry_socket(self):
        own = f"http://127.0.0.1:{self.service.port}"
        cases = (({"Origin": FOREIGN}, 403), ({"Origin": "null"}, 403), ({"Origin": own}, 101),
                 # Behind a proxy that rewrote Host, the browser still says the page is same-origin.
                 ({"Origin": "https://lab.example", "Sec-Fetch-Site": "same-origin"}, 101),
                 ({}, 101), ({"Origin": own, "Host": "attacker.example"}, 421))
        for headers, expected in cases:
            with self.subTest(headers=headers):
                status, connection = self.service.upgrade("/ws", headers)
                connection.close()
                self.assertEqual(status, expected)

    def test_a_socket_that_floods_events_is_closed(self):
        status, connection = self.service.upgrade("/ws", {"Origin": f"http://127.0.0.1:{self.service.port}"})
        self.assertEqual(status, 101)
        with mock.patch.object(telemetry, "emit") as emit:
            connection.sendall(b"".join(masked_frame(json.dumps({"type": "flood"})) for _ in range(int(telemetry.WS_MESSAGE_BURST) + 30)))
            received = b""
            try:
                while chunk := connection.recv(65536):
                    received += chunk
            except OSError:
                pass
        connection.close()
        self.assertLessEqual(emit.call_count, telemetry.WS_MESSAGE_BURST + 2)
        self.assertIn(struct.pack("!H", 1008), received)  # closed for a policy violation


class LearningServiceGuardTests(unittest.TestCase):
    def setUp(self):
        self.service = Serving(learning.Handler)
        self.calls = []
        self.patch = mock.patch.object(learning, "http_json", lambda url, method="GET", *args, **kwargs: (self.calls.append((method, url)), (404, {}))[1])
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.service.close()

    def test_only_the_labs_pages_open_a_session_socket(self):
        path = "/api/sessions/session-unknown/events?token=x"

        def status(origin):
            code, connection = self.service.upgrade(path, {"Origin": origin})
            connection.close()
            return code

        self.assertEqual(status(FOREIGN), 403)
        # The lab's own origins pass the guard (and then find no such session).
        for origin in ("http://localhost:5601", f"http://127.0.0.1:{self.service.port}"):
            self.assertEqual(status(origin), 404, origin)

    def test_another_sites_page_or_host_name_changes_nothing(self):
        body = {"scenario": "http-error-regression", "scenario_key": "quiet-river-signal", "mode": "guided"}
        json_type = {"Content-Type": "application/json"}
        cases = (({**json_type, "Origin": FOREIGN}, 403), ({"Content-Type": "text/plain"}, 415),
                 ({**json_type, "Host": "attacker.example"}, 421), ({"Content-Type": "application/x-www-form-urlencoded"}, 415))
        for headers, expected in cases:
            with self.subTest(headers=headers):
                self.assertEqual(self.service.request("/api/runs", "POST", body, headers), expected)
        self.assertEqual(self.service.request("/api/runs/run-000000000000", "DELETE", headers={"Origin": FOREIGN}), 403)
        self.assertEqual(self.service.request("/health", headers={"Host": "attacker.example"}), 421)
        self.assertEqual(self.calls, [])  # nothing reached the controller

    def test_the_launchers_closing_beacon_is_still_accepted(self):
        # navigator.sendBeacon sends text/plain; the discard it carries is checked by its run token.
        status = self.service.request("/api/runs/run-000000000000/discard", "POST", {"run_token": "unknown"},
                                      {"Content-Type": "text/plain;charset=UTF-8", "Origin": "http://localhost:8090"})
        self.assertEqual(status, 401)

    def test_host_names(self):
        self.assertEqual([learning.host_name(value) for value in ("LocalHost:5601", "[::1]:8091", "127.0.0.1", "")],
                         ["localhost", "::1", "127.0.0.1", ""])


class ControllerGuardTests(unittest.TestCase):
    def test_posts_must_be_json(self):
        service = Serving(controller.Handler)
        try:
            self.assertEqual(service.request("/api/runs", "POST", b'{"scenario":"slow-payments"}', {"Content-Type": "text/plain"}), 415)
            with mock.patch.object(controller, "create_run", side_effect=controller.RunLimitReached("20 investigations are already open.")):
                self.assertEqual(service.request("/api/runs", "POST", {"scenario": "slow-payments"}, {"Content-Type": "application/json"}), 429)
        finally:
            service.close()

    def test_open_runs_are_capped(self):
        template = json.loads((ROOT / "learning/scenarios/http-error-regression/scenario.json").read_text())
        manifest = controller.materialize(template, 4242, run_id="run-0000000c0a01")
        active = {f"run-active{index:06d}": {"state": "READY"} for index in range(3)}
        with mock.patch.object(controller, "MAX_ACTIVE_RUNS", 3), mock.patch.dict(controller.runs, active, clear=True), \
                mock.patch.object(controller, "load_template", return_value=template), mock.patch.object(controller, "catalog_entry", return_value=None), \
                mock.patch.object(controller, "materialize", return_value=manifest), mock.patch.object(controller.threading, "Thread"):
            with self.assertRaises(controller.RunLimitReached):
                controller.create_run(scenario_name="http-error-regression")
            self.assertNotIn(manifest["run_id"], controller.runs)
            # Ended runs don't count.
            controller.runs["run-active000000"]["state"] = "COMPLETED"
            with mock.patch.object(controller, "MANIFEST_DIR", Path(tempfile.mkdtemp(prefix="guard-manifests-"))):
                controller.create_run(scenario_name="http-error-regression")
            self.assertIn(manifest["run_id"], controller.runs)


class MicroserviceGuardTests(unittest.TestCase):
    def test_a_fault_must_be_posted_as_json(self):
        service = Serving(microservice.Handler)
        fault = {"scenario_id": "guard", "fault": "latency", "delay_ms": 1, "paths": ["/never"]}
        try:
            self.assertEqual(service.request("/_control/fault", "POST", fault, {"Content-Type": "text/plain"}), 415)
            self.assertEqual(service.request("/_control/fault", "POST", fault, {"Content-Type": "application/json"}), 200)
            self.assertEqual(service.request("/_control/fault?scenario_id=guard", "DELETE"), 200)
        finally:
            service.close()


class ConfigurationTests(unittest.TestCase):
    def test_the_gateway_checks_host_names_and_keeps_web_pages_from_elasticsearch(self):
        conf = (ROOT / "kibana-gateway/nginx.conf").read_text(encoding="utf-8")
        servers = conf.split("  server {")[1:]
        self.assertEqual(len(servers), 2)
        for server in servers:
            self.assertIn("if ($lab_host_allowed = 0) {\n      return 421;", server)
        elasticsearch = next(server for server in servers if "listen 9200;" in server)
        self.assertIn("if ($from_web_page) {\n      return 403;", elasticsearch)
        self.assertIn("proxy_pass http://elasticsearch:9200;", elasticsearch)
        socket_route = conf[conf.index("location = /ws {"):]
        self.assertIn("proxy_set_header Host $http_host;", socket_route[:socket_route.index("}")])

    def test_only_the_browser_facing_ports_are_published_and_elasticsearch_only_through_the_gateway(self):
        config = json.loads(subprocess.run(["docker", "compose", "config", "--format", "json"], cwd=ROOT, capture_output=True, text=True, check=True).stdout) \
            if subprocess.run(["docker", "compose", "version"], capture_output=True).returncode == 0 else None
        if config is None:
            self.skipTest("docker compose is not available")
        published = {name: {(port.get("host_ip"), str(port["published"])) for port in service.get("ports", [])}
                     for name, service in config["services"].items() if service.get("ports")}
        self.assertEqual(set(published), {"kibana-gateway", "browser-telemetry", "learning-service"})
        self.assertEqual({port for host, port in published["kibana-gateway"] if port == "9200"}, {"9200"})
        self.assertTrue(all(host in {"127.0.0.1", "::1"} for host, port in published["kibana-gateway"] if port == "9200"))
        for name in ("browser-telemetry", "learning-service", "kibana-gateway"):
            self.assertEqual(config["services"][name]["environment"].get("LAB_ALLOW_ANY_HOST"), "false", name)
        for name, service in config["services"].items():
            if name != "scenario-recorder":
                self.assertIn("no-new-privileges:true", service.get("security_opt", []), name)
                self.assertIn("ALL", service.get("cap_drop", []), name)

    def test_only_the_iximiuz_vm_serves_every_host_name(self):
        self.assertRegex((ROOT / "iximiuz/start-lab.sh").read_text(encoding="utf-8"), r"(?m)^LAB_ALLOW_ANY_HOST=true$")
        self.assertNotRegex((ROOT / ".env.example").read_text(encoding="utf-8"), r"LAB_ALLOW_ANY_HOST=true")

    def test_the_gateways_host_list(self):
        script = ROOT / "kibana-gateway/lab-allowed-hosts.sh"

        def written(**env):
            with tempfile.NamedTemporaryFile(suffix=".conf") as out:
                subprocess.run(["sh", str(script)], env={"PATH": os.environ["PATH"], "LAB_ALLOWED_HOSTS_FILE": out.name, **env}, check=True, capture_output=True)
                return Path(out.name).read_text()

        strict = written(LAB_ALLOWED_HOSTS="Lab.Example,192.168.1.20,bad;host,evil\"name")
        self.assertIn("default 0;", strict)
        names = set(re.findall(r'"([^"]+)" 1;', strict))
        self.assertEqual(names, {"localhost", "127.0.0.1", "[::1]", "::1", "kibana-gateway", "lab.example", "192.168.1.20"})
        self.assertIn("default 1;", written(LAB_ALLOW_ANY_HOST="true"))


if __name__ == "__main__":
    unittest.main()
