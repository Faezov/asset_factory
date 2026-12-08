import tempfile
import unittest
from pathlib import Path
from fastapi import HTTPException
from pipelines.jobs import build_command
from shared.character_glb import Glb
from studio.worker import generate
from studio.catalog import Catalog
from studio.refinement import MaterialEdit, Regenerate, VersionRequest, router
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

    def test_material_worker_publishes_new_version_with_same_payload(self):
        model = Glb(self.path)
        model.doc["materials"] = [{"pbrMetallicRoughness":{"baseColorFactor":[.2,.4,.6,.7]}}]
        model.doc["meshes"][0]["primitives"][0]["material"] = 0
        source = self.path.with_name("painted.glb")
        model.save(source)
        self.c.scan()
        v = next(a["versions"][0] for a in self.c.assets() if a["name"] == "Painted")
        original = source.read_bytes()
        job = self.routes["material"](v["id"], MaterialEdit(stamp=v["stamp"], material=0, color="#ff0000", roughness=.25))
        with (self.c.home / "worker.lock").open("a") as lock:
            generate(self.c, self.c.job(job["id"]), lock)
        versions = next(a["versions"] for a in self.c.assets() if a["name"] == "Painted")
        self.assertEqual([2, 1], [v["number"] for v in versions])
        new = Glb(self.c.file(versions[0]["path"]))
        self.assertEqual(new.binary, model.binary)
        self.assertEqual(new.doc["materials"][0]["pbrMetallicRoughness"],
                         {"roughnessFactor":.25, "baseColorFactor":[1,0,0,.7]})
        self.assertEqual(source.read_bytes(), original)

    def test_material_worker_can_tint_a_mesh_with_the_implicit_default_material(self):
        self.assertEqual(self.routes["settings"](self.v["id"])["materials"][0]["name"], "Default material")
        job = self.routes["material"](self.v["id"], MaterialEdit(stamp=self.v["stamp"], material=0, color="#0000ff"))
        with (self.c.home / "worker.lock").open("a") as lock:
            generate(self.c, self.c.job(job["id"]), lock)
        model = Glb(self.c.file(self.c.assets()[0]["versions"][0]["path"]))
        self.assertEqual(model.doc["meshes"][0]["primitives"][0]["material"], 0)
        self.assertEqual(model.doc["materials"][0]["pbrMetallicRoughness"]["baseColorFactor"], [0,0,1,1])
        self.assertEqual(model.binary, Glb(self.path).binary)

    def test_geometry_preserves_shared_positions_and_other_binary_views(self):
        import struct
        from pipelines.geometry import reduce_geometry, simplifier
        try:
            simplifier()
        except ValueError as exc:
            self.skipTest(str(exc))
        model = Glb(self.path)
        positions = [(x, y, 0) for y in range(5) for x in range(5)]
        indices = [n for y in range(4) for x in range(4)
                   for n in (y*5+x,y*5+x+1,y*5+x+5,y*5+x+1,y*5+x+6,y*5+x+5)]
        xyz = b"".join(struct.pack("<3f", *p) for p in positions)
        model.doc["accessors"][0].update(bufferView=model.append_view(xyz), count=len(positions), max=[4,4,0])
        model.doc["accessors"].append(dict(bufferView=model.append_view(bytes(indices)), count=len(indices),
                                           componentType=5121, type="SCALAR"))
        model.doc["meshes"][0]["primitives"] = [{"indices":1, "attributes":{"POSITION":0}} for _ in range(2)]
        reduce_geometry(model, 32)
        out = self.c.root / "lower.glb"
        model.save(out)
        result = Glb(out)
        old = result.doc["accessors"][0]["bufferView"]
        self.assertEqual(bytes(result.view(old)), xyz)
        primitives = result.doc["meshes"][0]["primitives"]
        self.assertNotEqual(primitives[0]["indices"], primitives[1]["indices"])
        self.assertLess(sum(result.doc["accessors"][p["indices"]]["count"] for p in primitives), 2*len(indices))

    def test_regenerate_refined_version_reuses_original_generator_and_pins(self):
        image = self.c.home / "inputs/reference.png"
        image.parent.mkdir()
        image.touch()
        params = dict(triangles=24000, seed=0, steps=12)
        job = self.c.create_job("Crate", self.asset["id"], str(image.relative_to(self.c.root)), params)
        staged = self.c.home / "jobs" / job / "output"
        staged.mkdir(parents=True)
        model = Glb(self.path)
        model.doc["materials"] = [{"name": "Paint"}]
        model.save(staged / "crate.glb")
        with (self.c.home / "worker.lock").open("a") as lock:
            generate(self.c, self.c.job(job), lock)
            original = self.c.assets()[0]["versions"][0]
            edited = self.routes["material"](job, MaterialEdit(stamp=original["stamp"], material=0, roughness=.2))
            generate(self.c, self.c.job(edited["id"]), lock)
        v = self.c.assets()[0]["versions"][0]
        self.assertEqual(self.routes["settings"](v["id"])["recipe"], params)
        request = Regenerate(stamp=v["stamp"], seed=17, steps=9)
        new = self.c.job(self.routes["regenerate"](v["id"], request)["id"])
        self.assertEqual((new["state"], new["asset"]), ("queued", self.asset["id"]))
        cmd = build_command(self.c.root, new, self.c.home / "jobs" / new["id"])
        self.assertEqual((cmd[2].name, cmd[3]), ("generate3d.py", image))
        self.assertEqual(cmd[-6:], ["--triangles","24000","--steps","9","--seed","17"])
        self.assertEqual(self.c.job(job)["params"], params)
        with self.assertRaises(HTTPException):
            self.routes["regenerate"](v["id"], Regenerate(stamp=v["stamp"], clearance=.03))
        image.unlink()
        self.assertIsNone(self.routes["settings"](v["id"])["recipe"])
        with self.assertRaises(HTTPException):
            self.routes["regenerate"](v["id"], request)
