"""Fit one candidate and checkpoint both the outfit and removable skinned mesh."""
from pathlib import Path
import json
import sys
import bpy
import numpy as np
from mathutils import Vector
sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
from pipelines.equipment.equipment_builder.common import load,opt,triangles,tree,attach,bind,skin_weights,clear_surface,export_piece
from pipelines.equipment.equipment_builder.legs import Legs
from pipelines.equipment.equipment_builder.torso import Torso,open_plugs
from pipelines.equipment.equipment_builder.slots import GARMENTS
from pipelines.equipment.procedural_vest.review import edge_ids,length

SLOTS={'legs':Legs,'torso':Torso}


def main(cfg):
    folder=Path(cfg['candidate'])
    folder.mkdir(parents=True,exist_ok=True)
    bpy.ops.wm.open_mainfile(filepath=cfg['proxy'])
    source,=[o for o in bpy.context.scene.objects if o.type=='MESH']
    raw=opt.world_vertices(source);src_faces=triangles(source)
    added=load(cfg['character'])
    body,=[o for o in added if o.type=='MESH']
    rig,=[o for o in added if o.type=='ARMATURE']
    scene=bpy.context.scene
    scene.render.fps=30;rig.data.pose_position='REST';bpy.context.view_layer.update()
    rule=SLOTS[cfg['slot']](body,rig,raw,src_faces,cfg['clearance'],cfg.get('tailored',False))
    shirt=cfg['slot']=='torso'
    if shirt:
        if cfg['method']=='cage':
            from pipelines.equipment.equipment_builder.shirt_repair import prepare
            raw,repair,changed=prepare(source,raw,src_faces,rule)
            if changed:
                rule=Torso(body,rig,raw,triangles(source),cfg['clearance'])
            (folder/'repair.json').write_text(json.dumps(repair,indent=2))
        else:
            raw=open_plugs(source,raw,rule.opening_field(raw,src_faces))
        openings={}
    else: openings=rule.apertures(raw,src_faces)
    if cfg['method']=='template':
        from pipelines.equipment.equipment_builder.appearance import transfer
        raw,faces,uvs=rule.template(cfg['triangles'])
        data=bpy.data.meshes.new('Procedural trouser surface')
        data.from_pydata(raw.tolist(),[],faces);data.update()
        garment=bpy.data.objects.new('Trousers',data);scene.collection.objects.link(garment)
        layer=data.uv_layers.new(name='Trouser pattern')
        for poly,chart in zip(data.polygons,uvs):
            poly.use_smooth=True
            for i,uv in zip(poly.loop_indices,chart):layer.data[i].uv=uv
        transfer(source,garment,folder)
        bpy.data.objects.remove(source,do_unlink=True)
    else:garment=source
    garment.name=GARMENTS[cfg['slot']][0]
    faces=triangles(garment)
    p=rule.map(raw)
    restbody=opt.world_vertices(body)
    vest=attach(cfg['vest'],rig) if cfg.get('vest') else None
    trousers=attach(cfg['trousers'],rig) if cfg.get('trousers') else None
    if trousers: trousers.name='Outfit Trousers'
    cage_audit=None
    if cfg['method']=='cage':
        from pipelines.equipment.equipment_builder.shirt_cage import fit
        names,_=rule.skin_rule(p)
        q,weights,cage_audit=fit(rule,raw,body,rig,trousers,names,folder)
    else:
        skin=tree(restbody,triangles(body))
        q=clear_surface(p,faces,skin,cfg['clearance'])
        if trousers:
            q=rule.over_trousers(q,trousers)
        band=None
        if vest:
            vest.name='Leather Vest'
            if cfg.get('tailored'): q,band=rule.waistband(q,vest)
        names,keep=rule.skin_rule(q)
        weights=skin_weights(body,q,names,keep)
        if cfg.get('smooth_weights',True): weights=rule.soften_skin(q,raw,names,weights)
        if band is not None:
            top=skin_weights(vest,q,names,lambda w:w)
            blend=band[:,None]
            weights=(1-blend)*weights+blend*top
            discard=np.argsort(weights,axis=1)[:,:-4]
            np.put_along_axis(weights,discard,0.,axis=1)
            weights/=weights.sum(1)[:,None]
        if cfg.get('motion_fit'):
            from pipelines.equipment.equipment_builder.motion import correct
            q=correct(q,faces,body,rig,names,weights,cfg['clearance'],articulated=shirt)
        if trousers: q=rule.over_trousers(q,trousers)
    if shirt: openings=rule.apertures(q,faces)
    bind(garment,rig,q,names,weights)
    edges=edge_ids(faces)
    baseline=length(raw,edges);final=length(q,edges)
    good=baseline>np.ptp(raw[:,2])*1e-5
    ratios=final[good]/baseline[good]
    scale=np.median(ratios)
    normalized=ratios/scale
    audit=dict(landmarks=rule.meta,source_apertures=openings,method=cfg['method'],triangles=len(faces),
               fit_distortion=dict(median_global_scale=float(scale),
                   p95_abs_relative_pct=float(np.percentile(abs(normalized-1)*100,95)),
                   p99_abs_relative_pct=float(np.percentile(abs(normalized-1)*100,99))),
               correction_p95_mm=float(np.percentile(np.linalg.norm(q-p,axis=1),95)*1000))
    if cage_audit: audit['control_surface']=cage_audit
    if shirt: audit['fitted_apertures']=audit.pop('source_apertures')
    (folder/'fit.json').write_text(json.dumps(audit,indent=2))
    lo,hi=opt.clip_range(rig);scene.frame_start=round(lo);scene.frame_end=round(hi)
    rig.data.pose_position='POSE';scene.frame_set(scene.frame_start)
    export_piece(garment,rig,folder/'export.glb')
    scene.frame_set(round(lo+.28*(hi-lo)))
    bpy.ops.object.select_all(action='DESELECT')
    garment.select_set(True);bpy.context.view_layer.objects.active=garment
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type=='VIEW_3D':
                space=area.spaces.active;space.overlay.show_overlays=False
                space.shading.type='MATERIAL'
                space.region_3d.view_location=Vector((restbody.max(0)+restbody.min(0))/2)
                space.region_3d.view_distance=np.ptp(restbody[:,2])*1.55
                space.region_3d.view_rotation=Vector((.23,-1,.07)).to_track_quat('Z','Y')
    bpy.ops.file.pack_all()
    bpy.ops.wm.save_as_mainfile(filepath=str(folder/'dressed_character.blend'))
    with (Path(cfg['work'])/'progress.md').open('a') as stream:
        stream.write(f"\nCheckpointed {folder.name} with its skinned garment, dressed scene and fit measurements.\n")

if __name__=='__main__':main(json.loads(Path(sys.argv[-1]).read_text()))
