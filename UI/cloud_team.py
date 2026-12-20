"""One durable conversation per dashboard configuration, one active run at a time."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import tempfile
import threading
import time
import uuid

import cloud_agents
from cloud_workspace import review
from cloud_plan import AGENTS, DEFAULTS, CHOICES, LIMITS, message, plan, project_jobs, request, verdict
from hub import Problem

ACTIVE = ("running", "paused", "approval", "interrupted")


def validate(changes):
    for k, v in changes.items():
        if k not in DEFAULTS:
            raise Problem(400, "Unknown cloud setting.")
        if k in LIMITS:
            lo, hi = LIMITS[k]
            types = (int, float) if k in ("rate", "dollars") else (int,)
            if type(v) not in types or not lo <= v <= hi:
                raise Problem(400, f"Choose {k} between {lo} and {hi}.")
        elif k in AGENTS and (not isinstance(v, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}", v)):
            raise Problem(400, "Invalid model identifier.")
        elif type(v) != type(DEFAULTS[k]) or (k in CHOICES and v not in CHOICES[k]):
            raise Problem(400, f"Invalid {k}.")


def check_text(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise Problem(400, f"Enter 1–{limit} characters.")
    if re.search(r"sk-[\w-]{16,}|-----BEGIN .*PRIVATE KEY|(?i:api[_-]?key|password|authorization)\s*[:=]\s*\S+", value):
        raise Problem(400, "Remove possible credentials before sharing.")
    try:
        value.encode()
    except UnicodeError:
        raise Problem(400, "Invalid text encoding.")
    return value.strip()


def storage():
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    config = Path(os.environ.get("HYBRID_LLMS_CONFIG") or base / "hybrid-llms/config")
    return config.with_name(config.name + ".cloud.json")


def project_directory(value):
    try:
        if isinstance(value, str) and Path(value).is_absolute():
            path = Path(value).resolve(strict=True)
            if path.is_dir() and path.parent != path and path != Path.home().resolve():
                return str(path)
    except (OSError, RuntimeError, ValueError):
        pass
    raise Problem(400, "Use an absolute path to an existing project directory. Home and root are excluded.")


class Team:
    def __init__(self, path=None, providers=cloud_agents):
        self.path = path or storage()
        self.providers = providers
        self.changed = threading.Condition()
        self.version = 0
        self.cancel = threading.Event()
        self.worker = None
        self.next_call = dict.fromkeys(AGENTS, 0)
        data = json.loads(self.path.read_text()) if self.path.exists() else {}
        self.settings = {**DEFAULTS, **data.get("settings", {})}
        validate(self.settings)
        self.run = data.get("run")
        if self.run:
            validate(self.run["settings"])
        if self.active() and self.run["state"] != "approval":
            self.run["state"] = "interrupted"
            self.run["busy"] = {}
            self.run["warnings"].append("Interrupted calls may have incurred usage. Resume to retry unfinished work.")

    def active(self):
        return self.run and self.run["state"] in ACTIVE

    def save(self):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", dir=self.path.parent, delete=False) as out:
            try:
                json.dump(dict(settings=self.settings, run=self.run), out)
                out.flush()
                os.fsync(out.fileno())
                os.replace(out.name, self.path)
            finally:
                Path(out.name).unlink(missing_ok=True)
        self.version += 1
        self.changed.notify_all()

    def snapshot(self, version=None):
        with self.changed:
            if version == self.version:
                self.changed.wait(12)
            run = deepcopy(self.run)
            if not self.settings["enabled"]:
                run = None
            if run:
                run.pop("queue")
                if self.active() and not run["settings"]["live"]:
                    run.update(messages=[], busy={})
            return dict(version=self.version, settings=self.settings.copy(), run=run,
                        choices=CHOICES, limits=LIMITS, defaults=DEFAULTS)

    def connections(self):
        with ThreadPoolExecutor(2) as pool:
            return dict(zip(AGENTS, pool.map(self.providers.status, AGENTS)))

    def configure(self, changes):
        validate(changes)
        with self.changed:
            candidate = {**self.settings, **changes}
            changed_models = {a for a in AGENTS if candidate[a] != self.settings[a]}
            if candidate["enabled"] or changed_models:
                for name, status in self.connections().items():
                    if candidate["enabled"] and status["error"]:
                        raise Problem(409, status["error"])
                    if (candidate["enabled"] or name in changed_models) and candidate[name] not in status["models"]:
                        raise Problem(400, f"Choose an available {name} model.")
            if self.active() and not candidate["enabled"]:
                self.stop()
            previous, self.settings = self.settings, candidate
            try:
                self.save()
            except OSError:
                self.settings = previous
                raise
            return self.snapshot()

    def start(self, data):
        if self.active() or (self.worker and self.worker.is_alive()):
            raise Problem(409, "Wait for the current run to finish.")
        if not self.settings["enabled"]:
            raise Problem(409, "Enable Team Work Mode (Cloud) in Settings → Features and save changes.")
        overrides = {k: data[k] for k in ("strategy", "lead", "output") if k in data}
        validate(overrides)
        cfg = {**self.settings, **overrides}
        prompt = check_text(data.get("prompt"), 8000)
        command = "$team_work_mode_cloud"
        if prompt == command:
            if data.get("fresh") or not self.run:
                raise Problem(400, "Add a task after $team_work_mode_cloud.")
            prompt = self.run["prompt"]
        elif prompt.split(None, 1)[0] == command:
            prompt = prompt[len(command):].strip()
        refs = data.get("references", "")
        if refs != "":
            check_text(refs, 16000)
            if "\n" not in refs or "\x00" in refs:
                raise Problem(400, "Share a named text file.")
        workspace = project_directory(data["workspace"]) if "workspace" in data else None
        history = []
        if self.run and not data.get("fresh") and self.run.get("workspace") == workspace:
            history = self.run["history"][:]
            if self.run["state"] == "complete":
                history.append([self.run["prompt"][:1000], self.run["answer"][:2500]])
        strategy, lead, queue = plan(prompt, cfg, workspace)
        previous = self.run
        self.run = dict(id=uuid.uuid4().hex, prompt=prompt, history=history[-3:], references=refs,
                        strategy=strategy, lead=lead, settings=cfg, workspace=workspace, queue=queue, round=1,
                        state="approval" if cfg["approval"] else "running", started=time.time(),
                        elapsed=0, instructions=[], messages=[], warnings=[], failed=[], busy={},
                        usage={a:dict(tokens=0, cost=0) for a in AGENTS}, answer="",
                        completed=0, total=sum(map(len, queue))+1)
        try:
            self.save()
        except OSError:
            self.run = previous
            raise
        if self.run["state"] == "running":
            self.launch()

    def launch(self):
        self.cancel = threading.Event()
        self.deadline = time.monotonic() + self.run["settings"]["timeout"] - self.run["elapsed"]
        self.run["started"] = time.time() - self.run["elapsed"]
        self.worker = threading.Thread(target=self.execute, daemon=True)
        self.worker.start()

    def stop(self):
        self.cancel.set()
        self.run.update(state="cancelled", busy={})
        self.changed.notify_all()

    def codex(self, data):
        """Expose only the requested run's public outcome. Use the dashboard's saved permissions."""
        with self.changed:
            action = data.get("action")
            if action == "start":
                start = dict(prompt=data.get("prompt"), fresh=True)
                if "workspace" in data:
                    start["workspace"] = data["workspace"]
                self.start(start)
            elif action in ("wait", "cancel"):
                if not self.run or self.run["id"] != data.get("id"):
                    raise Problem(409, "No matching cloud run.")
                if action == "cancel" and self.active():
                    self.stop()
                    self.save()
                elif action == "wait" and self.run["state"] in ("running", "approval"):
                    run = self.run
                    self.changed.wait_for(lambda: run["state"] not in ("running", "approval"), 15)
                    if self.run is not run:
                        raise Problem(409, "The requested cloud run was replaced.")
            else:
                raise Problem(400, "Use start, wait or cancel.")
            run = self.run
            result = {k: run[k] for k in ("id", "state", "round", "completed", "total", "warnings")}
            if run["state"] == "complete":
                result["answer"] = run["answer"]
            return result

    def control(self, data):
        action = data.get("action")
        with self.changed:
            r = self.run
            if action == "start":
                self.start(data)
                return self.snapshot()
            if not self.active() or r["id"] != data.get("id"):
                raise Problem(409, "No matching active run.")
            if action == "stop":
                self.stop()
            elif action == "pause" and r["state"] == "running":
                r["state"] = "paused"
            elif (action, r["state"]) in (("approve", "approval"), ("resume", "interrupted")):
                r["state"] = "running"
                self.launch()
            elif action == "resume" and r["state"] == "paused":
                r["state"] = "running"
            elif action == "direct" and len(r["instructions"]) < 10:
                if r["answer"]:
                    raise Problem(409, "The answer is ready. Send a follow-up after completion.")
                note = check_text(data.get("prompt"), 1500)
                r["instructions"].append(note)
                target = re.match(r"@(codex|claude)\b", note.lower())
                if target and target[1] not in r["failed"]:
                    # Ensure a late mention reaches its recipient even during synthesis.
                    pending = [job for group in r["queue"][1:] for job in group]
                    if not any(job["agent"] == target[1] for job in pending):
                        r.setdefault("redirects", []).append(dict(agent=target[1], task=note))
                        r["total"] += 1
                named = re.match(r"@(codex|claude) take the lead", note.lower())
                if named:
                    r["lead"] = named[1]
            else:
                raise Problem(409, "Action unavailable in this state.")
            self.save()
            return self.snapshot()

    def gate(self):
        while self.run["state"] == "paused" and not self.cancel.is_set() and time.monotonic() < self.deadline:
            self.changed.wait(max(0, self.deadline-time.monotonic()))
        if self.cancel.is_set() or time.monotonic() >= self.deadline:
            raise TimeoutError()

    def call(self, agent, prompt, dollars):
        cfg = self.run["settings"]
        for attempt in range(3):
            delay = max(0, self.next_call[agent]-time.monotonic())
            if self.cancel.wait(min(delay, max(0, self.deadline-time.monotonic()))):
                raise TimeoutError()
            with self.changed:
                self.gate()
            self.next_call[agent] = time.monotonic() + 1
            try:
                return self.providers.generate(agent, cfg[agent], prompt, dollars, self.cancel, self.deadline,
                                               self.run.get("workspace"))
            except cloud_agents.Unavailable as error:
                # Claude may have changed files before the CLI failed. Avoid replaying the call.
                if agent == "claude":
                    return f"{error} Check for partial changes before retrying."
                if attempt == 2:
                    return str(error)
                self.next_call[agent] = time.monotonic() + 2**attempt

    def batch(self, jobs):
        r = self.run
        cfg = r["settings"]
        with self.changed:
            self.gate()
            if jobs[0].get("final") and r.get("redirects"):
                return
            remaining = cfg["tokens"] - sum(v["tokens"] for v in r["usage"].values())
            money = cfg["dollars"] - sum(v["cost"] for v in r["usage"].values())
            prompts = [request(r, j, r["messages"][:j["context"]]) for j in jobs]
            estimate = sum((12000 if j["agent"] == "codex" else 3000) + len(p.encode()) // 3 + 1200
                           for j,p in zip(jobs, prompts))
            if estimate > remaining or estimate * cfg["rate"] / 1e6 > money:
                raise Problem(409, "Insufficient token or cost budget for the next step.")
            r["busy"] = {j["agent"]: j["task"] for j in jobs}
            directions = len(r["instructions"])
            self.save()
        with ThreadPoolExecutor(len(jobs)) as pool:
            results = {pool.submit(self.call, j["agent"], p, money/len(jobs)): j for j,p in zip(jobs,prompts)}
            for future in as_completed(results):
                j = results[future]
                result = future.result()
                with self.changed:
                    if self.cancel.is_set():
                        return
                    agent = j["agent"]
                    r["busy"].pop(agent, None)
                    if isinstance(result, str):
                        r["warnings"].append(result)
                        r["failed"].append(agent)
                        if r.get("workspace") or not cfg["fallback"] or len(r["failed"]) == len(AGENTS):
                            raise Problem(503, "Provider unavailable.")
                        self.save()
                        continue
                    raw, tokens, cost, checked = result
                    usage = r["usage"][agent]
                    usage["tokens"] += tokens
                    usage["cost"] += cost if cost is not None else tokens*cfg["rate"]/1e6
                    if (sum(v["tokens"] for v in r["usage"].values()) > cfg["tokens"] or
                            sum(v["cost"] for v in r["usage"].values()) > cfg["dollars"]):
                        r["warnings"].append("Reported usage exceeded budget during an in-flight call.")
                    if j.get("final") and directions != len(r["instructions"]):
                        self.save()
                        continue
                    if j.get("final"):
                        self.evaluate(j, raw, checked)
                    else:
                        kind, text, again, replacement, notes = message(raw)
                        candidate = review(r["references"], replacement) if r["references"] else None
                        if candidate and not candidate["valid"]:
                            again = True
                        r["messages"].append(dict(agent=agent, type=kind, text=text, again=again,
                                                  round=r["round"], task=j["task"], file=candidate, notes=notes))
                    r["completed"] += 1
                    r["queue"][0].remove(j)
                    r["elapsed"] = cfg["timeout"] - (self.deadline-time.monotonic())
                    self.save()

    def evaluate(self, job, raw, checked):
        r = self.run
        project = r.get("workspace")
        status, answer = verdict(raw, project, checked)
        if project and status == "complete":
            writer = next(m for m in reversed(r["messages"]) if m["agent"] == "claude")
            if writer["type"] != "completion" or writer["again"] or not writer["notes"].get("checks", "").strip():
                status, answer = "incomplete", "Claude must finish the requested work and report checks and outcomes."
        if status == "complete":
            r["answer"] = answer
            return
        if status == "blocked" or r["failed"] or r["round"] >= r["settings"]["rounds"]:
            raise Problem(409, "Task unfinished. " + answer[:2500])
        # Preserve the review before scheduling more work. The failed verdict consumed a call.
        r["messages"].append(dict(agent=job["agent"], type="feedback", text=answer[:12000],
                                  again=True, round=r["round"], task=job["task"], file=None))
        r["total"] += 1

    def advance(self):
        r = self.run
        cfg = r["settings"]
        while r["queue"] and not r["queue"][0]:
            r["queue"].pop(0)
        available = [a for a in AGENTS if a not in r["failed"]]
        if r["lead"] not in available:
            r["lead"] = available[0]
        if r.get("redirects"):
            if r["queue"] and r["queue"][0][0].get("final"):
                r["queue"].pop(0)
            r["queue"].insert(0, [r["redirects"].pop(0)])
        if not r["queue"]:
            current = [m for m in r["messages"] if m["round"] == r["round"]]
            issues = [m for m in current if m["again"] or m["type"] in ("question", "disagreement", "review request")]
            if cfg["delegate"]:
                issues.extend(m for m in current if m["type"] == "task assignment" and m not in issues)
            if r.get("workspace"):
                if issues and r["round"] < cfg["rounds"]:
                    r["round"] += 1
                    r["queue"] = [project_jobs(repair=True)]
                    r["total"] += len(r["queue"][0])
                else:
                    r["queue"] = [[dict(agent="codex", task="Verify the finished project and report the outcome.", final=True)]]
            elif issues and r["round"] < cfg["rounds"] and len(available) > 1:
                r["round"] += 1
                order = sorted(available, key=lambda a: a == issues[-1]["agent"])
                task = "Resolve outstanding questions and disagreements with evidence. Refine the solution."
                r["queue"] = [[dict(agent=a, task=task)] for a in order]
                if cfg["delegate"] and issues[-1]["type"] == "task assignment":
                    r["queue"][0][0]["task"] = "Evaluate and address the peer's proposed subtask within the original objective."
                r["total"] += len(order)
            else:
                r["queue"] = [[dict(agent=r["lead"], task="Synthesize the final answer.", final=True)]]
        group = r["queue"][0]
        for j in group:
            j.setdefault("context", len(r["messages"]))
            if j.get("final") and not r.get("workspace"):
                j["agent"] = r["lead"]
            if j["agent"] in r["failed"]:
                j["agent"] = available[0]
        return group[:cfg["concurrency"] if len(available)>1 else 1]

    def execute(self):
        r = self.run
        try:
            while True:
                with self.changed:
                    self.gate()
                    if r["answer"]:
                        r["state"] = "complete"
                        break
                    jobs = self.advance()
                self.batch(jobs)
        except (Problem, TimeoutError) as error:
            with self.changed:
                if not self.cancel.is_set():
                    r["state"] = "failed"
                    r["warnings"].append(str(error) or "Collaboration timed out.")
        except Exception:
            with self.changed:
                r["state"] = "failed"
                r["warnings"].append("Collaboration failed. Check storage and provider configuration.")
        finally:
            with self.changed:
                r["busy"] = {}
                r["elapsed"] = r["settings"]["timeout"] - (self.deadline-time.monotonic())
                self.save()
