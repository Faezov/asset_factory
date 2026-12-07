"""Measure the dressed scene in Blender, render the cut, and independently reimport the vest."""
from collections import Counter,defaultdict
import hashlib
import json
import math
from pathlib import Path
import sys

import bpy
import numpy as np
from mathutils import Vector
from mathutils.kdtree import KDTree

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from pipelines.equipment.procedural_vest.mesh import opt,triangles,tree,unit
from shared.blender_scene import studio


def render(scene,rig,vest,folder):
    p=opt.world_vertices(vest)
    cam,lights=studio(scene)
    center=Vector((p.min(axis=0)+p.max(axis=0))/2)
    height=np.ptp(p[:,2])
    scene.render.resolution_x=scene.render.resolution_y=620
    scene.cycles.samples=10
    def joint(name):
        b=next(b for b in rig.data.bones if b.name.split(':')[-1]==name)
        return np.asarray(rig.matrix_world@b.head_local)
    x=unit(joint('LeftArm')-joint('RightArm'))
    up=unit(joint('Neck')-(joint('LeftFoot')+joint('RightFoot'))/2)
    front=unit(np.cross(x,up))
    for name,angle,walking in [('front',0,None),('side',90,None),('back',180,None),('quarter',31,None),
                               ('walk_front',5,.25),('walk_quarter',30,.64)]:
        if walking is not None:
            rig.data.pose_position='POSE'
            lo,hi=opt.clip_range(rig)
            opt.at_frame(scene,lo+walking*(hi-lo))
        a=math.radians(angle)
        forward=Vector(front*math.cos(a)+x*math.sin(a))
        right=Vector(x*math.cos(a)-front*math.sin(a))
        z=Vector((0,0,1)); target=center.copy()
        cam.data.ortho_scale=height*1.38
        if name=='walk_quarter':
            body=next(ob for ob in scene.objects if ob.type=='MESH' and ob!=vest)
            points=opt.world_vertices(body)
            target=Vector((points.max(0)+points.min(0))/2)
            cam.data.ortho_scale=np.ptp(points[:,2])*1.10
        cam.location=target+(forward+z*.085)*3
        cam.rotation_euler=(target-cam.location).to_track_quat('-Z','Y').to_euler()
        for lamp,lx,ly,lz,power,size in lights:
            lamp.location=center+(right*lx+forward*ly+z*lz)*1.45
            lamp.rotation_euler=(center-lamp.location).to_track_quat('-Z','Y').to_euler()
            lamp.data.energy=power*1.45**2
            lamp.data.size=size*1.45
        scene.render.filepath=str(folder/(name+'.png'))
        bpy.ops.render.render(write_still=True)


def surface_topology(faces):
    directed=Counter((a,b) for f in faces for a,b in zip(f,(*f[1:],f[0])))
    edges=Counter()
    for (a,b),count in directed.items(): edges[tuple(sorted((a,b)))]+=count
    inconsistent=sum(count==2 and directed[(a,b)]!=1 for (a,b),count in edges.items())
    graph=defaultdict(set)
    for (a,b),count in edges.items():
        if count==1: graph[a].add(b);graph[b].add(a)
    todo=set(graph); loops=[]
    while todo:
        stack=[todo.pop()]; size=0
        while stack:
            v=stack.pop();size+=1
            nxt=todo&graph[v];todo-=nxt;stack.extend(nxt)
        loops.append(size)
    return dict(opening_loops=len(loops),loop_sizes=sorted(loops),inconsistent_winding_edges=inconsistent,open_edges=sum(v==1 for v in edges.values()),
                nonmanifold_edges=sum(v>2 for v in edges.values()),branched_boundary=any(len(x)!=2 for x in graph.values()))


def edge_ids(faces):
    return np.unique(np.sort(np.concatenate([faces[:,[i,(i+1)%faces.shape[1]]] for i in range(faces.shape[1])]),axis=1),axis=0)


def length(p,edges):
    return np.linalg.norm(p[edges[:,0]]-p[edges[:,1]],axis=1)


def strain(p,e,rest):
    r=length(p,e)/rest
    return dict(p95_abs_pct=float(np.percentile(abs(r-1)*100,95)),p99_abs_pct=float(np.percentile(abs(r-1)*100,99)),
                max_ratio=float(r.max()))


def measured(skin,points):
    distances=np.empty(len(points))
    for i,p in enumerate(points):
        hit,norm,_,d=skin.find_nearest(p)
        distances[i]=d if (p-hit)@np.asarray(norm)>=0 else -d
    return dict(inside_pct=float(100*np.mean(distances<-.0002)),inside_samples=int(sum(distances<-.0002)),
                min_mm=float(distances.min()*1000),median_mm=float(np.median(distances)*1000),
                samples=len(points),worst_index=int(distances.argmin()))


