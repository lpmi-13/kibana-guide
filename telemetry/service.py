"""HTTP dashboard shell and dependency-free WebSocket telemetry collector."""

import base64
import hashlib
import json
import logging
import os
import re
import struct
import threading
import time
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from logging.handlers import RotatingFileHandler
from pathlib import Path
from urllib.parse import urlparse

PORT = int(os.getenv("PORT", "8090"))
KIBANA_URL = os.getenv("KIBANA_URL", "http://localhost:5601")
LEARNING_URL = os.getenv("LEARNING_URL", "http://localhost:8091")
# Kibana Quest's playground page (plan-docs/KIBANA_QUEST.md, G-5). The launcher shows its card only once
# this names an http(s) page, which happens when the quest is published.
QUEST_URL = os.getenv("KIBANA_QUEST_URL", "").strip()
QUEST_URL = QUEST_URL if re.fullmatch(r"https?://[^\s\"'<>]+", QUEST_URL) else ""
LOG_FILE = Path(os.getenv("LOG_DIR", "/tmp")) / "browser-telemetry.json"
LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
_log_writer = logging.getLogger("browser-telemetry")
_log_writer.setLevel(logging.INFO)
_log_writer.propagate = False
_log_handler = RotatingFileHandler(
    LOG_FILE, maxBytes=10 * 1024 * 1024, backupCount=1, encoding="utf-8", delay=True
)
_log_handler.setFormatter(logging.Formatter("%(message)s"))
_log_writer.addHandler(_log_handler)
INDEX = Path(__file__).with_name("index.html")
PREPARING = Path(__file__).with_name("preparing.html")
FAVICONS = {
    "/favicon.svg": (Path(__file__).with_name("favicon.svg"), "image/svg+xml"),
    "/favicon.png": (Path(__file__).with_name("favicon.png"), "image/png"),
    "/favicon.ico": (Path(__file__).with_name("favicon.ico"), "image/x-icon"),
    "/apple-touch-icon.png": (Path(__file__).with_name("apple-touch-icon.png"), "image/png"),
}
lock = threading.Lock()

# Launch handoff. Start opens /preparing#<launch id> in a new tab and later posts the outcome here (the
# Kibana URL, or why preparation stopped); the preparation page polls for it. The launcher can't always
# reach that tab directly: on iximiuz it runs in a pane inside a page with Cross-Origin-Opener-Policy:
# same-origin, so the browser opens its popup as noopener (window.open returns null, the tab has no opener
# and its own sessionStorage). Outcomes are small, kept briefly, and readable only by their unguessable id.
HANDOFF_PATH = re.compile(r"^/preparing/handoff/([A-Za-z0-9-]{16,64})$")
HANDOFF_TTL_SECONDS = 900
HANDOFF_LIMIT = 200
HANDOFF_MAX_BYTES = 8192
handoffs = {}  # launch id -> (stored at, outcome JSON bytes)
handoff_lock = threading.Lock()

# Who may use this service (it has no logins; these checks are about the other pages a learner's browser
# opens). Host: only the names the lab is reached by, so a page whose domain is re-pointed at 127.0.0.1
# (DNS rebinding) can't use the published port. LAB_ALLOWED_HOSTS adds names; LAB_ALLOW_ANY_HOST=true is
# for a machine no learner's browser reaches directly (the iximiuz VM, behind its authenticated proxy).
# Origin: only the launcher's own pages may open the telemetry socket or post a launch outcome.
ALLOWED_HOSTS = {"localhost", "127.0.0.1", "::1", "browser-telemetry"} | {
    value.strip().lower() for value in os.getenv("LAB_ALLOWED_HOSTS", "").split(",") if value.strip()}
ALLOW_ANY_HOST = os.getenv("LAB_ALLOW_ANY_HOST", "false").lower() in {"1", "true", "yes"}
# The telemetry socket: at most this many open at once, each sending at most WS_MESSAGES_PER_SECOND on
# average (WS_MESSAGE_BURST at once). The launcher sends three events per launch.
WS_MAX_CONNECTIONS = int(os.getenv("WS_MAX_CONNECTIONS", "32"))
WS_MESSAGES_PER_SECOND = 5.0
WS_MESSAGE_BURST = 20.0
socket_slots = threading.BoundedSemaphore(WS_MAX_CONNECTIONS)


def host_name(value):
    """A Host header's name, lowercased, without its port or an IPv6 address's brackets."""
    value = (value or "").strip().lower()
    if value.startswith("["):
        return value[1:value.index("]")] if "]" in value else value
    return value.rsplit(":", 1)[0] if value.count(":") == 1 else value


