"""Motion library, fractional trim and clip identity regressions without Blender."""

import tempfile
import unittest
from io import BytesIO

import numpy as np
from fastapi import HTTPException, UploadFile

from pipelines.characters.motion_clip import duration
from shared.character_glb import Glb
from studio.animations import Edit, Selection, router
from studio.catalog import Catalog
from studio.workshop import Outfit, resolve
from studio.workshop import router as workshop
from tests.test_studio import triangle


class AnimationTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.c = Catalog(tmp.name)
        self.c.init()
        raw = self.c.root / "geometry.glb"
        raw.write_bytes(triangle())
        model = Glb(raw)
        d = model.doc
        d["nodes"] = [
            {"name": "Armature", "children": [1, 2]},
            {"name": "Hips"},
            {"name": "Body", "mesh": 0, "skin": 0},
        ]
        d["skins"] = [{"joints": [1]}]

        def accessor(array, width, component=5126):
            d["accessors"].append(
                {
                    "bufferView": model.append_view(array.tobytes()),
                    "count": len(array),
                    "componentType": component,
                    "type": width,
                }
            )
            return len(d["accessors"]) - 1

        clock = accessor(np.array([0, 1], dtype="<f4"), "SCALAR")
        rotation = accessor(
            np.array([[0, 0, 0, 32767], [0, 0, 32767, 0]], dtype="<i2"), "VEC4", 5122
        )
        d["accessors"][rotation]["normalized"] = True
        shift = accessor(np.array([[0, 0, 0], [2, 0, 0]], dtype="<f4"), "VEC3")
        d["animations"] = [
            {
                "name": "Stride",
                "samplers": [
                    {"input": clock, "output": rotation},
                    {"input": clock, "output": shift, "interpolation": "STEP"},
                ],
                "channels": [
                    {"sampler": 0, "target": {"node": 1, "path": "rotation"}},
                    {"sampler": 1, "target": {"node": 0, "path": "translation"}},
                ],
            }
        ]
        self.body = self.c.root / "characters/body.glb"
        self.body.parent.mkdir()
        model.save(self.body)
        self.variant = self.body.with_name("body_lod.glb")
        d["materials"] = [{"name": "LOD material"}]
        model.save(self.variant)
        self.c.scan()
        self.keys = {a["name"]: a["versions"][0]["id"] for a in self.c.assets()}
        self.body_id = self.keys["Body"]
        self.lod_id = self.keys["Body lod"]
        self.api = {r.name: r.endpoint for r in router(self.c).routes}

    def test_fractional_trim_and_cross_version_export(self):
        v = self.api["edit"](
            Edit(
                character=self.body_id,
                clip="embedded-0",
                name="Quarter turn",
                start=0.25,
                end=0.75,
                loop=False,
            )
        )
        result = self.api["model"](
            Selection(character=self.lod_id, clips=[v["id"], "embedded-0"])
        )
        self.addCleanup(result.background.func)
        glb = Glb(result.path)
        self.assertEqual(
            [a["name"] for a in glb.doc["animations"]], ["Quarter turn", "Stride"]
        )
        a = glb.doc["animations"][0]
        self.assertFalse(a["extras"]["loop"])
        self.assertEqual(duration(glb, 0), 0.5)
        sampler = a["samplers"][0]
        np.testing.assert_allclose(
            glb.arr(sampler["output"])[:, 2:],
            [
                [np.sin(np.pi / 8), np.cos(np.pi / 8)],
                [np.sin(3 * np.pi / 8), np.cos(3 * np.pi / 8)],
            ],
            atol=1e-6,
        )
        self.assertEqual(a["channels"][1]["target"]["node"], 0)
        np.testing.assert_array_equal(
            glb.arr(a["samplers"][1]["output"]), np.zeros((2, 3))
        )
        self.assertTrue(glb.binary.startswith(Glb(self.variant).binary))
        self.assertEqual(
            [v["name"] for v in self.api["library"](self.lod_id)["clips"]],
            ["Stride", "Quarter turn"],
        )

    def test_archive_preserves_saved_outfit_clip_identity(self):
        older, later = [
            self.api["edit"](
                Edit(character=self.body_id, clip="embedded-0", name=name)
            )["id"]
            for name in ("First", "Second")
        ]
        state = Outfit(character=self.lod_id, clip=2)
        _, pins, _, _ = resolve(self.c, state)
        state.pins = pins
        self.api["archive"](older, False)
        resolve(self.c, state)
        self.assertEqual(state.clip, 1)
        self.api["archive"](later, False)
        with self.assertRaisesRegex(ValueError, "saved motion"):
            resolve(self.c, state)
        self.api["archive"](later, True)
        self.assertIn(
            "Second", workshop(self.c).routes[0].endpoint(self.lod_id)["clips"]
        )

    def test_import_rejects_incompatible_and_truncated_input_without_publication(self):
        model = Glb(self.body)
        model.doc["nodes"][1]["name"] = "Unrelated"
        wrong = self.c.root / "wrong.glb"
        model.save(wrong)
        for data in (wrong.read_bytes(), b"glTF"):
            upload = UploadFile(BytesIO(data), filename="bad.glb")
            with self.assertRaises(HTTPException) as caught:
                self.api["import_clip"](self.body_id, "Bad", upload, "", 0)
            self.assertEqual(caught.exception.status_code, 422)
        self.assertEqual(len(self.api["library"](self.body_id)["clips"]), 1)
