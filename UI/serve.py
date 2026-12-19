"""Serve the local dashboard and collect metadata from running Hybrid-LLM processes."""
import argparse
from collections import deque
from contextlib import contextmanager
import fcntl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
from pathlib import Path
import re
import shutil
import socket
import socketserver
import subprocess
import tempfile
from threading import Lock, Thread
import time
from urllib.parse import parse_qs, urlsplit
import sys

sys.dont_write_bytecode = True
import cloud_team
import hardware
import hub
import library
from downloads import Downloads


ROOT = Path(__file__).resolve().parent
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/cloud.js": ("cloud.js", "text/javascript"),
    "/cloud.css": ("cloud.css", "text/css"),
    "/panel.js": ("panel.js", "text/javascript"),
    "/settings.js": ("settings.js", "text/javascript"),
    "/settings.css": ("settings.css", "text/css"),
    "/models.js": ("models.js", "text/javascript"),
    "/models.css": ("models.css", "text/css"),
    "/style.css": ("style.css", "text/css"),
    "/runtime.js": ("runtime.js", "text/javascript"),
    "/handoff.webp": ("handoff.webp", "image/webp"),
}
for font in (ROOT / "fonts").glob("*.woff2"):
    ASSETS["/fonts/" + font.name] = ("fonts/" + font.name, "font/woff2")


class Telemetry:
    def __init__(self):
        self.latest = None
        self.team = None
        self.samples = deque(maxlen=4096)
        self.faults = deque(maxlen=1024)
        self.lock = Lock()

    def receive(self, event):
        if not isinstance(event, dict):
            return
        phase = event.get("phase")
        now = int(time.time() * 1000)
        with self.lock:
            if phase == "team" and event.get("id") and event.get("stage") in (
                    "analysis", "peer review", "refinement", "review", "expired", "failed", "complete", "cancelled"):
                if self.latest and self.latest["id"] == event["id"]:
                    self.team = {k: event.get(k) for k in ("stage", "model", "round", "limit", "times", "tokens", "elapsed")}
                    self.team["at"] = now
                    self.latest["phase"] = event["stage"]
                return
            if phase == "fault":
                if isinstance(event.get("status"), int) and isinstance(event.get("type"), str):
                    self.faults.append(dict(at=now, code=event["status"], name=event["type"][:64]))
                return
            run_id = event.get("id")
            if not isinstance(run_id, str) or not isinstance(event.get("strategy"), str):
                return
            if phase == "start":
                self.team = None
                self.latest = dict(id=run_id, strategy=event["strategy"], phase=phase, stages={})
                return
            current = self.latest if self.latest and self.latest["id"] == run_id else None
            if phase in ("complete", "failed", "host-review"):
                if current:
                    current["phase"] = phase
                return
            backend, step, ms = event.get("backend"), event.get("step"), event.get("ms")
            if (phase not in ("step-start", "step-done", "step-failed") or backend not in ("local", "cloud")
                    or not isinstance(step, str) or not isinstance(ms, (int, float))
                    or not math.isfinite(ms) or ms < 0):
                return
            if phase != "step-start":
                self.samples.append(dict(at=now, backend=backend, ms=ms))
            if current:
                stage = current["stages"].setdefault(backend, dict(ms=0, count=0))
                stage.update(step=step, phase=phase)
                current["phase"] = phase
                if phase != "step-start":
                    stage["ms"] += ms
                    stage["count"] += 1

    def snapshot(self):
        now = int(time.time() * 1000)
        cutoff = now - 15 * 60 * 1000
        with self.lock:
            return json.dumps(dict(
                now=now, latest=self.latest, team=self.team, faults=list(self.faults)[-2:][::-1],
                markers=[f["at"] for f in self.faults if f["at"] >= cutoff],
                samples=[s for s in self.samples if s["at"] >= cutoff],
            ), separators=(",", ":")).encode()


