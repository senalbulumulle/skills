"""Review-only file snapshots. Paths and commands are never taken from agent output."""
import difflib
import subprocess
import sys
import tempfile


def review(reference, source):
    name, _, before = reference.partition("\n")
    if not isinstance(source, str) or not source.strip() or source == before or len(source) > 24000:
        return None
    try:
        source.encode()
    except UnicodeError:
        return None
    check = "Text comparison only"
    valid = True
    if name.endswith((".py", ".json")):
        # Validate in a short-lived isolated interpreter. Never import or run the proposed code.
        script = ("import sys; compile(sys.stdin.read(), 'proposal.py', 'exec')" if name.endswith(".py")
                  else "import sys,json; json.load(sys.stdin)")
        try:
            with tempfile.TemporaryDirectory() as cwd:
                result = subprocess.run([sys.executable, "-I", "-S", "-c", script], cwd=cwd,
                                        input=source.encode(), stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, timeout=3)
                valid = result.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            valid = False
        check = "Syntax check passed" if valid else "Syntax check failed"
    diff = difflib.unified_diff(before.splitlines(True), source.splitlines(True), "original", "proposal")
    return dict(source=source, check=check, valid=valid, diff="".join(diff))
