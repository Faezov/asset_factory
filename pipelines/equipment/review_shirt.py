#!/usr/bin/env python3
"""Compare shirt visibility through walk, running and three arm poses, and optionally build an equipped body."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile
from shared.files import digest, record

from config.paths import CONDA_ROOT, workspace_path

ROOT=workspace_path()
WORKERS = Path(__file__).with_name('equipment_builder')


def recipe(scene,running,character,garment,mask):
    files=[scene,running,WORKERS/'capture_shirt.py',WORKERS/'visibility.py',Path(__file__)]
    if mask:files.extend([character,garment,WORKERS/'body_variant.py',WORKERS/'mask_scene.py'])
    return {'inputs':{p.name:digest(p) for p in files},'mask':mask}


def finish_mask(scene,character,garment,tmp,out,analysis_python,blender):
    stats=json.loads((out/'mask.json').read_text())
    faults=['lost_silhouette_pixels','new_exposed_skin_pixels','new_trousers_pixels']
    if any(stats[k] for k in faults):
        raise ValueError(f'Body mask exposed unintended pixels: {stats}')
    body_file=out/'body_when_equipped.glb'
    # Build into the scratch directory. Failed workers leave the last validated products intact.
    subprocess.run([analysis_python,WORKERS/'body_variant.py',character,garment,tmp/'mapping.npz',
                    tmp/'variant.glb',tmp/'body_variant.json'],check=True)
    subprocess.run([blender,'-b','--factory-startup','--python-exit-code','1','-P',WORKERS/'mask_scene.py',
                    '--',scene,out/'hidden_faces.npy',tmp/'equipped.blend'],check=True)
    (tmp/'variant.glb').replace(body_file)
    (tmp/'body_variant.json').replace(out/'body_variant.json')
    (tmp/'equipped.blend').replace(out/'equipped.blend')


def run_review(scene,running,out,analysis_python,blender='blender',character=None,garment=None):
    mask=character is not None
    spec=recipe(scene,running,character,garment,mask)
    out.mkdir(parents=True,exist_ok=True)
    receipt=out/'review.json'
    if receipt.is_file():
        old=json.loads(receipt.read_text())
        if old['recipe']==spec and all((out/n).is_file() and digest(out/n)==v for n,v in old['outputs'].items()):
            return
    required=['visibility.json']
    with tempfile.TemporaryDirectory(dir=out) as scratch:
        tmp=Path(scratch)
        args=['--mask'] if mask else []
        subprocess.run([blender,'-b','--factory-startup','--python-exit-code','1','-P',WORKERS/'capture_shirt.py',
                        '--',scene,running,tmp,*args],check=True)
        subprocess.run([analysis_python,WORKERS/'visibility.py',tmp,out],check=True)
        if mask:
            finish_mask(scene,character,garment,tmp,out,analysis_python,blender)
            required+=['body_when_equipped.glb','body_variant.json','equipped.blend','hidden_faces.npy','mask.json','masked/visibility.json']
    record(receipt,dict(recipe=spec,outputs={n:digest(out/n) for n in required}))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scene',type=Path)
    parser.add_argument('--running',type=Path,default=ROOT/'animations/running.fbx')
    parser.add_argument('-o','--output',type=Path,required=True)
    parser.add_argument('--analysis-python',type=Path,default=CONDA_ROOT/'envs/mia/bin/python')
    parser.add_argument('--character',type=Path,help='Canonical GLB for optional body masking')
    parser.add_argument('--garment',type=Path,help='Opaque shirt GLB paired with --character')
    args=parser.parse_args()
    if bool(args.character)!=bool(args.garment):parser.error('Specify both --character and --garment to build a mask')
    run_review(args.scene.resolve(),args.running.resolve(),args.output.resolve(),args.analysis_python,
               character=args.character,garment=args.garment)


if __name__=='__main__':main()
