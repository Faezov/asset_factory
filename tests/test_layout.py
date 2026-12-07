"""Contracts that let application code and the asset workspace move independently."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from config.paths import APP_ROOT, WORKSPACE_ENV, workspace_path
from pipelines.jobs import build_command
from shared.assets import discovered_id, glb_info, publication
from studio.catalog import Catalog
from tests.test_studio import triangle


class LayoutTest(unittest.TestCase):
    def test_workspace_precedence(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            checkout = base / "app"
            checkout.mkdir()
            with patch("config.paths.APP_ROOT", checkout), patch.dict(
                os.environ, {"XDG_DATA_HOME": str(base / "data")}, clear=True
            ):
                self.assertEqual(workspace_path(), base / "data/asset-factory")
                (checkout / "equipment").mkdir()
                self.assertEqual(workspace_path(), checkout)
                os.environ[WORKSPACE_ENV] = str(base / "environment")
                self.assertEqual(workspace_path(), base / "environment")
                self.assertEqual(workspace_path(base / "explicit"), base / "explicit")

    def test_legacy_cli_outside_checkout_uses_selected_workspace(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = {**os.environ, WORKSPACE_ENV: str(root), "PYTHONPATH": ""}
            cli = [sys.executable, str(APP_ROOT / "generate3d.py")]
            help_text = subprocess.check_output([*cli, "--help"], cwd=root, env=env, text=True)
            self.assertIn("--output-dir", help_text)
            # The original API also allowed callers to change the generation log at runtime.
            check = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import generate3d
from backends import generate3d as backend
assert generate3d is backend
assert backend.ROOT == Path.cwd()
generate3d.LOG = Path.cwd() / 'custom.log'
assert backend.LOG == generate3d.LOG
assert backend.load_template()
"""
            subprocess.run([sys.executable, "-c", check, str(APP_ROOT)], cwd=root, env=env, check=True)

    def test_pipeline_inputs_are_scoped_to_selected_library(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            library = base / "library"
            library.mkdir()
            directory = library / ".asset-factory/jobs/version"
            job = dict(kind="prop", image="input/box.png", id="version", asset="box",
                       params=dict(triangles=1200, seed=7, steps=4))
            cmd = build_command(library, job, directory)
            self.assertEqual(cmd[2], APP_ROOT / "generate3d.py")
            self.assertEqual(cmd[3], library / job["image"])
            self.assertEqual(cmd[cmd.index("--output-dir") + 1], directory / "output")
            self.assertEqual(publication(job), Path("props/box/version.glb"))
            (library / "link").symlink_to(base, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "outside workspace"):
                build_command(library, {**job, "image": "link/elsewhere.png"}, directory)

    def test_discovery_preserves_ids_and_metadata_across_workspace_roots(self):
        rel = Path("generated/crate.glb")
        expected_id = hashlib.sha256(b"generated/crate.glb").hexdigest()[:24]
        self.assertEqual(discovered_id(rel), expected_id)
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("a", "b"):
                catalog = Catalog(Path(tmp) / name)
                catalog.init()
                model = catalog.root / rel
                model.parent.mkdir()
                model.write_bytes(triangle())
                catalog.scan()
                asset, = catalog.assets()
                version, = asset["versions"]
                self.assertEqual(asset["id"], expected_id)
                self.assertEqual((version["id"], version["number"]), (expected_id, 1))
                for key, value in glb_info(model).items():
                    self.assertEqual(version[key], value)
