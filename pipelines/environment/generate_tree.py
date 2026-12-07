#!/usr/bin/env python3
"""Static Sapling trees for Godot. Requires Sapling Tree Gen >=1.0 in Blender >=5.2.
Run with normal Python; Blender's background process generates and exports the tree.
No Conda dependencies. Optional local albedo maps, no downloads performed by this script.
"""
import argparse
import ast
import json
import math
from pathlib import Path
import random
import shutil
import subprocess
import sys


def arguments(argv):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--species', default='birch', help='birch, pine, oak, or exact Sapling preset name')
    p.add_argument('--seed', type=int, default=42)
    p.add_argument('--height', type=float, default=15, help='Final height in metres')
    p.add_argument('--density', type=float, default=1.0, help='Multiplier of preset leaf count')
    p.add_argument('--bark', type=Path, help='Optional seamless bark base-colour image')
    p.add_argument('--leaf', type=Path, help='Optional single-leaf base-colour image (not an atlas)')
    p.add_argument('--blender', default=shutil.which('blender') or '/snap/bin/blender')
    p.add_argument('--list', action='store_true', help='List installed Sapling presets')
    p.add_argument('-o', '--output', type=Path)
    p.add_argument('--overwrite', action='store_true')
    a = p.parse_args(argv)
    if not 2 <= a.height <= 40 or not .2 <= a.density <= 2 or not 0 <= a.seed <= 2147483647:
        p.error('Use height 2..40, density 0.2..2 and nonnegative seed <=2147483647')
    for k in ('bark', 'leaf'):
        val = getattr(a, k)
        if val:
            val = val.expanduser().resolve()
            if not val.is_file(): p.error(f'Missing {k} texture: {val}')
            setattr(a, k, str(val))
    if not a.output:
        from config.paths import workspace_path
        a.output = workspace_path() / 'generated' / f'{a.species}_{a.seed}.glb'
    a.output = str(a.output.expanduser().resolve())
    return a


def launcher():
    a = arguments(sys.argv[1:])
    out = Path(a.output)
    if not a.list:
        if out.suffix.lower() != '.glb': raise SystemExit('Output must end in .glb')
        if out.exists() and not a.overwrite: raise SystemExit(f'{out} exists; use --overwrite or another -o')
        out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [a.blender, '--background', '--python-exit-code', '1', '--python', str(Path(__file__).resolve()), '--', '--worker', json.dumps(vars(a))]
    try:
        subprocess.run(cmd, check=True)
    except FileNotFoundError:
        raise SystemExit('Blender not found. Use --blender /snap/bin/blender')
    except subprocess.CalledProcessError as e:
        raise SystemExit(e.returncode)
    if not a.list and not out.is_file(): raise SystemExit('No GLB was exported')


def load_preset(path):
    # Sapling presets are literal dictionaries with optional comment headers.
    text = '\n'.join(line for line in path.read_text(encoding='utf-8-sig').splitlines() if not line.lstrip().startswith('#')).strip()
    try:
        data = ast.literal_eval(text)
    except (SyntaxError, ValueError):
        data = json.loads(text)
    if not isinstance(data, dict): raise ValueError(f'Expected a preset dictionary: {path}')
    return data