def web_origin(url):
    """scheme://host[:port] of an http(s) URL, lowercased, or None."""
    parsed = urlparse(url) if isinstance(url, str) else None
    if not parsed or parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    return f"{parsed.scheme}://{parsed.netloc}".lower()


# Kibana's origin when the launcher is told it (locally http://localhost:5601). On iximiuz it is
# "same-origin": Kibana is on the launcher's own origin.
KIBANA_ORIGIN = web_origin(KIBANA_URL)


def same_origin_request(headers):
    """Whether a request comes from a page on this service's own origin, or from no page at all (curl
    and the tests send no Origin). Behind a proxy that rewrites Host, the browser's Sec-Fetch-Site still
    says same-origin."""
    origin = headers.get("Origin")
    if origin is None:
        return True
    if headers.get("Sec-Fetch-Site") == "same-origin":
        return True
    parsed = urlparse(origin.strip())
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc) and parsed.netloc.lower() == (headers.get("Host") or "").strip().lower()


def destination_allowed(url, page_origin):
    """A launch outcome may only send the preparation tab to Kibana: its configured origin, or the
    launcher's own (iximiuz serves both from one origin). Anything else would make /preparing an open
    redirect."""
    origin = web_origin(url)
    return origin is not None and origin in {KIBANA_ORIGIN, page_origin} - {None}


def valid_outcome(outcome, page_origin=None):
    if not isinstance(outcome, dict):
        return False
    if "url" in outcome:
        return isinstance(outcome["url"], str) and destination_allowed(outcome["url"], page_origin)
    halt = outcome.get("halt")
    if not (isinstance(halt, dict) and all(isinstance(value, str) for value in halt.values())):
        return False
    return not halt.get("link") or destination_allowed(halt["link"], page_origin)


def store_handoff(launch_id, body):
    now = time.monotonic()
    with handoff_lock:
        for key in [key for key, (at, _) in handoffs.items() if now - at > HANDOFF_TTL_SECONDS]:
            del handoffs[key]
        while len(handoffs) >= HANDOFF_LIMIT:
            del handoffs[next(iter(handoffs))]
        handoffs.pop(launch_id, None)
        handoffs[launch_id] = (now, body)


def read_handoff(launch_id):
    with handoff_lock:
        entry = handoffs.get(launch_id)
    if entry and time.monotonic() - entry[0] <= HANDOFF_TTL_SECONDS:
        return entry[1]
    return b'{"pending":true}'


def emit(payload, client):
    event = {
        "@timestamp": datetime.now(timezone.utc).isoformat(),
        "log.level": "INFO",
        "message": "kibana browser interaction",
        "service.name": "browser-telemetry",
        "service.environment": "demo",
        "event.dataset": "kibana.browser",
        "event.action": str(payload.get("type", "unknown"))[:64],
        "session.id": str(payload.get("session_id", "unknown"))[:128],
        "client.address": client,
        "browser.viewport": str(payload.get("viewport", ""))[:32],
        "url.path": str(payload.get("path", ""))[:512],
    }
    # Whether Start found the scenario prepared ahead (the launcher prepares the selected card).
    if isinstance(payload.get("prepared_ahead"), bool):
        event["labels.prepared_ahead"] = payload["prepared_ahead"]
    line = json.dumps(event, separators=(",", ":"))
    with lock:
        _log_writer.info(line)
    print(line, flush=True)


def read_exact(connection, length):
    data = bytearray()
    while len(data) < length:
        chunk = connection.recv(length - len(data))
        if not chunk:
            return None
        data.extend(chunk)
    return bytes(data)


def read_frame(connection):
    header = read_exact(connection, 2)
    if not header:
        return None, None
    opcode = header[0] & 0x0F
    masked, length = bool(header[1] & 0x80), header[1] & 0x7F
    if length in (126, 127):
        extended = read_exact(connection, 2 if length == 126 else 8)
        if not extended:
            return None, None
        length = struct.unpack("!H" if length == 126 else "!Q", extended)[0]
    if length > 64 * 1024:
        raise ValueError("WebSocket message is too large")
    mask = read_exact(connection, 4) if masked else b""
    data = read_exact(connection, length)
    if data is None or mask is None:
        return None, None
    if masked:
        data = bytearray(value ^ mask[index % 4] for index, value in enumerate(data))
    return opcode, bytes(data)


