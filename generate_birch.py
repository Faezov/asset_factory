#!/usr/bin/env python3
"""Generate a seeded, textured silver birch GLB for Godot or Blender.
Requires numpy, Pillow and trimesh (already in the asset3d/mia environments).
Usage: python3 generate_birch.py --seed 42 --height 8 -o generated/birch.glb
Coordinates: glTF Y up, trunk base at origin. No collision or wind animation.
"""
import argparse
from pathlib import Path
import math
import numpy as np
from PIL import Image, ImageDraw, ImageFilter
import trimesh
from trimesh.visual.material import PBRMaterial
from trimesh.visual.texture import TextureVisuals


def unit(v):
    return v / max(np.linalg.norm(v), 1e-10)


def bark_image(rng):
    w, h = 512, 1024
    # Fine grain + long vertical, low-frequency colour variation.
    coarse = Image.fromarray(rng.integers(0, 256, (128, 32), dtype=np.uint8)).resize((w, h), Image.Resampling.BILINEAR)
    grain = (np.asarray(coarse, dtype=float) - 127) * .16 + rng.normal(0, 3.5, (h, w))
    rgb = np.clip(np.array([207, 203, 187])[None, None, :] + grain[..., None], 0, 255).astype(np.uint8)
    im = Image.fromarray(rgb, 'RGB')
    d = ImageDraw.Draw(im)
    # Horizontal lenticels, peeling scars, smaller dark fissures.
    for _ in range(1050):
        x, y = int(rng.integers(w)), int(rng.integers(h))
        length = int(rng.integers(3, 38)); thick = int(rng.integers(1, 5))
        shade = int(rng.integers(60, 155))
        for xx in (x-w, x, x+w):
            d.line([(xx, y), (xx+length//3, y+int(rng.integers(-1,2))), (xx+length, y)], fill=(shade,shade-3,shade-9), width=thick)
    for _ in range(45):
        x, y = int(rng.integers(w)), int(rng.integers(h))
        a, b = int(rng.integers(10,65)), int(rng.integers(4,22))
        shade = int(rng.integers(38,85))
        pts = [(-a,0),(-a//2,-b),(0,-b//2),(a,-b//3),(a//2,b),(0,b//2),(-a//3,b)]
        for xx in (x-w,x,x+w):
            d.polygon([(xx+dx,y+dy) for dx,dy in pts], fill=(shade,shade-2,shade-5))
            d.line([(xx-a,y+b+2),(xx+a//2,y+b+3)],fill=(231,226,212),width=2)
    return im.filter(ImageFilter.GaussianBlur(.35))


def leaf_image(rng):
    # Three green variants in one atlas. Geometry defines the leaf silhouette.
    w, h = 384, 128
    data = np.empty((h,w,3), dtype=np.uint8)
    for i, color in enumerate(([81,119,41],[107,140,53],[57,97,35])):
        yy, xx = np.mgrid[0:h,0:128]
        shade = (1 - abs(xx-64)/64)*8 + (yy/h)*5 + rng.normal(0,2,(h,128))
        data[:,i*128:(i+1)*128] = np.clip(np.array(color)[None,None,:]+shade[...,None],0,255)
    im = Image.fromarray(data,'RGB'); d = ImageDraw.Draw(im)
    for i in range(3):
        x = i*128+64
        d.line((x,5,x,123),fill=(145,157,85),width=2)
        for y in (24,40,56,72,88):
            d.line((x,y,x-43,y-18),fill=(119,142,65),width=1)
            d.line((x,y,x+43,y-18),fill=(119,142,65),width=1)
    return im


class Geometry:
    def __init__(self):
        self.v=[]; self.f=[]; self.uv=[]; self.n=[]

    def tube(self, points, radii, sides=8, vscale=1.0):
        points=np.asarray(points); radii=np.asarray(radii)
        start=len(self.v); dist=0.0
        for i,p in enumerate(points):
            tangent=unit(points[min(i+1,len(points)-1)]-points[max(i-1,0)])
            ref=np.array([0.,0.,1.]) if abs(tangent[2])<.9 else np.array([1.,0.,0.])
            a=unit(np.cross(tangent,ref)); b=np.cross(tangent,a)
            if i: dist+=np.linalg.norm(p-points[i-1])
            # Duplicate UV seam; smooth ring normals are explicit.
            for j in range(sides+1):
                t=2*math.pi*j/sides; n=a*math.cos(t)+b*math.sin(t)
                self.v.append(p+radii[i]*n); self.n.append(n); self.uv.append((j/sides,dist*vscale))
        for i in range(len(points)-1):
            for j in range(sides):
                a=start+i*(sides+1)+j; b=a+sides+1
                self.f.extend(((a,a+1,b+1),(a,b+1,b)))

    def leaf(self,p,size,rng):
        # A folded, pointed birch leaf, angled in a random direction.
        axis=unit(rng.normal(size=3)); cross=unit(np.cross(axis,rng.normal(size=3)))
        normal=unit(np.cross(axis,cross)); width=size*rng.uniform(.32,.45)
        coords=[p-axis*size*.45,p-cross*width,p+axis*size*.55,p+cross*width,p+normal*size*.075]
        j=len(self.v); self.v.extend(coords)
        fs=[(0,1,4),(1,2,4),(2,3,4),(3,0,4)]
        # Normals match winding and leaf material is double-sided.
        n=unit(np.cross(coords[1]-coords[0],coords[4]-coords[0]))
        self.n.extend([n]*5); self.f.extend(tuple(j+k for k in f) for f in fs)
        c=int(rng.integers(3)); u=lambda x:(c+.03+.94*x)/3
        self.uv.extend([(u(.5),.03),(u(.03),.46),(u(.5),.97),(u(.97),.46),(u(.5),.5)])

    def mesh(self,material):
        # Build in Z-up coordinates, then convert to standard glTF Y-up.
        v=np.asarray(self.v); n=np.asarray(self.n)
        v=v[:,[0,2,1]]*np.array([1,1,-1]); n=n[:,[0,2,1]]*np.array([1,1,-1])
        return trimesh.Trimesh(vertices=v, faces=np.asarray(self.f), vertex_normals=n,
            visual=TextureVisuals(uv=np.asarray(self.uv), material=material), process=False)


def generate(height, seed, density):
    rng=np.random.default_rng(seed); bark=Geometry(); foliage=Geometry()
    H=height; S=H/8
    z=np.linspace(0,H,25); phase=rng.uniform(0,6.28)
    trunk=np.column_stack((S*.17*(z/H)**1.3*np.sin(z/H*4+phase), S*.24*(z/H)**1.4*np.cos(z/H*3+phase), z))
    radii=S*(.125*(1-z/H)**.85+.006); radii[:3]*=[1.45,1.18,1.05]
    bark.tube(trunk,radii,12,.65/S)
    def at(f):
        return np.array([np.interp(f*H,z,trunk[:,k]) for k in range(3)])
    def cloud(p, count, spread):
        for _ in range(max(1,round(count*density))):
            offset=rng.normal(size=3)*spread*S; offset=np.clip(offset,-spread*S*2,spread*S*2)
            q=p+offset; q[2]=max(q[2],H*.24)
            foliage.leaf(q,rng.uniform(.095,.16)*S,rng)
    # Spiral arrangement avoids an artificial symmetric, conifer-like crown.
    for i,f in enumerate(np.linspace(.29,.92,22)):
        f=float(np.clip(f+rng.uniform(-.02,.02),.27,.95)); a=phase+i*2.39996+rng.uniform(-.35,.35)
        d=np.array([math.cos(a),math.sin(a),0]); side=np.array([-d[1],d[0],0]); base=at(f)
        span=S*(.55+1.65*math.sin(math.pi*(f-.18)/.9))*rng.uniform(.75,1.15)
        rise=min(H*(.99-f),S*rng.uniform(.55,1.45)); curve=rng.uniform(-.3,.3)*S
        t=np.linspace(0,1,7)
        pts=np.array([base+d*span*x+side*curve*x*x+np.array([0,0,rise*x-.22*S*x**3]) for x in t])
        r=S*(.045*(1-f)+.012); bark.tube(pts,r*(1-t)**1.1+.002*S,7,.75/S)
        for k,g in enumerate(np.linspace(.34,.99,6)):
            origin=np.array([np.interp(g,t,pts[:,j]) for j in range(3)])
            sign=(-1)**k; direction=unit(d*.65+side*sign*rng.uniform(.65,1.1))
            L=S*rng.uniform(.45,.9)*(1-.4*g); tip=origin+direction*L+np.array([0,0,S*rng.uniform(.12,.43)])
            mid=(origin+tip)/2+np.array([0,0,.12*S]); bark.tube([origin,mid,tip],[r*.35,r*.16,.0015*S],5,.85/S)
            for q in (0.43,.8,1.):
                p=(1-q)*origin+q*tip
                spr=unit(direction*.4+side*rng.uniform(-1,1)+np.array([0,0,rng.uniform(-.5,.8)]))
                end=p+spr*S*rng.uniform(.19,.36)
                bark.tube([p,end],[.0035*S,.001*S],4,1/S)
                cloud(end,10,.19); cloud(p,4,.12)
        cloud(pts[-1],15,.23)
    # A narrow, irregular crown tip.
    for f in (.91,.95,.98):
        cloud(at(f),30,.20)
    bm=PBRMaterial(name='Birch bark',baseColorTexture=bark_image(rng),metallicFactor=0.,roughnessFactor=.87)
    lm=PBRMaterial(name='Birch leaves',baseColorTexture=leaf_image(rng),metallicFactor=0.,roughnessFactor=.84,doubleSided=True)
    scene=trimesh.Scene()
    scene.add_geometry(bark.mesh(bm),geom_name='Trunk_and_branches',node_name='Trunk_and_branches')
    scene.add_geometry(foliage.mesh(lm),geom_name='Leaves',node_name='Leaves')
    return scene


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--height',type=float,default=8.0,help='Tree height in metres (default 8)')
    p.add_argument('--seed',type=int,default=42)
    p.add_argument('--density',type=float,default=1.,help='Leaf density multiplier (default 1)')
    from config.paths import workspace_path
    p.add_argument('-o','--output',type=Path,default=workspace_path()/'generated'/'birch.glb')
    args=p.parse_args()
    if not 2 <= args.height <= 30 or not .2 <= args.density <= 2: p.error('height must be 2..30; density .2..2')
    scene=generate(args.height,args.seed,args.density)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_bytes(scene.export(file_type='glb'))
    print('Triangles:', sum(len(m.faces) for m in scene.geometry.values()))
    print('Bounds (Y up):',scene.bounds.round(3).tolist())
    print('Saved:',args.output.resolve(), f'({args.output.stat().st_size/1048576:.2f} MiB)')

if __name__=='__main__': main()
