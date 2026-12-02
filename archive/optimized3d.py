#!/usr/bin/env python3
"""Reduce an FBX/GLB mesh to a target triangle count and export a Godot-ready GLB.

Uses Blender in background mode; ordinary Python needs no extra packages.
Examples:
  python3 optimized3d.py generated/ranger_walking.fbx
  python3 optimized3d.py generated/ranger_walking.fbx --triangles 30000
  python3 optimized3d.py ranger.glb --triangles 50000 -o ranger_low.glb
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import time


def path(value):
    return Path(value).expanduser().resolve()


def find_blender(explicit):
    candidate = explicit or os.environ.get('BLENDER_BIN') or 'blender'
    found = shutil.which(os.path.expanduser(candidate))
    if found:
        return found
    if not explicit and not os.environ.get('BLENDER_BIN'):
        for candidate in ('/snap/bin/blender', '/usr/bin/blender', '/usr/local/bin/blender'):
            if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                return candidate
    raise SystemExit('Blender not found. Use --blender /path/to/blender.')


def read_glb(file):
    """Read the GLB JSON chunk and verify basic container integrity."""
    with file.open('rb') as f:
        header = f.read(12)
        if len(header) != 12:
            raise ValueError('Truncated GLB header')
        magic, version, size = struct.unpack('<4sII', header)
        if magic != b'glTF' or version != 2 or size != file.stat().st_size:
            raise ValueError('Invalid GLB header or file length')
        length, kind = struct.unpack('<I4s', f.read(8))
        if kind != b'JSON' or length > size - 20:
            raise ValueError('Invalid GLB JSON chunk')
        return json.loads(f.read(length))


def glb_stats(doc):
    accessors = doc.get('accessors', [])
    triangles = 0
    for mesh in doc.get('meshes', []):
        for prim in mesh.get('primitives', []):
            if prim.get('mode', 4) != 4:
                continue
            idx = prim.get('indices', prim.get('attributes', {}).get('POSITION'))
            if idx is not None:
                triangles += accessors[idx]['count'] // 3
    return dict(triangles=triangles, skins=len(doc.get('skins', [])),
                animations=len(doc.get('animations', [])),
                materials=len(doc.get('materials', [])), images=len(doc.get('images', [])))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('model', type=path, help='Existing FBX, GLB or glTF file')
    p.add_argument('--triangles', '--faces', type=int, default=50000,
                   help='Approximate total triangle budget (default: 50000)')
    p.add_argument('-o', '--output', type=path, help='Output GLB (default: INPUT_STEM_optimized.glb)')
    p.add_argument('--blender', help='Blender executable (or BLENDER_BIN)')
    p.add_argument('--overwrite', action='store_true', help='Allow replacement of an existing output')
    a = p.parse_args()
    if not a.model.is_file() or a.model.suffix.lower() not in ('.fbx', '.glb', '.gltf'):
        p.error('Provide an existing FBX, GLB or glTF file.')
    if a.triangles < 4:
        p.error('--triangles must be at least 4.')
    output = a.output or a.model.with_name(a.model.stem + '_optimized.glb')
    if output.suffix.lower() != '.glb' or output == a.model:
        p.error('Output must be a different .glb file; the source is never overwritten.')
    if output.exists() and not a.overwrite:
        p.error(f'Output exists: {output}. Use --overwrite or choose a different -o path.')
    blender = find_blender(a.blender)
    output.parent.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    print(f'Blender: {blender}\nInput: {a.model}\nOutput: {output}\nTarget: {a.triangles:,} triangles', flush=True)
    # Stage the export beside the destination: a failed export cannot replace a good asset.
    with tempfile.TemporaryDirectory(prefix='optimize3d_', dir=output.parent) as temp:
        temp = Path(temp)
        staged = temp / 'model.glb'
        cfg = temp / 'config.json'
        report = temp / 'report.json'
        cfg.write_text(json.dumps(dict(model=str(a.model), output=str(staged),
                                       report=str(report), triangles=a.triangles)))
        cmd = [blender, '--background', '--factory-startup', '--python-exit-code', '1',
               '--python', str(Path(__file__).resolve()), '--', '--worker', str(cfg)]
        subprocess.run(cmd, check=True)
        if not staged.is_file() or not report.is_file():
            raise SystemExit('Blender did not complete the export.')
        result = json.loads(report.read_text())
        stats = glb_stats(read_glb(staged))
        if not stats['triangles']:
            raise SystemExit('Export contains no triangles.')
        if result['skinned_meshes'] and not stats['skins']:
            raise SystemExit('Export lost its skin; original asset is unchanged.')
        if result['animated'] and not stats['animations']:
            raise SystemExit('Export lost its animation; original asset is unchanged.')
        if result['textured_materials'] and not stats['images']:
            raise SystemExit('Export lost its image textures; original asset is unchanged.')
        if output.exists() and not a.overwrite:
            raise SystemExit('Output appeared during export; refusing to overwrite it.')
        os.replace(staged, output)
    print('\n=== Optimization complete ===')
    print(f"Triangles: {result['before']:,} -> {stats['triangles']:,} "
          f"({100 * (1 - stats['triangles']/result['before']):.1f}% reduction)")
    print(f"Skins: {stats['skins']}; animation clips: {stats['animations']}; "
          f"materials: {stats['materials']}; embedded/referenced images: {stats['images']}")
    if stats['triangles'] > a.triangles * 1.05:
        print('Warning: Blender exceeded the requested triangle budget; the target is approximate.')
    print(f'Saved: {output} ({output.stat().st_size / 1024**2:.1f} MiB)')
    print(f'Finished in {time.monotonic()-started:.1f}s. Inspect materials and joint deformation before game use.')


def count_triangles(obj):
    obj.data.calc_loop_triangles()
    return len(obj.data.loop_triangles)


def allocate(counts, budget):
    """Distribute a total budget proportionally, retaining at least one triangle per nonempty mesh."""
    total = sum(counts)
    if total <= budget:
        return list(counts)
    if budget < sum(c > 0 for c in counts):
        raise ValueError('Triangle budget is smaller than the number of nonempty meshes.')
    exact = [budget * c / total for c in counts]
    targets = [min(c, max(1, int(x))) if c else 0 for c, x in zip(counts, exact)]
    # Correct rounding without allocating more than a mesh's source triangle count.
    while sum(targets) > budget:
        i = max((i for i,t in enumerate(targets) if t > 1), key=lambda i: targets[i]-exact[i])
        targets[i] -= 1
    while sum(targets) < budget:
        i = max((i for i,t in enumerate(targets) if t < counts[i]), key=lambda i: exact[i]-targets[i])
        targets[i] += 1
    return targets


def skin_audit(obj):
    rigs = [m.object for m in obj.modifiers if m.type == 'ARMATURE' and m.object]
    if not rigs:
        return None
    names = {b.name for r in rigs for b in r.data.bones if b.use_deform}
    indices = {g.index for g in obj.vertex_groups if g.name in names}
    unweighted = sum(not any(g.group in indices and g.weight > 1e-8 for g in v.groups)
                     for v in obj.data.vertices)
    return unweighted, len(obj.data.vertices)


def worker(config):
    import bpy
    c = json.loads(Path(config).read_text())
    bpy.ops.wm.read_factory_settings(use_empty=True)
    source = Path(c['model'])
    if source.suffix.lower() == '.fbx':
        bpy.ops.import_scene.fbx(filepath=str(source))
    else:
        bpy.ops.import_scene.gltf(filepath=str(source))
    meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH' and len(o.data.polygons)]
    if not meshes:
        raise RuntimeError('No polygon meshes were imported.')
    counts = [count_triangles(o) for o in meshes]
    targets = allocate(counts, c['triangles'])
    skinned = sum(any(m.type == 'ARMATURE' and m.object for m in o.modifiers) for o in meshes)
    animated = any(o.animation_data and (o.animation_data.action or len(o.animation_data.nla_tracks))
                   for o in bpy.context.scene.objects)
    materials = {m for o in meshes for m in o.data.materials if m}
    textured = sum(bool(m.use_nodes and m.node_tree and any(n.type == 'TEX_IMAGE' and n.image
                     for n in m.node_tree.nodes)) for m in materials)
    print(f'Imported meshes: {len(meshes)}; triangles: {sum(counts):,}; skinned: {skinned}; animated: {animated}', flush=True)
    for obj, before, target in zip(meshes, counts, targets):
        if target >= before:
            print(f'{obj.name}: {before:,} triangles (unchanged)', flush=True)
            continue
        if obj.data.shape_keys:
            raise RuntimeError(f'{obj.name} has shape keys. Refusing destructive decimation of morph targets.')
        if obj.data.users > 1:
            obj.data = obj.data.copy()
        uv_count = len(obj.data.uv_layers)
        weight_before = skin_audit(obj)
        bpy.ops.object.select_all(action='DESELECT')
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        mod = obj.modifiers.new('AssetFactory_Decimate', 'DECIMATE')
        mod.decimate_type = 'COLLAPSE'
        mod.ratio = target / before
        mod.use_collapse_triangulate = True
        # Apply only decimation to base geometry, before any armature deformation.
        # Never apply the armature or bake a posed mesh into the rest geometry.
        obj.modifiers.move(len(obj.modifiers)-1, 0)
        status = bpy.ops.object.modifier_apply(modifier=mod.name)
        if 'FINISHED' not in status:
            raise RuntimeError(f'Decimation failed for {obj.name}')
        after = count_triangles(obj)
        if not after or len(obj.data.uv_layers) < uv_count:
            raise RuntimeError(f'{obj.name}: decimation lost geometry or UV layers.')
        weight_after = skin_audit(obj)
        if weight_before is not None:
            if weight_after is None or weight_after[0] == weight_after[1]:
                raise RuntimeError(f'{obj.name}: skin weights lost during decimation.')
            print(f'  Unweighted vertices: {weight_before[0]:,}/{weight_before[1]:,} -> '
                  f'{weight_after[0]:,}/{weight_after[1]:,}', flush=True)
            if weight_after[0]:
                print('  Warning: some vertices have no deform-bone weights; inspect animation.', flush=True)
        print(f'{obj.name}: {before:,} -> {after:,} triangles (target {target:,})', flush=True)
    # Keep textures at original resolution; exporter embeds supported PBR images.
    # Export the live skeleton and sampled animations, not the evaluated posed mesh.
    bpy.context.view_layer.update()
    print('Exporting GLB with materials, skins and animations...', flush=True)
    status = bpy.ops.export_scene.gltf(filepath=c['output'], export_format='GLB',
                                       export_apply=False, export_animations=True,
                                       export_skins=True, export_materials='EXPORT',
                                       export_texcoords=True, export_normals=True)
    if 'FINISHED' not in status:
        raise RuntimeError('glTF export failed.')
    Path(c['report']).write_text(json.dumps(dict(before=sum(counts),
                                                skinned_meshes=skinned,
                                                animated=animated,
                                                textured_materials=textured)))


if __name__ == '__main__':
    try:
        if '--' in sys.argv and sys.argv[sys.argv.index('--')+1:sys.argv.index('--')+2] == ['--worker']:
            worker(sys.argv[sys.argv.index('--')+2])
        else:
            main()
    except subprocess.CalledProcessError as e:
        sys.exit(f'Blender failed (exit {e.returncode}). Original asset unchanged.')
