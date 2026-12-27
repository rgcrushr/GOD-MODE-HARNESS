"""Optional, localhost-only companion for the *existing* Tk chat session.

HTTP threads never touch Tk or an Ollama worker.  The desktop publishes
incremental chat/state and executes authenticated commands on its main thread.
Use Tailscale Serve (not Funnel) to reach the loopback listener over HTTPS.
"""
import collections
import hashlib
import itertools
import json
import math
import os
import queue
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from paths import atomic_write

PORT = 8765
ASSETS = Path(__file__).resolve().parent / "mobile_web"
MAX_TEXT = 32000
MAX_BODY = 200000  # JSON UTF-8 and escaping overhead
MAX_EVENTS = 12000
MAX_CHARS = 2_000_000
MAX_PAIRED_DEVICES = 16

# Only these shared user-facing options are remotely editable. In particular,
# the phone cannot disable its own listener, revoke all pairings, or write
# arbitrary configuration keys.
MOBILE_SETTINGS_KEYS = (
    "model", "ollama_host", "num_ctx", "temperature", "top_p",
    "repeat_penalty", "num_predict", "system_prompt", "show_thinking",
    "sim_enabled", "sim_retrospective_tokens", "sim_max_injected_lessons",
    "sim_max_injected_chars", "night_mode", "continuous_loop_mode",
)