def worker(a):
    import bpy
    import addon_utils
    import importlib
    import numpy as np
    from mathutils import Matrix

    # Use installed extension, not a factory-reset profile that disables it.
    mods = [m for m in addon_utils.modules() if m.__name__.split('.')[-1] in ('sapling_tree_gen', 'add_curve_sapling')]
    names = [m.__name__ for m in mods]
    names += [n for n in bpy.context.preferences.addons.keys() if n.split('.')[-1] in ('sapling_tree_gen', 'add_curve_sapling')]
    if not names:
        raise RuntimeError('Install and enable Sapling Tree Gen in Blender Preferences > Get Extensions first.')
    name = next((n for n in names if n.endswith('sapling_tree_gen')), names[0])
    if not addon_utils.check(name)[1]:
        addon_utils.enable(name, default_set=False)
    mod = importlib.import_module(name)
    root = Path(mod.__file__).resolve().parent
    presets = {p.stem: p for p in root.rglob('*') if p.is_file() and p.parent.name == 'presets' and p.suffix in ('.py', '.json') and not p.name.startswith('_')}
    if a['list']:
        print('Installed Sapling presets:', ', '.join(sorted(presets)), flush=True)
        return
    key = {'birch':'silver_birch','pine':'monterey_pine','oak':'black_oak'}.get(a['species'], a['species'])
    if key not in presets: raise RuntimeError(f'Preset {key} missing. Available: {sorted(presets)}. Update Sapling if necessary.')
    settings = load_preset(presets[key])
    props = bpy.ops.curve.tree_add.get_rna_type().properties
    allowed = {p.identifier for p in props if not p.is_readonly}
    settings = {k:v for k,v in settings.items() if k in allowed}
    settings.update({k:v for k,v in dict(seed=a['seed'], showLeaves=True, bevel=True, useArm=False, armAnim=False, leafAnim=False, makeMesh=True).items() if k in allowed})
    if 'leaves' in settings:
        n = settings['leaves']; settings['leaves'] = int(math.copysign(max(1,round(abs(n)*a['density'])),n))
    # Preserve the preset's scale: normalize final baked geometry instead.
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete(use_global=False)
    bpy.context.scene.cursor.location = (0,0,0)
    print(f'Growing {key}, seed {a["seed"]} using {name}', flush=True)
    result = bpy.ops.curve.tree_add('EXEC_DEFAULT', **settings)
    if 'FINISHED' not in result: raise RuntimeError(f'Sapling returned {result}')
    bpy.context.view_layer.update()
    deps = bpy.context.evaluated_depsgraph_get()
    # Bake only visible geometry; exclude hidden Sapling source curves and rig helpers.
    baked = []
    for obj in list(bpy.context.scene.objects):
        if obj.type not in ('MESH','CURVE') or not obj.visible_get(): continue
        if 'tree_curves' in obj.name.lower() or 'prun' in obj.name.lower(): continue
        ev = obj.evaluated_get(deps)
        mesh = bpy.data.meshes.new_from_object(ev, preserve_all_data_layers=True, depsgraph=deps)
        if not mesh.polygons: bpy.data.meshes.remove(mesh); continue
        mesh.transform(ev.matrix_world)
        is_leaf = 'lea' in obj.name.lower() or any('leaf' in m.name.lower() for m in mesh.materials if m)
        baked.append((mesh,is_leaf,obj.name))
    if not baked or not any(x[1] for x in baked) or not any(not x[1] for x in baked):
        raise RuntimeError(f'Expected both bark and foliage; found {[(x[2],len(x[0].polygons)) for x in baked]}. Check Sapling version/preset.')
    for obj in list(bpy.context.scene.objects): bpy.data.objects.remove(obj,do_unlink=True)
    # Normalize total height and place the lowest point on the ground.
    z0=min(v.co.z for mesh,_,_ in baked for v in mesh.vertices)
    z1=max(v.co.z for mesh,_,_ in baked for v in mesh.vertices)
    if z1-z0 < .001: raise RuntimeError('Invalid generated tree height')
    scale=a['height']/(z1-z0)
    transform=Matrix.Scale(scale,4) @ Matrix.Translation((0,0,-z0))

    def material(name, color, image=None):
        m=bpy.data.materials.new(name); m.use_nodes=True; m.diffuse_color=(*color,1)
        bs=m.node_tree.nodes.get('Principled BSDF')
        bs.inputs['Base Color'].default_value=(*color,1)
        bs.inputs['Roughness'].default_value=.83
        bs.inputs['Metallic'].default_value=0
        m.use_backface_culling=False
        if image:
            t=m.node_tree.nodes.new('ShaderNodeTexImage'); t.image=image
            m.node_tree.links.new(t.outputs['Color'],bs.inputs['Base Color'])
        return m

    def procedural_bark():
        rng=np.random.default_rng(451); h,w=1024,512
        coarse=rng.normal(0,1,(h,16)); coarse=np.repeat(coarse,32,axis=1)
        grain=rng.normal(0,.014,(h,w)) + .025*coarse
        base=np.clip(np.array([.79,.77,.69])+grain[:,:,None],0,1)
        for _ in range(900):
            x=int(rng.integers(w)); y=int(rng.integers(h)); length=int(rng.integers(3,40)); thick=int(rng.integers(1,5)); shade=float(rng.uniform(.12,.45))
            base[y:min(y+thick,h),(np.arange(x,x+length)%w),:]=[shade,shade*.95,shade*.87]
        for _ in range(30):
            x=int(rng.integers(w)); y=int(rng.integers(h)); length=int(rng.integers(15,70)); thick=int(rng.integers(5,18))
            base[y:min(y+thick,h),(np.arange(x,x+length)%w),:]=[.12,.10,.08]
        rgba=np.ones((h,w,4),dtype=np.float32); rgba[:,:,:3]=base
        img=bpy.data.images.new('Birch bark procedural',width=w,height=h,alpha=True)
        img.pixels.foreach_set(rgba.ravel()); img.pack(); return img

    bark_image=bpy.data.images.load(a['bark'],check_existing=True) if a['bark'] else (procedural_bark() if 'birch' in key else None)
    leaf_image=bpy.data.images.load(a['leaf'],check_existing=True) if a['leaf'] else None
    for image in (bark_image,leaf_image):
        if image and not image.packed_file: image.pack()
    bark=material('Bark',(.30,.22,.15),bark_image)
    # Linear RGB: restrained natural greens, not luminous neon green.
    leaves=[material(f'Foliage {i+1}',c,leaf_image) for i,c in enumerate([(.10,.20,.045),(.16,.28,.065),(.21,.34,.085)])]
    rng=random.Random(a['seed'])
    count=0
    for mesh,is_leaf,old_name in baked:
        mesh.transform(transform); mesh.update()
        mesh.materials.clear()
        if is_leaf:
            for mat in (leaves[:1] if leaf_image else leaves): mesh.materials.append(mat)
            if leaf_image and not mesh.uv_layers.active: raise RuntimeError('This Sapling leaf mesh has no UVs. Omit --leaf for now.')
            for poly in mesh.polygons:
                poly.material_index=0 if leaf_image else rng.choices((0,1,2),weights=(3,5,2))[0]
        else:
            mesh.materials.append(bark)
            # Keep Sapling UVs when present; otherwise use simple local planar bark UVs.
            if bark_image and not mesh.uv_layers.active:
                uv=mesh.uv_layers.new(name='BarkUV')
                for poly in mesh.polygons:
                    axis=0 if abs(poly.normal.x)>abs(poly.normal.y) else 1
                    for li in poly.loop_indices:
                        v=mesh.vertices[mesh.loops[li].vertex_index].co
                        uv.data[li].uv=(v[1-axis]/.8,v.z/1.6)
            for poly in mesh.polygons: poly.material_index=0; poly.use_smooth=True
        obj=bpy.data.objects.new('Leaves' if is_leaf else 'Trunk_and_branches',mesh)
        bpy.context.collection.objects.link(obj)
        mesh.calc_loop_triangles(); count+=len(mesh.loop_triangles)
        print(f'{old_name}: {len(mesh.loop_triangles):,} triangles',flush=True)
    print(f'Total {count:,} triangles; height {a["height"]:.2f} m',flush=True)
    if count>100000: print('High-detail master: consider lower density or game LODs before instancing widely.',flush=True)
    result=bpy.ops.export_scene.gltf(filepath=a['output'],export_format='GLB',export_animations=False)
    if 'FINISHED' not in result: raise RuntimeError('GLB export failed')
    print('Saved:',a['output'],flush=True)


if __name__=='__main__':
    if '--' in sys.argv and sys.argv[sys.argv.index('--')+1:sys.argv.index('--')+2]==['--worker']:
        worker(json.loads(sys.argv[sys.argv.index('--')+2]))
    else:
        launcher()
