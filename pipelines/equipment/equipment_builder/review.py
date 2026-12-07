"""Common fitted equipment validation, including rebinding to a fresh character."""
from pathlib import Path
import hashlib
import json
import sys
import struct
import bpy
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
from pipelines.equipment.equipment_builder.slots import GARMENTS
from pipelines.equipment.equipment_builder.common import opt,load,draw,attach,triangles,tree,distances
from pipelines.equipment.procedural_vest.review import edge_ids,length,strain,nearest_error,body_fingerprint,surface_topology


def inventory(path):
    with Path(path).open('rb') as f:
        f.seek(12);size,tag=struct.unpack('<I4s',f.read(8))
        if tag!=b'JSON':raise ValueError('Invalid GLB')
        doc=json.loads(f.read(size))
    return dict(meshes=len(doc['meshes']),skins=len(doc['skins']),
                joints=sorted(doc['nodes'][i]['name'] for i in doc['skins'][0]['joints']),
                clips=[a['name'] for a in doc.get('animations',[])])


def main(cfg,images=True):
    folder=Path(cfg['candidate'])
    original_inventory=inventory(cfg['character'])
    label,artifact=GARMENTS[cfg['slot']]
    serialized=inventory(folder/artifact)
    if serialized!=original_inventory: raise ValueError(f'Equipment rig or clip inventory changed: {serialized}')
    bpy.ops.wm.open_mainfile(filepath=str(folder/'dressed_character.blend'))
    scene=bpy.context.scene
    rig,=[o for o in scene.objects if o.type=='ARMATURE']
    garment=scene.objects[label]
    vest=scene.objects.get('Leather Vest')
    trousers=scene.objects.get('Outfit Trousers')
    companion=vest or trousers
    body,=[o for o in scene.objects if o.type=='MESH' and o not in (companion,garment)]
    rig.data.pose_position='REST';bpy.context.view_layer.update()
    gp=opt.world_vertices(garment);bp=opt.world_vertices(body)
    gf,bf=triangles(garment),triangles(body)
    vf=triangles(companion) if companion else None
    fingerprint=body_fingerprint(body)
    if images:
        for ob in (body,companion):
            if ob:ob.hide_render=True
        draw(folder,[garment],'garment')
        for ob in (body,companion):
            if ob:ob.hide_render=False
        draw(folder,[body],'outfit')
    edges=edge_ids(gf);gl=length(gp,edges);good=gl>np.ptp(gp[:,2])*1e-5;edges,gl=edges[good],gl[good]
    be=edge_ids(bf);bl=length(bp,be);mid=bp[be].mean(1)
    good=(mid[:,2]>gp[:,2].min())&(mid[:,2]<gp[:,2].max())&(bl>np.ptp(bp[:,2])*1e-5)
    be,bl=be[good],bl[good]
    lo,hi=opt.clip_range(rig)
    report=dict(export_inventory=serialized,triangles=len(gf),vertices=len(gp),clip_frames=[lo,hi],joints=len(rig.data.bones),
                topology=surface_topology(gf.tolist()),body_fingerprint=fingerprint,
                binding_to_one_character_rig=all(o.modifiers[0].object==rig for o in (garment,body,companion) if o),
                frames={})
    weights=[[g.weight for g in v.groups if g.weight>0] for v in garment.data.vertices]
    report['weights']=dict(max_influences=max(map(len,weights)),unweighted=sum(not w for w in weights),
                           max_sum_error=max(abs(sum(w)-1) for w in weights),
                           groups=[g.name for g in garment.vertex_groups])
    regions={}
    if cfg['slot']=='torso':
        midpoint=gp[edges].mean(axis=1)
        body_midpoint=bp[be].mean(axis=1)
        bones={b.name.split(':')[-1]:np.array(rig.matrix_world@b.head_local) for b in rig.data.bones}
        radius=.064*np.ptp(bp[:,2])
        for label,joint in [('shoulders','Arm'),('elbows','ForeArm')]:
            joints=[bones[s+joint] for s in ('Left','Right')]
            def nearby(points):
                return np.minimum.reduce([np.linalg.norm(points-j,axis=1) for j in joints])<radius
            regions[label]=nearby(midpoint),nearby(body_midpoint)
    poses=[];body_samples=[]
    capture={round(lo+(hi-lo)*t) for t in (0,.25,.5,.75,1)}
    for frame in ['rest',*range(round(lo),round(hi)+1)]:
        if frame!='rest':
            rig.data.pose_position='POSE';scene.frame_set(frame)
        v=opt.world_vertices(garment);b=opt.world_vertices(body)
        skin=tree(b,bf);cloth=tree(v,gf)
        points=np.vstack([v,v[gf].mean(1)])
        sd,_=distances(skin,points)
        crossed={i for i,_ in cloth.overlap(skin)}
        cross_vest=0
        if companion:
            cross_vest=len({i for i,_ in cloth.overlap(tree(opt.world_vertices(companion),vf))})
        report['frames'][frame]=dict(samples=len(sd),inside_pct=float(100*np.mean(sd<-.0002)),min_mm=float(sd.min()*1000),
                 median_mm=float(np.median(sd)*1000),p05_mm=float(np.percentile(sd,5)*1000),
                 crossed_triangles=len(crossed),vest_crossed_triangles=cross_vest,
                 garment_strain=strain(v,edges,gl),body_strain=strain(b,be,bl))
        measured=report['frames'][frame]
        if cfg['slot']=='torso':
            measured['trousers_crossed_triangles']=measured.pop('vest_crossed_triangles')
            measured['joints']={name:dict(garment=strain(v,edges[g],gl[g]) if g.any() else None,
                                          body=strain(b,be[d],bl[d]) if d.any() else None)
                                for name,(g,d) in regions.items()}
        if frame in capture:
            poses.append((frame,v));body_samples.append(b[::11])
        if images and frame in [round(lo+(hi-lo)*.25),round(lo+(hi-lo)*.65)]:
            draw(folder,[body],f'walk{frame}',[('quarter',32),('front',0)])
    (folder/'contacts.json').write_text(json.dumps(report,indent=2))
    objects=load(cfg['character'],True)
    original,=[o for o in objects if o.type=='ARMATURE']
    refbody,=[o for o in objects if o.type=='MESH']
    clean=body_fingerprint(refbody)
    if (clean['mesh_uv_skin_sha256']!=fingerprint['mesh_uv_skin_sha256'] or
            sorted(clean['packed_body_images'].values())!=sorted(fingerprint['packed_body_images'].values())):
        raise ValueError('Canonical body data changed')
    piece=attach(folder/artifact,original)
    errors=[];body_errors=[]
    for k,(frame,pos) in enumerate(poses):
        bpy.context.scene.frame_set(frame)
        imported=opt.world_vertices(piece)
        errors.append(max(nearest_error(imported,pos),nearest_error(pos,imported)))
        body_errors.append(float(np.linalg.norm(opt.world_vertices(refbody)[::11]-body_samples[k],axis=1).max()))
    count=[[g.weight for g in v.groups if g.weight>0] for v in piece.data.vertices]
    report['reimport']=dict(original_skeleton_attachment_error_m=max(errors),body_pose_change_m=max(body_errors),
                            triangles=len(triangles(piece)),max_influences=max(map(len,count)),unweighted=sum(not w for w in count),
                            max_sum_error=max(abs(sum(w)-1) for w in count),uv_layers=len(piece.data.uv_layers),
                            character_clip=opt.clip_range(original))
    if max(errors)>.0001 or max(body_errors)>1e-6 or min(map(len,count))<1 or max(map(len,count))>4 or report['reimport']['max_sum_error']>1e-5:
        raise ValueError(f"Failed equipment reimport {report['reimport']}")
    if len(gf)>cfg['triangles']:raise ValueError('Exceeded triangle budget')
    report['sha256']=hashlib.sha256((folder/artifact).read_bytes()).hexdigest()
    (folder/'metrics.json').write_text(json.dumps(report,indent=2))
    with (Path(cfg['work'])/'progress.md').open('a') as stream:
        stream.write(f"Validated {folder.name} on {round(hi-lo)+1} walk frames and rebound its GLB to the original skeleton.\n")

if __name__=='__main__':
    args=sys.argv[sys.argv.index('--')+1:]
    main(json.loads(Path(args[0]).read_text()),'--measure-only' not in args)