@contextmanager
def listen_for_events(telemetry):
    directory = Path.home() / ".cache" / "hybrid-llms"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / "ui.sock"
    with (directory / "ui.lock").open("a") as lock, socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        # Hold the lock through cleanup so two dashboard instances cannot unlink each other's socket.
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if path.is_socket():
            path.unlink()
        sock.bind(str(path))
        try:
            path.chmod(0o600)

            def collect():
                while True:
                    try:
                        telemetry.receive(json.loads(sock.recv(4096)))
                    except (ValueError, UnicodeError):
                        continue
                    except OSError:
                        return

            Thread(target=collect, daemon=True).start()
            yield directory
        finally:
            path.unlink(missing_ok=True)


def runtime_status(command="status"):
    binary = ROOT.parent / "build" / "hybrid-llms"
    if not binary.is_file():
        binary = shutil.which("hybrid-llms")
    if not binary:
        raise FileNotFoundError("hybrid-llms")
    result = subprocess.run([binary, command], capture_output=True, check=True, timeout=15)
    return binary, json.loads(result.stdout)


def model_inventory(status):
    local = status["local"]
    return dict(
        configured_model=local["configured_model"],
        selected_model=local.get("selected_model"),
        model_locked=bool(os.environ.get("HYBRID_LLMS_LOCAL_MODEL")),
        codex_installed=status["cloud"]["codex"]["installed"],
        reachable=local["reachable"],
        hardware=hardware.capacity(library.directory(local) if local["backend"] == "managed" else Path.home()),
        backend=local["backend"],
        entries=library.inventory(local),
        models=[model["name"] for model in local.get("models", [])],
    )


ModelError = hub.Problem


def config_with_setting(original, key, name):
    # The config reader uses the last assignment and strips one pair of quotes.
    value = name.encode()
    if name != name.strip() or name.startswith(("'", '"')):
        value = b'"' + value + b'"'
    pattern = rb"(?m)^[ \t]*" + re.escape(key.encode()) + rb"[ \t]*=[ \t]*([^\r\n]*)"
    matches = list(re.finditer(pattern, original))
    if matches:
        start, end = matches[-1].span(1)
        return original[:start] + value + original[end:]
    newline = b"\r\n" if b"\r\n" in original else b"\n"
    if original and not original.endswith(b"\n"):
        original += newline
    return original + key.encode() + b" = " + value + newline


@contextmanager
def stage_settings(status, changes):
    # Follow the same config source as the CLI, including explicit and XDG paths.
    path = Path(status["config_file"] or Path.home() / ".config/hybrid-llms/config").resolve()
    if path.exists() and not path.is_file():
        raise ModelError(409, "The current configuration is not a writable settings file.")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    original = path.read_bytes() if path.exists() else None
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as staged:
        temp = Path(staged.name)
        try:
            updated = original or b""
            for key, value in changes.items():
                updated = config_with_setting(updated, key, value)
            staged.write(updated)
            staged.flush()
            os.fsync(staged.fileno())
            if original is not None:
                shutil.copymode(path, temp)
            yield temp
            if (path.read_bytes() if path.exists() else None) != original:
                raise ModelError(409, "Settings changed while saving. Reopen the panel and try again.")
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def feature_settings(changes=None):
    binary, state = runtime_status("settings")
    flags = state["features"]
    locked = [key for key in flags if os.environ.get("HYBRID_LLMS_" + key.upper())]
    if changes is not None:
        if not changes or changes.keys() - flags.keys() or any(type(v) is not type(flags[k]) for k,v in changes.items()):
            raise ModelError(400, "Invalid feature name or value type.")
        if not 1 <= changes.get("team_work_max_rounds", 3) <= 8:
            raise ModelError(400, "Choose one to eight rounds.")
        model = changes.get("team_work_local_model", "")
        if model and (len(model.encode()) >= 512 or any(c in model for c in "\0\r\n")
                      or model not in {m["name"] for m in runtime_status()[1]["local"].get("models", [])}):
            raise ModelError(400, "Select an available local model.")
        if changes.keys() & set(locked):
            raise ModelError(409, "An environment variable controls this feature.")
        with stage_settings(state, {k: v if isinstance(v, str) else str(int(v)) for k, v in changes.items()}) as temp:
            # Validate the staged file with the runtime parser before committing it.
            check = subprocess.run([binary, "--config", temp, "settings"], capture_output=True,
                                   check=True, timeout=10)
            state["features"] = json.loads(check.stdout)["features"]
            if any(state["features"].get(k) != v for k, v in changes.items()):
                raise ModelError(409, "The runtime could not apply these settings.")
    state["locked"] = locked
    home = str(Path.home()) + "/"
    if state["config_file"].startswith(home):
        state["config_file"] = "~/" + state["config_file"][len(home):]
    if changes is None:
        state["hardware"] = hardware.capacity(Path.home())
    return state


