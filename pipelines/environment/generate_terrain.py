#!/usr/bin/env python3
"""Generate a forest path as a textured GLB using Blender in background mode.

Examples:
    python3 generate_terrain.py
    python3 generate_terrain.py --length 100 --width 20 --seed 42
    python3 generate_terrain.py --height 0.3 --path-width 3 --overwrite

World coordinates in Godot: X = walking direction, Y = up, Z = depth.
The central path is flat at Y=0 and the terrain is centered at the origin.
No additional packages are needed outside Blender.
"""
import argparse
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib


def arguments():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--length', type=float, default=100, help='Length along X in meters')
    p.add_argument('--width', type=float, default=20, help='Total depth in meters')
    p.add_argument('--path-width', type=float, default=2, help='Flat central path width in meters')
    p.add_argument('--height', type=float, default=0.6, help='Maximum shoulder elevation in meters')
    p.add_argument('--step', type=float, default=0.25, help='Maximum mesh grid spacing in meters')
    p.add_argument('--seed', type=int, default=42)
    p.add_argument('--texture-size', type=int, choices=(512, 1024, 2048, 4096), default=2048)
    p.add_argument('--repeat-length', type=float, default=12.5, help='Texture repeat distance along X in meters')
    from config.paths import workspace_path
    p.add_argument('-o', '--output', type=Path, default=workspace_path()/'generated/terrain.glb')
    p.add_argument('--blender', help='Blender executable (or BLENDER_BIN)')
    p.add_argument('--overwrite', action='store_true')
    a = p.parse_args()
    vals = (a.length, a.width, a.path_width, a.height, a.step, a.repeat_length)
    if not all(math.isfinite(v) for v in vals):
        p.error('Dimensions must be finite.')
    if not (a.length > 0 and 0 < a.path_width < a.width and a.height >= 0 and a.step > 0 and a.repeat_length > 0):
        p.error('Use positive dimensions, 0 < path-width < width, and height >= 0.')
    if a.seed < 0:
        p.error('Seed must be nonnegative.')
    nx = math.ceil(a.length / a.step)
    ny = math.ceil(a.path_width / a.step) + 2 * math.ceil((a.width-a.path_width)/2/a.step)
    if nx * ny > 500_000:
        p.error('Grid too dense (over one million triangles). Increase --step.')
    a.output = a.output.expanduser().resolve()
    if a.output.suffix.lower() != '.glb':
        p.error('Output must end in .glb.')
    if a.output.exists() and not a.overwrite:
        p.error(f'{a.output} exists. Use --overwrite or -o another.glb.')
    return a


def find_blender(explicit):
    candidate = explicit or os.environ.get('BLENDER_BIN')
    for item in ([candidate] if candidate else ['blender', '/snap/bin/blender', '/usr/bin/blender', '/usr/local/bin/blender']):
        found = shutil.which(os.path.expanduser(item))
        if found:
            return found
    raise SystemExit('Blender not found. Use --blender /path/to/blender.')


def smoothstep(t):
    import numpy as np
    t = np.clip(t, 0, 1)
    return t * t * (3 - 2 * t)


def noise(nx, ny, cx, cy, rng):
    """Smooth, periodic 2D value noise; result shape (ny, nx)."""
    import numpy as np
    grid = rng.random((cy, cx), dtype=np.float32)
    x = np.arange(nx, dtype=np.float32) * (cx / nx)
    y = np.arange(ny, dtype=np.float32) * (cy / ny)
    ix, iy = x.astype(np.int32), y.astype(np.int32)
    tx, ty = smoothstep(x - ix).astype(np.float32), smoothstep(y - iy).astype(np.float32)
    x0, x1 = ix % cx, (ix + 1) % cx
    y0, y1 = iy % cy, (iy + 1) % cy
    lo = grid[y0[:, None], x0] * (1-tx) + grid[y0[:, None], x1] * tx
    hi = grid[y1[:, None], x0] * (1-tx) + grid[y1[:, None], x1] * tx
    return (lo * (1-ty[:, None]) + hi * ty[:, None]).astype(np.float32)


def terrain_geometry(c):
    """Build a grid with vertices exactly on both flat path boundaries."""
    import numpy as np
    length, width, path, step = (c[k] for k in ('length', 'width', 'path_width', 'step'))
    nx = math.ceil(length/step)
    inner = math.ceil(path/step)
    outer = math.ceil((width-path)/2/step)
    x = np.linspace(-length/2, length/2, nx+1, dtype=np.float32)
    y = np.concatenate((np.linspace(-width/2, -path/2, outer+1)[:-1],
                        np.linspace(-path/2, path/2, inner+1),
                        np.linspace(path/2, width/2, outer+1)[1:])).astype(np.float32)
    xx, yy = np.meshgrid(x, y)
    rng = np.random.default_rng(c['seed'])
    large = noise(len(x), len(y), max(2, round(length/12)), max(2, round(width/6)), rng)
    small = noise(len(x), len(y), max(2, round(length/3)), max(2, round(width/2)), rng)
    shoulder = smoothstep((np.abs(yy)-path/2) / min(3.5, (width-path)/2))
    # Mostly low mounds, smoothly blended into the flat walking strip.
    z = c['height'] * shoulder * (0.70*large + 0.30*small)
    vertices = np.stack((xx, yy, z), axis=-1).reshape(-1, 3)
    uv = np.stack(((xx+length/2)/c['repeat_length'], (yy+width/2)/width), axis=-1).reshape(-1, 2)
    # Quads face upwards; Blender triangulates them on export.
    ids = np.arange(vertices.shape[0], dtype=np.int32).reshape(len(y), len(x))
    faces = np.stack((ids[:-1,:-1], ids[:-1,1:], ids[1:,1:], ids[1:,:-1]), axis=-1).reshape(-1,4)
    return vertices, faces, uv


