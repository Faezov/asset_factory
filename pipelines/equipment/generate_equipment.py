#!/usr/bin/env python3
"""Build a removable sleeveless leather vest from a Mixamo-style rest torso."""
import argparse
import os
import json
from pathlib import Path
import subprocess

from config.paths import workspace_path

ROOT = workspace_path()
WORKERS = Path(__file__).with_name('procedural_vest')


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('character', type=Path)
    cli.add_argument('--output-dir', type=Path, default=ROOT/'equipment/leather_vest')
    cli.add_argument('--experiment-dir', type=Path, default=ROOT/'experiments/procedural_equipment')
    cli.add_argument('--clearance', type=float, default=.010, help='Target inner clearance in metres')
    cli.add_argument('--thickness', type=float, default=.004, help='Shell thickness in metres')
    cli.add_argument('--blender', default=os.environ.get('BLENDER_BIN','blender'))
    a=cli.parse_args()
    character=a.character.resolve()
    out,review=a.output_dir.resolve(),a.experiment_dir.resolve()
    if not character.is_file() or character.suffix.lower()!='.glb':
        cli.error('Provide an existing animated character GLB')
    if not (0<a.clearance<.1 and 0<a.thickness<.05):
        cli.error('Expected positive clearance below 0.1 m and thickness below 0.05 m')
    for f in (out/'vest.blend',out/'vest.glb',review/'dressed_character.blend',review/'metrics.json',review/'preview.jpg'):
        if f.exists(): cli.error(f'Choose a fresh destination. {f} exists.')
    from pipelines.equipment.procedural_vest.leather import textures
    out.mkdir(parents=True,exist_ok=True)
    review.mkdir(parents=True,exist_ok=True)
    maps=review/'maps'
    maps.mkdir(exist_ok=True)
    textures(maps)
    cmd=[a.blender,'-b','--factory-startup','--python-exit-code','1','-P']
    subprocess.run([*cmd,str(WORKERS/'mesh.py'),'--',str(character),str(out),str(review),
                    str(a.clearance),str(a.thickness)],check=True)
    subprocess.run([*cmd,str(WORKERS/'review.py'),'--',str(character),str(out),str(review)],check=True)
    make_sheet(review)
    metrics=json.loads((review/'metrics.json').read_text())
    walk=[item for key,item in metrics['frames'].items() if key!='rest']
    with (review/'progress.md').open('a') as log:
        log.write(f"Validated {len(walk)} walking frames and {metrics['triangles']:,} garment triangles. "
                  f"Worst sampled outer contact was {max(f['outer']['inside_pct'] for f in walk):.3f}%. "
                  "Six views are in preview.jpg. Per-frame measurements and the reimport check are in metrics.json.\n")


def make_sheet(review):
    from PIL import Image, ImageDraw
    tags=['front','side','back','quarter','walk_front','walk_quarter']
    sheet=Image.new('RGB',(3*460,2*492),'#24262a')
    d=ImageDraw.Draw(sheet)
    for i,name in enumerate(tags):
        with Image.open(review/(name+'.png')) as im:
            sheet.paste(im.convert('RGB').resize((460,460), Image.Resampling.LANCZOS),(i%3*460,i//3*492+32))
        d.text((i%3*460+12,i//3*492+9),name.replace('_',' ').upper(),fill='white')
    sheet.save(review/'preview.jpg',quality=94)


if __name__=='__main__':
    main()
