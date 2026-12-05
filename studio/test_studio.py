"""Regression checks for discovery and interrupted jobs, with no inference or rendering."""

import fcntl
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from .catalog import Catalog
from .worker import main as worker


def triangle():
    doc = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
        "buffers": [{"byteLength": 36}],
        "bufferViews": [{"buffer": 0, "byteLength": 36}],
        "accessors": [
            {
                "bufferView": 0,
                "componentType": 5126,
                "type": "VEC3",
                "count": 3,
                "min": [0, 0, 0],
                "max": [1, 1, 0],
            }
        ],
    }
    header = json.dumps(doc).encode()
    header += b" " * (-len(header) % 4)
    return (
        struct.pack("<4sIII4s", b"glTF", 2, 28 + len(header) + 36, len(header), b"JSON")
        + header
        + struct.pack("<I4s9f", 36, b"BIN\0", 0, 0, 0, 1, 0, 0, 0, 1, 0)
    )


class StudioTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = Catalog(self.root)
        self.store.init()

    def test_discovery_and_staged_generation_recovery(self):
        original = self.root / "generated" / "crate.glb"
        original.parent.mkdir()
        original.write_bytes(triangle())
        self.store.scan()
        (asset,) = self.store.assets()
        job = self.store.create_job(asset["name"], asset["id"], "unneeded.png", {})
        output = self.store.home / "jobs" / job / "output"
        output.mkdir(parents=True)
        (output / "crate.glb").write_bytes(triangle())
        with self.store.db() as db:
            db.execute("UPDATE jobs SET state='running' WHERE id=?", (job,))
        # A second worker must leave the existing worker's job untouched.
        with (self.store.home / "worker.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            worker(self.root)
        self.assertEqual(self.store.job(job)["state"], "running")

        def skip_thumbnail(c, row, lock):
            with c.db() as db:
                db.execute("UPDATE versions SET thumbnail='failed' WHERE id=?", (row["id"],))

        with (
            patch("studio.worker.thumbnail", skip_thumbnail),
            patch(
                "studio.worker.subprocess.run", side_effect=AssertionError("Unexpected generation")
            ),
        ):
            worker(self.root)
        reopened = Catalog(self.root)
        reopened.scan()
        versions = reopened.assets()[0]["versions"]
        self.assertEqual([v["number"] for v in versions], [2, 1])
        self.assertEqual(reopened.job(job)["state"], "completed")
        self.assertEqual((self.root / versions[0]["path"]).read_bytes(), original.read_bytes())
        (self.root / versions[0]["path"]).touch()
        reopened.scan()
        self.assertEqual([v["id"] for v in reopened.assets()[0]["versions"]], [job, asset["id"]])
        self.assertEqual(original.read_bytes(), triangle())

    def test_incomplete_job_and_imported_uuid_prop(self):
        job = self.store.create_job("Crate", None, "unused.png", {})
        with self.store.db() as db:
            db.execute("UPDATE jobs SET state='running' WHERE id=?", (job,))
        worker(self.root)
        self.assertEqual(self.store.job(job)["state"], "interrupted")
        imported = self.root / "props" / ("a" * 32 + ".glb")
        imported.parent.mkdir()
        imported.write_bytes(triangle())
        with_bad = self.root / "props" / "invalid.glb"
        with_bad.write_bytes(b"incomplete")
        self.store.scan()
        (asset,) = self.store.assets()
        self.assertEqual(asset["versions"][0]["path"], str(imported.relative_to(self.root)))
        imported.unlink()
        self.store.scan()
        self.assertEqual(self.store.assets(), [])

    def test_removal_survives_rescan_and_queued_version_publication(self):
        original = self.root / "generated" / "crate.glb"
        original.parent.mkdir()
        original.write_bytes(triangle())
        self.store.scan()
        (asset,) = self.store.assets()
        key = asset["id"]
        job = self.store.create_job("Crate", key, "unused.png", {})
        self.store.set_removed(key, True)
        self.store.set_removed(key, True)
        with self.assertRaises(ValueError):
            self.store.create_job("Crate", key, "unused.png", {})

        # Publish a version already queued at removal time, using a staged GLB.
        output = self.store.home / "jobs" / job / "output"
        output.mkdir(parents=True)
        (output / "crate.glb").write_bytes(triangle())
        with patch("studio.worker.thumbnail", side_effect=AssertionError("Removed asset preview")):
            worker(self.root)
        reopened = Catalog(self.root)
        reopened.init()
        reopened.scan()
        self.assertEqual(reopened.assets(), [])
        self.assertEqual([r["id"] for r in reopened.removed_assets()], [key])
        self.assertEqual(reopened.job(job)["state"], "completed")
        reopened.set_removed(key, False)
        reopened.set_removed(key, False)
        self.assertEqual(reopened.removed_assets(), [])
        (restored,) = reopened.assets()
        self.assertEqual([v["id"] for v in restored["versions"]], [job, key])
        for v in restored["versions"]:
            self.assertEqual((self.root / v["path"]).read_bytes(), triangle())


if __name__ == "__main__":
    unittest.main()
