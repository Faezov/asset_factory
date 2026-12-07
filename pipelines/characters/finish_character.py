#!/usr/bin/env python3
"""Restore a Pixal3D material and register a verified, animated single-mesh GLB."""
import argparse
import copy
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from PIL import Image
from shared.character_glb import Glb

WORKER = Path(__file__).with_name('character_registration.py')


def single_material(asset):
    doc = asset.doc
    if (len(doc['buffers']) != 1 or 'uri' in doc['buffers'][0] or len(doc['materials']) != 1
            or len(doc['meshes']) != 1 or doc.get('extensionsUsed') or doc.get('extensionsRequired')):
        raise ValueError('Expected a single-mesh, single-material core glTF with one embedded buffer')
    for prim in doc['meshes'][0]['primitives']:
        if prim.get('material') != 0 or 'TEXCOORD_0' not in prim['attributes']:
            raise ValueError('Each primitive must use the embedded material and UV0')
    if any('bufferView' not in im for im in doc['images']):
        raise ValueError('Expected embedded images')
    tex = doc['materials'][0]['pbrMetallicRoughness']['baseColorTexture']
    material = doc['materials'][0]
    slots = [v for group in (material, material['pbrMetallicRoughness'])
             for key, v in group.items() if key.endswith('Texture')]
    if any(slot.get('texCoord', 0) != 0 for slot in slots):
        raise ValueError('The character finishing path requires all texture slots to use UV0')
    return doc['textures'][tex['index']]['source']


def restore(source, model, output, correction=None, rotation=None):
    raw, target = Glb(source), Glb(model)
    base, old = single_material(raw), single_material(target)
    original, incoming = raw.img(base), target.img(old)
    if original.size != incoming.size or original.tobytes() != incoming.tobytes():
        raise ValueError('Source base-colour pixels differ from the incoming atlas')
    if correction:
        if raw.doc['materials'][0].get('alphaMode', 'OPAQUE') != 'OPAQUE':
            raise ValueError('RGB atlas correction requires an opaque source material')
        with Image.open(correction) as image:
            if image.format != 'PNG' or image.mode != 'RGB' or image.size != original.size:
                raise ValueError('Replacement must be an RGB PNG of the original atlas dimensions')
    for key in ('materials', 'textures', 'samplers'):
        if key in raw.doc:
            target.doc[key] = copy.deepcopy(raw.doc[key])
        else:
            target.doc.pop(key, None)
    # Preserve all non-image views and their layout. Accessor payloads include
    # positions, UVs, skin weights, inverse bind matrices and animation curves.
    image_views = {im['bufferView'] for im in target.doc['images']}
    views = target.doc['bufferViews']
    retained = [(i, target.view(i)) for i in range(len(views)) if i not in image_views]
    target.doc['bufferViews'] = []
    target.binary = b''
    remap = {}
    for i, data in retained:
        j = target.append_view(data)
        remap[i] = j
        for key in ('byteStride', 'target', 'name'):
            if key in views[i]:
                target.doc['bufferViews'][j][key] = views[i][key]
    for accessor in target.doc['accessors']:
        if 'sparse' in accessor or 'bufferView' not in accessor:
            raise ValueError('Expected dense accessors')
        accessor['bufferView'] = remap[accessor['bufferView']]
    target.doc['images'] = copy.deepcopy(raw.doc['images'])
    for i, item in enumerate(target.doc['images']):
        data = correction.read_bytes() if correction and i == base else raw.view(item['bufferView'])
        item['bufferView'] = target.append_view(data)
        if correction and i == base:
            item['mimeType'] = 'image/png'
    if rotation:
        if len(target.doc['scenes']) != 1:
            raise ValueError('Expected one scene for character registration')
        alignment = json.loads(Path(rotation).read_text())
        if 'source_sha256' in alignment and alignment['source_sha256'] != hashlib.sha256(Path(source).read_bytes()).hexdigest():
            raise ValueError('The alignment was calibrated against a different source GLB')
        matrix = alignment['glb_root_matrix']
        if len(matrix) != 16 or not all(math.isfinite(v) for v in matrix):
            raise ValueError('Expected a finite 4x4 root transform')
        scene = target.doc['scenes'][0]
        target.doc['nodes'].append(dict(name='Character', matrix=matrix, children=scene['nodes']))
        scene['nodes'] = [len(target.doc['nodes'])-1]
    target.save(output)


