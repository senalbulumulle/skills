"""Opt in with python3 tests/live_cloud.py. Uses both CLI accounts and incurs usage."""
import sys
from pathlib import Path
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "UI"))
import cloud_agents

for agent, model in (("codex", "default"), ("claude", "sonnet")):
    assert not cloud_agents.status(agent)["error"]
    reply, tokens, cost, _ = cloud_agents.generate(
        agent, model, "Return only the number of letters in cat. Do not use tools.",
        .5, threading.Event(), time.monotonic() + 60)
    assert "3" in reply and tokens > 0
    print(agent, tokens, cost)