def mobile_settings_snapshot(cfg):
    values = {key: cfg[key] for key in MOBILE_SETTINGS_KEYS}
    revision = hashlib.sha256(json.dumps(values, sort_keys=True,
        ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()
    return values, revision


def validate_mobile_settings(cfg, updates):
    """Build a new configuration without mutating the active one."""
    if not isinstance(updates, dict) or set(updates) - set(MOBILE_SETTINGS_KEYS):
        raise ValueError("Unknown or unavailable setting.")
    result = dict(cfg)
    booleans = {"show_thinking", "sim_enabled", "night_mode", "continuous_loop_mode"}
    integer_min = {"num_ctx": 1, "num_predict": -2, "sim_retrospective_tokens": 1,
                   "sim_max_injected_lessons": 1, "sim_max_injected_chars": 200}
    for key, value in updates.items():
        if key in booleans:
            if type(value) is not bool:
                raise ValueError(f"{key} must be on or off.")
        elif key in integer_min:
            if type(value) is not int or not integer_min[key] <= value <= 2147483647:
                raise ValueError(f"{key} must be a whole number of at least {integer_min[key]}.")
        elif key in ("temperature", "top_p", "repeat_penalty"):
            if (type(value) not in (int, float) or not math.isfinite(value)
                    or value < 0 or (key == "top_p" and value > 1)
                    or (key == "repeat_penalty" and value == 0)):
                raise ValueError(f"Invalid {key}.")
            value = float(value)
        elif key == "model":
            if not isinstance(value, str) or not value.strip() or len(value) > 512:
                raise ValueError("Enter a valid Ollama model name.")
            value = value.strip()
        elif key == "system_prompt":
            if not isinstance(value, str) or len(value) > MAX_TEXT:
                raise ValueError("System prompt must be at most 32,000 characters.")
            value = value.strip()
        elif key == "ollama_host":
            if not isinstance(value, str) or len(value) > 2048:
                raise ValueError("Enter a valid Ollama server URL.")
            value = value.strip().rstrip("/")
            try:
                url = urlsplit(value)
                port = url.port
                valid = (url.scheme in ("http", "https") and url.hostname and
                         url.username is None and url.password is None and not url.query and
                         not url.fragment and not any(c.isspace() or ord(c)<32 or ord(c)==127 for c in value)
                         and (port is None or port > 0))
            except ValueError:
                valid = False
            if not valid:
                raise ValueError("Use an HTTP or HTTPS Ollama server URL, e.g. http://localhost:11434.")
        result[key] = value
    return result


def _new_code():
    return "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(16))


def mobile_auth_path():
    # Keep credentials outside the project/harness folder, so updates, backups
    # or sharing the harness ZIP do not copy authentication material.
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    return base / "CloudCat" / "mobile_auth.json"


class DeviceCredentials:
    """Store hashes only; client tokens are random, long-lived bearer secrets."""
    def __init__(self, path=None):
        self.path = Path(path) if path is not None else mobile_auth_path()
        self.hashes = set()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("version") == 1 and isinstance(data.get("tokens"), list):
                self.hashes = {h for h in data["tokens"] if isinstance(h, str) and
                               len(h) == 64 and all(c in "0123456789abcdef" for c in h)}
        except (OSError, ValueError, UnicodeError):
            # Fail closed on a missing, corrupt or inaccessible store. A new
            # pairing is issued only after a successful atomic write.
            pass

    @staticmethod
    def digest(token):
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    def valid_digest(self, digest):
        return isinstance(digest, str) and any(
            secrets.compare_digest(digest, h) for h in self.hashes)

    def _save(self, hashes):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(self.path, json.dumps({"version": 1, "tokens": sorted(hashes)}, indent=2))
        self.hashes = hashes  # Update authorization only after disk commit.

    def issue(self):
        if len(self.hashes) >= MAX_PAIRED_DEVICES:
            raise ValueError("Too many paired devices. Reset pairing in desktop Settings.")
        token = secrets.token_urlsafe(32)
        self._save(self.hashes | {self.digest(token)})
        return token

    def revoke(self, digest):
        if self.valid_digest(digest):
            self._save(self.hashes - {digest})

    def reset(self):
        self._save(set())


class Command:
    def __init__(self, body, credential=None):
        self.body = body
        self.credential = credential
        self.lock = threading.Lock()
        self.done = threading.Event()
        self.started = False
        self.result = None

    def cancel(self, result):
        with self.lock:
            if self.started or self.done.is_set():
                return False
            self.result = result
            self.done.set()
            return True

    def run(self, dispatch):
        with self.lock:
            if self.done.is_set():
                return
            self.started = True
        try:
            # The credential is set only by the authenticated server, never
            # trusted from client JSON. It scopes destructive confirmations.
            self.result = dispatch({**self.body, "_mobile_credential": self.credential})
        except Exception:
            self.result = (500, "Desktop action failed. Check the desktop before retrying.")
        finally:
            self.done.set()


class MobileBridge:
    """Small bounded transcript mirror and private command mailbox."""
    def __init__(self, port=PORT, credential_path=None):
        self.code = _new_code()
        self.credentials = DeviceCredentials(credential_path)
        self.lock = threading.Lock()
        self.epoch = secrets.token_hex(8)
        self.events = collections.deque()
        self.seq = self.chars = 0
        self.truncated = False
        self.state = {}
        self.bad_attempts = collections.deque()
        self.commands = queue.Queue(maxsize=12)
        self.active = False
        self.server = _Server(("127.0.0.1", port), _Handler)
        self.server.bridge = self
        self.port = self.server.server_address[1]

    def start(self):
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       kwargs={"poll_interval": 0.1}, daemon=True)
        self.thread.start()
        self.active = True

    def close(self):
        if self.active:
            self.active = False
            self.server.shutdown()
        self.server.server_close()
        while True:
            try:
                self.commands.get_nowait().cancel((503, "Mobile access disabled."))
            except queue.Empty:
                break

    def _append(self, text, tag):
        if not text:
            return
        if len(text) > MAX_CHARS:
            text = text[-MAX_CHARS:]
            self.truncated = True
        self.seq += 1
        self.events.append((self.seq, tag, text))
        self.chars += len(text)
        while len(self.events) > MAX_EVENTS or self.chars > MAX_CHARS:
            self.chars -= len(self.events.popleft()[2])
            self.truncated = True

    def append(self, text, tag):
        with self.lock:
            self._append(text, tag)

    def reset(self, entries=()):
        with self.lock:
            self.epoch = secrets.token_hex(8)
            self.events.clear()
            self.seq = self.chars = 0
            self.truncated = False
            for tag, text in entries:
                self._append(text, tag)

    def publish(self, state):
        with self.lock:
            self.state = dict(state)

    def sync(self, epoch, cursor):
        with self.lock:
            floor = self.events[0][0] - 1 if self.events else self.seq
            replace = epoch != self.epoch or cursor < floor or cursor > self.seq
            if replace:
                cursor = floor
            events = list(itertools.islice(self.events, cursor - floor, cursor - floor + 250))
            next_cursor = events[-1][0] if events else cursor
            return {"epoch": self.epoch, "cursor": next_cursor, "replace": replace,
                    "truncated": self.truncated, "events": events, "state": self.state,
                    "more": next_cursor < self.seq}

    def _invalid_auth(self):
        # Called with self.lock held. Valid tokens are never rate limited.
        now = time.monotonic()
        while self.bad_attempts and self.bad_attempts[0] < now - 60:
            self.bad_attempts.popleft()
        if len(self.bad_attempts) >= 12:
            return 429
        self.bad_attempts.append(now)
        return 401

    @staticmethod
    def credential_digest(header):
        if isinstance(header, str) and header.startswith("Bearer "):
            token = header[7:]
            if len(token) == 43 and all(c in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_" for c in token):
                return DeviceCredentials.digest(token)
        return None

    def authorize(self, header):
        digest = self.credential_digest(header)
        with self.lock:
            return 200 if self.credentials.valid_digest(digest) else self._invalid_auth()

    def pairing_info(self):
        with self.lock:
            return self.code, len(self.credentials.hashes)

    def pair(self, header):
        supplied = (header or "").encode("utf-8")
        with self.lock:
            if not self.active:
                return 503, {"message": "Mobile access disabled."}
            now = time.monotonic()
            while self.bad_attempts and self.bad_attempts[0] < now - 60:
                self.bad_attempts.popleft()
            if len(self.bad_attempts) >= 12:
                return 429, {"message": "Too many attempts. Wait a minute."}
            if not secrets.compare_digest(("Pair " + self.code).encode("ascii"), supplied):
                status = self._invalid_auth()
                return status, {"message": "Incorrect or already used pairing code." if status == 401 else "Too many attempts. Wait a minute."}
            try:
                token = self.credentials.issue()
            except ValueError as exc:
                return 409, {"message": str(exc)}
            except OSError:
                return 500, {"message": "Could not save pairing on the desktop. Check its file permissions."}
            self.code = _new_code()  # A successful pairing consumes the code.
            return 200, {"token": token}

    def reset_pairing(self):
        with self.lock:
            self.credentials.reset()
            self.code = _new_code()
            self.bad_attempts.clear()

    def unpair(self, header):
        digest = self.credential_digest(header)
        with self.lock:
            try:
                self.credentials.revoke(digest)
            except OSError:
                return 500, {"message": "Could not revoke pairing. Reset it on the desktop."}
            return 200, {"message": "Unpaired."}

    def submit(self, body, header):
        command = Command(body, self.credential_digest(header))
        if not self.active:
            return 503, "Mobile access disabled."
        try:
            self.commands.put_nowait(command)
        except queue.Full:
            return 429, "Desktop is busy. Try again shortly."
        if command.done.wait(6):
            return command.result
        if command.cancel((503, "Desktop did not respond. No action was started.")):
            return command.result
        if command.done.is_set():
            return command.result
        return 202, "Action is processing. Check the conversation before retrying."

    def drain(self, dispatch):
        for _ in range(4):
            try:
                command = self.commands.get_nowait()
            except queue.Empty:
                return
            if not self.active:
                command.cancel((503, "Mobile access disabled."))
            else:
                # Reset/unpair may have happened after the HTTP authorization
                # but before Tk accepted the command.
                with self.lock:
                    valid = self.credentials.valid_digest(command.credential)
                if valid:
                    command.run(dispatch)
                else:
                    command.cancel((401, "Pairing revoked."))


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"
    request_queue_size = 12

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def get_request(self):
        sock, address = super().get_request()
        sock.settimeout(12)
        return sock, address


class _Handler(BaseHTTPRequestHandler):
    # Never log pairing codes, prompts, or request URLs.
    def log_message(self, *args):
        pass

    def _reply(self, status, data, content_type="application/json; charset=utf-8"):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass

    def _authorized(self):
        if self.headers.get("Sec-Fetch-Site") == "cross-site":
            self._reply(403, {"message": "Cross-site request rejected."})
            return False
        status = self.server.bridge.authorize(self.headers.get("Authorization"))
        if status != 200:
            self._reply(status, {"message": "Device not paired or pairing revoked." if status == 401 else "Too many attempts. Wait a minute."})
            return False
        if not self.server.bridge.active:
            self._reply(503, {"message": "Mobile access disabled."})
            return False
        return True

    def do_GET(self):
        path = urlsplit(self.path)
        assets = {"/": ("index.html", "text/html; charset=utf-8"),
                  "/app.js": ("app.js", "text/javascript; charset=utf-8"),
                  "/app.css": ("app.css", "text/css; charset=utf-8"),
                  "/icon.png": ("icon.png", "image/png"),
                  "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json")}
        if path.path in assets:
            name, mime = assets[path.path]
            try:
                self._reply(200, (ASSETS / name).read_bytes(), mime)
            except OSError:
                self._reply(404, {"message": "Mobile assets missing."})
        elif path.path == "/api/sync":
            if not self._authorized():
                return
            params = parse_qs(path.query)
            try:
                cursor = int(params.get("cursor", ["0"])[0])
            except ValueError:
                self._reply(400, {"message": "Invalid cursor."})
                return
            self._reply(200, self.server.bridge.sync(params.get("epoch", [""])[0], cursor))
        else:
            self._reply(404, {"message": "Not found."})

    def do_POST(self):
        path = urlsplit(self.path).path
        if path == "/api/pair":
            if self.headers.get("Sec-Fetch-Site") == "cross-site":
                self._reply(403, {"message": "Cross-site request rejected."})
                return
            status, data = self.server.bridge.pair(self.headers.get("Authorization"))
            self._reply(status, data)
            return
        if path == "/api/unpair":
            if self._authorized():
                status, data = self.server.bridge.unpair(self.headers.get("Authorization"))
                self._reply(status, data)
            return
        if path != "/api/action":
            self._reply(404, {"message": "Not found."})
            return
        if not self._authorized():
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY or self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                raise ValueError()
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict) or body.get("action") not in ("send", "stop", "interrupt", "rate", "skip", "loop",
                                           "bookmark", "release_bookmark", "arm_memory", "revert", "new_session",
                                           "get_settings", "save_settings"):
                raise ValueError()
            if body["action"] in ("send", "interrupt") and (
                    not isinstance(body.get("text"), str) or not body["text"].strip() or len(body["text"]) > MAX_TEXT):
                raise ValueError()
            if body["action"] == "rate" and (
                    type(body.get("rating")) is not int or body["rating"] not in (1, 2, 3, 4)
                    or not isinstance(body.get("note", ""), str) or len(body.get("note", "")) > 2000):
                raise ValueError()
            if body["action"] == "loop" and type(body.get("enabled")) is not bool:
                raise ValueError()
            if body["action"] == "save_settings" and (
                    not isinstance(body.get("values"), dict)
                    or not isinstance(body.get("settings_revision"), str)
                    or len(body["settings_revision"]) != 64):
                raise ValueError()
            if body["action"] in ("bookmark", "release_bookmark", "arm_memory", "revert", "new_session"):
                if type(body.get("memory_revision")) is not int:
                    raise ValueError()
                if body["action"] == "arm_memory" and body.get("target") not in ("revert", "new_session"):
                    raise ValueError()
                if body["action"] in ("revert", "new_session") and (
                        not isinstance(body.get("confirmation"), str) or len(body["confirmation"]) > 64):
                    raise ValueError()
        except (ValueError, TypeError, TimeoutError, UnicodeError):
            self._reply(400, {"message": "Invalid action or message too large."})
            return
        status, message = self.server.bridge.submit(body, self.headers.get("Authorization"))
        self._reply(status, message if isinstance(message, dict) else {"message": message})
