#!/usr/bin/env python3
"""Generate or import an equipment reference, fit it to a character, and validate the removable GLB."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from PIL import Image, ImageDraw
from shared.process import run
from shared.files import digest, record, read
from pipelines.equipment.equipment_builder.slots import GARMENTS
from pipelines.characters.finish_character import restore,verify_payloads

from config.paths import APP_ROOT, CONDA_ROOT, pixal_workflow, workspace_path

ROOT=workspace_path()
WORKERS = Path(__file__).with_name('equipment_builder')


def working_directory(output):
    output = output.expanduser().resolve()
    library = ROOT / 'equipment'
    if output.is_relative_to(library):
        return ROOT / 'experiments/equipment' / output.relative_to(library).with_suffix('')
    return output.parent / (output.stem + '.work')


def checkpoint(work,message):
    with (work/'progress.md').open('a') as f:f.write(message+'\n')


def image_source(image,work):
    image_hash=digest(image)
    workflow_hash=digest(pixal_workflow())
    cache=ROOT/'generated/equipment_sources'/(image_hash+'_'+workflow_hash)
    cache.mkdir(parents=True,exist_ok=True)
    with (cache/'build.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        manifest=cache/'source.json'
        if manifest.exists():
            info=read(manifest);source=ROOT/info['generated']
            if source.is_file() and digest(source)==info['source_sha256']:
                return source,info
        # Import a legacy checkpoint when this work directory already holds its provenance.
        known=work/'source.json'
        if known.exists():
            info=read(known);source=ROOT/info.get('generated','')
            if (info.get('input_sha256')==image_hash and info.get('workflow_sha256')==workflow_hash
                    and source.is_file() and digest(source)==info.get('source_sha256')):
                record(manifest,info);return source,info
        files=run('generate3d.py',image,capture=True)
        if len(files)!=1:raise RuntimeError('Expected exactly one saved Pixal3D garment')
        source=files[0]
        info=dict(input_sha256=image_hash,workflow_sha256=workflow_hash,source_sha256=digest(source),
                  generated=str(source.relative_to(ROOT)))
        record(manifest,info)
        return source,info


def sheet(directory,files,output):
    cols=4
    size=330
    canvas=Image.new('RGB',(size*cols,(size+26)*((len(files)+cols-1)//cols)),'#292b2d')
    draw=ImageDraw.Draw(canvas)
    for i,file in enumerate(files):
        x=i%cols*size;y=i//cols*(size+26)
        with Image.open(directory/(file+'.png')) as im:canvas.paste(im.convert('RGB').resize((size,size),Image.Resampling.LANCZOS),(x,y+26))
        draw.text((x+8,y+7),file.replace('_',' '),fill='white')
    canvas.save(output,quality=94)


def score(metrics):
    frames=metrics['frames']
    return (max(f['inside_pct'] for f in frames.values())+
            .3*max(f['crossed_triangles'] for f in frames.values())/metrics['triangles']*100)


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('source',type=Path)
    cli.add_argument('--character',type=Path,required=True)
    cli.add_argument('--slot',choices=GARMENTS,required=True)
    cli.add_argument('--triangles',type=int,default=18000)
    cli.add_argument('--clearance',type=float,default=.010,help='Requested rest-body clearance in metres')
    cli.add_argument('-o','--output',type=Path,required=True)
    cli.add_argument('--work-dir',type=Path,help='Checkpoint directory, default mirrors the library output path under experiments/equipment')
    cli.add_argument('--method',choices=('auto','direct','template','cage'),default='auto')
    cli.add_argument('--body-mask',action='store_true',help='Build and validate a reversible opaque-shirt body mesh variant')
    cli.add_argument('--godot-check',action='store_true',help='Render the cage shirt over the supplied trousers and verify equipment toggling in Godot')
    cli.add_argument('--running',type=Path,default=ROOT/'animations/running.fbx',help='Held-out running animation for shirt cage validation')
    cli.add_argument('--analysis-python',type=Path,default=CONDA_ROOT/'envs/mia/bin/python')
    cli.add_argument('--source-glb',type=Path,help='Use this archived Pixal3D result with the input image')
    cli.add_argument('--trousers',type=Path,help='Skinned lower garment to wear underneath a torso item')
    cli.add_argument('--yaw',type=float,default=0,help='Additional source rotation in degrees about its detected up axis')
    group=cli.add_mutually_exclusive_group()
    group.add_argument('--vest',type=Path)
    group.add_argument('--no-vest',action='store_true')
    cli.add_argument('--blender',default=os.environ.get('BLENDER_BIN','blender'))
    args=cli.parse_args()
    out=args.output.expanduser().resolve();source=args.source.expanduser().resolve()
    character=args.character.expanduser().resolve()
    vest = args.vest or (ROOT/'equipment/leather_vest/vest.glb' if args.slot=='legs' and not args.no_vest else None)
    vest = vest.expanduser().resolve() if vest else None
    trousers = args.trousers.expanduser().resolve() if args.trousers else None
    if args.godot_check and (args.method!='cage' or not trousers):cli.error('--godot-check requires a cage shirt and --trousers')
    if args.body_mask and args.method!='cage':cli.error('--body-mask requires --slot torso --method cage')
    if args.method=='cage' and (not args.running.is_file() or not args.analysis_python.is_file()):cli.error('Missing running FBX or analysis Python')
    if args.method=='cage' and args.slot!='torso': cli.error('The shirt cage requires --slot torso')
    if args.slot=='legs' and trousers: cli.error('--trousers layers a torso garment')
    if args.slot=='torso' and (vest or args.method=='template'): cli.error('Supported torso methods are direct and cage, optionally over trousers')
    if trousers and not trousers.is_file(): cli.error('Missing trousers GLB')
    if args.source_glb and (source.suffix.lower()=='.glb' or args.source_glb.suffix.lower()!='.glb' or not args.source_glb.is_file()):
        cli.error('--source-glb requires an image input and an existing garment GLB')
    if not source.is_file() or source.suffix.lower() not in ('.png','.jpg','.jpeg','.webp','.glb'):cli.error('Expected an image or an existing GLB')
    if not character.is_file() or (vest and not vest.is_file()):cli.error('Missing character or vest GLB')
    if out.suffix.lower()!='.glb' or out.exists():cli.error('Choose an unused .glb output path')
    if args.triangles<800 or not .0001<=args.clearance<=.08:cli.error('Expected at least 800 triangles and 0.0001–0.08 m clearance')
    work=(args.work_dir or working_directory(out)).resolve()
    work.mkdir(parents=True,exist_ok=True)
    with (work/'build.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if source.suffix.lower()=='.glb':
            raw=source;info=dict(source_sha256=digest(raw),generated=str(raw))
        elif args.source_glb:
            raw=args.source_glb.resolve()
            info=dict(input_sha256=digest(source),source_sha256=digest(raw),generated=str(raw),provenance='User-specified archived mesh')
        else:raw,info=image_source(source,work)
        pinned=work/'source.glb'
        if pinned.exists() and digest(pinned)!=info['source_sha256']:
            cli.error('This working directory holds a different source. Choose another --work-dir.')
        if not pinned.exists():shutil.copy2(raw,pinned)
        if not (work/'source.json').exists():record(work/'source.json',info)
        checkpoint(work,f"Retained source GLB {info['source_sha256']}.")
        run_blender=[args.blender,'-b','--factory-startup','--python-exit-code','1','-P']
        def worker(name,*params):
            subprocess.run([*run_blender,str(WORKERS/(name+'.py')),'--',*map(str,params)],cwd=APP_ROOT,check=True)
        prep=dict(source=info['source_sha256'],triangles=args.triangles,yaw=args.yaw)
        if args.slot=='torso': prep['slot']=args.slot
        key=hashlib.sha256(json.dumps(prep,sort_keys=True).encode()).hexdigest()[:12]
        cache=work/('proxy_'+key);cache.mkdir(exist_ok=True)
        if not (cache/'source_proxy.blend').exists():
            worker('source',pinned,cache,args.triangles,args.yaw,args.slot)
        if not (cache/'preview.jpg').exists():
            sheet(cache,['source_'+v for v in ('front','side','back','quarter')],cache/'preview.jpg')
            record(cache/'recipe.json',prep)
        recipe=dict(source=info['source_sha256'],character=digest(character),vest=digest(vest) if vest else None,
                    slot=args.slot,triangles=args.triangles,clearance=args.clearance,yaw=args.yaw,
                    implementation={p.name:digest(p) for p in [Path(__file__),*sorted(WORKERS.glob('*.py'))]})
        if args.method=='cage':
            # Reviews, runtime adapters and publication flags do not change fitted geometry.
            recipe['implementation']={p.name:digest(p) for p in
                [WORKERS/(n+'.py') for n in ('source','fit','common','slots','legs','torso','shirt_repair','shirt_cage')]}
        if trousers: recipe['trousers']=digest(trousers)
        artifact=GARMENTS[args.slot][1]
        run_hash=hashlib.sha256(json.dumps(recipe,sort_keys=True).encode()).hexdigest()[:12]
        def candidate(method):
            folder=work/(method+'_'+run_hash);folder.mkdir(exist_ok=True)
            cfg=dict(work=str(work),candidate=str(folder),proxy=str(cache/'source_proxy.blend'),source=str(pinned),
                     character=str(character),vest=str(vest) if vest else None,method=method,slot=args.slot,
                     triangles=args.triangles,clearance=args.clearance,tailored=True,motion_fit=True)
            if trousers: cfg['trousers']=str(trousers)
            config=folder/'build.json';record(config,cfg);record(folder/'recipe.json',recipe)
            if not (folder/'dressed_character.blend').exists():worker('fit',config)
            glb=folder/artifact
            if not glb.exists():
                if method in ('direct','cage'):
                    restore(pinned,folder/'export.glb',glb,None,None)
                else:shutil.copy2(folder/'export.glb',glb)
            if method in ('direct','cage'):
                record(folder/'material.json',verify_payloads(pinned,folder/'export.glb',glb,None))
            if not (folder/'metrics.json').exists():worker('review',config)
            result=read(folder/'metrics.json')
            if digest(glb)!=result['sha256']:raise ValueError('Checkpoint GLB was modified after validation')
            return folder,result
        method='direct' if args.method=='auto' else args.method
        best,metrics=candidate(method)
        if args.method=='auto' and args.slot=='legs':
            openings=read(best/'fit.json')['source_apertures']
            plugged=any(o['clear_probes']<3 for o in openings.values())
            if plugged or score(metrics)>2.5:
                alt,alternate=candidate('template')
                if plugged or score(alternate)<score(metrics):best,metrics=alt,alternate
        sheet(best,['garment_'+v for v in ('front','side','back','quarter')]+
                   ['outfit_front','outfit_back',*sorted(p.stem for p in best.glob('walk*_quarter.png'))],best/'preview.jpg')
        products={out:best/artifact}
        scene=best/'dressed_character.blend'
        release=dict(output=str(out),candidate=str(best),source=str(pinned),method=read(best/'fit.json')['method'],
                     glb_sha256=metrics['sha256'],scene=str(scene))
        if method=='cage':
            from pipelines.equipment.review_shirt import run_review
            fit=read(best/'fit.json')
            topo=metrics['topology']
            if (min(x['clear_probes'] for x in fit['fitted_apertures'].values())<4 or
                topo['opening_loops']!=4 or topo['nonmanifold_edges'] or topo['branched_boundary'] or topo['inconsistent_winding_edges']):
                checkpoint(work,f"Retained {best.name} for repair. Opening or topology checks failed.")
                cli.exit(2,f'Opening or topology check failed. Inspect {best}/preview.jpg and fit.json\n')
            review=best/('pose_review' if args.body_mask else 'pose_review_unmasked')
            run_review(scene,args.running.resolve(),review,args.analysis_python,args.blender,
                       character if args.body_mask else None,best/artifact if args.body_mask else None)
            release['pose_review']=str(review/'visibility.json')
            if args.body_mask:
                variant=out.with_suffix('.body.glb');manifest=out.with_suffix('.body.json')
                products.update({variant:review/'body_when_equipped.glb',manifest:review/'body_variant.json'})
                release.update(body_variant=str(variant),mask_manifest=str(manifest),scene=str(review/'equipped.blend'))
            textured=review/'textured_poses.json'
            art_recipe={label:digest(path) for label,path in {
                'scene':Path(release['scene']), 'motion':args.running, 'worker':WORKERS/'shirt_pose_views.py',
                'poses':WORKERS/'capture_shirt.py','studio':WORKERS/'common.py'}.items()}
            views=('run_quarter','run_side','raised_quarter','reach_quarter','elbow_quarter')
            if (not textured.exists() or read(textured).get('recipe')!=art_recipe
                    or any(not (review/(v+'.png')).is_file() for v in views)):
                worker('shirt_pose_views',release['scene'],args.running.resolve(),review/'visibility.json',review)
                record(textured,{**read(textured),'recipe':art_recipe})
            if args.godot_check:
                # The Godot snap can read the asset workspace but has its own /tmp.
                with tempfile.TemporaryDirectory(prefix='outfit_godot_', dir=review) as project:
                    for resource in (APP_ROOT/'config/godot/project.godot', WORKERS/'check_outfit.gd', WORKERS/'shirt_mask.gd'):
                        shutil.copy(resource, project)
                    command=['godot4','--rendering-method','gl_compatibility','--audio-driver','Dummy','--resolution','96x96',
                             '--path',project,'--script','res://check_outfit.gd','--',
                             character,trousers,best/artifact,review/'godot.json',review/'godot.png']
                    if args.body_mask:command += [review/'body_when_equipped.glb',review/'body_variant.json']
                    subprocess.run(command,check=True,timeout=120)
                engine=read(review/'godot.json')
                if not engine['shirt_visibility_test'] or engine['skeletons']!=1 or engine['body_mask_toggle']!=args.body_mask:
                    raise ValueError('Godot outfit verification failed')
                release['godot']=str(review/'godot.json')
        # Install sidecars first. A complete garment path is the publication marker.
        out.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=out.parent) as temp:
            for target in [*list(products)[1:],out]:
                src=products[target]
                if target.exists():
                    if target==out or digest(target)!=digest(src):raise FileExistsError(target)
                    continue
                staged=Path(temp)/target.name;shutil.copy2(src,staged)
                target.hardlink_to(staged)
        record(work/'release.json',release)
        checkpoint(work,f"Published {out} from {best.name}.")
        print(json.dumps(release,indent=2))

if __name__=='__main__':main()