def forest_textures(c):
    """Generate a seamless X-repeat forest floor: sRGB albedo and tangent normal.

    This is a procedural starter texture, not a photographic scan. No baked shadows.
    """
    import numpy as np
    n = c['texture_size']
    rng = np.random.default_rng(c['seed'] + 1)
    repeat, width = c['repeat_length'], c['width']
    def field(scale):
        return noise(n, n, max(2, min(n, round(repeat/scale))),
                     max(2, min(n, round(width/scale))), rng)
    broad = field(2.0)
    patch = field(0.45)
    detail = field(0.075)
    grain = field(0.018)
    fine = rng.random((n,n), dtype=np.float32)
    y = ((np.arange(n, dtype=np.float32)+0.5)/n - 0.5)*width
    edge = (np.abs(y[:,None]) - c['path_width']/2) + (broad-0.5)*0.35
    forest = smoothstep(edge/0.65)
    moss = forest * smoothstep((0.65*broad + 0.35*patch - 0.33)/0.40) * 0.8
    soil = np.array([0.36, 0.285, 0.205], dtype=np.float32)
    green = np.array([0.27, 0.315, 0.175], dtype=np.float32)
    rgb = soil + moss[...,None]*(green-soil)
    variation = 0.70 + 0.26*broad + 0.28*patch + 0.18*detail + 0.13*grain + 0.06*(fine-0.5)
    rgb *= variation[...,None]
    # Small ochre litter patches and pale mineral grains, mostly off the path.
    litter = forest * smoothstep((detail-0.72)/0.23) * (0.4+0.6*patch)
    rgb += litter[...,None]*np.array([0.13, 0.075, 0.025], dtype=np.float32)
    stones = smoothstep((grain-0.84)/0.13)*(0.12+0.30*(1-forest))
    rgb += stones[...,None]*np.array([0.13, 0.13, 0.12], dtype=np.float32)
    albedo = np.rint(np.clip(rgb,0,1)*255).astype(np.uint8)
    # Low-amplitude physical surface relief in meters, converted to a normal map.
    relief = 0.005*patch + 0.0025*detail + 0.0006*grain + 0.0015*litter
    dx = (np.roll(relief,-1,axis=1)-np.roll(relief,1,axis=1))/(2*repeat/n)
    dy = (np.roll(relief,-1,axis=0)-np.roll(relief,1,axis=0))/(2*width/n)
    normal = np.stack((-dx,-dy,np.ones_like(dx)),axis=-1)
    normal /= np.linalg.norm(normal,axis=-1,keepdims=True)
    normal = np.rint((normal*0.5+0.5)*255).astype(np.uint8)
    return albedo, normal


def write_png(path, pixels):
    """Write RGB PNG; array row zero corresponds to UV v=0 (bottom)."""
    h,w,channels = pixels.shape
    assert channels == 3 and pixels.dtype.name == 'uint8'
    def chunk(tag,data):
        return struct.pack('>I',len(data))+tag+data+struct.pack('>I',zlib.crc32(tag+data)&0xffffffff)
    # PNG rows run from top to bottom, unlike Blender UV coordinates.
    data = b''.join(b'\x00'+row.tobytes() for row in pixels[::-1])
    Path(path).write_bytes(b'\x89PNG\r\n\x1a\n' +
        chunk(b'IHDR', struct.pack('>IIBBBBB',w,h,8,2,0,0,0)) +
        chunk(b'IDAT',zlib.compress(data,6)) + chunk(b'IEND',b''))


