"""Non-interactive cloud team CLI adapters. Never forward diagnostics or tool events."""
from contextlib import nullcontext
import json
import os
from pathlib import Path
import re
import signal
import shlex
import subprocess
import tempfile
import time


class Unavailable(Exception):
    pass


def codex_models():
    home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
    try:
        data = json.loads((home / "models_cache.json").read_text())
        return [m["slug"] for m in data["models"] if m.get("visibility") == "list"
                and re.fullmatch(r"[\w.-]{1,80}", m["slug"])]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []


def status(agent):
    codex = agent == "codex"
    models = ["default", *codex_models()] if codex else ["sonnet", "opus", "haiku"]
    error = "Run codex login" if codex else "Run claude auth login"
    try:
        with tempfile.TemporaryDirectory() as root:
            cmd = ["codex", "login", "status"] if codex else ["claude", "auth", "status"]
            result = subprocess.run(cmd, cwd=root, capture_output=True, timeout=10)
            if not result.returncode and (codex or json.loads(result.stdout)["loggedIn"] is True):
                error = ""
    except FileNotFoundError:
        error = f"Install {agent} on the dashboard PATH"
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError):
        error = f"Check {agent} authentication and CLI version"
    return dict(models=models, error=error)


def command(agent, model, dollars, workspace=None, writable=False):
    if agent == "claude":
        # Per-process permission mode only. Keep unrelated MCP servers out of the team.
        return ["claude", "-p", "--permission-mode", "bypassPermissions" if workspace else "dontAsk",
                "--tools", "default" if workspace else "",
                "--strict-mcp-config", "--setting-sources", "user",
                "--no-session-persistence", "--output-format", "json", "--model", model,
                "--max-budget-usd", str(dollars)]
    args = ["codex", "-a", "never", "exec", "--ignore-user-config", "--ephemeral",
            "--skip-git-repo-check", "--sandbox", "workspace-write" if writable else "read-only", "--json",
            "-c", 'web_search="disabled"', "-c", "project_doc_max_bytes=0"]
    if not workspace:
        args.extend(["--disable", "shell_tool"])
    for feature in ("apps", "hooks", "plugins", "multi_agent"):
        args.extend(["--disable", feature])
    if model != "default":
        args.extend(["--model", model])
    return args + ["-"]


def verification(command):
    """Recognize direct check invocations, excluding shell chains and help/version probes."""
    try:
        args = shlex.split(command)
        if len(args) == 3 and Path(args[0]).name in ("sh", "bash", "zsh") and args[1] in ("-lc", "-c"):
            args = shlex.split(args[2])
    except ValueError:
        return None
    if not args or any(re.search(r"[;&|<>\n`]", arg) or arg in ("--help", "-h", "--version") for arg in args):
        return None
    tool = Path(args[0]).name
    if re.fullmatch(r"python[0-9.]*", tool):
        if args[1:2] == ["-m"]:
            args = args[2:]
            if not args or args[0] not in ("pytest", "unittest", "compileall", "py_compile"):
                return None
            tool = args[0]
        elif len(args) > 1 and re.match(r"(?:tests/|test_).*\.py$", args[1]):
            return "python tests"
    if tool in ("pytest", "unittest", "py_compile", "compileall", "ruff", "eslint", "tsc", "vitest", "jest"):
        return tool
    if tool in ("make", "npm", "yarn", "pnpm", "cargo", "go", "bun", "dotnet"):
        task = args[2:3] if args[1:2] == ["run"] else args[1:2]
        if task and task[0] in ("test", "check", "build", "lint"):
            return tool+" "+task[0]
    if len(args) > 1 and (tool, args[1]) in (("node", "--test"), ("node", "--check"), ("bash", "-n"), ("ruby", "-c")):
        return tool+" "+args[1]
    return None


def parse(agent, raw):
    if agent == "claude":
        data = json.loads(raw)
        if data.get("is_error"):
            raise Unavailable("Claude refused the request. Check model access and budget.")
        usage = data["usage"]
        tokens = sum(usage.get(k, 0) for k in ("input_tokens", "output_tokens",
                     "cache_creation_input_tokens", "cache_read_input_tokens"))
        return data["result"], tokens, data.get("total_cost_usd"), False
    answer = ""
    usage = {}
    checked = False
    for line in raw.splitlines():
        event = json.loads(line)
        if event["type"] == "item.completed":
            item = event["item"]
            if item["type"] == "agent_message":
                answer = item["text"]
            elif item["type"] == "command_execution":
                check = verification(item.get("command", ""))
                if check:
                    checked = check if item.get("exit_code") == 0 else False
        if event["type"] == "turn.completed":
            usage = event["usage"]
    return answer, usage["input_tokens"] + usage["output_tokens"], None, checked


def generate(agent, model, prompt, dollars, cancel, deadline, workspace=None, writable=False):
    directory = nullcontext(workspace) if workspace else tempfile.TemporaryDirectory(prefix="hybrid-team-")
    with directory as root:
        try:
            with subprocess.Popen(command(agent, model, dollars, workspace, writable), cwd=root, start_new_session=True,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, env=dict(os.environ, HYBRID_LLMS_DEPTH="1")) as proc:
                data = prompt.encode()
                try:
                    while not cancel.is_set() and time.monotonic() < deadline:
                        try:
                            raw, _ = proc.communicate(data, timeout=.2)
                            break
                        except subprocess.TimeoutExpired:
                            data = None
                    else:
                        raise TimeoutError()
                finally:
                    if proc.poll() is None:
                        try:
                            os.killpg(proc.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                if proc.returncode or len(raw) > 4_000_000:
                    raise Unavailable(f"Check {agent} model access, login, CLI version and rate limits.")
                answer, tokens, cost, checked = parse(agent, raw)
                if not isinstance(answer, str) or not answer.strip() or not tokens:
                    raise ValueError()
                return answer.strip(), tokens, cost, checked
        except TimeoutError:
            raise
        except (OSError, KeyError, ValueError, AttributeError, TypeError) as exc:
            raise Unavailable(f"Check {agent} installation and JSON output support.") from exc
