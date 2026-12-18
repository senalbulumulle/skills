"""File operations are confined to the CLI's managed directory and inventory."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

from hub import Problem


def directory(local):
    if local["backend"] != "managed":
        raise Problem(409, "Select the managed backend in Hybrid-LLM to install GGUF files.")
    return Path(local["models_dir"]).expanduser().resolve()


def database():
    base = Path.home() / ".local/share/hybrid-llms"
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    db = sqlite3.connect(base / "library.sqlite")
    db.execute("CREATE TABLE IF NOT EXISTS installs (path TEXT PRIMARY KEY, identity TEXT, info TEXT)")
    return db


def identity(path):
    stat = path.lstat()
    return f"{stat.st_dev}:{stat.st_ino}:{stat.st_size}:{stat.st_mtime_ns}"


def duplicate(root, digest):
    if digest:
        with database() as db:
            for name, key, info in db.execute("SELECT * FROM installs"):
                path = Path(name)
                if (path.parent == root and json.loads(info)["sha256"] == digest and
                        path.is_file() and identity(path) == key):
                    return True
    return False


def publish(temp, target, artifact):
    # Hard-link atomically without overwriting an existing file, even during a race.
    info = {k: artifact[k] for k in ("repo", "revision", "quant", "params", "sha256")}
    with database() as db:
        db.execute("INSERT OR REPLACE INTO installs VALUES (?, ?, ?)",
                   (str(target), identity(temp), json.dumps(info)))
        os.link(temp, target)


def file_path(root, name):
    path = root / name
    if path.is_absolute() and path.resolve() == path and root in path.parents and path.exists():
        return path
    raise Problem(409, "The local file moved or is outside the managed directory.")


def inventory(local):
    models = [dict(m) for m in local.get("models", [])]
    if local["backend"] != "managed":
        return models
    root = directory(local)
    engine = local.get("engine", {})
    receipts = {}
    if models:
        with database() as db:
            receipts = {path: (key, info) for path, key, info in db.execute("SELECT * FROM installs")}
    for row in models:
        name = row["name"]
        try:
            path = file_path(root, name)
            row["reveal"] = sys.platform == "darwin"
            row["running"] = engine.get("model_path") == str(path)
            receipt = receipts.get(str(path))
            if receipt and identity(path) == receipt[0]:
                row["source"] = json.loads(receipt[1])
                row["removable"] = not (row["running"] or engine.get("busy") or
                    (name == local.get("selected_model") and local["configured_model"] != "(first model found)"))
        except (OSError, Problem):
            continue
    return models


def manage(local, name, action):
    item = next((m for m in inventory(local) if m["name"] == name), None)
    if not item:
        raise Problem(404, "Model no longer in the inventory.")
    path = file_path(directory(local), name)
    if action == "reveal" and item.get("reveal"):
        subprocess.run(["/usr/bin/open", "-R", path], check=True)
    elif action == "delete" and item.get("removable"):
        with database() as db:
            result = db.execute("DELETE FROM installs WHERE path=? AND identity=?", (str(path), identity(path)))
            if result.rowcount != 1:
                raise Problem(409, "File changed. Refresh your inventory.")
            path.unlink()
    else:
        raise Problem(409, "Only inactive, unchanged dashboard downloads can be deleted.")
