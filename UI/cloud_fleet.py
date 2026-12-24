"""Route dashboard and MCP commands by run ID, with one scheduler per project."""
import threading
import uuid
from pathlib import Path

from cloud_team import Team, storage, project_directory
from hub import Problem


class Fleet:
    def __init__(self, path=None, providers=None):
        self.path = path or storage()
        self.options = {"providers": providers} if providers else {}
        self.lock = threading.RLock()
        self.changed = threading.Condition()
        self.version = 0
        self.root = self.path.with_name(self.path.name+".projects")
        self.main = Team(self.path, **self.options)
        self.teams = [self.main] + [Team(p, **self.options) for p in sorted(self.root.glob("*.json"))]
        for team in self.teams:
            self.attach(team)
            r = team.run
            if (self.main.settings["enabled"] and r and r["state"] == "interrupted"
                    and r.pop("restart", False)):
                with team.changed:
                    r["state"] = "running"
                    team.launch()

    def attach(self, team):
        team.on_change = self.notify
        team.settings = self.main.settings

    def notify(self):
        with self.changed:
            self.version += 1
            self.changed.notify_all()

    def connections(self):
        return self.main.connections()

    def snapshot(self, version=None):
        with self.changed:
            if version == self.version:
                self.changed.wait(12)
            current = self.version
        with self.lock:
            data = self.main.snapshot()
            runs = [t.snapshot()["run"] for t in self.teams if t.run]
            runs = sorted(filter(None, runs), key=lambda r: r["started"], reverse=True)
            return dict(data, version=current, runs=runs, run=runs[0] if runs else None)

    def configure(self, changes):
        with self.lock:
            self.main.configure(changes)
            for t in self.teams[1:]:
                with t.changed:
                    self.attach(t)
                    if not t.settings["enabled"] and t.active():
                        t.stop()
                        t.save()
            return self.snapshot()

    def route(self, data):
        if data.get("action") != "start":
            for t in self.teams:
                if t.run and t.run["id"] == data.get("id"):
                    return t
            raise Problem(409, "No matching cloud run.")
        workspace = project_directory(data["workspace"]) if "workspace" in data else None
        if not self.main.settings["enabled"]:
            raise Problem(409, "Enable Team Work Mode (Cloud) in Settings → Features and save changes.")
        if workspace:
            for t in self.teams:
                other = t.run and t.run.get("workspace")
                if other and t.active() and (Path(other).is_relative_to(workspace)
                                             or Path(workspace).is_relative_to(other)):
                    raise Problem(409, "An overlapping project is already active.")
        for t in self.teams:
            if not t.run or t.run.get("workspace") == workspace:
                return t
        team = Team(self.root/f"{uuid.uuid4().hex}.json", **self.options)
        self.attach(team)
        self.teams.append(team)
        return team

    def codex(self, data):
        with self.lock:
            team = self.route(data)
            if data.get("action") == "start":
                return team.codex(data)
        return team.codex(data)

    def control(self, data):
        with self.lock:
            team = self.route(data)
            team.control(data)
            return self.snapshot()

    def shutdown(self):
        for t in self.teams:
            with t.changed:
                t.cancel.set()
                t.changed.notify_all()
        for t in self.teams:
            if t.worker:
                t.worker.join(3)
