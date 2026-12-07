"""Repair a Pixal3D base-colour atlas using calibrated local regions in mesh and photo coordinates."""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile

import numpy as np
from PIL import Image
from numba import njit
from scipy import ndimage
from scipy.spatial import cKDTree
from shared.character_glb import Glb
from pipelines.characters.finish_character import single_material

@njit
def positions_on_atlas(p,uv,faces,size):
    """Interpolate original 3D position at covered texel centers, using GLB UV convention."""
    coords=uv*size-.5
    result=np.zeros((size,size,3),np.float32)
    valid=np.zeros((size,size),np.bool_)
    for face in faces:
        a,b,c=coords[face]
        u,v=b-a,c-a
        det=u[0]*v[1]-u[1]*v[0]
        if abs(det)<1e-10: continue
        for iy in range(max(0,int(np.ceil(min(a[1],b[1],c[1])))),min(size,int(np.floor(max(a[1],b[1],c[1])))+1)):
            for ix in range(max(0,int(np.ceil(min(a[0],b[0],c[0])))),min(size,int(np.floor(max(a[0],b[0],c[0])))+1)):
                sx,sy=ix-a[0],iy-a[1]
                t=(sx*v[1]-sy*v[0])/det
                w=(sy*u[0]-sx*u[1])/det
                if min(t,w,1-t-w)>=-1e-6:
                    for j in range(3):
                        result[iy,ix,j]=p[face[0],j]*(1-t-w)+p[face[1],j]*t+p[face[2],j]*w
                    valid[iy,ix]=True
    return result,valid

def smooth(x):
    t=np.clip(x,0,1)
    return t*t*(3-2*t)

def repair(source, reference, profile):
    for key, path in [('source_sha256', source), ('reference_sha256', reference)]:
        if key in profile and hashlib.sha256(path.read_bytes()).hexdigest() != profile[key]:
            raise ValueError(f'{path} does not match the calibrated {key}')
    src = Glb(source)
    base = single_material(src)
    if src.doc['materials'][0].get('alphaMode', 'OPAQUE') != 'OPAQUE':
        raise ValueError('RGB atlas correction requires an opaque source material')
    primitives = src.doc['meshes'][0]['primitives']
    if len(primitives) != 1 or primitives[0].get('mode', 4) != 4:
        raise ValueError('Atlas calibration requires one indexed triangle primitive')
    prim = primitives[0]
    p, uv = [src.arr(prim['attributes'][k]) for k in ('POSITION', 'TEXCOORD_0')]
    image = np.array(src.img(base))
    if image.shape[0] != image.shape[1] or uv.min() < 0 or uv.max() > 1:
        raise ValueError('Expected a square texture atlas with UV0 in the unit square')
    out = image.copy()
    xyz, valid = positions_on_atlas(p, uv, src.arr(prim['indices']).reshape(-1, 3), len(image))
    x, y, z = xyz.transpose(2, 0, 1)
    with Image.open(reference) as photo:
        if list(photo.size) != profile['reference_size']:
            raise ValueError('Reference dimensions differ from the pixel calibration')
        photo = np.asarray(photo.convert('RGB'))

    for region in profile['frontal_regions']:
        cx, cy = region['center']
        rx, ry = region['radii']
        radius = np.sqrt(((abs(x)-cx)/rx)**2 + ((y-cy)/ry)**2)
        area = smooth((1-radius)/region['feather']) * (z > region['min_z'])
        iy, ix = np.nonzero((area > 0) & valid)
        sx, sy = x[iy, ix], y[iy, ix]
        px = region['x_origin'] + np.sign(sx)*(region['x_offset'] + region['x_scale']*(abs(sx)-region['x_anchor']))
        py = region['y_origin'] - region['y_scale']*(sy-region['y_anchor'])
        sampled = np.column_stack([ndimage.map_coordinates(photo[:, :, c], [py, px], order=1, mode='nearest')
                                   for c in range(3)]).astype(float)
        alpha = area[iy, ix]
        old = image[iy, ix].astype(float)
        ring = (alpha < .65) & (old[:, 0] > 80) & (sampled[:, 0] > 65)
        if not np.any(ring):
            raise ValueError(f"No calibrated colour-matching rim for {region['name']}")
        gain = np.median(old[ring] / np.maximum(sampled[ring], 1), axis=0)
        out[iy, ix] = np.clip(old + (sampled*gain-old)*alpha[:, None], 0, 255).round().astype(np.uint8)

    limb = np.zeros_like(valid)
    for region in profile.get('limb_regions', []):
        limb |= ((abs(x) > region.get('min_abs_x', -np.inf)) &
                 (y > region.get('min_y', -np.inf)) & (y < region.get('max_y', np.inf)))
    if limb.any():
        clean_red = profile['clean_red']
        red = image[:, :, 0]
        dark = valid & limb & (red < profile['dark_red'])
        py, px = np.nonzero(valid & limb & (red > clean_red))
        if dark.any():
            py, px = py[::4], px[::4]
            if len(py) < 12:
                raise ValueError('Insufficient intact donor skin in the calibrated regions')
            iy, ix = np.nonzero(valid & limb & (red < clean_red))
            near = cKDTree(xyz[dark][::6]).query(xyz[iy, ix], workers=4)[0] < profile['fill_distance']
            iy, ix = iy[near], ix[near]
            d, j = cKDTree(xyz[py, px]).query(xyz[iy, ix], k=12, workers=4)
            weights = 1/np.maximum(d, profile['distance_floor'])**2
            rgb = (weights[:, :, None]*image[py[j], px[j]]).sum(1)/weights.sum(1)[:, None]
            alpha = smooth((clean_red-red[iy, ix].astype(float))/profile['red_feather'])
            out[iy, ix] = np.rint(out[iy, ix]*(1-alpha[:, None]) + rgb*alpha[:, None]).astype(np.uint8)

    changed = valid & np.any(out != image, axis=2)
    distance, index = ndimage.distance_transform_edt(~valid, return_indices=True)
    pad = (~valid) & (distance <= profile['padding_texels']) & changed[tuple(index)]
    out[pad] = out[index[0][pad], index[1][pad]]
    return Image.fromarray(out), dict(changed_atlas_pct=100*float(np.mean(np.any(out != image, axis=2))),
                                     changed_covered_pct=100*float(changed.sum()/valid.sum()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('source', 'reference', 'profile', 'output'):
        parser.add_argument('--'+key, type=Path, required=True)
    parser.add_argument('--metrics', type=Path)
    args = parser.parse_args()
    if args.output.suffix.lower() != '.png' or args.output.exists() or (args.metrics and
            (args.metrics.exists() or args.metrics.resolve() == args.output.resolve())):
        parser.error('Choose unused, distinct output paths and a PNG image destination')
    result, metrics = repair(args.source, args.reference, json.loads(args.profile.read_text()))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.output.parent) as work:
        staged = Path(work)/'repaired.png'
        result.save(staged)
        if args.metrics:
            args.metrics.parent.mkdir(parents=True, exist_ok=True)
            with args.metrics.open('x') as stream:
                json.dump(metrics, stream, indent=2)
        try:
            args.output.hardlink_to(staged)
        except OSError:
            if args.metrics:
                args.metrics.unlink()
            raise
    print(json.dumps(metrics))


if __name__ == '__main__':
    main()
