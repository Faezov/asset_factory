#!/usr/bin/env python3
"""Transfer MPFB clothes from the original template to a finished wrapped character.

Run inside Blender with the animated hybrid .blend open. The original template,
wrap result and hybrid are read-only inputs. Existing animation actions survive.
This is a fitted-cloth prototype, not arbitrary AI garment reconstruction.
"""
import argparse
import json
import math
import sys
from pathlib import Path


def args():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--template', type=Path, required=True)
    p.add_argument('--wrap', type=Path, required=True)
    p.add_argument('--clothes', nargs='+', required=True)
    p.add_argument('--no-mask', action='store_true', help='Keep covered body visible for debugging')
    p.add_argument('--overwrite', action='store_true')
    p.add_argument('-o', '--output', type=Path, required=True)
    return p.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else [])


def barycentric(p, a, b, c):
    """Barycentric coordinates on a nondegenerate triangle (numpy vectors)."""
    import numpy as np
    u, v, w = b-a, c-a, p-a
    uu, uv, vv = u@u, u@v, v@v
    den = uu*vv-uv*uv
    if den <= max(1e-30, uu*vv*1e-12):
        raise ValueError('Degenerate triangle')
    beta = (vv*(w@u)-uv*(w@v))/den
    gamma = (uu*(w@v)-uv*(w@u))/den
    q = np.clip([1-beta-gamma, beta, gamma], 0, 1)
    return q / q.sum()


