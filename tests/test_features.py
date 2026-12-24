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
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / "build/hybrid-llms"
KEY = "suggest_advanced_prompts"


class Chat(BaseHTTPRequestHandler):
    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.calls.append((self.path, data))
        if getattr(self.server, "slow", False):
            time.sleep(1.2)
            return
        if self.server.answer is None:
            self.send_error(503)
            return
        body = json.dumps({"usage":{"total_tokens":34}, "choices": [{"message": {"content": self.server.answer}}]}).encode()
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

    def call(self, mcp, tool=KEY, **arguments):
        req = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}
        mcp.stdin.write(json.dumps(req) + "\n")
        mcp.stdin.flush()
        self.assertTrue(select.select([mcp.stdout], [], [], 8)[0], "MCP timeout")
        reply = json.loads(mcp.stdout.readline())
        return reply.get("result", reply.get("error"))

    def test_cloud_command(self):
        tool = "team_work_mode_cloud"
        mcp = self.process(BINARY, "mcp")
        def start():
            return self.call(mcp, tool, action="start", prompt="Review this task")
        self.assertIn("hybrid-ui", start()["content"][0]["text"])
        ui = self.dashboard()
        self.assertIn("Settings", start()["content"][0]["text"])
        ui.terminate()
        ui.wait(timeout=3)
        cloud = Path(self.env["XDG_CONFIG_HOME"], "hybrid-llms", "config.cloud.json")
        cloud.parent.mkdir(parents=True, exist_ok=True)
        cloud.write_text(json.dumps({"settings":{"enabled":True,"approval":True}}))
        self.dashboard()
        pending = start()["structuredContent"]
        self.assertEqual(pending["state"], "approval")
        self.assertEqual(pending["dashboard"], f"http://localhost:{self.port}/")
        self.assertNotIn("prompt", pending)
        self.assertTrue(start()["isError"])
        self.assertEqual(self.call(mcp, tool, action="approve", id=pending["id"])["code"], -32602)
        self.assertTrue(self.call(mcp, tool, action="cancel", id="wrong")["isError"])
        for action in ("cancel", "wait"):
            result = self.call(mcp, tool, action=action, id=pending["id"])
            self.assertEqual(result["structuredContent"]["state"], "cancelled")
        self.env["HYBRID_LLMS_DEPTH"] = "1"
        mcp = self.process(BINARY, "mcp")
        self.assertIn("Nested", start()["content"][0]["text"])

    def test_unattended_cloud_project(self):
        project = self.home / "project with spaces"
        project.mkdir()
        source = project / "add.py"
        source.write_text("def add(a, b): return a-b\n")
        # Exercise the real CLI boundaries without using either provider account.
        for agent in ("claude", "codex"):
            script = self.home / agent
            script.write_text("""#!/usr/bin/env python3
import json, sys, time
from pathlib import Path
agent = Path(sys.argv[0]).name
context = json.loads(sys.stdin.read().split("\\n", 1)[1])
usage = dict(input_tokens=10, output_tokens=5)
assert Path("add.py").is_file()
job = context["assignment"]
if job.get("write"):
    Path(agent).touch()
    assert not Path("claude" if agent == "codex" else "codex").exists()
if agent == "claude":
    assert "bypassPermissions" in sys.argv
    source = Path("add.py")
    source.write_text(source.read_text().replace("a-b", "a+b"))
    import runpy
    assert runpy.run_path("add.py")["add"](2, 3) == 5
    report = dict(type="completion", text="Fixed addition", checks="add(2, 3) passed")
    print(json.dumps(dict(result=json.dumps(report), usage=usage)))
else:
    assert ("workspace-write" if job.get("write") else "read-only") in sys.argv and "shell_tool" not in sys.argv
    reply = dict(type="completion", text="Check the sum", checks="tested")
    if context["assignment"].get("final"):
        assert "a+b" in Path("add.py").read_text() and Path("codex").exists() and Path("claude").exists()
        print(json.dumps(dict(type="item.completed", item=dict(type="command_execution", command="python3 -m py_compile add.py", exit_code=0))))
        reply = dict(status="complete", answer="Fixed addition", checks="Inspected add.py")
    print(json.dumps(dict(type="item.completed", item=dict(type="agent_message", text=json.dumps(reply)))))
    print(json.dumps(dict(type="turn.completed", usage=usage)))
""")
            script.chmod(0o700)
        self.env["PATH"] = str(self.home) + os.pathsep + self.env["PATH"]
        cloud = self.home / "hybrid-llms/config.cloud.json"
        cloud.parent.mkdir(parents=True, exist_ok=True)
        cloud.write_text(json.dumps({"settings":{"enabled":True}}))
        self.dashboard()
        mcp = self.process(BINARY, "mcp")
        tool = "team_work_mode_cloud"
        result = self.call(mcp, tool, action="start", prompt="Fix addition", workspace=str(project))
        run = result["structuredContent"]
        self.assertEqual(run["state"], "running")
        result = self.call(mcp, tool, action="wait", id=run["id"])["structuredContent"]
        self.assertEqual(result["state"], "complete", result)
        self.assertIn("Inspected add.py", result["answer"])
        self.assertIn("a+b", source.read_text())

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

    def test_team_work(self):
        self.dashboard()
        mcp = self.process(BINARY, "mcp")
        def team(action, **kwargs):
            return self.call(mcp, "team_work_mode", action=action, **kwargs)

        self.assertTrue(team("start", objective="private")["isError"])
        for change in [{"team_work_max_rounds": n} for n in [0, 9, True, "3"]] + [
                {"team_work_local_model": "x\nport=99"}, {"team_work_progress": 1}]:
            self.request(change, 400)
        self.request(dict(team_work_mode=True, team_work_max_rounds=2))
        self.assertEqual(self.request()["features"]["team_work_max_rounds"], 2)
        self.assertFalse(self.chat.calls)
        self.assertTrue(team("start", objective=" ")["isError"])
        self.assertTrue(team("review", session="bad", feedback="test")["isError"])
        a = team("start", objective="private task", context="private context")["structuredContent"]
        b = team("start", objective="other task")["structuredContent"]
        self.assertNotEqual(a["session"], b["session"])
        self.assertEqual(team("finish", session=b["session"])["structuredContent"]["round"], 1)
        self.assertTrue(team("review", session=b["session"], feedback="stale")["isError"])
        revised = team("review", session=a["session"], feedback="test failure", issues="edge")["structuredContent"]
        self.assertEqual(revised["remaining"], 0)
        self.assertTrue(team("review", session=revised["session"], feedback="extra")["isError"])
        self.assertEqual(len(self.chat.calls), 3)
        body = self.chat.calls[-1][1]
        self.assertEqual(body["max_tokens"], 768)
        self.assertIn("private context", str(body))
        self.assertNotIn("other task", str(body))
        self.assertIn("test failure", str(body))
        self.assertEqual(team("finish", session=revised["session"])["structuredContent"]["status"], "complete")
        c = team("start", objective="private")["structuredContent"]
        self.assertEqual(team("cancel", session=c["session"])["structuredContent"]["status"], "cancelled")
        for _ in range(25):
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=2)
            conn.request("GET", "/api/runtime")
            snapshot = json.load(conn.getresponse())
            conn.close()
            if snapshot["team"] and snapshot["team"]["stage"] == "cancelled":
                break
            time.sleep(.02)
        self.assertEqual(snapshot["team"]["stage"], "cancelled")
        self.assertEqual(snapshot["team"]["tokens"], 34)
        self.assertNotIn("private", str(snapshot))
        self.assertNotIn(c["session"], str(snapshot))
        for invalid in [" ", None, "x"*8193]:
            self.chat.answer = invalid
            self.assertTrue(team("start", objective="hello")["isError"])
        self.env["HYBRID_LLMS_DEPTH"] = "1"
        nested = self.process(BINARY, "mcp")
        self.assertIn("Nested", self.call(nested, "team_work_mode", action="start",
                                        objective="hello")["content"][0]["text"])
        self.request(dict(team_work_mode=False))
        self.assertIn("Settings", team("start", objective="hello")["content"][0]["text"])
        self.assertFalse((self.home / "cloud-invoked").exists())

    def test_cancel_inflight(self):
        self.env.update(HYBRID_LLMS_TEAM_WORK_MODE="1")
        self.chat.slow = True
        mcp = self.process(BINARY, "mcp")
        mcp.stdin.write(json.dumps(dict(jsonrpc="2.0", id=10, method="tools/call", params=dict(
            name="team_work_mode", arguments=dict(action="start", objective="cancel me")))) + "\n")
        mcp.stdin.flush()
        for _ in range(100):
            if self.chat.calls:
                break
            time.sleep(.01)
        self.assertTrue(self.chat.calls)
        mcp.stdin.write(json.dumps(dict(jsonrpc="2.0", method="notifications/cancelled",
                                        params=dict(requestId=10))) + "\n")
        mcp.stdin.flush()
        self.assertTrue(select.select([mcp.stdout], [], [], 5)[0])
        self.assertIn("cancelled", mcp.stdout.readline())

    def test_team_timeout(self):
        self.env.update(HYBRID_LLMS_TEAM_WORK_MODE="1", HYBRID_LLMS_LOCAL_TIMEOUT="1")
        self.chat.slow = True
        mcp = self.process(BINARY, "mcp")
        result = self.call(mcp, "team_work_mode", action="start", objective="hello")
        self.assertTrue(result["isError"])
        self.assertIn("timeout", result["content"][0]["text"].lower())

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
        team = codex / "skills/team_work_mode"
        cloud_team = codex / "skills/team_work_mode_cloud"
        self.assertIn("name: team_work_mode_cloud", (cloud_team / "SKILL.md").read_text())
        self.assertIn("allow_implicit_invocation: false", (cloud_team / "agents/openai.yaml").read_text())
        self.assertTrue((team / "SKILL.md").exists())
        self.assertIn("allow_implicit_invocation: false", (team / "agents/openai.yaml").read_text())
        self.assertEqual(skill.read_bytes(), (ROOT / "integrations/skills" / KEY / "SKILL.md").read_bytes())
        self.assertEqual((codex / "config.toml").read_text().count("[mcp_servers.hybrid]"), 1)
        subprocess.run([ROOT / "scripts/uninstall.sh"], env=self.env, check=True, stdout=subprocess.DEVNULL)
        self.assertFalse(skill.exists())
        self.assertFalse(team.exists())
        self.assertFalse(cloud_team.exists())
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