def pose_geometry(vest,body,rig,folder):
    scene=bpy.context.scene
    rig.data.pose_position='REST';bpy.context.view_layer.update()
    g,b=opt.world_vertices(vest),opt.world_vertices(body)
    n=vest['outer_vertices'];nf=vest['outer_faces']
    outf=np.array([tuple(p.vertices) for p in vest.data.polygons[:nf]])
    tri=triangles(body);gi=triangles(vest)
    # Categories follow the two skins, the turned edges, and the hardware.
    category=np.full(len(gi), 'cut_edge', dtype='<U12')
    category[(gi<n).all(1)]='outer'
    category[((gi>=n)&(gi<2*n)).all(1)]='lining'
    category[(gi>=2*n).all(1)]='hardware'
    ge=edge_ids(outf);be=edge_ids(tri)
    lengths=length(b,be)
    kd=KDTree(n)
    for i,p in enumerate(g[:n]): kd.insert(p,i)
    kd.balance()
    body_h=np.ptp(b[:,2]); mids=b[be].mean(1)
    near=np.array([kd.find(p)[2] < .024*body_h for p in mids])
    be=be[near & (lengths>body_h*1e-5)]
    gl=length(g,ge);bl=length(b,be)
    ge=ge[gl>body_h*1e-5];gl=length(g,ge)
    groups=Counter();sums=[];counts=[]
    for v in vest.data.vertices:
        values=[a for a in v.groups if a.weight>0]
        sums.append(sum(a.weight for a in values));counts.append(len(values))
        for a in values: groups[vest.vertex_groups[a.group].name]+=1
    faces=[tuple(p.vertices) for p in vest.data.polygons]
    layer=vest.data.uv_layers.active
    coords=np.array([p.uv[:] for p in layer.data])
    outer_uv=np.array([[layer.data[i].uv[:] for i in p.loop_indices] for p in vest.data.polygons[:nf]])
    areas=.5*abs((outer_uv[:,:,0]*np.roll(outer_uv[:,:,1],-1,axis=1)-outer_uv[:,:,1]*np.roll(outer_uv[:,:,0],-1,axis=1)).sum(1))
    metrics=dict(triangles=len(gi),mesh_vertices=len(g),shell_vertices_per_side=n,
                 outer=surface_topology(outf.tolist()),solid=surface_topology(faces),
                 zero_weights=counts.count(0),max_influences=max(counts),max_weight_sum_error=float(max(abs(np.array(sums)-1))),
                 bone_groups_used=list(groups),uv_name=layer.name,uv_range=[coords.min(0).tolist(),coords.max(0).tolist()],
                 smallest_outer_uv_area=float(areas.min()),body_region_edges=len(be),shell_edges=len(ge),
                 bound_to_original=vest.modifiers[0].object==rig and body.modifiers[0].object==rig,
                 frames={})
    # Quad centroids plus vertices on both fabric faces; exact triangle-pair
    # intersection also detects a finger or forearm piercing between samples.
    result_poses=[];body_samples=[]
    lo,hi=opt.clip_range(rig)
    selected={round(lo+(hi-lo)*t) for t in [0,.25,.5,.75,1]}
    for f in ['rest',*range(math.ceil(lo),math.floor(hi)+1)]:
        if f!='rest':
            rig.data.pose_position='POSE';scene.frame_set(f)
        gp,bp=opt.world_vertices(vest),opt.world_vertices(body)
        skin=tree(bp,tri);whole=tree(gp,gi)
        outer=measured(skin,np.vstack((gp[:n],gp[outf].mean(1))))
        inner=measured(skin,np.vstack((gp[n:2*n],gp[outf+n].mean(1))))
        overlap=whole.overlap(skin)
        hits=Counter(category[i] for i in {i for i,_ in overlap})
        metrics['frames'][f]=dict(outer=outer,inner=inner,intersecting_outer_triangles=hits['outer'],
                                crossing_triangles_by_part={k:hits[k] for k in ('outer','lining','cut_edge','hardware')},
                                shell_strain=strain(gp,ge,gl),body_strain=strain(bp,be,bl))
        if f in selected:
            result_poses.append((f,gp));body_samples.append((f,bp[::7]))
    verts=g[gi]
    area2=np.linalg.norm(np.cross(verts[:,1]-verts[:,0],verts[:,2]-verts[:,0]),axis=1)
    metrics['degenerate_rest_triangles']=int((area2<1e-12).sum())
    metrics['clip_frames']=[lo,hi]
    return metrics,result_poses,body_samples


def nearest_error(left,right):
    kd=KDTree(len(right))
    for i,p in enumerate(right): kd.insert(p,i)
    kd.balance()
    return max(kd.find(p)[2] for p in left)


def load(path):
    bpy.ops.wm.read_factory_settings(use_empty=True);bpy.context.scene.render.fps=30
    bpy.ops.import_scene.gltf(filepath=str(path),disable_bone_shape=True)
    return opt.get_character()


def bone_locations(rig):
    return {b.name:np.array(rig.matrix_world@b.head_local) for b in rig.data.bones}


