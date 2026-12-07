"""Regression checks for discovery and interrupted jobs, with no inference or rendering."""

import fcntl
import json
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from studio.builds import command, publication
from studio.catalog import Catalog
from studio.worker import main as worker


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

    def test_build_commands_use_pinned_inputs_and_per_kind_destinations(self):
        directory = self.store.home / "jobs" / "job"
        job = dict(asset="asset", id="job", image="source.glb", kind="character",
                   params=dict(motion="animations/test.fbx", pose="A-pose", triangles=27000))
        cmd = command(self.store, job, directory)
        self.assertEqual(cmd[2].name, "build_character.py")
        self.assertEqual(cmd[cmd.index("--animation") + 1], self.root / "animations/test.fbx")
        self.assertIn("--preserve-source", cmd)
        self.assertEqual(publication(job), Path("characters/asset/job.glb"))
        job.update(kind="equipment", params=dict(character="body.glb", slot="legs", method="auto",
                                                 clearance=.013, triangles=18000))
        cmd = command(self.store, job, directory)
        self.assertIn("--no-vest", cmd)
        self.assertEqual(publication(job), Path("equipment/asset/job.glb"))
        job["params"].update(slot="torso", method="cage", body_mask=True, layer="legs.glb")
        cmd = command(self.store, job, directory)
        self.assertEqual(cmd[2].name, "build_equipment.py")
        self.assertEqual(cmd[cmd.index("--trousers") + 1], self.root / "legs.glb")
        self.assertIn("--body-mask", cmd)
        job.update(image="", params=dict(slot="vest", character="body.glb", clearance=.01))
        cmd = command(self.store, job, directory)
        self.assertEqual(cmd[2].name, "generate_equipment.py")
        self.assertEqual(cmd[cmd.index("--experiment-dir") + 1], directory / "review")

    def test_recovery_rejects_an_unrigged_character(self):
        job = self.store.create_job("Actor", None, "unused.glb", {"triangles": 50000}, "character")
        raw = self.store.home / "jobs" / job / "output"
        raw.mkdir(parents=True)
        (raw / "model.glb").write_bytes(triangle())
        with self.store.db() as db:
            db.execute("UPDATE jobs SET state='running' WHERE id=?", (job,))
        with patch("studio.worker.subprocess.run", side_effect=AssertionError("Unexpected generation")):
            worker(self.root)
        self.assertEqual(self.store.job(job)["state"], "failed")
        self.assertIn("skin", self.store.job(job)["error"])
        self.store.scan()
        self.assertEqual(self.store.assets(), [])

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

    def test_permanent_deletion_all_versions_and_interruption(self):
        source = self.root / "generated" / "crate.glb"
        source.parent.mkdir()
        source.write_bytes(triangle())
        sibling = source.with_suffix(".blend")
        sibling.write_bytes(b"keep")
        self.store.scan()
        (asset,) = self.store.assets()
        key = asset["id"]
        with self.assertRaisesRegex(ValueError, "Removed assets"):
            self.store.delete_removed(key)
        job = self.store.create_job("Crate", key, "ref.png", {})
        self.store.set_removed(key, True)
        with self.assertRaisesRegex(ValueError, "jobs"):
            self.store.delete_removed(key)
        self.assertTrue(source.is_file())
        output = self.store.home / "jobs" / job / "output"
        output.mkdir(parents=True)
        (output / "generated.glb").write_bytes(triangle())
        worker(self.root)
        version = self.root / "props" / key / (job + ".glb")
        thumb = self.store.home / "thumbs" / (key + ".webp")
        thumb.write_bytes(b"preview")

        unlink = os.unlink
        def interrupt(name, *, dir_fd):
            if name == job + ".glb":
                raise PermissionError("Disk error")
            unlink(name, dir_fd=dir_fd)

        with patch("studio.catalog.os.unlink", side_effect=interrupt), self.assertRaises(PermissionError):
            self.store.delete_removed(key)
        reopened = Catalog(self.root)
        reopened.init()
        reopened.scan()
        (entry,) = reopened.removed_assets()
        self.assertTrue(entry["deleting"])
        self.assertEqual(entry["version_count"], 2)
        with self.assertRaisesRegex(ValueError, "deletion has started"):
            reopened.set_removed(key, False)
        reopened.delete_removed(key)
        reopened.scan()
        self.assertEqual(reopened.assets(), [])
        self.assertEqual(reopened.removed_assets(), [])
        for path in (source, version, thumb):
            self.assertFalse(path.exists())
        self.assertEqual(sibling.read_bytes(), b"keep")
        self.assertEqual(reopened.job(job)["asset"], "")
        self.assertTrue((output.parent / "output.log").is_file())

    def test_deleting_a_link_preserves_the_other_asset(self):
        folder = self.root / "equipment"
        folder.mkdir()
        target = folder / "vest.glb"
        target.write_bytes(triangle())
        link = folder / "vest_copy.glb"
        link.symlink_to(target)
        self.store.scan()
        ids = {v["versions"][0]["path"]: v["id"] for v in self.store.assets()}
        key = ids["equipment/vest.glb"]
        self.store.set_removed(key, True)
        with self.assertRaisesRegex(ValueError, "Another asset links"):
            self.store.delete_removed(key)
        self.store.set_removed(key, False)
        copy = ids["equipment/vest_copy.glb"]
        self.store.set_removed(copy, True)
        self.store.delete_removed(copy)
        self.assertFalse(link.is_symlink())
        self.assertEqual(target.read_bytes(), triangle())

    def test_deletion_rejects_changed_file_and_redirected_directory(self):
        folder = self.root / "generated"
        folder.mkdir()
        path = folder / "crate.glb"
        path.write_bytes(triangle())
        self.store.scan()
        (asset,) = self.store.assets()
        self.store.set_removed(asset["id"], True)
        later = path.stat().st_mtime_ns + 2_000_000_000
        os.utime(path, ns=(later, later))
        with self.assertRaisesRegex(ValueError, "changed on disk"):
            self.store.delete_removed(asset["id"])
        self.store.scan()
        with tempfile.TemporaryDirectory() as outside:
            folder.rename(self.root / "original")
            folder.symlink_to(outside, target_is_directory=True)
            path.write_bytes(b"unrelated")
            with self.assertRaises(OSError):
                self.store.delete_removed(asset["id"])
            self.assertEqual(path.read_bytes(), b"unrelated")
        self.assertFalse(self.store.removed_assets()[0]["deleting"])


if __name__ == "__main__":
    unittest.main()