def worker(config):
    import bpy
    import numpy as np
    c = json.loads(Path(config).read_text())
    bpy.ops.wm.read_factory_settings(use_empty=True)
    verts, faces, uv = terrain_geometry(c)
    mesh = bpy.data.meshes.new('ForestTerrain')
    mesh.from_pydata(verts.tolist(), [], faces.tolist())
    mesh.update()
    obj = bpy.data.objects.new('ForestTerrain', mesh)
    bpy.context.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    mesh.polygons.foreach_set('use_smooth', np.ones(len(faces), dtype=np.bool_))
    layer = mesh.uv_layers.new(name='UVMap')
    loop_vertices = np.empty(len(mesh.loops), dtype=np.int32)
    mesh.loops.foreach_get('vertex_index', loop_vertices)
    uv_values = np.ascontiguousarray(uv[loop_vertices], dtype=np.float32).ravel()
    if hasattr(layer, 'uv'):
        layer.uv.foreach_set('vector', uv_values)
    else:
        layer.data.foreach_set('uv', uv_values)
    print(f'Mesh: {len(verts):,} vertices, {2*len(faces):,} triangles', flush=True)
    print('Generating forest floor textures...', flush=True)
    albedo, normal = forest_textures(c)
    folder = Path(config).parent
    mat = bpy.data.materials.new('ForestFloor')
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    bsdf = nodes.get('Principled BSDF')
    bsdf.inputs['Roughness'].default_value = 0.92
    bsdf.inputs['Metallic'].default_value = 0.0
    uv_node = nodes.new('ShaderNodeUVMap')
    uv_node.uv_map = layer.name
    for name, pixels, space in [('forest_albedo', albedo, 'sRGB'), ('forest_normal', normal, 'Non-Color')]:
        file = folder / (name+'.png')
        write_png(file, pixels)
        image = bpy.data.images.load(str(file))
        image.colorspace_settings.name = space
        image.pack()
        tex = nodes.new('ShaderNodeTexImage')
        tex.image, tex.extension = image, 'REPEAT'
        links.new(uv_node.outputs['UV'],tex.inputs['Vector'])
        if name.endswith('albedo'):
            links.new(tex.outputs['Color'],bsdf.inputs['Base Color'])
        else:
            norm = nodes.new('ShaderNodeNormalMap')
            norm.inputs['Strength'].default_value = 0.8
            norm.uv_map = layer.name
            links.new(tex.outputs['Color'],norm.inputs['Color'])
            links.new(norm.outputs['Normal'],bsdf.inputs['Normal'])
    obj.data.materials.append(mat)
    print('Exporting GLB...', flush=True)
    result = bpy.ops.export_scene.gltf(filepath=c['staged'], export_format='GLB',
                                      export_yup=True, use_selection=True, export_animations=False,
                                      export_tangents=True)
    if 'FINISHED' not in result:
        raise RuntimeError(f'GLB export failed: {result}')


def validate_glb(file):
    """Reject missing geometry, embedded textures or material links."""
    with Path(file).open('rb') as f:
        magic, version, size = struct.unpack('<4sII',f.read(12))
        length, tag = struct.unpack('<I4s',f.read(8))
        if magic != b'glTF' or version != 2 or size != Path(file).stat().st_size or tag != b'JSON':
            raise ValueError('Invalid GLB header')
        doc = json.loads(f.read(length))
    triangles = sum(doc['accessors'][p['indices']]['count']//3
                    for m in doc.get('meshes',[]) for p in m['primitives'] if p.get('mode',4)==4)
    images = doc.get('images',[])
    mats = doc.get('materials',[])
    if not triangles or len(images)<2 or not all('bufferView' in i for i in images):
        raise ValueError('GLB lacks geometry or embedded textures')
    if not any('baseColorTexture' in m.get('pbrMetallicRoughness',{}) and 'normalTexture' in m for m in mats):
        raise ValueError('GLB lacks material texture links')
    return triangles, len(images)


def main():
    a = arguments()
    blender = find_blender(a.blender)
    a.output.parent.mkdir(parents=True,exist_ok=True)
    print(f'Blender: {blender}\nTerrain: {a.length:g} x {a.width:g} m; path: {a.path_width:g} m; seed: {a.seed}\nOutput: {a.output}',flush=True)
    # Stage files in the destination folder (also suitable for Blender's Snap sandbox).
    with tempfile.TemporaryDirectory(prefix='terrain_',dir=a.output.parent) as td:
        staged, config = Path(td)/'terrain.glb', Path(td)/'config.json'
        c = vars(a).copy()
        c['output'], c['staged'] = str(a.output), str(staged)
        config.write_text(json.dumps(c))
        cmd = [blender,'--background','--factory-startup','--python-exit-code','1',
               '--python',str(Path(__file__).resolve()),'--','--worker',str(config)]
        subprocess.run(cmd,check=True)
        triangles, images = validate_glb(staged)
        if a.output.exists() and not a.overwrite:
            raise SystemExit('Output appeared during export; refusing to overwrite.')
        os.replace(staged,a.output)
    print(f'Saved: {a.output} ({a.output.stat().st_size/1024**2:.1f} MiB)')
    print(f'{triangles:,} triangles; {images} embedded textures')
    print('Godot: origin at path center; X = travel, Y = up, Z = depth.')
    print(f'Walking surface: Y=0, X in [{-a.length/2:g}, {a.length/2:g}], Z in [{-a.path_width/2:g}, {a.path_width/2:g}].')
    print('Add collision in Godot (a flat box for the central path is sufficient).')


if __name__ == '__main__':
    if '--' in sys.argv and sys.argv[sys.argv.index('--')+1:sys.argv.index('--')+2] == ['--worker']:
        worker(sys.argv[sys.argv.index('--')+2])
    else:
        try:
            main()
        except (subprocess.CalledProcessError, OSError, ValueError) as exc:
            raise SystemExit(f'Terrain generation failed: {exc}') from exc
