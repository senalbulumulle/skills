"""Offline cloud orchestration tests. No user accounts or network required."""
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "UI"))
import cloud_agents
from cloud_workspace import review
from cloud_team import Team, Problem
from cloud_plan import AGENTS, STRATEGIES, DEFAULTS, plan


class Providers:
    def __init__(self):
        self.calls = []
        self.offline = set()
        self.wait = threading.Event()
        self.wait.set()
        self.entered = threading.Event()
        self.barrier = None
        self.again = False
        self.checked = True
        self.status_reports = []

    def status(self, agent):
        return dict(models=[DEFAULTS[agent]], error="Login required" if agent in self.offline else "")

    def generate(self, agent, model, prompt, dollars, cancel, deadline, workspace, writable=False):
        context = json.loads(prompt.split("\n", 1)[1])
        self.calls.append((agent, context))
        self.entered.set()
        if self.barrier and (context["assignment"].get("write") or (not workspace and not context["contributions"])):
            self.barrier.wait(2)
        while not self.wait.wait(.01):
            if cancel.is_set():
                raise TimeoutError()
        if agent in self.offline:
            raise cloud_agents.Unavailable("offline")
        if context["assignment"].get("final"):
            reply = (self.status_reports.pop(0) if self.status_reports else
                     json.dumps(dict(status="complete", answer="final answer", checks="checked files")))
            return reply, 20, .01, self.checked
        if workspace and (agent == "claude" or writable):
            return json.dumps(dict(type="completion", text="Finished edits", checks="tests passed")), 10, .01, False
        return json.dumps(dict(type="question" if self.again else "proposal",
                               text=agent+" contribution", again=self.again)), 10, .01, False


class TeamTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.project = Path(root.name)/"project"
        self.project.mkdir()
        self.providers = Providers()
        self.team = Team(Path(root.name)/"state", self.providers)
        self.team.configure(dict(enabled=True))
        self.team.next_call = dict.fromkeys(AGENTS, 0)
        self.addCleanup(self.cleanup)

    def cleanup(self):
        self.team.cancel.set()
        self.providers.wait.set()
        with self.team.changed:
            self.team.changed.notify_all()
        if self.team.worker:
            self.team.worker.join(3)

    def start(self, **opts):
        return self.team.control(dict(action="start", prompt="Implement a parser", **opts))["run"]

    def action(self, action, **opts):
        self.team.control(dict(action=action, id=self.team.run["id"], **opts))

    def finish(self, state="complete"):
        self.team.worker.join(12)
        self.assertEqual(self.team.run["state"], state, self.team.run["warnings"])
        return self.team.run

    def test_claude_permissions_are_scoped_to_team_calls(self):
        project = str(self.project)
        args = cloud_agents.command("claude", "sonnet", 1, project)
        self.assertEqual(args[args.index("--permission-mode")+1], "bypassPermissions")
        self.assertEqual(args[args.index("--tools")+1], "default")
        self.assertNotIn("--restricted", args)
        self.assertIn("--strict-mcp-config", args)
        codex = cloud_agents.command("codex", "default", 1, project)
        self.assertNotIn("bypassPermissions", codex)
        self.assertEqual(codex[codex.index("--sandbox")+1], "read-only")
        self.assertNotIn("shell_tool", codex)
        self.assertIn("shell_tool", cloud_agents.command("codex", "default", 1))
        self.assertNotIn("bypassPermissions", cloud_agents.command("claude", "sonnet", 1))
        self.providers.barrier = threading.Barrier(2)
        with patch.object(self.providers, "generate", wraps=self.providers.generate) as generate:
            result = self.team.codex(dict(action="start", prompt="Implement and verify the fix", workspace=project))
            self.assertEqual(result["state"], "running")
            self.finish()
            self.assertEqual(generate.call_count, 5)
            for call in generate.call_args_list:
                self.assertNotEqual(call.args[-1], str(Path(project).resolve()))
                self.assertNotIn("Never use tools", call.args[2])
            self.assertEqual(self.providers.calls[-1][0], "codex")
            self.assertEqual(len(self.providers.calls[-1][1]["contributions"]), 4)

    def test_project_repairs_after_unsuccessful_verification(self):
        self.providers.status_reports = [json.dumps(dict(status="incomplete", answer="Missing CLI test"))]
        self.start(workspace=str(self.project))
        r = self.finish()
        self.assertEqual((r["round"], r["completed"], r["total"]), (2, 9, 9))
        self.assertIn("checked files", r["answer"])
        second = [c for a, c in self.providers.calls if a == "claude" and c["round"] == 2]
        self.assertEqual(second[0]["contributions"][-1]["text"], "Missing CLI test")

    def test_project_does_not_accept_proposals_or_missing_checks(self):
        self.team.configure(dict(rounds=1))
        self.providers.status_reports = ["Design reviewed. Implementation and verification remain outstanding.",
                                         json.dumps(dict(status="blocked", answer="Missing build tool"))]
        for reason in ("completion report", "Missing build tool", "successful verification"):
            self.providers.checked = False
            self.start(workspace=str(self.project))
            r = self.finish("failed")
            self.assertIn(reason, r["warnings"][-1])
            self.assertLess(r["completed"], r["total"])
            self.assertNotIn("answer", self.team.codex(dict(action="wait", id=r["id"])))

    def test_positive_review_cannot_replace_the_implementation(self):
        original = self.providers.generate
        def proposal(agent, *args, **kwargs):
            if agent == "claude":
                return '{"type":"proposal","text":"No files modified or tests performed."}', 10, .01, False
            return original(agent, *args, **kwargs)
        self.team.configure(dict(rounds=1))
        with patch.object(self.providers, "generate", side_effect=proposal):
            self.start(workspace=str(self.project))
            r = self.finish("failed")
            self.assertIn("Both writers must finish", r["warnings"][-1])

    def test_project_requires_both_agents_even_with_fallback(self):
        self.team.configure(dict(fallback=True))
        self.providers.offline.add("claude")
        self.start(workspace=str(self.project))
        self.finish("failed")
        self.assertEqual(sum(a == "claude" for a, _ in self.providers.calls), 3)

    def test_invalid_workspace(self):
        for path in ("/", str(Path.home()), ".", str(self.team.path), str(self.team.path.parent/"missing")):
            self.assertRaises(Problem, self.start, workspace=path)
        self.assertFalse(self.providers.calls)

    def test_failed_claude_actions_are_not_replayed(self):
        self.providers.offline.add("claude")
        self.start(lead="claude")
        self.finish("failed")
        self.assertEqual(sum(a == "claude" for a, _ in self.providers.calls), 1)
        self.assertIn("partial changes", self.team.run["warnings"][0])

    def test_codex_result_and_dashboard_command(self):
        result = self.team.codex(dict(action="start", prompt="Review this task"))
        final = self.team.codex(dict(action="wait", id=result["id"]))
        self.assertEqual(final["answer"], "final answer")
        self.assertNotIn("messages", final)
        self.finish()
        self.team.configure(dict(approval=True))
        self.team.control(dict(action="start", prompt="$team_work_mode_cloud"))
        self.assertEqual(self.team.run["prompt"], "Review this task")
        self.action("stop")
        self.team.control(dict(action="start", prompt="$team_work_mode_cloud New task"))
        self.assertEqual(self.team.run["prompt"], "New task")

    def test_configuration(self):
        self.team.configure(dict(enabled=False))
        self.assertRaises(Problem, self.start)
        for invalid in (dict(rounds=True), dict(rate=float("nan")), dict(codex="bad"),
                        dict(strategy="bad"), dict(unknown=False), dict(concurrency=3)):
            self.assertRaises(Problem, self.team.configure, invalid)
        self.providers.offline.add("claude")
        self.assertRaises(Problem, self.team.configure, dict(enabled=True, fallback=True))
        self.assertFalse(Team(self.team.path).settings["enabled"])
        self.assertEqual(self.team.path.stat().st_mode & 0o777, 0o600)

    def test_plans(self):
        for strategy in STRATEGIES:
            _, lead, groups = plan("@claude take the lead", dict(DEFAULTS, strategy=strategy))
            self.assertEqual(lead, "claude")
            self.assertEqual({j["agent"] for group in groups for j in group}, set(AGENTS))
        _, _, groups = plan("one; two; one", DEFAULTS)
        self.assertEqual(len(groups[0]), 2)
        self.assertNotIn("two", groups[0][0]["task"])

    def test_review_order_and_restart(self):
        self.start(strategy="review and refine", references="notes.txt\nnotes")
        r = self.finish()
        self.assertEqual(r["answer"], "final answer")
        self.assertEqual(r["completed"], r["total"])
        calls = self.providers.calls
        self.assertEqual([a for a,_ in calls], ["codex","claude","codex","codex"])
        for i, (_, c) in enumerate(calls):
            self.assertEqual(c["objective"], r["prompt"])
            self.assertEqual(c["references"], "notes.txt\nnotes")
            self.assertEqual(len(c["contributions"]), i)
        self.assertEqual(Team(self.team.path).run["answer"], r["answer"])

    def test_parallel_and_round_cap(self):
        self.providers.barrier = threading.Barrier(2)
        self.providers.again = True
        self.team.configure(dict(rounds=2))
        self.start(strategy="debate")
        r = self.finish()
        self.assertEqual(r["round"], 2)
        self.assertEqual(len(r["messages"]), 6)
        self.assertEqual(sum(v["tokens"] for v in r["usage"].values()), 80)

    def test_approval_pause_and_stop(self):
        self.team.configure(dict(approval=True))
        self.providers.wait.clear()
        self.start()
        self.assertFalse(self.providers.calls)
        self.assertRaises(Problem, self.start)
        self.action("approve")
        self.assertTrue(self.providers.entered.wait(1))
        self.action("pause")
        self.action("direct", prompt="@claude take the lead")
        self.providers.wait.set()
        time.sleep(.1)
        self.assertIn(len(self.providers.calls), (1, 2))
        self.action("resume")
        self.assertEqual(self.finish()["lead"], "claude")
        self.assertIn("@claude take the lead", self.providers.calls[-1][1]["instructions"])
        self.start()
        self.action("approve")
        self.action("stop")
        self.finish("cancelled")

    def test_recovery(self):
        self.providers.wait.clear()
        self.start()
        self.assertTrue(self.providers.entered.wait(1))
        recovered = Team(self.team.path, self.providers)
        self.action("stop")
        self.finish("cancelled")
        self.providers.wait.set()
        self.team = recovered
        self.assertEqual(self.team.run["state"], "interrupted")
        self.action("resume")
        self.finish()

    def test_budgets_and_credentials(self):
        self.assertRaises(Problem, self.start, references="password=secret")
        for budget in [dict(tokens=1000), dict(tokens=180000, dollars=.01)]:
            self.team.configure(budget)
            self.start()
            self.finish("failed")
        self.assertFalse(self.providers.calls)

    def test_fallback(self):
        self.team.configure(dict(fallback=True))
        self.providers.offline.add("codex")
        self.start()
        self.assertEqual(self.finish()["lead"], "claude")
        self.assertTrue(self.team.run["warnings"])

    def test_timeout_and_failure(self):
        with patch.object(self.providers, "generate", side_effect=TimeoutError):
            self.start()
            self.finish("failed")
        self.providers.offline.add("codex")
        self.start()
        self.finish("failed")

    def test_proposals_never_execute(self):
        sentinel = self.team.path.parent / "sentinel"
        candidate = review("demo.py\npass", f"open({str(sentinel)!r}, 'w').close()")
        self.assertTrue(candidate["valid"])
        self.assertFalse(sentinel.exists())
        self.assertIn("-pass", candidate["diff"])
        self.assertFalse(review("demo.py\npass", "def f(:")["valid"])
        self.assertFalse(review("data.json\n{}", "{")["valid"])
        self.assertTrue(review("data.json\n{}", "[]")["valid"])
        self.assertIsNone(review("demo.py\npass", "pass"))

    def test_file_check_reaches_peer(self):
        response = json.dumps(dict(type="proposal", text="fix", replacement="x = 2", summary="fixed"))
        final = json.dumps(dict(status="complete", answer="fixed"))
        with patch.object(self.providers, "generate", side_effect=[(response, 40, None, False)]*3 +
                          [(final, 40, None, False)]) as generate:
            self.start(references="demo.py\nx = 1", strategy="review and refine")
            r = self.finish()
            self.assertIn("Syntax check passed", generate.call_args_list[1].args[2])
            self.assertIn("+x = 2", generate.call_args_list[1].args[2])
            self.assertEqual(r["messages"][0]["notes"]["summary"], "fixed")

    def test_late_redirect(self):
        original = self.providers.generate
        redirected = threading.Event()
        def redirect(agent, model, prompt, *args):
            if '"final": true' in prompt and not redirected.is_set():
                redirected.set()
                self.action("direct", prompt="@claude Check the example again")
            return original(agent, model, prompt, *args)
        with patch.object(self.providers, "generate", side_effect=redirect):
            self.start()
            r = self.finish()
            self.assertTrue(redirected.is_set())
            self.assertEqual(r["completed"], r["total"])
            self.assertEqual(self.providers.calls[-2][0], "claude")
            self.assertIn("Check the example", self.providers.calls[-2][1]["assignment"]["task"])

    def test_hidden_activity_and_disable(self):
        self.team.configure(dict(live=False))
        self.providers.wait.clear()
        self.start()
        self.assertTrue(self.providers.entered.wait(2))
        self.assertFalse(self.team.snapshot()["run"]["busy"])
        self.team.configure(dict(enabled=False))
        self.finish("cancelled")
        self.assertIsNone(self.team.snapshot()["run"])

    def test_serial_independence(self):
        self.team.configure(dict(concurrency=1))
        self.start(strategy="parallel")
        self.finish()
        for _, context in self.providers.calls[:2]:
            self.assertFalse(context["contributions"])

    def test_private_events_excluded(self):
        events = [dict(type="item.completed", item=dict(type=k,text=k)) for k in
                  ("agent_message","reasoning","command_execution")]
        events.append(dict(type="turn.completed",usage=dict(input_tokens=6,output_tokens=5)))
        self.assertEqual(cloud_agents.parse("codex", "\n".join(map(json.dumps,events))),
                         ("agent_message",11,None,False))
        events[2]["item"].update(exit_code=0, command="pwd")
        self.assertFalse(cloud_agents.parse("codex", "\n".join(map(json.dumps, events)))[3])
        events[2]["item"]["command"] = "pytest -q"
        self.assertEqual(cloud_agents.parse("codex", "\n".join(map(json.dumps, events))),
                         ("agent_message",11,None,"pytest"))


if __name__ == "__main__":
    unittest.main()
