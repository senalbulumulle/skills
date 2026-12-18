"""A serial, process-owned transfer queue. Only verified files enter the inventory."""
import hashlib
from pathlib import Path
import shutil
import tempfile
import threading
import time
import uuid

import hub
import library


class Downloads:
    def __init__(self, opener=hub.fetch):
        self.open = opener
        self.jobs = {}
        self.changed = threading.Condition()
        self.version = 0
        self.stopped = False
        threading.Thread(target=self._worker, daemon=True).start()

    def _notify(self):
        self.version += 1
        self.changed.notify_all()

    def snapshot(self, since=None):
        with self.changed:
            if since == self.version:
                self.changed.wait_for(lambda: self.version != since, timeout=10)
            return dict(version=self.version, jobs=[dict(job["public"]) for job in self.jobs.values()])

    def add(self, root, artifact):
        file = artifact["file"]
        if not hub.FILE.fullmatch(file) or ".." in file:
            raise hub.Problem(400, "Invalid filename.")
        root.mkdir(parents=True, exist_ok=True)
        target = root / file
        with self.changed:
            if self.stopped:
                raise hub.Problem(503, "Dashboard shutting down.")
            if library.duplicate(root, artifact["sha256"]):
                raise hub.Problem(409, "This file is already installed under another name.")
            if target.exists() or target.is_symlink():
                raise hub.Problem(409, "A file with this name already exists.")
            reserved = 0
            for job in self.jobs.values():
                public = job["public"]
                if public["state"] in ("complete", "cancelled"):
                    continue
                if target == job["target"] or (artifact["sha256"] and artifact["sha256"] == job["artifact"]["sha256"]):
                    raise hub.Problem(409, "Already in Downloads. Resume or retry there.")
                reserved += public["size"] - public["done"]
            if shutil.disk_usage(root).free < reserved + artifact["size"]:
                raise hub.Problem(409, "Not enough free disk space for this queue.")
            key = uuid.uuid4().hex
            public = dict(id=key, file=file, repo=artifact["repo"], size=artifact["size"],
                          done=0, speed=0, state="queued", error="")
            self.jobs[key] = dict(public=public, artifact=artifact, target=target, temp=None, active=False)
            self._notify()
            return dict(public)

    def control(self, key, action):
        with self.changed:
            job = self.jobs.get(key)
            if not job:
                raise hub.Problem(404, "Unknown download.")
            public = job["public"]
            state = public["state"]
            if action == "pause" and state in ("queued", "downloading"):
                state = "paused"
            elif (action, state) in (("resume", "paused"), ("retry", "failed")):
                state = "queued"
            elif action == "cancel" and state not in ("cancelled", "complete"):
                state = "cancelled"
                if not job["active"] and job["temp"]:
                    job["temp"].unlink(missing_ok=True)
            else:
                raise hub.Problem(409, "Download state changed. Try again.")
            public.update(state=state, speed=0, error="")
            self._notify()
            return dict(public)

    def shutdown(self):
        with self.changed:
            self.stopped = True
            for job in self.jobs.values():
                if job["public"]["state"] != "complete":
                    job["public"]["state"] = "cancelled"
                if job["temp"]:
                    job["temp"].unlink(missing_ok=True)
            self._notify()

    def _worker(self):
        while True:
            with self.changed:
                job = self.changed.wait_for(lambda: self.stopped or next(
                    (j for j in self.jobs.values() if j["public"]["state"] == "queued"), None))
                if self.stopped:
                    return
                public = job["public"]
                job["active"] = True
                public.update(state="downloading", speed=0)
                self._notify()
            try:
                self._transfer(job)
            except Exception as error:
                with self.changed:
                    if public["state"] in ("downloading", "verifying"):
                        message = str(error) if isinstance(error, hub.Problem) else "Transfer interrupted. Check disk space and network, then retry."
                        public.update(state="failed", error=message, speed=0)
            finally:
                with self.changed:
                    job["active"] = False
                    if public["state"] in ("complete", "cancelled") and job["temp"]:
                        try:
                            job["temp"].unlink(missing_ok=True)
                        except OSError:
                            pass
                    self._notify()

    def _transfer(self, job):
        artifact, target, public = job["artifact"], job["target"], job["public"]
        size = artifact["size"]
        if target.parent.resolve() != target.parent or target.exists():
            raise hub.Problem(409, "Destination changed or already exists.")
        with self.changed:
            if public["state"] != "downloading":
                return
            if not job["temp"]:
                with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".hybrid-", suffix=".part", delete=False) as tmp:
                    job["temp"] = Path(tmp.name)
        temp = job["temp"]
        if temp.is_symlink() or not temp.is_file():
            raise hub.Problem(409, "Temporary file changed.")
        offset = temp.stat().st_size
        if shutil.disk_usage(target.parent).free < size - offset:
            raise hub.Problem(409, "Not enough disk space. Free space before retrying.")
        if offset < size:
            with self.open(artifact["url"], offset) as response:
                if response.status == 200:
                    offset = 0
                elif response.status != 206 or response.headers.get("Content-Range") != f"bytes {offset}-{size-1}/{size}":
                    raise hub.Problem(502, "Unexpected byte range. Cancel and restart this download.")
                if int(response.headers.get("Content-Length", size-offset)) != size-offset:
                    raise hub.Problem(502, "File size does not match repository metadata.")
                last, previous = time.monotonic(), offset
                # Open only the existing staging file, never recreate it after cancellation.
                with temp.open("r+b") as stream:
                    stream.seek(offset)
                    stream.truncate()
                    while offset < size:
                        chunk = response.read(min(262144, size-offset))
                        if not chunk:
                            raise hub.Problem(502, "Incomplete transfer. Retry to continue.")
                        with self.changed:
                            if public["state"] != "downloading":
                                return
                            stream.write(chunk)
                            offset += len(chunk)
                            public.update(done=offset)
                            now = time.monotonic()
                            if now - last >= .35:
                                public.update(speed=(offset-previous)/(now-last))
                                previous, last = offset, now
                                self._notify()
        with self.changed:
            if public["state"] != "downloading":
                return
            public.update(state="verifying", speed=0)
            self._notify()
        digest = hashlib.sha256()
        with temp.open("rb") as stream:
            valid = stream.read(4) == b"GGUF" and temp.stat().st_size == size
            stream.seek(0)
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                if public["state"] != "verifying":
                    return
                digest.update(block)
        with self.changed:
            if public["state"] != "verifying":
                return
            if not valid or (artifact["sha256"] and digest.hexdigest() != artifact["sha256"]):
                temp.unlink()
                job["temp"] = None
                public.update(done=0)
                raise hub.Problem(502, "GGUF or SHA-256 verification failed. Retry for a fresh copy.")
            library.publish(temp, target, artifact)
            public.update(state="complete")
