"""Exercise the dashboard and long-lived MCP server against a local chat stub."""
import http.client
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / "build/hybrid-llms"
KEY = "suggest_advanced_prompts"


class Chat(BaseHTTPRequestHandler):
    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.calls.append((self.path, data))
        if self.server.answer is None:
            self.send_error(503)
            return
        body = json.dumps({"choices": [{"message": {"content": self.server.answer}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class Features(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.path = self.home / ".config/hybrid-llms/config"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("HYBRID_LLMS_")}
        self.env.update(HOME=temp.name, XDG_CONFIG_HOME=temp.name, CODEX_HOME=str(self.home / ".codex"),
                        ZDOTDIR=temp.name)
        self.chat = HTTPServer(("127.0.0.1", 0), Chat)
        self.chat.calls = []
        self.chat.answer = "Build the settings page. Verify keyboard navigation."
        threading.Thread(target=self.chat.serve_forever, kwargs={"poll_interval": .02}, daemon=True).start()
        self.addCleanup(self.chat.server_close)
        self.addCleanup(self.chat.shutdown)
        self.env.update(HYBRID_LLMS_LOCAL_API="openai", HYBRID_LLMS_LOCAL_MODEL="test",
                        HYBRID_LLMS_LOCAL_URL=f"http://127.0.0.1:{self.chat.server_port}",
                        HYBRID_LLMS_CODEX_CMD=f"touch {self.home}/cloud-invoked", HYBRID_LLMS_MCP_CLOUD="codex")

    def process(self, *cmd):
        proc = subprocess.Popen(cmd, env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.addCleanup(proc.__exit__, None, None, None)
        self.addCleanup(proc.terminate)
        return proc

    def dashboard(self):
        ui = self.process(sys.executable, ROOT / "UI/serve.py", "--port", "0")
        self.port = int(ui.stdout.readline().strip().rsplit(":", 1)[1].rstrip("/"))
        return ui

    def request(self, data=None, code=200, origin=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        headers = {"Content-Type": "application/json"}
        if origin:
            headers["Origin"] = origin
        body = data if isinstance(data, bytes) else json.dumps(data)
        try:
            conn.request("GET" if data is None else "POST", "/api/features", None if data is None else body, headers)
            response = conn.getresponse()
            raw = response.read()
            self.assertEqual(response.status, code, raw)
            if code == 200:
                return json.loads(raw)
        finally:
            conn.close()

    def call(self, mcp, **arguments):
        req = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": KEY, "arguments": arguments}}
        mcp.stdin.write(json.dumps(req) + "\n")
        mcp.stdin.flush()
        self.assertTrue(select.select([mcp.stdout], [], [], 8)[0], "MCP timeout")
        reply = json.loads(mcp.stdout.readline())
        return reply.get("result", reply.get("error"))

    def test_live_feature(self):
        dashboard = self.dashboard()
        mcp = self.process(BINARY, "mcp")
        self.assertFalse(self.request()["features"][KEY])
        blocked = self.call(mcp, prompt="hello")
        self.assertTrue(blocked["isError"])
        self.assertIn("Settings → Features", blocked["content"][0]["text"])
        self.assertFalse(self.chat.calls)
        self.assertTrue(self.request({KEY: True})["features"][KEY])
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        dashboard.terminate()
        dashboard.wait(timeout=3)
        self.dashboard()
        self.assertTrue(self.request()["features"][KEY])
        for bad in [{}, {"prompt": ""}, {"prompt": 3}, {"prompt": "hi", "cloud": "codex"},
                    {"prompt": "hi", "context": []}]:
            self.assertEqual(self.call(mcp, **bad)["code"], -32602)
        self.assertTrue(self.call(mcp, prompt=" \n")["isError"])
        self.assertFalse(self.chat.calls)
        # Codex resolves the prior request before invoking the tool, just as it
        # strips the command prefix for a request provided on the same line.
        for args in [dict(prompt="Add settings"), dict(prompt="Create a settings screen.", context="Use HTML.")]:
            result = self.call(mcp, **args)
            self.assertFalse(result["isError"])
            self.assertEqual(result["content"], [{"type": "text", "text": "```text\n" + self.chat.answer + "\n```"}])
            route, body = self.chat.calls[-1]
            self.assertEqual(route, "/v1/chat/completions")
            self.assertEqual(body["model"], "test")
            system, user = body["messages"]
            self.assertEqual(system["role"], "system")
            self.assertEqual(json.loads(user["content"].split("\n", 1)[0]), args)
        self.chat.answer = "Keep this sample:\n```js\nhello()\n```"
        result = self.call(mcp, prompt="keep code")
        self.assertEqual(result["content"][0]["text"], "````text\n" + self.chat.answer + "\n````")
        for bad in [None, "  "]:
            self.chat.answer = bad
            self.assertTrue(self.call(mcp, prompt="hello")["isError"])
        self.assertFalse(self.request({KEY: False})["features"][KEY])
        self.assertTrue(self.call(mcp, prompt="hello")["isError"])
        self.assertEqual(len(self.chat.calls), 5)
        self.assertFalse((self.home / "cloud-invoked").exists())

    def test_update_integrity(self):
        self.path = self.home / "custom"
        self.env["HYBRID_LLMS_CONFIG"] = str(self.path)
        original = b"# keep\r\ntoken = secret-value\r\nsuggest_advanced_prompts=0\r\n  suggest_advanced_prompts = 0"
        self.path.write_bytes(original)
        self.path.chmod(0o640)
        self.dashboard()
        self.assertNotIn("secret-value", json.dumps(self.request()))
        for invalid in [b"{", b"null", [], {}, {KEY: 1}, {KEY: "true"}, {KEY: None}, {"token": False},
                        {KEY: True, "other": False}, {"a\nport = 7": True}]:
            self.request(invalid, 400)
        self.request({KEY: True}, 403, origin="https://example.org")
        self.assertEqual(self.path.read_bytes(), original)
        self.request({KEY: True})
        self.assertEqual(self.path.read_bytes(), original[:-1] + b"1")
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o640)
        mcp = self.process(BINARY, "mcp")
        self.assertFalse(self.call(mcp, prompt="hello")["isError"])
        self.path.write_text(KEY + " = 2\n")
        self.request({KEY: False}, 503)
        self.assertTrue(self.call(mcp, prompt="hello")["isError"])
        self.path.unlink()
        self.assertTrue(self.call(mcp, prompt="hello")["isError"])
        self.assertEqual(len(self.chat.calls), 1)

    def test_skill_registration(self):
        codex = self.home / ".codex"
        codex.mkdir()
        prefix = self.home / ".local"
        (prefix / "bin").mkdir(parents=True)
        (prefix / "bin/hybrid-llms").symlink_to(BINARY)
        skill = codex / "skills" / KEY / "SKILL.md"
        other = codex / "skills/hybrid/SKILL.md"
        other.parent.mkdir(parents=True)
        other.write_text("personal skill")
        for _ in range(2):
            subprocess.run([ROOT / "scripts/install.sh", "--no-build"], env=self.env,
                           check=True, stdout=subprocess.DEVNULL)
        self.assertEqual(skill.read_bytes(), (ROOT / "integrations/skills" / KEY / "SKILL.md").read_bytes())
        self.assertEqual((codex / "config.toml").read_text().count("[mcp_servers.hybrid]"), 1)
        subprocess.run([ROOT / "scripts/uninstall.sh"], env=self.env, check=True, stdout=subprocess.DEVNULL)
        self.assertFalse(skill.exists())
        self.assertEqual(other.read_text(), "personal skill")

    def test_override_and_missing_model(self):
        self.env.update(HYBRID_LLMS_SUGGEST_ADVANCED_PROMPTS="1", HYBRID_LLMS_LOCAL_API="managed",
                        HYBRID_LLMS_MODELS_DIR=str(self.home))
        self.dashboard()
        self.assertIn(KEY, self.request()["locked"])
        self.request({KEY: False}, 409)
        self.assertFalse(self.path.exists())
        result = self.call(self.process(BINARY, "mcp"), prompt="hello")
        self.assertTrue(result["isError"])
        self.assertIn("model", result["content"][0]["text"].lower())
        self.assertFalse((self.home / "cloud-invoked").exists())


if __name__ == "__main__":
    unittest.main()
