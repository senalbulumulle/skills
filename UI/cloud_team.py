"""Checkpointed scheduler for one cloud conversation."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import tempfile
import shutil
from cloud_tree import Project
import threading
import time
import uuid

import cloud_agents
from cloud_workspace import review
from cloud_plan import AGENTS, DEFAULTS, CHOICES, LIMITS, message, parse_object, plan, project_jobs, request, verdict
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
        self.project = None
        self.on_change = None
        self.next_call = dict.fromkeys(AGENTS, 0)
        data = json.loads(self.path.read_text()) if self.path.exists() else {}
        self.settings = {**DEFAULTS, **data.get("settings", {})}
        validate(self.settings)
        self.memory = data.get("memory", {})
        self.run = data.get("run")
        if self.run:
            validate(self.run["settings"])
            if self.active() and self.run.get("workspace") and "autonomy" not in self.run["settings"]:
                self.run["state"] = "failed"
                self.run["warnings"].append("Legacy project run stopped. Inspect earlier changes before starting again.")
            self.run["settings"] = {**DEFAULTS, **self.run["settings"]}
        if self.active() and self.run["state"] != "approval":
            self.run["restart"] = bool(self.run.get("workspace") and self.run["state"] == "running"
                and self.run["settings"].get("autonomy") == "autonomous" and not self.run.get("publishing"))
            self.run["state"] = "interrupted"
            self.run["busy"] = {}
            self.run["warnings"].append("Interrupted calls may have incurred usage. Only unfinished steps will retry.")

    def active(self):
        return self.run and self.run["state"] in ACTIVE

    def save(self):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", dir=self.path.parent, delete=False) as out:
            try:
                json.dump(dict(settings=self.settings, run=self.run, memory=self.memory), out)
                out.flush()
                os.fsync(out.fileno())
                os.replace(out.name, self.path)
            finally:
                Path(out.name).unlink(missing_ok=True)
        self.version += 1
        if self.on_change:
            self.on_change()
        self.changed.notify_all()

    def snapshot(self, version=None):
        with self.changed:
            if version == self.version:
                self.changed.wait(12)
            run = deepcopy(self.run)
            if not self.settings["enabled"]:
                run = None
            if run:
                queue = run.pop("queue")
                run["pending"] = [dict(j, stage=i+1) for i, group in enumerate(queue) for j in group]
                run["awaiting_publication"] = bool(run["answer"] and run["state"] == "paused")
                if run["state"] != "complete":
                    run["answer"] = ""
                if self.active() and not run["settings"]["live"]:
                    run.update(messages=[], busy={}, pending=[], audit=[], diff="", files=[])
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
        archive = []
        if previous and previous.get("workspace") == workspace and workspace:
            archive = previous.get("archive", [])[-4:] + [{
                k: previous.get(k) for k in ("started", "state", "prompt", "audit", "files", "usage", "warnings")
            }]
        self.run = dict(id=uuid.uuid4().hex, archive=archive, prompt=prompt, history=history[-3:], references=refs,
                        strategy=strategy, lead=lead, settings=cfg, workspace=workspace, queue=queue, round=1,
                        audit=[], memory=self.memory.get(workspace, []) if workspace else [],
                        state="approval" if cfg["approval"] or cfg["autonomy"] == "supervised" else "running", started=time.time(),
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
        if not self.worker or not self.worker.is_alive():
            self.cleanup()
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
                if r.get("publishing"):
                    raise Problem(409, "Publication interrupted. Inspect the project and backups before starting a new run.")
                r["state"] = "running"
                self.launch()
            elif action == "resume" and r["state"] == "paused":
                r["publish_ok"] = bool(r["answer"])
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
                    r["pinned"] = True
            else:
                raise Problem(409, "Action unavailable in this state.")
            self.save()
            return self.snapshot()

    def gate(self):
        while self.run["state"] == "paused" and not self.cancel.is_set() and time.monotonic() < self.deadline:
            self.changed.wait(max(0, self.deadline-time.monotonic()))
        if self.cancel.is_set() or time.monotonic() >= self.deadline:
            raise TimeoutError()

    def call(self, job, prompt, dollars):
        agent = job["agent"]
        cfg = self.run["settings"]
        for attempt in range(3):
            delay = max(0, self.next_call[agent]-time.monotonic())
            if self.cancel.wait(min(delay, max(0, self.deadline-time.monotonic()))):
                raise TimeoutError()
            with self.changed:
                self.gate()
            self.next_call[agent] = time.monotonic() + 1
            work = self.project.checkout(self.project.root/job["origin"]) if self.project else None
            try:
                args = (agent, cfg[agent], prompt, dollars, self.cancel, self.deadline,
                        str(work) if work else None)
                if self.project and job.get("write") and agent == "codex":
                    response = self.providers.generate(*args, writable=True)
                else:
                    response = self.providers.generate(*args)
                return response, work
            except cloud_agents.Unavailable as error:
                if agent == "claude" and not work:
                    return f"{error} Check for partial changes before retrying."
                if attempt == 2:
                    return str(error)
                with self.changed:
                    self.run["warnings"].append(f"{agent} unavailable. Retrying in a fresh copy.")
                    self.save()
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
            if self.project:
                for job in r["queue"][0]:
                    job.setdefault("origin", r.get("checkpoint", "original"))
            prompts = [request(r, j, r["messages"][:j["context"]]) for j in jobs]
            estimate = sum((12000 if j["agent"] == "codex" else 3000) + len(p.encode()) // 3 + 1200
                           for j,p in zip(jobs, prompts))
            if estimate > remaining or estimate * cfg["rate"] / 1e6 > money:
                raise Problem(409, "Insufficient token or cost budget for the next step.")
            r["elapsed"] = cfg["timeout"] - (self.deadline-time.monotonic())
            r["busy"] = {j["agent"]: j["task"] for j in jobs}
            directions = len(r["instructions"])
            self.save()
        with ThreadPoolExecutor(len(jobs)) as pool:
            # Reserve a share for outstanding verification and repair calls.
            allowance = money / (len(jobs) if not self.project else max(len(jobs), r["total"]-r["completed"]))
            results = {pool.submit(self.call, j, p, allowance): j for j,p in zip(jobs,prompts)}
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
                    (raw, tokens, cost, checked), work = result
                    r.setdefault("audit", []).append(dict(agent=agent, task=j["task"], at=time.time(),
                        round=r["round"], check=checked, tokens=tokens))
                    usage = r["usage"][agent]
                    usage["tokens"] += tokens
                    usage["cost"] += cost if cost is not None else tokens*cfg["rate"]/1e6
                    if (sum(v["tokens"] for v in r["usage"].values()) > cfg["tokens"] or
                            sum(v["cost"] for v in r["usage"].values()) > cfg["dollars"]):
                        raise Problem(409, "Reported usage exceeded budget during an in-flight call.")
                    if j.get("final") and directions != len(r["instructions"]):
                        self.save()
                        continue
                    if j.get("final"):
                        self.evaluate(j, raw, checked)
                    else:
                        kind, text, again, replacement, notes = message(raw)
                        if self.project and kind == "question" and again:
                            r["state"] = "paused"
                            r["warnings"].append(text[:1500])
                        if j.get("planning"):
                            doc = parse_object(raw)
                            if cfg["lead"] == "automatic" and doc.get("lead") in AGENTS and not r["prompt"].startswith("@") and not r.get("pinned"):
                                r["lead"] = doc["lead"]
                            tasks = doc.get("tasks")
                            if not cfg["delegate"] or not isinstance(tasks, list) or not all(
                                    isinstance(t, str) and t.strip() for t in tasks):
                                tasks = []
                            tasks = [t[:1200] for t in tasks[:6]]
                            if len(tasks) == 1:
                                tasks.append("Develop independent regression tests for the objective.")
                            groups = project_jobs(r, tasks)
                            r["queue"].extend(groups)
                            r["total"] += sum(map(len, groups))
                            r["strategy"] = "parallel"
                        if j.get("write"):
                            conflict = self.project.merge(work, self.project.root/j["origin"])
                            if conflict:
                                text, again, kind = conflict, True, "disagreement"
                            elif kind != "completion" or not notes.get("checks", "").strip():
                                again = True
                            r["audit"][-1]["files"] = r["files"][:100]
                        if j.get("peer_review") and (kind not in ("verification result", "completion", "consensus")
                                                     or not notes.get("checks", "").strip()):
                            again = True
                        if self.project:
                            r["audit"][-1].update(decision=notes.get("decision", ""), checks=notes.get("checks", ""))
                        candidate = review(r["references"], replacement) if r["references"] else None
                        if candidate and not candidate["valid"]:
                            again = True
                        r["messages"].append(dict(agent=agent, type=kind, text=text, again=again,
                                                  round=r["round"], task=j["task"], file=candidate, notes=notes,
                                                  writer=j.get("write", False), peer_review=j.get("peer_review", False)))
                    r["completed"] += 1
                    r["queue"][0].remove(j)
                    r["elapsed"] = cfg["timeout"] - (self.deadline-time.monotonic())
                    self.save()

    def evaluate(self, job, raw, checked):
        r = self.run
        project = r.get("workspace")
        status, answer = verdict(raw, project, checked)
        if project and status == "complete":
            writers = [m for m in r["messages"] if m.get("writer") and m["round"] == r["round"]]
            if not writers or any(m["type"] != "completion" or m["again"] for m in writers):
                status, answer = "incomplete", "Both writers must finish assigned work and report checks."
            elif any(m.get("peer_review") and m["again"] and m["round"] == r["round"] for m in r["messages"]):
                status, answer = "incomplete", "Peer review found unresolved issues."
            if any(m["type"] in ("question", "disagreement", "review request", "task assignment")
                   and m["round"] == r["round"] for m in r["messages"]):
                status, answer = "incomplete", "Unresolved team feedback."
            if r.get("conflicts"):
                status, answer = "incomplete", "Unresolved merge conflict."
        if status == "complete":
            r["answer"] = answer
            return
        if project and status == "blocked" and r["round"] < r["settings"]["rounds"]:
            r["state"] = "paused"
            r["warnings"].append(answer[:2500])
        elif status == "blocked" or r["failed"] or r["round"] >= r["settings"]["rounds"]:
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
                    issue = issues[-1]
                    signature = [issue["text"][:1500], r.get("diff", "")[:2000]]
                    if r.get("last_issue") == signature:
                        raise Problem(409, "Repeated blocker without progress. " + issue["text"][:500])
                    r["last_issue"] = signature
                    r["round"] += 1
                    if cfg["lead"] == "automatic" and not r["prompt"].startswith("@") and not r.get("pinned"):
                        r["lead"] = next(a for a in AGENTS if a != issue["agent"])
                    r["strategy"] = "review and refine"
                    tasks = ["Resolve outstanding feedback and verify. " + issue["text"][:1500],
                             "Check the peer's work. Add missing tests, avoid overlapping edits."]
                    if issue["type"] == "task assignment":
                        tasks[0] = "Address your peer's request within scope. " + issue["text"][:1500]
                    r["queue"] = project_jobs(r, tasks)
                    if issue["type"] == "task assignment" and r["queue"][0][0]["agent"] == issue["agent"]:
                        first, second = r["queue"][0]
                        first["agent"], second["agent"] = second["agent"], first["agent"]
                    if r.pop("conflicts", None):
                        r["queue"] = [[j] for j in r["queue"][0]]
                    r["total"] += 2
                elif not any(m.get("peer_review") for m in current):
                    r["strategy"] = "peer review"
                    r["queue"] = [[dict(agent="claude", peer_review=True, task=(
                        "Review Codex's contribution and integration against the objective. "
                        "Use verification result with checks, or feedback with again true for errors."))]]
                    r["total"] += 1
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
        if (r.get("workspace") and len(group) == 1 and group[0].get("write")
                and "context" not in group[0] and cfg["lead"] == "automatic"):
            # For an unpaired task prefer the less loaded contributor.
            group[0]["agent"] = min(AGENTS, key=lambda a: r["usage"][a]["tokens"])
        for j in group:
            j.setdefault("context", len(r["messages"]))
            if j.get("final") and not r.get("workspace"):
                j["agent"] = r["lead"]
            if j["agent"] in r["failed"]:
                j["agent"] = available[0]
        return group[:cfg["concurrency"] if len(available)>1 else 1]

    def cleanup(self):
        if self.project:
            shutil.rmtree(self.project.root, ignore_errors=True)
            self.project = None

    def execute(self):
        r = self.run
        try:
            if r.get("workspace"):
                self.project = Project(r, self.path)
            while True:
                with self.changed:
                    self.gate()
                    if r["answer"]:
                        if self.project:
                            if r["settings"]["autonomy"] != "autonomous" and not r.pop("publish_ok", False):
                                r["warnings"].append("Review the proposed changes. Resume to publish.")
                                r["state"] = "paused"
                                self.save()
                                self.gate()
                            r["publishing"] = True
                            self.save()
                            try:
                                self.project.publish(self.gate)
                            except Problem:
                                r["publishing"] = False
                                raise
                            r["publishing"] = False
                            notes = [m["notes"]["decision"] for m in r["messages"] if m.get("notes", {}).get("decision")]
                            self.memory[r["workspace"]] = (r.get("memory", []) + notes + [r["answer"][:500]])[-5:]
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
                if r["state"] in ("complete", "cancelled", "failed") and not r.get("publishing"):
                    self.cleanup()