def switch_model(name):
    binary, status = runtime_status()
    inventory = model_inventory(status)
    if inventory["model_locked"]:
        raise ModelError(409, "HYBRID_LLMS_LOCAL_MODEL controls the default. Clear it to switch models.")
    if not inventory["reachable"]:
        raise ModelError(503, "The local backend is unavailable.")
    if name not in inventory["models"]:
        raise ModelError(400, "That model is unavailable. Reopen LLMs to refresh the list.")
    if name == inventory["selected_model"]:
        return inventory

    with stage_settings(status, {"local_model": name}) as temp:
        if status["local"]["backend"] == "managed":
            # engine start uses the inference lease and waits for the health check.
            result = subprocess.run([binary, "--config", temp, "engine", "start"], capture_output=True)
            if result.returncode:
                raise ModelError(502, "The engine could not load this model. The previous default is still selected.")
    inventory.update(configured_model=name, selected_model=name)
    return inventory


model_lock = Lock()


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        self.dispatch(True)

    def do_GET(self):
        self.dispatch(False)

    def dispatch(self, write):
        host = self.headers.get("Host")
        port = self.server.server_port
        url = urlsplit(self.path)
        external = (self.headers.get("Origin", f"http://{host}") != f"http://{host}" or
                    self.headers.get("Sec-Fetch-Site") == "cross-site")
        if (host not in (f"localhost:{port}", f"127.0.0.1:{port}") or
                (external and (write or url.path not in ASSETS))):
            self.send_error(403)
            return
        try:
            if url.path.startswith("/api/team") and self.server.team is None:
                raise ModelError(503, "Check the cloud settings file format and permissions, then restart the dashboard.")
            if write:
                size = int(self.headers.get("Content-Length", "0"))
                limit = 100000 if url.path == "/api/team" else 4096
                if self.headers.get_content_type() != "application/json" or not 0 < size <= limit:
                    raise ModelError(400, "Expected a small JSON request.")
                try:
                    payload = json.loads(self.rfile.read(size))
                except ValueError:
                    raise ModelError(400, "Expected valid JSON.")
                if not isinstance(payload, dict):
                    raise ModelError(400, "Expected a JSON object.")
                result = self.update(url.path, payload)
            elif url.path == "/api/runtime":
                return self.respond(200, self.server.telemetry.snapshot())
            elif url.path in ASSETS:
                file, mime = ASSETS[url.path]
                return self.respond(200, (ROOT / file).read_bytes(), mime)
            elif url.path == "/api/downloads/events":
                return self.stream(self.server.downloads)
            elif url.path == "/api/team/events":
                return self.stream(self.server.team)
            else:
                query = {k: v[0] for k, v in parse_qs(url.query, max_num_fields=16).items()}
                result = self.read_api(url.path, query)
            self.respond(200, json.dumps(result).encode())
        except ModelError as error:
            self.respond(error.code, json.dumps({"error": str(error)}).encode())
        except (BrokenPipeError, ConnectionResetError):
            pass
        except (OSError, subprocess.SubprocessError, KeyError, ValueError, TypeError):
            if url.path == "/api/features":
                return self.respond(503, b'{"error":"Check the Hybrid-LLM configuration and file permissions, then retry."}')
            self.respond(503, b'{"error":"Could not read model data. Check the runtime or connection and retry."}')

    def read_api(self, path, query):
        if path == "/api/team":
            return self.server.team.snapshot()
        if path == "/api/team/providers":
            return self.server.team.connections()
        if path == "/api/features":
            return feature_settings()
        if path == "/api/models":
            with model_lock:
                return model_inventory(runtime_status()[1])
        if path == "/api/discover":
            local = runtime_status()[1]["local"]
            root = library.directory(local) if local["backend"] == "managed" else Path.home()
            return hub.search(query, hardware.capacity(root))
        if path == "/api/card":
            return hub.card(query.get("repo", ""))
        if path == "/api/downloads":
            return self.server.downloads.snapshot()
        raise ModelError(404, "Unknown endpoint.")

    def update(self, path, payload):
        if path == "/api/team/settings":
            return self.server.team.configure(payload)
        if path == "/api/team":
            return self.server.team.control(payload)
        if path == "/api/features":
            if not model_lock.acquire(blocking=False):
                raise ModelError(409, "Another settings update is in progress. Try again.")
            try:
                return feature_settings(payload)
            finally:
                model_lock.release()
        if not all(isinstance(v, str) for v in payload.values()):
            raise ModelError(400, "Invalid model request.")
        if path == "/api/downloads":
            action = payload.get("action")
            if action == "install":
                root = library.directory(runtime_status()[1]["local"])
                artifact = hub.artifact(payload.get("repo", ""), payload.get("file"), payload.get("revision"))
                return self.server.downloads.add(root, artifact)
            return self.server.downloads.control(payload.get("id"), action)
        if path != "/api/models":
            raise ModelError(404, "Unknown endpoint.")
        name = payload.get("model")
        if not name or len(name.encode()) >= 512 or any(c in name for c in "\0\r\n"):
            raise ModelError(400, "Invalid model name.")
        if not model_lock.acquire(blocking=False):
            raise ModelError(409, "Another model operation is in progress.")
        try:
            action = payload.get("action", "switch")
            if action == "switch":
                return switch_model(name)
            library.manage(runtime_status()[1]["local"], name, action)
            return model_inventory(runtime_status()[1])
        finally:
            model_lock.release()

    def stream(self, source):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        version = None
        while True:
            state = source.snapshot(version)
            version = state["version"]
            self.wfile.write(b"data: " + json.dumps(state).encode() + b"\n\n")
            self.wfile.flush()

    def respond(self, code, data, mime="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'")
        self.send_header("Cache-Control", "no-store" if mime == "application/json" else "no-cache")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_request(self, code="-", size="-"):
        if code != 200:
            super().log_request(code, size)


