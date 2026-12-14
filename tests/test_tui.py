"""Exercise the real renderer, mouse input, live updates and screen restoration."""
import fcntl
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
import unittest


class TerminalScreen(unittest.TestCase):
    @unittest.skipUnless(shutil.which("fish") and shutil.which("tmux"), "requires Fish and tmux")
    def test_installer_routes_fish_through_launcher(self):
        root = pathlib.Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as scratch:
            home = pathlib.Path(scratch)
            prefix = home / "Hybrid's tools"
            env = dict(os.environ, HOME=scratch, CODEX_HOME=str(home / "codex"),
                       XDG_CONFIG_HOME=str(home / "config"), ZDOTDIR=scratch)
            bin_dir = prefix / "bin"
            bin_dir.mkdir(parents=True)
            for name in ["hybrid-llms", "hybrid-tui", "hybrid-codex"]:
                binary = bin_dir / name
                binary.write_text("#!/bin/sh\nprintf '<%s>\\n' \"$@\"\n")
                binary.chmod(0o755)
            install = [root / "scripts/install.sh", "--prefix", prefix, "--no-build", "--codex-shell", "fish"]
            for _ in range(2):
                subprocess.run(install, env=env, check=True, stdout=subprocess.DEVNULL)
            result = subprocess.check_output(["fish", "-ic", "codex 'one argument' ''"], env=env, text=True)
            self.assertEqual(result, "<one argument>\n<>\n")
            function = home / "config/fish/functions/codex.fish"
            self.assertEqual(function.read_text().count("function codex"), 1)
            subprocess.run([root / "scripts/uninstall.sh", "--prefix", prefix], env=env,
                           check=True, stdout=subprocess.DEVNULL)
            self.assertFalse(function.exists())

    @unittest.skipUnless(shutil.which("tmux"), "requires tmux to drive a terminal")
    def test_app_server_start_failure_reaches_calling_terminal(self):
        root = pathlib.Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory(dir="/tmp") as scratch:
            directory = pathlib.Path(scratch)
            (directory / "hybrid-tui").symlink_to(pathlib.Path(BINARY).resolve())
            launcher = directory / "hybrid-codex"
            shutil.copy2(root / "scripts/hybrid-codex", launcher)
            cli = directory / "codex"
            cli.write_text("#!/bin/sh\necho 'test app-server failed to start' >&2\nexit 37\n")
            cli.chmod(0o755)
            mux = ["tmux", "-f", "/dev/null", "-S", str(directory / "outer")]
            # Keep the caller's diagnostics after the nested terminal closes.
            report = directory / "report"
            status = directory / "status"
            subprocess.run([*mux, "new-session", "-d", "--", "sh", "-c",
                            'unset HYBRID_CODEX_HOSTED; PATH="$1:$PATH"; export PATH; '
                            '"$1/hybrid-codex" 2>"$1/report"; echo $? >"$1/status"; exec sleep 30',
                            "test", scratch], check=True)
            try:
                for _ in range(100):
                    if status.exists() and status.read_text().strip():
                        break
                    time.sleep(0.05)
                self.assertTrue(status.exists(), "launcher failed to return")
                self.assertNotEqual(status.read_text().strip(), "0")
                self.assertIn("test app-server failed to start", report.read_text())
            finally:
                subprocess.run([*mux, "kill-server"], check=True)

    @unittest.skipUnless(shutil.which("tmux"), "requires tmux to drive a terminal")
    def test_task_details_and_return(self):
        binary = pathlib.Path(BINARY).resolve()
        with tempfile.TemporaryDirectory(dir="/tmp") as scratch:
            mux = ["tmux", "-f", "/dev/null", "-S", scratch + "/mux"]
            log = pathlib.Path(scratch, "events")
            log.write_text("12:00:01  Received $hybrid request\n")
            def tmux(*args):
                return subprocess.check_output([*mux, *args], text=True)

            def wait_for(needle):
                for _ in range(120):
                    text = tmux("capture-pane", "-p")
                    if needle in text:
                        return text
                    time.sleep(0.04)
                self.fail(f"missing {needle!r} on screen")

            tmux("new-session", "-d", "-x", "100", "-y", "40", "-s", "test",
                 "--", "sh", "-c", "echo 'original conversation'; exec sleep 60")
            try:
                tmux("set-option", "-g", "status", "off")
                tmux("new-window", "--", str(binary), "view", str(log))
                wait_for("More Details")
                # Xterm SGR mouse press at the center of the focused button.
                tmux("send-keys", "-l", "\x1b[<0;50;29M\x1b[<0;50;29m")
                wait_for("Live logs")
                with log.open("a") as f:
                    f.write("12:00:02  Started local step")
                    f.flush()
                    time.sleep(0.12)
                    f.write(" answer\n")
                wait_for("Started local step answer")
                tmux("send-keys", "Escape")
                wait_for("More Details")
                tmux("resize-window", "-x", "42", "-y", "16")
                tmux("send-keys", "Enter")
                wait_for("Live logs")
                log.unlink()
                wait_for("original conversation")

                # An abruptly terminated host leaves its file, but the kernel
                # releases its lock. The managed spinner must still return.
                with log.open("w") as owner:
                    fcntl.flock(owner, fcntl.LOCK_EX)
                    tmux("new-window", "--", str(binary), "view", str(log), "--watch-owner")
                    wait_for("Esc  return to Codex")
                wait_for("original conversation")
                self.assertTrue(log.exists())
            finally:
                tmux("kill-server")


if __name__ == "__main__":
    BINARY = sys.argv.pop(1)
    unittest.main()