def verify_payloads(source, model, output, correction):
    """Check the serialized material, geometry, skin and clip against their separate inputs."""
    raw, proxy, final = (Glb(path) for path in (source, model, output))
    base = single_material(raw)
    for key in ('materials', 'textures', 'samplers'):
        if raw.doc.get(key) != final.doc.get(key):
            raise ValueError(f'Source {key} differ after serialization')
    for key in ('meshes', 'skins', 'animations'):
        if proxy.doc[key] != final.doc[key]:
            raise ValueError(f'Optimized {key} differ after serialization')
    for original, saved in zip(proxy.doc['accessors'], final.doc['accessors'], strict=True):
        a, b = original['bufferView'], saved['bufferView']
        if original != dict(saved, bufferView=a) or proxy.view(a) != final.view(b):
            raise ValueError('A mesh, skin or animation accessor changed')
    image_hashes = []
    for i, (original, saved) in enumerate(zip(raw.doc['images'], final.doc['images'], strict=True)):
        payload = final.view(saved['bufferView'])
        expected = correction.read_bytes() if correction and i == base else raw.view(original['bufferView'])
        if payload != expected:
            raise ValueError(f'Embedded image {i} differs from its designated source')
        image_hashes.append(hashlib.sha256(payload).hexdigest())
    return dict(source_sha256=hashlib.sha256(Path(source).read_bytes()).hexdigest(),
                optimized_sha256=hashlib.sha256(Path(model).read_bytes()).hexdigest(),
                image_sha256=image_hashes, unchanged_accessors=len(final.doc['accessors']))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('model', type=Path, help='Verified optimized skinned GLB')
    p.add_argument('--source', required=True, type=Path, help='Original Pixal3D GLB with the matching atlas')
    p.add_argument('--albedo', type=Path, help='Optional locally corrected RGB PNG')
    align = p.add_mutually_exclusive_group()
    align.add_argument('--alignment', type=Path, help='Recorded rigid registration JSON')
    align.add_argument('--rigged-fbx', type=Path, help='Derive registration from the pre-decimation MIA FBX')
    p.add_argument('--preview-blend', action='store_true')
    p.add_argument('--report', type=Path, help='Write reimport checks and artifact hashes')
    p.add_argument('--blender', default=os.environ.get('BLENDER_BIN', 'blender'))
    p.add_argument('-o', '--output', type=Path, required=True)
    args = p.parse_args()
    out = args.output.resolve()
    extras = [out.with_suffix('.blend')] if args.preview_blend else []
    if args.report:
        extras.append(args.report.resolve())
    paths = [out, *extras]
    if out.suffix != '.glb' or any(f.exists() for f in paths) or len(set(paths)) != len(paths):
        p.error('Choose distinct unused output paths and a .glb destination')
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='finish_', dir=out.parent) as folder:
        folder = Path(folder)
        model, source = args.model.resolve(), args.source.resolve()
        alignment = args.alignment.resolve() if args.alignment else None
        cmd = [args.blender, '-b', '--factory-startup', '--python-exit-code', '1', '-P', str(WORKER), '--']
        if args.rigged_fbx:
            alignment = folder/'alignment.json'
            subprocess.run([*cmd, 'align', str(source), str(args.rigged_fbx.resolve()), str(alignment)], check=True)
        staged = folder/'character.glb'
        restore(source, model, staged, args.albedo, alignment)
        payloads = verify_payloads(source, model, staged, args.albedo)
        report = folder/'verify.json'
        blend = folder/'character.blend'
        subprocess.run([*cmd, 'verify', str(model), str(staged), str(alignment or '-'),
                        str(report), str(blend) if args.preview_blend else '-'], check=True)
        audit = json.loads(report.read_text())
        audit['payloads'] = payloads
        audit['sha256'] = hashlib.sha256(staged.read_bytes()).hexdigest()
        if alignment:
            audit['alignment'] = json.loads(alignment.read_text())
        if args.albedo:
            audit['albedo_sha256'] = hashlib.sha256(args.albedo.read_bytes()).hexdigest()
        report.write_text(json.dumps(audit, indent=2)+'\n')
        # All validation precedes publication. Roll back only files linked by us.
        published = []
        try:
            if args.preview_blend:
                dest = out.with_suffix('.blend')
                os.link(blend, dest)
                published.append(dest)
            if args.report:
                args.report.parent.mkdir(parents=True, exist_ok=True)
                with args.report.open('xb') as stream:
                    published.append(args.report)
                    stream.write(report.read_bytes())
            os.link(staged, out)
        except BaseException:
            for path in published:
                path.unlink(missing_ok=True)
            raise
    print(f'Validated {out} ({audit["sha256"]})')


if __name__ == '__main__':
    main()