class CloudCommand(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(10)
        try:
            raw = self.rfile.readline(65537)
            if len(raw) > 65536 or not raw.endswith(b"\n"):
                raise ValueError()
            result = self.server.team.codex(json.loads(raw))
            result["dashboard"] = f"http://localhost:{self.server.port}/"
        except ModelError as error:
            result = {"error": str(error)}
        except (ValueError, TypeError, AttributeError, KeyError):
            result = {"error": "Invalid cloud team command."}
        except OSError:
            result = {"error": "Check the dashboard and cloud settings file."}
        self.wfile.write(json.dumps(result, ensure_ascii=False).encode() + b"\n")


@contextmanager
def cloud_commands(directory, server):
    # The telemetry lock protects this socket's entire lifetime.
    if not directory or not server.team:
        yield
        return
    path = directory / "team.sock"
    if path.is_socket():
        path.unlink()
    with socketserver.ThreadingUnixStreamServer(str(path), CloudCommand) as commands:
        commands.daemon_threads = True
        commands.team = server.team
        commands.port = server.server_port
        path.chmod(0o600)
        Thread(target=commands.serve_forever, daemon=True).start()
        try:
            yield
        finally:
            commands.shutdown()
            path.unlink(missing_ok=True)


def serve(port, telemetry):
    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server, listen_for_events(telemetry) as directory:
        server.telemetry = telemetry
        try:
            server.team = cloud_team.Team()
        except (OSError, ValueError, TypeError, KeyError, AttributeError, ModelError):
            server.team = None
            print("Cloud team state is unreadable. Check the cloud configuration file.", file=sys.stderr)
        server.downloads = Downloads()
        try:
            with cloud_commands(directory, server):
                print(f"Hybrid-LLM dashboard at http://localhost:{server.server_port}/", flush=True)
                server.serve_forever()
        finally:
            if server.team:
                with server.team.changed:
                    server.team.cancel.set()
                    server.team.changed.notify_all()
            server.downloads.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    try:
        serve(args.port, Telemetry())
    except KeyboardInterrupt:
        pass
    except OSError as error:
        parser.exit(1, f"Dashboard could not start: {error}\n")