def main():
    import bpy
    import numpy as np
    from mathutils import Matrix, Vector
    from mathutils.bvhtree import BVHTree
    from bl_ext.blender_org.mpfb.services.humanservice import HumanService
    from bl_ext.blender_org.mpfb.services.assetservice import AssetService

    a = args()
    source = Path(bpy.data.filepath).resolve()
    template, wrap, output = (p.expanduser().resolve() for p in (a.template, a.wrap, a.output))
    if not bpy.data.filepath or any(not p.is_file() or p.suffix.lower() != '.blend' for p in (source, template, wrap)):
        raise RuntimeError('Load the animated hybrid .blend and supply valid template and wrap .blend files')
    if output.suffix.lower() != '.blend' or output in (source, template, wrap):
        raise ValueError('Output must be a different .blend file')
    if output.exists() and not a.overwrite:
        raise FileExistsError(f'{output} exists; use --overwrite')
    if len(set(a.clothes)) != len(a.clothes):
        raise ValueError('Duplicate clothing names')
    scene = bpy.context.scene
    permanent = set(scene.objects)
    rig = scene.objects.get('Human.rig')
    body = scene.objects.get('Human')
    if not rig or rig.type != 'ARMATURE' or not body or body.type != 'MESH' or len(permanent) != 2:
        raise RuntimeError('Expected the undressed finished hybrid: Human + Human.rig only')
    if not any(m.type == 'ARMATURE' and m.object == rig for m in body.modifiers):
        raise RuntimeError('Hybrid body has no armature binding')
    ad = rig.animation_data
    if not ad or not ad.action:
        raise RuntimeError('Load hybrid_male.blend (animated), not hybrid_male_rest.blend')
    active_action = ad.action
    frame, subframe = scene.frame_current, scene.frame_subframe
    orig_range = scene.frame_start, scene.frame_end
    old_pose = rig.data.pose_position
    deform = {b.name for b in rig.data.bones if b.use_deform}
    rig.data.pose_position = 'REST'
    bpy.context.view_layer.update()

    def coords(mesh):
        arr = np.empty(len(mesh.vertices)*3, np.float32)
        mesh.vertices.foreach_get('co', arr)
        return arr.reshape(-1,3).astype(np.float64)

    def vertex_ids(mesh, name='template_vertex_id'):
        attr = mesh.attributes.get(name)
        if attr is None or attr.domain != 'POINT' or attr.data_type != 'INT':
            raise RuntimeError(f'Missing vertex correspondence {name} in {mesh.name}')
        v = np.empty(len(mesh.vertices), np.int32)
        attr.data.foreach_get('value', v)
        if len(np.unique(v)) != len(v):
            raise RuntimeError(f'Duplicate vertex IDs in {mesh.name}')
        return v

    def error(A,B):
        return max(abs(A[i][j]-B[i][j]) for i in range(4) for j in range(4))

    def activate(o):
        if bpy.context.object and bpy.context.object.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        for ob in scene.objects: ob.select_set(False)
        o.hide_set(False); o.select_set(True)
        bpy.context.view_layer.objects.active = o

    # The saved wrapping pair provides a point-by-point deformation field.
    with bpy.data.libraries.load(str(wrap), link=False) as (src,dst):
        required = ['Template_MPFb','Wrapped_MPFb']
        if any(n not in src.objects for n in required) or 'pose_match_report.json' not in src.texts:
            raise RuntimeError('Use a wrap_mesh.py result with pose metadata')
        dst.objects = required
        dst.texts = ['pose_match_report.json']
    posed, wrapped = dst.objects
    meta = json.loads(dst.texts[0].as_string())
    ids = vertex_ids(body.data)
    if not np.array_equal(ids, vertex_ids(posed.data)) or not np.array_equal(ids,vertex_ids(wrapped.data)):
        raise RuntimeError('Hybrid and wrap vertex correspondence differs')
    X, Y = coords(posed.data), coords(wrapped.data)
    height = float(np.ptp(Y[:,2]))
    if height <= 0 or not np.isfinite(Y).all(): raise RuntimeError('Invalid body geometry')
    if error(body.matrix_world, Matrix.Identity(4)) > 1e-5 or not np.allclose(coords(body.data),Y,atol=height*1e-5,rtol=0):
        raise RuntimeError('Hybrid rest geometry differs from this wrap result')
    if set(meta['posed_bone_matrices']) != set(rig.data.bones.keys()) or any(error(b.matrix_local,meta['posed_bone_matrices'][b.name]) > 1e-4 for b in rig.data.bones):
        raise RuntimeError('Hybrid rest skeleton differs from wrap metadata')
    posed.data.calc_loop_triangles()
    triangles = [tuple(t.vertices) for t in posed.data.loop_triangles]
    # Ignore degenerate triangles; use the same indices for correspondence.
    valid = [t for t in triangles if np.linalg.norm(np.cross(X[t[1]]-X[t[0]],X[t[2]]-X[t[0]])) > height**2*1e-12]
    tree = BVHTree.FromPolygons([Vector(x) for x in X], valid, all_triangles=True)
    delta = Y-X
    fit_tree = BVHTree.FromPolygons([Vector(y) for y in Y], valid, all_triangles=True)

    # Load the native, full MPFB template (with helper geometry) to fit the
    # known garment normally. Never ask MPFB to recognize the hybrid mesh.
    with bpy.data.libraries.load(str(template), link=False) as (src,dst):
        dst.objects = list(src.objects)
    imported = [o for o in dst.objects if o is not None]
    for o in imported:
        if o.name not in scene.objects: scene.collection.objects.link(o)
        o.hide_set(False)
    rigs = [o for o in imported if o.type == 'ARMATURE']
    if len(rigs) != 1: raise RuntimeError('Original template must have one armature')
    tr = rigs[0]
    bodies = [o for o in imported if o.type=='MESH' and any(m.type=='ARMATURE' and m.object==tr for m in o.modifiers)]
    if len(bodies)!=1: raise RuntimeError('Use the original undressed MPFB template')
    tb=bodies[0]
    if ids.min()<0 or ids.max()>=len(tb.data.vertices): raise RuntimeError('Invalid native MPFB IDs')
    if set(meta['rest_bone_matrices']) != set(tr.data.bones.keys()) or any(error(b.matrix_local,meta['rest_bone_matrices'][b.name])>1e-5 for b in tr.data.bones):
        raise RuntimeError('Original template skeleton differs from recorded skeleton')
    bpy.context.view_layer.update()
    if error(tr.matrix_world,meta['template_rig_world'])>1e-5:
        raise RuntimeError('Original template transform differs from recorded transform')
    tr.animation_data_clear(); tr.data.pose_position='REST'
    bpy.context.view_layer.update()
    clothes=[]
    for name in a.clothes:
        filename = name if name.endswith('.mhclo') else name+'.mhclo'
        asset = AssetService.find_asset_absolute_path(filename, asset_subdir='clothes')
        if not asset: raise FileNotFoundError(f'Clothing asset not installed: {filename}')
        activate(tb)
        o=HumanService.add_mhclo_asset(asset,tb,subdiv_levels=0,material_type='GAMEENGINE',import_subrig=False)
        if not any(m.type=='ARMATURE' and m.object==tr for m in o.modifiers):
            raise RuntimeError(f'{name}: MPFB did not bind clothing to source skeleton')
        # Identity attribute guards against topology changes in evaluation.
        attr=o.data.attributes.new('equipment_vertex_id','INT','POINT')
        attr.data.foreach_set('value',np.arange(len(o.data.vertices),dtype=np.int32))
        clothes.append((Path(filename).stem,o))
        print('MPFB fitted:',name,flush=True)
    # Recreate the exact original T pose on the donor skeleton. Parent order
    # matters; use recorded parent matrices, not current dependency evaluation.
    tr.data.pose_position='POSE'
    for pb in tr.pose.bones:
        desired=Matrix(meta['posed_bone_matrices'][pb.name])
        kw={}
        if pb.parent:
            kw=dict(parent_matrix=Matrix(meta['posed_bone_matrices'][pb.parent.name]),parent_matrix_local=pb.parent.bone.matrix_local)
        pb.matrix_basis=pb.bone.convert_local_to_pose(desired,pb.bone.matrix_local,invert=True,**kw)
    bpy.context.view_layer.update()
    pose_error=max(error(p.matrix,meta['posed_bone_matrices'][p.name]) for p in tr.pose.bones)
    if pose_error>1e-4: raise RuntimeError(f'Donor pose mismatch: {pose_error}')
    # Check the posed original body really matches the reference, independent
    # of bone transforms. Disable garment masks while keeping helper mask.
    for m in tb.modifiers:
        if m.type=='MASK' and m.name.startswith('Delete.'): m.show_viewport=False
    attr=tb.data.attributes.get('template_vertex_id') or tb.data.attributes.new('template_vertex_id','INT','POINT')
    attr.data.foreach_set('value',np.arange(len(tb.data.vertices),dtype=np.int32))
    bpy.context.view_layer.update()
    deps=bpy.context.evaluated_depsgraph_get()
    ev=tb.evaluated_get(deps)
    check=bpy.data.meshes.new_from_object(ev,preserve_all_data_layers=True,depsgraph=deps)
    check.transform(ev.matrix_world)
    ix=vertex_ids(check)
    if not np.array_equal(ix,ids) or not np.allclose(coords(check),X,atol=height*2e-5,rtol=0):
        raise RuntimeError('Donor body does not match recorded pose-matched template')
    bpy.data.meshes.remove(check)

    made=[]
    for name,o in clothes:
        bpy.context.view_layer.update()
        deps=bpy.context.evaluated_depsgraph_get()
        ev=o.evaluated_get(deps)
        mesh=bpy.data.meshes.new_from_object(ev,preserve_all_data_layers=True,depsgraph=deps)
        mesh.transform(ev.matrix_world)
        ix=vertex_ids(mesh,'equipment_vertex_id')
        if len(ix)!=len(o.data.vertices) or not np.array_equal(np.sort(ix),np.arange(len(ix))):
            raise RuntimeError(f'{name}: garment topology changed during donor posing')
        P=coords(mesh); Q=P.copy(); distances=[]; offsets=[]
        # Interpolate the wrap displacement at each garment vertex's nearest
        # reference surface point. Keep the original garment offset/thickness.
        for i,p in enumerate(P):
            loc,n,ti,d=tree.find_nearest(Vector(p))
            if ti is None: raise RuntimeError('Garment correspondence failed')
            t=np.array(valid[ti]); b=barycentric(np.asarray(loc),*X[t])
            Q[i]+=b@delta[t]
            distances.append(d)
            loc2,n2,_,_=fit_tree.find_nearest(Vector(Q[i]))
            offsets.append(float((Vector(Q[i])-loc2).dot(n2)))
        if not np.isfinite(Q).all(): raise RuntimeError('Invalid fitted geometry')
        # Remove imported evaluated deform weights before assigning explicit ones.
        # Object vertex group names must match the stored deform indices.
        out=bpy.data.objects.new('Equipment.'+name,mesh)
        scene.collection.objects.link(out)
        out.matrix_world=Matrix.Identity(4)
        gn={g.index:g.name for g in o.vertex_groups if g.name in deform}
        # Clear inherited deform data with temporary group slots. Reuse group
        # order from donor, then reset weights explicitly by original vertex ID.
        for g in o.vertex_groups: out.vertex_groups.new(name=g.name)
        out.vertex_groups.clear()
        groups={n:out.vertex_groups.new(name=n) for n in sorted(deform)}
        for i,j in enumerate(ix):
            row=sorted([(gn[g.group],float(g.weight)) for g in o.data.vertices[int(j)].groups if g.group in gn and g.weight>1e-8],key=lambda r:r[1],reverse=True)[:4]
            s=sum(w for _,w in row)
            if s<=0: raise RuntimeError(f'{name}: unweighted donor vertex {j}')
            for n,w in row: groups[n].add([i],w/s,'REPLACE')
        mesh.vertices.foreach_set('co',Q.astype(np.float32).ravel());mesh.update()
        out.parent=rig;out.matrix_parent_inverse=rig.matrix_world.inverted();out.matrix_world=Matrix.Identity(4)
        mod=out.modifiers.new('Shared skeleton','ARMATURE');mod.object=rig;mod.use_deform_preserve_volume=False
        # Copy only the known clothing deletion group using original body IDs.
        # The original canonical mesh remains unchanged; mask is reversible.
        delete='Delete.'+name.replace(' ','_')
        dg=tb.vertex_groups.get(delete)
        count=0
        if dg is not None and not a.no_mask:
            g=body.vertex_groups.new(name=delete)
            for i,j in enumerate(ids):
                w=next((v.weight for v in tb.data.vertices[int(j)].groups if v.group==dg.index),0.)
                if w>0: g.add([i],float(w),'REPLACE');count+=1
            if count:
                m=body.modifiers.new(delete,'MASK');m.vertex_group=g.name;m.invert_vertex_group=True
        elif not a.no_mask:
            print(f'WARNING: no native body mask for {name}; inspect clipping')
        made.append(out)
        print(f'{name}: {len(P):,} vertices; masked body vertices={count}; donor surface p95={100*np.percentile(distances,95)/height:.2f}% height; approximate inside samples={sum(x<-.002*height for x in offsets)}',flush=True)
    # Keep only the original hybrid and new independent garment objects.
    for o in list(scene.objects):
        if o not in permanent and o not in made: bpy.data.objects.remove(o,do_unlink=True)
    for o in (posed,wrapped):
        bpy.data.objects.remove(o,do_unlink=True)
    bpy.context.view_layer.update()
    # Rest geometry must be unchanged by binding. Confirm movement on the
    # existing active clip without changing any animation data.
    def evaluated(o):
        e=o.evaluated_get(bpy.context.evaluated_depsgraph_get())
        m=np.asarray(e.matrix_world,dtype=float)
        return coords(e.data)@m[:3,:3].T+m[:3,3]
    for o in made:
        if not np.allclose(evaluated(o),coords(o.data),atol=height*1e-5,rtol=0):
            raise RuntimeError(f'{o.name}: rest binding changed fitted surface')
    rig.data.pose_position='POSE'
    lo,hi=map(float,active_action.frame_range)
    samples=[]
    for t in (0,.25,.5,.75,1):
        f=lo+t*(hi-lo);scene.frame_set(math.floor(f),subframe=f-math.floor(f));bpy.context.view_layer.update()
        samples.append([evaluated(o) for o in made])
    for i,o in enumerate(made):
        motion=max(float(np.max(np.linalg.norm(s[i]-samples[0][i],axis=1))) for s in samples[1:])
        if not math.isfinite(motion) or motion<height*1e-5: raise RuntimeError(f'{o.name}: no animated motion')
        print(f'PASS: {o.name} follows existing {active_action.name} clip; motion={motion:.6f}')
    if rig.animation_data.action!=active_action or sum(o.type=='ARMATURE' for o in scene.objects)!=1:
        raise RuntimeError('Animation or skeleton changed unexpectedly')
    rig.data.pose_position=old_pose
    scene.frame_start,scene.frame_end=orig_range
    scene.frame_set(frame,subframe=subframe)
    activate(body)
    bpy.ops.file.pack_all()
    output.parent.mkdir(parents=True,exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(output),relative_remap=False)
    print('Saved:',output)
    print('Inspect garment seams, penetration and gait visually; this is not a collision-free fitting guarantee.')


if __name__=='__main__':
    main()