def body_fingerprint(body):
    """Hash the imported body mesh, UVs, skin and embedded material images."""
    digest=hashlib.sha256()
    def update(seq,dtype):
        digest.update(np.asarray(seq,dtype=dtype).tobytes())
    update([v.co[:] for v in body.data.vertices],'<f4')
    update(triangles(body),'<i4')
    for layer in body.data.uv_layers:
        update([p.uv[:] for p in layer.data],'<f4')
    for v in body.data.vertices:
        for g in sorted(v.groups,key=lambda g:g.group):
            digest.update(body.vertex_groups[g.group].name.encode())
            update([v.index],'<i4');update([g.weight],'<f4')
    images={}
    for m in body.data.materials:
        for node in m.node_tree.nodes:
            if node.type=='TEX_IMAGE' and node.image:
                im=node.image
                images[im.name]=hashlib.sha256(im.packed_file.data).hexdigest()
    return dict(mesh_uv_skin_sha256=digest.hexdigest(),packed_body_images=images)


def main():
    args=sys.argv[sys.argv.index('--')+1:]
    src,out,folder=[Path(s).resolve() for s in args[:3]]
    bpy.ops.wm.open_mainfile(filepath=str(folder/'dressed_character.blend'))
    scene=bpy.context.scene
    rig,=[o for o in scene.objects if o.type=='ARMATURE']
    vest=next(o for o in scene.objects if o.get('outer_vertices'))
    body=next(o for o in scene.objects if o.type=='MESH' and o!=vest)
    dressed_body=body_fingerprint(body)
    joints=bone_locations(rig)
    rig.data.pose_position='REST';bpy.context.view_layer.update()
    if '--metrics-only' not in args[3:]:
        render(scene,rig,vest,folder)
    metrics,poses,body_samples=pose_geometry(vest,body,rig,folder)
    (folder/'fit_metrics.json').write_text(json.dumps(metrics,indent=2))
    rig,garment=load(out/'vest.glb')
    saved=bone_locations(rig)
    if joints.keys()!=saved.keys(): raise ValueError('Garment skeleton names changed')
    max_joint=max(np.linalg.norm(p-saved[k]) for k,p in joints.items())
    errors=[]
    for f,reference in poses:
        bpy.context.scene.frame_set(f);points=opt.world_vertices(garment)
        errors.append(max(nearest_error(reference,points),nearest_error(points,reference)))
    materials=[m.name for m in garment.data.materials]
    images=[im for im in bpy.data.images if im.packed_file]
    duration=list(opt.clip_range(rig))
    report=dict(bones=len(joints),max_rest_joint_error_m=float(max_joint),max_vertex_error_m=max(errors),
                clip_range=duration,materials=materials,packed_images=len(images),uv_layers=len(garment.data.uv_layers))
    if max(errors)>1e-4 or max_joint>1e-4 or duration!=metrics['clip_frames'] or len(images)<2:
        raise ValueError(f'Garment reimport mismatch {report}')
    counts=[sum(a.weight>0 for a in v.groups) for v in garment.data.vertices]
    report['reimport_max_influences']=max(counts)
    report['reimport_unweighted']=counts.count(0)
    if max(counts)>4 or min(counts)==0: raise ValueError('GLB skin weights failed validation')
    orig,source_body=load(src)
    if body_fingerprint(source_body)!=dressed_body: raise ValueError('Source body mesh, UVs, skin or images changed')
    metrics['body_fingerprint']=dressed_body
    body_error=0.
    for f,ref in body_samples:
        bpy.context.scene.frame_set(f)
        body_error=max(body_error,float(np.linalg.norm(opt.world_vertices(source_body)[::7]-ref,axis=1).max()))
    # Exercise the equipment use case: attach the standalone GLB mesh to
    # the already imported character skeleton, discarding its transport rig.
    before=set(bpy.context.scene.objects)
    bpy.ops.import_scene.gltf(filepath=str(out/'vest.glb'),disable_bone_shape=True)
    imported=set(bpy.context.scene.objects)-before
    piece,=[o for o in imported if o.type=='MESH']
    transport,=[o for o in imported if o.type=='ARMATURE']
    piece_world=piece.matrix_world.copy()
    piece.parent=orig
    piece.matrix_world=piece_world
    piece.modifiers[0].object=orig
    bpy.data.objects.remove(transport,do_unlink=True)
    attach_errors=[]
    for f,reference in poses:
        bpy.context.scene.frame_set(f)
        attach_errors.append(nearest_error(opt.world_vertices(piece),reference))
    report['reattached_original_rig_error_m']=max(attach_errors)
    if max(attach_errors)>1e-4: raise ValueError(f'Reattachment changed the fit: {max(attach_errors)}')
    metrics.update(round_trip=report,source_body_max_pose_error_m=body_error,source_sha256=hashlib.sha256(src.read_bytes()).hexdigest())
    if body_error>1e-6 or not metrics['bound_to_original']: raise ValueError('Dressed character changed')
    (folder/'metrics.json').write_text(json.dumps(metrics,indent=2))
    print('Validated',report,flush=True)

if __name__=='__main__': main()
