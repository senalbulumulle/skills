"""Disposable project snapshots and guarded publication of reviewed files."""
import difflib
import hashlib
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile

from hub import Problem

SKIP = {".git", ".hg", ".svn", "node_modules", ".venv", "__pycache__", ".pytest_cache", ".DS_Store"}


def files(root, strict=False):
    result = {}
    for parent, dirs, names in os.walk(root, onerror=raise_error):
        if strict and any(Path(parent, n).is_symlink() for n in dirs + names if n not in SKIP):
            raise Problem(409, "A task introduced a symbolic link. Inspect the change before retrying.")
        dirs[:] = [d for d in dirs if d not in SKIP and not Path(parent, d).is_symlink()]
        for name in names:
            path = Path(parent, name)
            if name in SKIP or name == ".env" or name.startswith(".env.") or path.is_symlink():
                continue
            mode = path.stat().st_mode
            if strict and not stat.S_ISREG(mode):
                raise Problem(409, "Only regular project files can be published.")
            if stat.S_ISREG(mode):
                digest = hashlib.sha256()
                with path.open("rb") as stream:
                    for block in iter(lambda: stream.read(65536), b""):
                        digest.update(block)
                result[str(path.relative_to(root))] = (digest.hexdigest(), mode & 0o777)
    return result


def raise_error(error):
    raise error


def copy_tree(source, dest):
    dest.mkdir(mode=0o700)
    for name in files(source):
        target = dest/name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source/name, target)
        target.chmod((source/name).stat().st_mode & 0o777)


def fingerprint(snapshot):
    return hashlib.sha256(repr(sorted(snapshot.items())).encode()).hexdigest()


def delta(a, b):
    return sorted(k for k in a.keys() | b.keys() if a.get(k) != b.get(k))


def replace(source, target):
    if not source.exists():
        target.unlink()
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as f:
        tmp = Path(f.name)
    try:
        shutil.copyfile(source, tmp)
        tmp.chmod(source.stat().st_mode & 0o777)
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def preview(base, tree, names):
    def lines(path):
        if not path.exists():
            return []
        with path.open("rb") as f:
            return f.read(16000).decode(errors="replace").splitlines(True)
    diff = ""
    for name in names:
        diff += "".join(difflib.unified_diff(lines(base/name), lines(tree/name), "a/"+name, "b/"+name))
        if len(diff) >= 32000:
            return diff[:32000] + "\n…"
    return diff


class Project:
    def __init__(self, run, state):
        self.run = run
        self.source = Path(run["workspace"])
        self.root = state.parent/(state.name+".work")/run["id"]
        if self.root.is_relative_to(self.source):
            raise Problem(409, "Choose a project outside dashboard storage.")
        if not self.source.is_dir() or self.source.resolve() != self.source:
            raise Problem(409, "The project directory moved or became a symbolic link.")
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.base = self.root/"original"
        if run.get("checkpoint") and not (self.root/run["checkpoint"]).is_dir():
            raise Problem(409, "The saved project checkpoint is missing.")
        if not self.base.exists():
            if run.get("checkpoint"):
                raise Problem(409, "The original project snapshot is missing.")
            temp = Path(tempfile.mkdtemp(dir=self.root))
            copy_tree(self.source, temp/"snapshot")
            (temp/"snapshot").rename(self.base)
        self.tree = self.root/run.get("checkpoint", "original")

    def checkout(self, origin=None):
        dest = Path(tempfile.mkdtemp(dir=self.root))/"project"
        copy_tree(origin or self.tree, dest)
        return dest

    def merge(self, work, origin):
        # Keep every checkpoint immutable. Completed siblings share a common ancestor.
        base, ours, theirs = files(origin), files(self.tree), files(work, strict=True)
        merged = self.checkout()
        conflicts = []
        for name in delta(base, theirs):
            if ours.get(name) == theirs.get(name):
                continue
            if ours.get(name) == base.get(name):
                replace(work/name, merged/name)
                continue
            if name in base and name in ours and name in theirs and base[name][1] == ours[name][1] == theirs[name][1]:
                result = subprocess.run(["git", "merge-file", "-p", str(merged/name), str(origin/name), str(work/name)],
                                        capture_output=True, timeout=10)
                if result.returncode == 0:
                    (merged/name).write_bytes(result.stdout)
                    continue
            conflicts.append(name)
        self.tree = merged
        self.run["checkpoint"] = str(merged.relative_to(self.root))
        snapshot = files(merged)
        self.run["fingerprint"] = fingerprint(snapshot)
        names = delta(files(self.base), snapshot)
        self.run.update(files=names, diff=preview(self.base, merged, names))
        if conflicts:
            self.run["conflicts"] = conflicts
            return "Reconcile competing edits to " + ", ".join(conflicts) + "\n" + preview(origin, work, conflicts)
        return ""

    def publish(self, gate):
        original, final = files(self.base), files(self.tree, strict=True)
        if fingerprint(final) != self.run.get("fingerprint"):
            raise Problem(409, "Staged files changed after review. No files published.")
        if files(self.source) != original:
            raise Problem(409, "Project changed during review. No files published.")
        written = []
        gate()
        try:
            for name in delta(original, final):
                gate()
                target = self.source/name
                if target.resolve() != target or target.is_symlink():
                    raise Problem(409, "Unsafe publication path.")
                if name not in original and os.path.lexists(target):
                    raise Problem(409, "A new file already exists.")
                if name in original and (not target.is_file() or
                        target.stat().st_mode & 0o777 != original[name][1] or
                        hashlib.sha256(target.read_bytes()).hexdigest() != original[name][0]):
                    raise Problem(409, "A project file changed during publication.")
                replace(self.tree/name, target)
                written.append(name)
        except Exception:
            for name in reversed(written):
                replace(self.base/name, self.source/name)
            raise