def send_frame(connection, payload, opcode=1):
    data = payload.encode() if isinstance(payload, str) else payload
    prefix = bytes([0x80 | opcode])
    if len(data) < 126:
        header = prefix + bytes([len(data)])
    else:
        header = prefix + bytes([126]) + struct.pack("!H", len(data))
    connection.sendall(header + data)


class Handler(BaseHTTPRequestHandler):
    def refused(self, changes=False):
        """Answer, and return True, for a host name the lab isn't reached by, or (for a socket or a post)
        a page on another origin."""
        if not (ALLOW_ANY_HOST or host_name(self.headers.get("Host")) in ALLOWED_HOSTS):
            self.send_error(421, "This service answers only the lab's own host names (see LAB_ALLOWED_HOSTS)")
            return True
        if changes and not same_origin_request(self.headers):
            self.send_error(403, "This request did not come from the lab launcher")
            return True
        return False

    def do_GET(self):
        if self.refused(changes=self.headers.get("Upgrade", "").lower() == "websocket"):
            return
        if self.path == "/health":
            self.respond(b'{"status":"ok"}', "application/json")
        elif self.path == "/ws" and self.headers.get("Upgrade", "").lower() == "websocket":
            self.websocket()
        elif self.path in ("/", "/index.html"):
            page = (
                INDEX.read_text(encoding="utf-8")
                .replace("__KIBANA_URL__", json.dumps(KIBANA_URL))
                .replace("__LEARNING_URL__", json.dumps(LEARNING_URL))
                .replace("__QUEST_URL__", json.dumps(QUEST_URL))
            )
            self.respond(page.encode(), "text/html; charset=utf-8")
        elif self.path == "/preparing":
            self.respond(PREPARING.read_bytes(), "text/html; charset=utf-8")
        elif handoff := HANDOFF_PATH.match(self.path):
            self.respond(read_handoff(handoff.group(1)), "application/json")
        elif self.path in FAVICONS:
            path, content_type = FAVICONS[self.path]
            self.respond(path.read_bytes(), content_type)
        else:
            self.send_error(404)

    def do_POST(self):
        if self.refused(changes=True):
            return
        handoff = HANDOFF_PATH.match(self.path)
        if not handoff:
            self.send_error(404)
            return
        # A JSON body must say so: a cross-site form or no-cors fetch can't without a CORS preflight.
        if self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != "application/json":
            self.send_error(415)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = -1
        if not 0 < length <= HANDOFF_MAX_BYTES:
            self.send_error(413 if length > HANDOFF_MAX_BYTES else 400)
            return
        try:
            outcome = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            outcome = None
        if not valid_outcome(outcome, web_origin(self.headers.get("Origin"))):
            self.send_error(400)
            return
        store_handoff(handoff.group(1), json.dumps(outcome, separators=(",", ":")).encode())
        self.send_response(204)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def respond(self, body, content_type):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def websocket(self):
        key = self.headers.get("Sec-WebSocket-Key")
        if not key:
            self.send_error(400, "Missing WebSocket key")
            return
        if not socket_slots.acquire(blocking=False):
            self.send_error(503, "Too many telemetry connections")
            return
        try:
            self.serve_socket(key)
        finally:
            socket_slots.release()

    def serve_socket(self, key):
        accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        self.send_response(101, "Switching Protocols")
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept)
        self.end_headers()
        connection = self.connection
        connection.settimeout(45)
        send_frame(connection, json.dumps({"type": "connected", "connection_id": uuid.uuid4().hex}))
        allowance, checked = WS_MESSAGE_BURST, time.monotonic()
        try:
            while True:
                opcode, data = read_frame(connection)
                if opcode in (None, 8):
                    break
                if opcode == 9:
                    send_frame(connection, data, 10)
                elif opcode == 1:
                    now = time.monotonic()
                    allowance = min(WS_MESSAGE_BURST, allowance + (now - checked) * WS_MESSAGES_PER_SECOND)
                    checked = now
                    if allowance < 1:
                        # Close: policy violation (1008). The launcher reconnects after a pause.
                        send_frame(connection, struct.pack("!H", 1008) + b"too many messages", 8)
                        break
                    allowance -= 1
                    payload = json.loads(data.decode("utf-8"))
                    if not isinstance(payload, dict):
                        continue
                    emit(payload, self.client_address[0])
                    send_frame(connection, json.dumps({"type": "accepted", "event": payload.get("type")}))
        except (OSError, ValueError, json.JSONDecodeError):
            pass

    def log_message(self, *_args):
        return


if __name__ == "__main__":
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"\nLab ready. Open http://localhost:{PORT}/ in your browser.\n", flush=True)
    server.serve_forever()
