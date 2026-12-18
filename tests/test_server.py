"""Exercise the Codex CLI handoff, HTTP routes, and cross-process engine lock."""
import fcntl
import http.client
import json
import os
from pathlib import Path
import shlex
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

HERE = Path(__file__).resolve()
if len(sys.argv) == 4 and sys.argv[1] == "engine":
    model, port = sys.argv[2:]
    if Path(model).name == "unloadable.gguf":
        sys.exit(1)

    class Engine(BaseHTTPRequestHandler):
        def send_json(self, value):
            data = json.dumps(value).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self.send_json({"status": "ok"})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            assert body["model"] == Path(model).name
            Path(model + ".active").touch()
            time.sleep(0.35)
            self.send_json({"choices": [{"message": {"content": Path(model).name}}]})

    HTTPServer(("127.0.0.1", int(port)), Engine).serve_forever()

if len(sys.argv) == 3 and sys.argv[1] == "codex":
    assert os.environ["HYBRID_LLMS_DEPTH"] == "1"
    Path(sys.argv[2]).write_text(sys.stdin.read())
    print("diagnostic output")
    sys.exit(0)

BINARY = Path(sys.argv.pop(1)).resolve()


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_for(check):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(0.02)
    raise AssertionError("service did not reach expected state")


class ServerTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        runner = shlex.join([sys.executable, str(HERE)])
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("HYBRID_LLMS_")}
        self.env.update(HOME=temp.name, HYBRID_LLMS_CONFIG="/dev/null",
                        HYBRID_LLMS_CODEX_CMD=runner + " codex {out}", HYBRID_LLMS_MODELS_DIR=temp.name,
                        HYBRID_LLMS_ENGINE_PORT=str(port()), HYBRID_LLMS_LLAMA_CMD=runner + " engine {model} {port}")
        self.addCleanup(self.cli, "engine", "stop")

    def cli(self, *args, **kwargs):
        return subprocess.run([BINARY, *args], env=self.env, text=True, capture_output=True,
                              timeout=15, **kwargs)

    def test_codex(self):
        result = self.cli("cloud", "codex", input="line one\nline two")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "line one\nline two\n")
        for retired in ("claude", "gemini"):
            self.assertNotEqual(self.cli("cloud", retired, "hello").returncode, 0)
        cfg = self.home / "old.config"
        cfg.write_text("default_cloud = claude\nclaude_cmd = false\ngemini_cmd = false\n")
        migrated = self.cli("--config", str(cfg), "config", check=True).stdout
        self.assertIn("default_cloud = codex\n", migrated)
        self.assertNotIn("claude_cmd", migrated)

    def test_engine_requests(self):
        for name in ("first.gguf", "second.gguf"):
            (self.home / name).touch()
        with subprocess.Popen([BINARY, "local", "-m", "first", "hello"], env=self.env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as first:
            try:
                wait_for((self.home / "first.gguf.active").exists)
                other = self.cli("local", "-m", "second", "hello")
                self.assertEqual(other.returncode, 0, other.stderr)
                self.assertEqual(other.stdout.strip(), "second.gguf")
                output, diagnostic = first.communicate(timeout=5)
                self.assertEqual(first.returncode, 0, diagnostic)
                self.assertEqual(output.strip(), "first.gguf")
            finally:
                if first.poll() is None:
                    first.kill()

    def test_busy_engine_through_mcp(self):
        model = self.home / "busy.gguf"
        model.touch()
        port_number = self.env["HYBRID_LLMS_ENGINE_PORT"]
        cache = self.home / ".cache" / "hybrid-llms"
        cache.mkdir(parents=True)
        self.env["HYBRID_LLMS_LOCAL_TIMEOUT"] = "1"
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
                "name": "hybrid", "arguments": {"prompt": "hello", "local_model": model.name}}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
                "name": "hybrid_status", "arguments": {}}},
        ]
        with (cache / f"engine-{port_number}.lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            result = subprocess.run([BINARY, "mcp"], env=self.env, text=True, capture_output=True,
                                    input="".join(json.dumps(r) + "\n" for r in requests),
                                    timeout=4, check=True)
        status, attempt = map(json.loads, result.stdout.splitlines())
        self.assertEqual(status["id"], 2)
        details = json.loads(status["result"]["content"][0]["text"])
        self.assertTrue(details["local"]["engine"]["busy"])
        self.assertEqual(attempt["id"], 1)
        self.assertTrue(attempt["result"]["isError"])
        self.assertIn("busy", attempt["result"]["content"][0]["text"])
        self.assertEqual(self.cli("local", "-m", model.name, "hello", check=True).stdout.strip(), model.name)

    def test_http(self):
        number = port()
        self.env["HYBRID_LLMS_TOKEN"] = "test-only"
        with subprocess.Popen([BINARY, "serve", "--port", str(number)], env=self.env) as server:
            def request(method, path, body=None, token="test-only"):
                conn = http.client.HTTPConnection("127.0.0.1", number, timeout=4)
                try:
                    conn.request(method, path, body=json.dumps(body) if body else None,
                                 headers={"Authorization": "Bearer " + token})
                    response = conn.getresponse()
                    return response.status, response.read().decode()
                finally:
                    conn.close()

            def ready():
                try:
                    return request("GET", "/health")[0] == 200
                except OSError:
                    return False

            try:
                wait_for(ready)
                self.assertEqual(request("GET", "/v1/status", token="bad")[0], 401)
                bad_args = {"name": "web_search", "arguments": {"limit": 0}}
                self.assertEqual(request("POST", "/v1/research", bad_args, token="bad")[0], 401)
                self.assertEqual(request("POST", "/v1/research", bad_args)[0], 400)
                self.assertEqual(request("GET", "/v1/research")[0], 405)
                status, body = request("GET", "/v1/models")
                self.assertEqual(status, 200)
                ids = [entry["id"] for entry in json.loads(body)["data"]]
                self.assertEqual([m for m in ids if m.startswith("cloud/")], ["cloud/codex"])
                data = {"model": "cloud/codex", "messages": [{"role": "user", "content": "hello"}]}
                for name in ("claude", "gemini"):
                    self.assertEqual(request("POST", "/v1/chat/completions", dict(data, model="cloud/"+name))[0], 400)
                status, body = request("POST", "/v1/chat/completions", data)
                self.assertEqual(status, 200)
                self.assertIn("hello", json.loads(body)["choices"][0]["message"]["content"])
                status, body = request("POST", "/v1/chat/completions", dict(data, stream=True))
                self.assertEqual(status, 200)
                events = [line[6:] for line in body.splitlines() if line.startswith("data: ")]
                self.assertIsNone(json.loads(events[0])["choices"][0]["finish_reason"])
                self.assertEqual(json.loads(events[1])["choices"][0]["finish_reason"], "stop")
                self.assertEqual(events[2], "[DONE]")
            finally:
                server.terminate()
                server.wait(timeout=5)

    def test_model_selection(self):
        config = self.home / "config"
        original = b"# local settings\r\nlocal_model = first\r\nlocal_timeout = 5\r\n"
        config.write_bytes(original)
        self.env["HYBRID_LLMS_CONFIG"] = str(config)
        for name in ("first.gguf", "second model.gguf", "unloadable.gguf"):
            (self.home / name).touch()
        dashboard = HERE.parents[1] / "UI" / "serve.py"
        api_port = port()
        with subprocess.Popen([sys.executable, "-u", str(dashboard), "--port", "0"], env=self.env,
                              stdout=subprocess.PIPE, text=True) as ui, \
             subprocess.Popen([BINARY, "mcp"], env=self.env, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, text=True) as mcp, \
             subprocess.Popen([BINARY, "serve", "--port", str(api_port)], env=self.env) as api:
            try:
                ui_port = int(ui.stdout.readline().strip().split()[-1].rsplit(":", 1)[1].rstrip("/"))

                def request(number, path, data=None, origin=None):
                    conn = http.client.HTTPConnection("localhost", number, timeout=10)
                    headers = {"Content-Type": "application/json"}
                    if origin:
                        headers["Origin"] = origin
                    try:
                        conn.request("POST" if data else "GET", path, json.dumps(data) if data else None, headers)
                        response = conn.getresponse()
                        return response.status, response.read()
                    finally:
                        conn.close()

                def generate():
                    message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
                        "name": "local_generate", "arguments": {"prompt": "hello"}}}
                    mcp.stdin.write(json.dumps(message) + "\n")
                    mcp.stdin.flush()
                    return json.loads(mcp.stdout.readline())["result"]["content"][0]["text"]

                self.assertEqual(generate(), "first.gguf")
                self.assertEqual(request(api_port, "/health")[0], 200)
                self.assertEqual(json.loads(request(ui_port, "/api/models")[1])["selected_model"], "first.gguf")
                for invalid in ("second", "../other.gguf", "second model.gguf\nport=42", None):
                    self.assertEqual(request(ui_port, "/api/models", {"model": invalid})[0], 400)
                choice = {"model": "second model.gguf"}
                self.assertEqual(request(ui_port, "/api/models", choice, "https://example.org")[0], 403)
                self.assertEqual(config.read_bytes(), original)

                status, body = request(ui_port, "/api/models", choice, f"http://localhost:{ui_port}")
                self.assertEqual(status, 200, body)
                self.assertEqual(json.loads(body)["selected_model"], choice["model"])
                expected = original.replace(b"first", b"second model.gguf")
                self.assertEqual(config.read_bytes(), expected)
                self.assertEqual(generate(), choice["model"])
                payload = {"prompt": "hello", "strategy": "local"}
                self.assertEqual(json.loads(request(api_port, "/v1/hybrid", payload)[1])["answer"], choice["model"])
                self.assertEqual(self.cli("local", "-m", "first", "hello", check=True).stdout.strip(), "first.gguf")

                self.assertEqual(request(ui_port, "/api/models", {"model": "unloadable.gguf"})[0], 502)
                self.assertEqual(config.read_bytes(), expected)
                self.assertEqual(self.cli("local", "hello", check=True).stdout.strip(), choice["model"])
            finally:
                mcp.stdin.close()
                api.terminate()
                ui.terminate()

    def test_installed_dashboard(self):
        root = HERE.parents[1]
        prefix = self.home / "Hybrid's tools"
        make = ["make", "-C", str(root), f"PREFIX={prefix}", f"BINDIR={prefix}/bin"]
        subprocess.run([*make, "install"], check=True, stdout=subprocess.DEVNULL)
        launcher = prefix / "bin/hybrid-ui"
        assets = prefix / "share/hybrid-llms/UI"
        (self.home / "installed.gguf").touch()
        with subprocess.Popen([launcher, "--port", "0"], env=self.env, cwd=self.home,
                              stdout=subprocess.PIPE, text=True) as ui:
            try:
                address = ui.stdout.readline().strip().split()[-1]
                number = int(address.rsplit(":", 1)[1].rstrip("/"))
                for path in ["/", "/runtime.js", "/panel.js", "/settings.js", "/settings.css", "/models.js", "/models.css", "/style.css", "/handoff.webp", "/api/models",
                             *(f"/fonts/{f.name}" for f in (root / "UI/fonts").glob("*.woff2"))]:
                    conn = http.client.HTTPConnection("localhost", number, timeout=5)
                    try:
                        conn.request("GET", path)
                        response = conn.getresponse()
                        self.assertEqual(response.status, 200, path)
                        if path == "/api/models":
                            self.assertIn("installed.gguf", json.load(response)["models"])
                        else:
                            file = root / "UI" / (path.lstrip("/") or "index.html")
                            self.assertEqual(response.read(), file.read_bytes(), path)
                    finally:
                        conn.close()
            finally:
                ui.terminate()
        extra = assets / "keep.txt"
        extra.touch()
        subprocess.run([*make, "uninstall"], check=True, stdout=subprocess.DEVNULL)
        self.assertFalse(launcher.exists())
        self.assertEqual(list(assets.iterdir()), [extra])

    def test_web_dashboard(self):
        dashboard = HERE.parents[1] / "UI" / "serve.py"
        with subprocess.Popen([sys.executable, "-u", str(dashboard), "--port", "0"], env=self.env,
                              stdout=subprocess.PIPE, text=True) as ui:
            try:
                address = ui.stdout.readline().strip().split()[-1]
                number = int(address.rsplit(":", 1)[1].rstrip("/"))

                def snapshot():
                    conn = http.client.HTTPConnection("localhost", number, timeout=3)
                    try:
                        conn.request("GET", "/api/runtime")
                        return json.load(conn.getresponse())
                    finally:
                        conn.close()

                # First paint must be empty even before JS loads and through old bookmarks.
                for path in ("/", "/?sample"):
                    conn = http.client.HTTPConnection("localhost", number, timeout=3)
                    try:
                        conn.request("GET", path)
                        page = conn.getresponse().read().decode()
                    finally:
                        conn.close()
                    self.assertIn('data-signal="none"', page)
                    self.assertNotIn("Sample session", page)
                    self.assertNotIn("server_busy", page)
                    self.assertNotIn("2.7", page)
                empty = snapshot()
                self.assertIsNone(empty["latest"])
                self.assertEqual(empty["samples"], [])
                self.assertEqual(empty["faults"], [])
                (self.home / "sample.gguf").touch()
                conn = http.client.HTTPConnection("localhost", number, timeout=3)
                try:
                    conn.request("GET", "/api/models")
                    response = conn.getresponse()
                    self.assertEqual(response.status, 200)
                    inventory = json.load(response)
                finally:
                    conn.close()
                self.assertTrue(inventory["reachable"])
                self.assertIn("sample.gguf", inventory["models"])
                self.assertIsInstance(inventory["codex_installed"], bool)
                prompt = "private dashboard test input"
                with subprocess.Popen([BINARY, "ask", "-s", "draft-review", "--json", prompt],
                                      env=self.env, stdout=subprocess.PIPE, text=True) as run:
                    wait_for(lambda: (snapshot()["latest"] or {}).get("phase") == "step-start")
                    result = json.loads(run.communicate(timeout=8)[0])
                self.assertEqual(run.returncode, 0)
                wait_for(lambda: snapshot()["latest"]["phase"] == "complete")
                data = snapshot()
                self.assertEqual(data["latest"]["strategy"], "draft-review")
                self.assertEqual(list(data["latest"]["stages"]), ["local", "cloud"])
                self.assertEqual([s["ms"] for s in data["samples"]], [s["ms"] for s in result["trace"]])
                self.assertNotIn(prompt, json.dumps(data))

                request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
                    "name": "hybrid", "arguments": {"prompt": prompt, "strategy": "draft-review", "cloud": "host"}}}
                self.cli("mcp", input=json.dumps(request) + "\n", check=True)
                wait_for(lambda: snapshot()["latest"]["phase"] == "host-review")
                self.assertEqual(list(snapshot()["latest"]["stages"]), ["local"])

                for tool, backend in (("local_generate", "local"), ("cloud_ask", "cloud")):
                    arguments = {"prompt": prompt}
                    if backend == "cloud":
                        arguments["cloud"] = "codex"
                    request["params"] = {"name": tool, "arguments": arguments}
                    self.cli("mcp", input=json.dumps(request) + "\n", check=True)
                    wait_for(lambda: snapshot()["latest"]["strategy"] == backend and
                             snapshot()["latest"]["phase"] == "complete")
                    self.assertEqual(snapshot()["latest"]["stages"][backend]["count"], 1)

                api_port = port()
                with subprocess.Popen([BINARY, "serve", "--port", str(api_port)], env=self.env) as api:
                    try:
                        def send_invalid_request():
                            conn = http.client.HTTPConnection("localhost", api_port, timeout=2)
                            try:
                                conn.request("POST", "/v1/hybrid", body="{}")
                                return conn.getresponse().status == 400
                            except OSError:
                                return False
                            finally:
                                conn.close()
                        wait_for(send_invalid_request)
                        wait_for(lambda: bool(snapshot()["faults"]))
                        fault = snapshot()["faults"][0]
                        self.assertEqual((fault["code"], fault["name"]), (400, "invalid_request_error"))
                        self.assertIn(fault["at"], snapshot()["markers"])
                    finally:
                        api.terminate()
                        api.wait(timeout=5)
            finally:
                ui.terminate()
                ui.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
