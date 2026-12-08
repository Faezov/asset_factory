"""Check the bone mapping, mask provenance, saved outfits and standalone exports."""
import json
from pathlib import Path
import struct
import tempfile
import unittest
import zipfile

from fastapi import HTTPException
from shared.character_glb import Glb
from shared.files import digest
from studio.catalog import Catalog
from studio.workshop import NamedOutfit, Outfit, inventory, router
from tests.test_studio import triangle


class WorkshopTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.c = Catalog(self.root)
        self.c.init()
        source = self.root / 'source.glb'
        source.write_bytes(triangle())
        self.body = self.root / 'characters/test/body.glb'
        self.shirt = self.root / 'equipment/test_shirt/shirt.glb'
        for target in (self.body, self.shirt):
            model = Glb(source)
            doc = model.doc
            doc['nodes'] = [dict(name='Torso', mesh=0, skin=0), dict(name='Hips', children=[2]), dict(name='Spine')]
            doc['scenes'] = [dict(nodes=[0, 1])]
            def accessor(raw, component, kind, count):
                doc['accessors'].append(dict(bufferView=model.append_view(raw), componentType=component, type=kind, count=count))
                return len(doc['accessors']) - 1
            prim = doc['meshes'][0]['primitives'][0]
            prim['indices'] = accessor(struct.pack('<3H', 0, 1, 2), 5123, 'SCALAR', 3)
            prim['attributes']['JOINTS_0'] = accessor(bytes(12), 5121, 'VEC4', 3)
            prim['attributes']['WEIGHTS_0'] = accessor(struct.pack('<4f', 1, 0, 0, 0)*3, 5126, 'VEC4', 3)
            matrices = struct.pack('<16f', *(float(i % 5 == 0) for i in range(16)))*2
            doc['skins'] = [dict(joints=[1, 2] if target == self.body else [2, 1],
                                 inverseBindMatrices=accessor(matrices, 5126, 'MAT4', 2))]
            target.parent.mkdir(parents=True)
            model.save(target)
        variant = Glb(self.body)
        variant.doc['accessors'].append(variant.doc['accessors'][1].copy())
        variant.doc['meshes'][0]['primitives'][0]['indices'] = len(variant.doc['accessors'])-1
        self.variant = self.shirt.with_suffix('.body.glb')
        variant.save(self.variant)
        self.shirt.with_suffix('.body.json').write_text(json.dumps(dict(body_sha256=digest(self.body),
            shirt_sha256=digest(self.shirt), variant_sha256=digest(self.variant))))
        self.c.scan()
        entries = {v['slot']: k for k,v in inventory(self.c).items()}
        self.state = Outfit(character=entries['character'], torso=entries['torso'], mask=True, clip=-1)
        self.route = {r.path.rsplit('/',1)[-1]:r.endpoint for r in router(self.c).routes}

    def test_shared_joints_reversible_mask_and_exported_parts(self):
        before = digest(self.body)
        result = self.route['model'](self.state, bundle=True)
        self.addCleanup(result.background.func)
        with zipfile.ZipFile(result.path) as package:
            self.assertEqual(package.read('parts/character.glb'), self.body.read_bytes())
            self.assertEqual(package.read('parts/torso.glb'), self.shirt.read_bytes())
            self.assertEqual(package.read('parts/torso.body.glb'), self.variant.read_bytes())
            assembled = self.root / 'outfit.glb'
            assembled.write_bytes(package.read('outfit.glb'))
        model = Glb(assembled)
        self.assertEqual(len(model.doc['nodes']), 4)
        self.assertEqual([s['joints'] for s in model.doc['skins']], [[1, 2], [2, 1]])
        self.assertEqual(model.doc['nodes'][3]['extras']['equipmentSlot'], 'torso')
        indices = model.doc['meshes'][0]['extras']['assetFactoryBodyIndices']
        self.assertNotEqual(indices['full'], indices['masked'])
        self.assertEqual(digest(self.body), before)
        restored = self.route['model'](Outfit(character=self.state.character, clip=-1))
        self.addCleanup(restored.background.func)
        self.assertEqual(Glb(restored.path).doc['meshes'], Glb(self.body).doc['meshes'])

    def test_saved_outfit_cannot_recover_removed_or_changed_equipment(self):
        saved = self.route['save'](NamedOutfit(name='Field outfit', outfit=self.state))
        self.assertEqual(self.route['workshop']()['saved'][0], saved)
        self.c.set_removed(self.state.torso, True)
        self.assertNotIn(self.state.torso, inventory(self.c))
        with self.assertRaisesRegex(HTTPException, 'unavailable'):
            self.route['model'](Outfit(**saved['outfit']))
        self.c.set_removed(self.state.torso, False)
        self.variant.write_bytes(self.shirt.read_bytes())
        with self.assertRaisesRegex(HTTPException, 'mask'):
            self.route['model'](Outfit(**saved['outfit']))
        self.c.set_removed(self.state.torso, True)
        self.c.delete_removed(self.state.torso)
        self.c.scan()
        self.assertNotIn(self.state.torso, inventory(self.c))
