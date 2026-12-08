import tempfile
import unittest
from pathlib import Path
from fastapi import HTTPException
from studio.catalog import Catalog
from studio.refinement import VersionRequest, router
from tests.test_studio import triangle


class RefinementTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.c = Catalog(tmp.name)
        self.c.init()
        self.path = Path(tmp.name) / "generated/crate.glb"
        self.path.parent.mkdir()
        self.path.write_bytes(triangle())
        self.c.scan()
        self.asset, = self.c.assets()
        self.v, = self.asset["versions"]
        self.routes = {r.path.split("/")[-1]: r.endpoint for r in router(self.c).routes}

    def test_approval_is_persistent_and_specific_to_reviewed_file(self):
        approve = self.routes["approve"]
        request = VersionRequest(stamp=self.v["stamp"])
        approve(self.v["id"], request)
        self.assertTrue(Catalog(self.c.root).assets()[0]["versions"][0]["approved"])
        self.path.touch()
        with self.assertRaises(HTTPException):
            approve(self.v["id"], request)
        self.c.scan()
        self.assertFalse(self.c.assets()[0]["versions"][0]["approved"])
        self.c.set_removed(self.asset["id"], True)
        with self.assertRaises(HTTPException):
            approve(self.v["id"], request)
        self.c.delete_removed(self.asset["id"])
        with self.c.db() as db:
            self.assertEqual(0, db.execute("select count(*) from preferred_versions").fetchone()[0])
