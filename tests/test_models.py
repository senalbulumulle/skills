"""Offline integration checks. All model data and transfers are synthetic."""
import hashlib
import io
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "UI"))
import downloads
import hardware
import hub
import library

MACHINE = dict(total=16 << 30, available=8 << 30, free=100 << 30)
REV = "a" * 40
REPO = "example/Small-Instruct-GGUF"
FILE = "small-Q4_K_M.gguf"


def row():
    return dict(id=REPO, pipeline_tag="text-generation", tags=["gguf", "license:mit"],
                sha=REV, gguf=dict(total=800_000_000, architecture="llama", context_length=4096),
                siblings=[dict(rfilename=FILE, size=455_000_000, lfs=dict(sha256="b"*64)),
                          dict(rfilename="small-Q8_0.gguf", size=820_000_000)])


class Catalog(unittest.TestCase):
    def setUp(self):
        hub.cache.clear()

    def test_limits_and_format(self):
        for value in [None, -100, True, 0, "3B", 4_000_000_001]:
            item = row()
            item["gguf"]["total"] = value
            self.assertIsNone(hub.parse_model(item))
        for change in [dict(pipeline_tag="image-to-text"), dict(gated=True), dict(tags=["embedding"]),
                       dict(id="example/Large-35B"), dict(id="example/Audio-GGUF"), dict(id="../other")]:
            self.assertIsNone(hub.parse_model(dict(row(), **change)))
        for file in ["../" + FILE, "mmproj-Q4_K_M.gguf", "adapter-Q4_K_M.gguf", "weights.py",
                     "small-Q4_K_M-00001-of-00003.gguf", "/a/weights.gguf"]:
            self.assertIsNone(hub.parse_model(dict(row(), siblings=[dict(rfilename=file,size=500000000)])))
        with self.assertRaises(hub.Problem):
            hub.model("../evil")
        for url in ("http://huggingface.co", "https://evil.invalid", "https://huggingface.co@evil.invalid"):
            with self.assertRaises(hub.Problem):
                hub.check_url(url)

    def test_discovery_and_pinned_install(self):
        link = '<https://huggingface.co/api/models?cursor=two>; rel="next"'
        with patch.object(hub, "metadata", side_effect=[([row()], link), (row(), ""), ([], "")]) as read:
            query = dict(q="Small", category="tiny")
            result = hub.search(query,MACHINE)
            self.assertEqual(result["models"][0]["recommended"], FILE)
            self.assertEqual(result["models"][0]["license"], "mit")
            self.assertEqual(result["models"][0]["variants"][0]["fit"],"Excellent fit")
            artifact = hub.artifact(REPO, FILE, REV)
            self.assertEqual(artifact["url"],f"https://huggingface.co/{REPO}/resolve/{REV}/{FILE}")
            for filename, revision in [("other.gguf",REV), (FILE,"main")]:
                with self.assertRaises(hub.Problem):
                    hub.artifact(REPO,filename,revision)
            self.assertIsNone(hub.search(dict(query,page=result["next"]),MACHINE)["next"])
            self.assertEqual(read.call_count,3)

    def test_capacity(self):
        for free,available,label in [(0,8,"Incompatible"),(10,1,"Limited memory"),(10,3,"Good fit"),(10,8,"Excellent fit")]:
            self.assertEqual(hardware.estimate(1<<30,dict(MACHINE,available=available<<30,free=free<<30))[1],label)


DATA = b"GGUF" + bytes(512 * 1024)


def artifact(file=FILE, data=DATA):
    return dict(repo=REPO, revision=REV, quant="Q4_K_M", params=800000000, file=file, size=len(data),
                sha256=hashlib.sha256(data).hexdigest(), url="https://huggingface.co/example")


class Response(io.BytesIO):
    def __init__(self, data=DATA, offset=0):
        super().__init__(data[offset:])
        self.status = 206 if offset else 200
        self.headers = {"Content-Range":f"bytes {offset}-{len(data)-1}/{len(data)}"}


def wait(manager, index, state):
    for _ in range(400):
        job = manager.snapshot()["jobs"][index]
        if job["state"] == state:
            return job
        time.sleep(.01)
    raise AssertionError(job)


class Transfers(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        env = patch.dict(os.environ,HOME=home.name)
        env.start()
        self.addCleanup(env.stop)
        self.root = Path(home.name).resolve() / "custom"
        self.local = dict(backend="managed",models_dir=str(self.root),models=[dict(name=FILE)],
                          configured_model="(first model found)")

    def test_pause_range_resume_queue_and_delete(self):
        started, release = threading.Event(), threading.Event()
        offsets = []
        class Slow(Response):
            def read(self,n):
                if self.tell():
                    started.set()
                    release.wait(4)
                return super().read(n)
        def open_file(url,offset):
            offsets.append(offset)
            return Response(offset=offset) if offset else Slow()
        manager = downloads.Downloads(open_file)
        first = manager.add(self.root,artifact())
        self.assertTrue(started.wait(3))
        with self.assertRaises(hub.Problem):
            manager.add(self.root,artifact())
        second = manager.add(self.root,artifact("second-Q4_0.gguf",DATA+b"2"))
        self.assertEqual(second["state"],"queued")
        manager.control(second["id"],"cancel")
        manager.control(first["id"],"pause")
        self.assertFalse((self.root/FILE).exists())
        self.assertEqual(wait(manager,0,"paused")["done"],262144)
        release.set()
        manager.control(first["id"],"resume")
        wait(manager,0,"complete")
        self.assertEqual(offsets,[0,262144])
        self.assertEqual((self.root/FILE).read_bytes(), DATA)
        self.assertEqual(library.inventory(self.local)[0]["source"]["repo"], REPO)
        with self.assertRaises(hub.Problem):
            manager.add(self.root,artifact("same-contents-Q4_K_M.gguf"))
        for changes in [dict(engine=dict(busy=True)),dict(selected_model=FILE,configured_model=FILE)]:
            with self.assertRaises(hub.Problem):
                library.manage(dict(self.local,**changes),FILE,"delete")
        self.assertTrue((self.root/FILE).exists())
        library.manage(self.local,FILE,"delete")
        self.assertFalse((self.root/FILE).exists())

    def test_verification_retry_and_foreign_files(self):
        replies = iter([Response(DATA[:-1]+b"x"),Response()])
        manager = downloads.Downloads(lambda *args: next(replies))
        key = manager.add(self.root,artifact())["id"]
        self.assertIn("SHA-256",wait(manager,0,"failed")["error"])
        self.assertFalse((self.root/FILE).exists())
        manager.control(key,"retry")
        wait(manager,0,"complete")
        (self.root/FILE).write_bytes(b"replaced")
        with self.assertRaises(hub.Problem):
            library.manage(self.local,FILE,"delete")
        self.assertEqual((self.root/FILE).read_bytes(),b"replaced")

    def test_space_paths_and_cancel_failure(self):
        manager = downloads.Downloads(lambda *args: Response(DATA[:8]))
        with patch.object(downloads.shutil,"disk_usage") as usage:
            usage.return_value.free = 1
            with self.assertRaises(hub.Problem):
                manager.add(self.root,artifact())
        with self.assertRaises(hub.Problem):
            manager.add(self.root,artifact("../other.gguf"))
        key = manager.add(self.root,artifact())["id"]
        wait(manager,0,"failed")
        manager.control(key,"cancel")
        self.assertFalse(list(self.root.iterdir()))


if __name__ == "__main__":
    unittest.main()
