"""Offline project lifecycle tests using disposable directories and stub providers."""
import json
from pathlib import Path
import tempfile
import unittest

from test_cloud import Providers
from cloud_fleet import Fleet
from cloud_tree import Project
from cloud_team import Problem
from cloud_agents import verification


class Workers(Providers):
    def generate(self, agent, model, prompt, dollars, cancel, deadline, workspace, writable=False):
        job = json.loads(prompt.split("\n", 1)[1])["assignment"]
        if job.get("write"):
            Path(workspace, agent).write_text(job["task"])
        response = super().generate(agent, model, prompt, dollars, cancel, deadline, workspace, writable)
        if job.get("planning"):
            return json.dumps(dict(type="proposal", text="plan", lead="claude",
                                   tasks=["Create parser", "Add tests"])), 10, .01, False
        return response


class Projects(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.source = self.root/"source"
        self.source.mkdir()
        self.state = self.root/"state"
        self.workers = Workers()

    def fleet(self):
        fleet = Fleet(self.state, self.workers)
        self.addCleanup(fleet.shutdown)
        return fleet

    def start(self, fleet, source=None):
        return fleet.codex(dict(action="start", workspace=str(source or self.source), prompt="Build a parser"))

    def test_merge_drift_and_rollback(self):
        (self.source/"a").write_text("user")
        project = Project(dict(workspace=str(self.source), id="test"), self.state)
        a, b = project.checkout(), project.checkout()
        (a/"a").write_text("agent a")
        (b/"b").write_text("agent b")
        self.assertFalse(project.merge(a, project.base))
        self.assertFalse(project.merge(b, project.base))
        self.assertEqual(project.run["files"], ["a", "b"])
        def abort():
            if (self.source/"a").read_text() != "user":
                raise TimeoutError()
        self.assertRaises(TimeoutError, project.publish, abort)
        self.assertEqual((self.source/"a").read_text(), "user")
        (self.source/"a").write_text("new edit")
        self.assertRaises(Problem, project.publish, lambda: None)
        self.assertEqual((self.source/"a").read_text(), "new edit")
        self.assertFalse((self.source/"b").exists())

    def test_overlapping_edits(self):
        (self.source/"a").write_text("original\n")
        project = Project(dict(workspace=str(self.source), id="test"), self.state)
        a, b = project.checkout(), project.checkout()
        (a/"a").write_text("first\n")
        (b/"a").write_text("second\n")
        project.merge(a, project.base)
        self.assertIn("second", project.merge(b, project.base))
        self.assertEqual(project.run["conflicts"], ["a"])
        self.assertEqual((self.source/"a").read_text(), "original\n")

    def test_concurrent_projects(self):
        fleet = self.fleet()
        fleet.configure(dict(enabled=True))
        other = self.root/"other"
        other.mkdir()
        self.workers.wait.clear()
        one = self.start(fleet)
        two = self.start(fleet, other)
        self.assertRaises(Problem, self.start, fleet)
        self.assertEqual(len(fleet.snapshot()["runs"]), 2)
        fleet.codex(dict(action="cancel", id=two["id"]))
        self.workers.wait.set()
        self.assertEqual(fleet.codex(dict(action="wait", id=one["id"]))["state"], "complete")
        self.assertEqual((self.source/"claude").read_text(), "Create parser")
        self.assertEqual((self.source/"codex").read_text(), "Add tests")
        self.assertFalse(list(other.iterdir()))

    def test_restart_from_checkpoint(self):
        fleet = self.fleet()
        fleet.configure(dict(enabled=True))
        run = self.start(fleet)
        with fleet.main.changed:
            self.assertTrue(fleet.main.changed.wait_for(lambda: fleet.main.run["completed"] >= 3, 6))
        fleet.shutdown()
        resumed = self.fleet()
        self.assertEqual(resumed.codex(dict(action="wait", id=run["id"]))["state"], "complete")
        self.assertEqual(sum(bool(c["assignment"].get("write")) for _,c in self.workers.calls), 2)
        self.assertEqual((self.source/"claude").read_text(), "Create parser")

    def test_review_before_publication(self):
        fleet = self.fleet()
        fleet.configure(dict(enabled=True, autonomy="semi-autonomous"))
        run = self.start(fleet)
        result = fleet.codex(dict(action="wait", id=run["id"]))
        self.assertEqual(result["state"], "paused")
        self.assertFalse(list(self.source.iterdir()))
        fleet.control(dict(action="resume", id=run["id"]))
        self.assertEqual(fleet.codex(dict(action="wait", id=run["id"]))["state"], "complete")
        self.assertTrue((self.source/"codex").exists())

    def test_tamper_and_link_protection(self):
        project = Project(dict(workspace=str(self.source), id="test"), self.state)
        work = project.checkout()
        (work/"a").write_text("reviewed")
        project.merge(work, project.base)
        (project.tree/"a").write_text("changed after review")
        self.assertRaises(Problem, project.publish, lambda: None)
        self.assertFalse(list(self.source.iterdir()))
        (work/"link").symlink_to(self.state)
        self.assertRaises(Problem, project.merge, work, project.base)

    def test_command_evidence(self):
        for cmd in ("pwd", "echo pytest", "cat pytest", "pytest || true", "npm test --help", "ls"):
            self.assertFalse(verification(cmd))
        self.assertEqual(verification("/bin/zsh -lc 'python3 -m unittest discover'"), "unittest")


if __name__ == "__main__":
    unittest.main()
