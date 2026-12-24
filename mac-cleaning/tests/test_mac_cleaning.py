"""Exercise the public CLI in an isolated home with real Git worktrees."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/mac_cleaning.py"


class CleanupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.codex = self.home / "custom codex"
        self.cache = self.codex / "cache"
        self.cache.mkdir(parents=True)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(HOME=str(self.home), CODEX_HOME=str(self.codex),
                        GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        self.repo = self.home / "main"
        self.tree = self.codex / "worktrees/abc/old checkout"

    def cli(self, *args, ok=True):
        result = subprocess.run([sys.executable, "-B", SCRIPT, *args], cwd=self.home,
                                env=self.env, text=True, capture_output=True)
        self.assertEqual(result.returncode == 0, ok, result.stderr + result.stdout)
        return result.stdout if ok else result.stderr

    def git(self, *args, cwd=None):
        return subprocess.check_output(
            ["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", *args],
            cwd=cwd or self.repo, env=self.env, text=True, stderr=subprocess.PIPE)

    def checkout(self):
        self.repo.mkdir()
        self.git("init", "-q")
        (self.repo / ".gitignore").write_text("ignored\n")
        self.git("add", ".gitignore")
        self.git("commit", "-qm", "init")
        self.git("worktree", "add", "-q", "--detach", self.tree)

    def test_app_and_extended_storage(self):
        support = self.home / "Library/Application Support"
        app = support / "Editor/Code Cache"
        browser = support / "Google/Chrome/Profile 2/Service Worker/CacheStorage"
        backup = support / "MobileSync/Backup"
        sandbox = self.home / "Library/Containers/example/Data/Library/Caches"
        for path in (app, browser, backup, sandbox):
            path.mkdir(parents=True)
        (support / "Alias").symlink_to(app.parent)
        normal = self.cli("scan", "--no-projects", "--limit", "0")
        self.assertIn(str(app), normal)
        self.assertIn(str(browser), normal)
        self.assertNotIn("Alias", normal)
        self.assertNotIn(str(backup), normal)
        self.assertNotIn(str(sandbox), normal)
        self.assertNotIn(str(app), self.cli("scan", "--codex-only"))
        self.cli("scan", "--macos", "--codex-only", ok=False)
        # Stub du so tests never measure the host's shared directories.
        du = self.home / "du"
        du.write_text("#!/bin/sh\necho 42\n")
        du.chmod(0o755)
        self.env["PATH"] = str(self.home) + os.pathsep + self.env["PATH"]
        extended = self.cli("scan", "--macos", "--no-projects", "--limit", "0")
        for path in (app, browser, backup, sandbox):
            self.assertIn("review only", next(line for line in extended.splitlines() if str(path) in line))
            self.cli("clean", path, "--apply", ok=False)
            self.assertTrue(path.exists())

    def test_scan_preview_apply(self):
        payload = self.cache / "data"
        payload.write_bytes(os.urandom(100000))
        history = self.codex / "sessions"
        history.mkdir()
        (history / "keep").write_text("keep")
        self.assertIn(str(self.cache), self.cli("scan", "--codex-only", "--limit", "1"))
        self.assertIn("review only", self.cli("inspect", self.codex))
        self.cli("preview", self.cache)
        self.cli("clean", self.cache, ok=False)
        self.cli("clean", history, "--apply", ok=False)
        self.assertTrue(payload.exists())
        self.cli("clean", self.cache, "--apply")
        self.assertFalse(self.cache.exists())
        self.assertEqual((history / "keep").read_text(), "keep")

    def test_custom_codex_home_inside_cache(self):
        parent = self.home / "Library/Caches/com.openai.codex"
        custom = parent / "custom-codex"
        sessions = custom / "sessions"
        sessions.mkdir(parents=True)
        self.env["CODEX_HOME"] = str(custom)
        for args in (("preview", parent), ("clean", parent, "--apply")):
            self.assertIn("protected", self.cli(*args, ok=False))
            self.assertTrue(sessions.exists())

    def test_full_scan_and_unsupported_cache(self):
        cache = self.home / "Library/Caches/other"
        cache.mkdir(parents=True)
        self.assertIn(str(cache), self.cli("scan"))
        self.assertNotIn(str(cache), self.cli("scan", "--codex-only"))
        self.cli("clean", cache, "--apply", ok=False)
        self.assertTrue(cache.exists())

    def test_nested_rust_build_ranks_first_and_stays_read_only(self):
        project = self.home / "Local-Project/editor/fork"
        target = project / "target"
        data = target / "debug/incremental/objects"
        data.parent.mkdir(parents=True)
        data.write_bytes(os.urandom(200000))
        (project / "Cargo.toml").touch()
        (self.cache / "small").write_bytes(os.urandom(4096))
        first = self.cli("scan", "--limit", "1")
        self.assertIn(str(target), first)
        self.assertIn("Rust build", first)
        self.assertIn("review only", first)
        self.assertNotIn(str(target), self.cli("scan", "--codex-only"))
        self.assertNotIn(str(target), self.cli("scan", "--no-projects"))
        self.cli("preview", target, ok=False)
        self.cli("clean", target, "--apply", ok=False)
        self.assertEqual(data.stat().st_size, 200000)

    def test_project_markers_and_pruning(self):
        root = self.home / "Projects"
        for manifest, output in (("CMakeLists.txt", "build"), ("pom.xml", "target"),
                                 ("Package.swift", ".build"), ("build.gradle.kts", "build"),
                                 ("package.json", "dist")):
            project = root / manifest
            (project / output).mkdir(parents=True)
            (project / manifest).touch()
        for path in ("web/node_modules/pkg/node_modules", "web/.next", "api/.venv",
                     "misc/target", "misc/build", "misc/dist", ".git/node_modules",
                     "a/b/c/d/e/f/g/node_modules"):
            (root / path).mkdir(parents=True)
        output = self.cli("scan", "--limit", "0")
        for name in ("CMake build", "Maven build", "Swift build", "Gradle build",
                     "JavaScript build", "web/.next", "api/.venv", "web/node_modules"):
            self.assertIn(name, output)
        for name in ("misc/", ".git/", "pkg/node_modules", "g/node_modules"):
            self.assertNotIn(name, output)

    def test_custom_roots_and_symlinks(self):
        one, two = self.home / "extra projects", self.home / "other"
        for root in (one, two, self.home / "Projects"):
            (root / "node_modules").mkdir(parents=True)
        (one / "link").symlink_to(two)
        (one / ".next").symlink_to(two)
        output = self.cli("scan", "--project-root", one, "--project-root", two)
        self.assertIn(str(one / "node_modules"), output)
        self.assertIn(str(two / "node_modules"), output)
        self.assertNotIn(str(self.home / "Projects"), output)
        self.assertNotIn(str(one / "link"), output)
        self.assertNotIn(str(one / ".next"), output)
        for invalid in ("other", one / "link", self.home / "absent"):
            self.cli("scan", "--project-root", invalid, ok=False)
        self.cli("scan", "--codex-only", "--project-root", one, ok=False)

    def test_shared_caches_are_inventory_only(self):
        paths = [self.home / name for name in (".cache/custom", ".gradle/wrapper/dists",
                                              ".cargo/git", "Library/pnpm/store")]
        for path in paths:
            path.mkdir(parents=True)
        scan = self.cli("scan", "--no-projects")
        limited = self.cli("scan", "--codex-only")
        for path in paths:
            self.assertIn(str(path), scan)
            self.assertNotIn(str(path), limited)
            self.cli("clean", path, "--apply", ok=False)
            self.assertTrue(path.exists())

    def test_open_cache(self):
        with (self.cache / "busy").open("w") as stream:
            stream.write("still running")
            self.assertIn("open files", self.cli("clean", self.cache, "--apply", ok=False))
        self.assertTrue((self.cache / "busy").exists())

    def test_symlinks_and_nested_repo(self):
        outside = self.home / "private"
        outside.mkdir()
        (outside / "keep").touch()
        self.cache.rmdir()
        self.cache.symlink_to(outside)
        self.cli("clean", self.cache, "--apply", ok=False)
        self.cache.unlink()
        self.cache.mkdir()
        (self.cache / "link").symlink_to(outside)
        (self.cache / ".git").mkdir()
        self.cli("clean", self.cache, "--apply", ok=False)
        (self.cache / ".git").rmdir()
        self.cli("clean", self.cache, "--apply")
        self.assertTrue((outside / "keep").exists())

    def test_worktree_removal(self):
        self.checkout()
        self.assertIn(str(self.tree), self.cli("scan", "--codex-only"))
        self.cli("preview", self.tree)
        self.assertTrue(self.tree.exists())
        self.cli("clean", self.tree, "--apply")
        self.assertNotIn(str(self.tree), self.git("worktree", "list", "--porcelain"))
        self.assertTrue(self.repo.exists())
        self.assertFalse(self.tree.exists())

    def test_checkout_changes_after_preview(self):
        self.checkout()
        self.cli("preview", self.tree)
        for file in ("ignored", "untracked", ".gitignore"):
            path = self.tree / file
            path.write_text("keep")
            self.assertIn("modified", self.cli("clean", self.tree, "--apply", ok=False))
            self.assertEqual(path.read_text(), "keep")
            path.unlink()

    def test_locked_then_unique_commit(self):
        self.checkout()
        self.git("worktree", "lock", self.tree)
        self.assertIn("locked", self.cli("clean", self.tree, "--apply", ok=False))
        self.git("worktree", "unlock", self.tree)
        self.git("commit", "--allow-empty", "-qm", "keep", cwd=self.tree)
        self.assertIn("retained", self.cli("clean", self.tree, "--apply", ok=False))
        self.assertTrue(self.tree.exists())


if __name__ == "__main__":
    unittest.main()
