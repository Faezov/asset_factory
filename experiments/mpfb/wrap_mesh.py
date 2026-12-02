"""Conservative non-rigid ICP preview for match_pose.py's wrap_posed.blend.
Run inside Blender. No additional packages beyond Blender's NumPy.
This is graph-regularized displacement ICP, not the Amberg affine solver.
"""
import argparse
import json
import sys
from pathlib import Path
import numpy as np


def vertex_normals(x, triangles):
    a,b,c = x[triangles].transpose(1,0,2)
    fn = np.cross(b-a,c-a)
    n = np.zeros_like(x)
    for k in range(3):
        np.add.at(n, triangles[:,k], fn)
    return n / np.maximum(np.linalg.norm(n,axis=1,keepdims=True),1e-15)


def solve_field(desired, weights, edges, initial, smooth, anchor, sweeps):
    # Minimize weighted data residual + graph displacement gradients + rest anchor.
    i,j = np.concatenate([edges,edges[:,::-1]],axis=0).T
    n = len(desired)
    degree = np.bincount(i,minlength=n)
    denom = weights + smooth*degree + anchor
    u = initial.copy()
    for _ in range(sweeps):
        neighbors = np.stack([np.bincount(i,weights=u[j,k],minlength=n) for k in range(3)],axis=1)
        u = (weights[:,None]*desired + smooth*neighbors)/denom[:,None]
    return u


def metrics(dist, height):
    return {'median_pct_height':float(np.median(dist)/height*100),
            'p95_pct_height':float(np.percentile(dist,95)/height*100),
            'rms_pct_height':float(np.sqrt(np.mean(dist**2))/height*100)}


def fit(x0, triangles, edges, query, *, iterations=20, smooth=2.0,
        anchor=.05, gate=.06, step=.008, max_move=.07, sweeps=45):
    """query(x) returns closest points, normals, distances in same space."""
    height = float(np.ptp(x0[:,2]))
    if not np.isfinite(height) or height <= 0:
        raise ValueError('Invalid source height')
    edge0 = np.linalg.norm(x0[edges[:,0]]-x0[edges[:,1]],axis=1)
    valid_edge = edge0 > height*1e-5
    if not valid_edge.any():
        raise ValueError('No usable edges')
    def strain(x):
        e = edges[valid_edge]
        return np.linalg.norm(x[e[:,0]]-x[e[:,1]],axis=1)/edge0[valid_edge]
    def score(d):
        return float(np.mean(np.minimum(d,gate*height)**2))
    x = x0.copy()
    q, normals, dist = query(x)
    if not np.isfinite(dist).all():
        raise ValueError('Invalid surface distances')
    before = metrics(dist,height)
    history = []
    for it in range(iterations):
        n = vertex_normals(x,triangles)
        dot = np.sum(n*normals,axis=1)
        # Reject distant or opposing surfaces; downweight grazing correspondences.
        w = np.clip((dot-.15)/.85,0,1)**2 * np.clip(1-(dist/(gate*height))**2,0,1)**2
        if not np.any(w>.05):
            raise RuntimeError('No reliable correspondences; check pose/normal orientation')
        u = solve_field(q-x0,w,edges,x-x0,smooth,anchor,sweeps)
        mag = np.linalg.norm(u,axis=1,keepdims=True)
        u *= np.minimum(1,max_move*height/np.maximum(mag,1e-15))
        delta = x0+u-x
        mag = np.linalg.norm(delta,axis=1,keepdims=True)
        delta *= np.minimum(1,step*height/np.maximum(mag,1e-15))
        old_score = score(dist)
        accepted = False
        for alpha in (1.,.5,.25,.125,.0625):
            candidate = x+alpha*delta
            ratios = strain(candidate)
            # Reject major local edge collapse/stretch, and restrict bulk strain.
            if ratios.min()<.20 or ratios.max()>4 or np.percentile(ratios,99)>1.8 or np.percentile(ratios,1)<.55:
                continue
            nq,nn,nd = query(candidate)
            if not np.isfinite(nd).all() or score(nd)>=old_score*(1-1e-7):
                continue
            x,q,normals,dist = candidate,nq,nn,nd
            accepted = True
            break
        if not accepted:
            print(f'Iteration {it+1}: no safe improving step; stopping',flush=True)
            break
        row = metrics(dist,height)
        row.update(iteration=it+1,reliable_pct=float(np.mean(w>.05)*100),step_scale=alpha)
        history.append(row)
        print(f"Iteration {it+1:02}: median={row['median_pct_height']:.3f}% p95={row['p95_pct_height']:.3f}% reliable={row['reliable_pct']:.1f}%",flush=True)
    ratios = strain(x)
    report = {'before':before,'after':metrics(dist,height),'iterations_accepted':len(history),
              'max_displacement_pct_height':float(np.max(np.linalg.norm(x-x0,axis=1))/height*100),
              'edge_length_ratio':{f'p{p}':float(np.percentile(ratios,p)) for p in (0,1,50,99,100)},
              'history':history}
    if not np.isfinite(x).all():
        raise RuntimeError('Non-finite result')
    return x,report


def coordinates(mesh):
    v=np.empty(len(mesh.vertices)*3,dtype=np.float32)
    mesh.vertices.foreach_get('co',v)
    return v.reshape(-1,3).astype(np.float64)


def triangles(mesh):
    mesh.calc_loop_triangles()
    a=np.empty(len(mesh.loop_triangles)*3,dtype=np.int32)
    mesh.loop_triangles.foreach_get('vertices',a)
    return a.reshape(-1,3)


def signature(mesh):
    attr=mesh.attributes.get('template_vertex_id')
    if attr is None or attr.domain!='POINT' or attr.data_type!='INT':
        raise RuntimeError('Missing original template vertex IDs; use wrap_posed.blend')
    ids=np.empty(len(mesh.vertices),np.int32)
    attr.data.foreach_get('value',ids)
    if len(np.unique(ids))!=len(ids):
        raise RuntimeError('Duplicate template IDs')
    loops=np.empty(len(mesh.loops),np.int32)
    mesh.loops.foreach_get('vertex_index',loops)
    sizes=np.empty(len(mesh.polygons),np.int32)
    mesh.polygons.foreach_get('loop_total',sizes)
    edges=np.empty(len(mesh.edges)*2,np.int32)
    mesh.edges.foreach_get('vertices',edges)
    uv={}
    for layer in mesh.uv_layers:
        arr=np.empty(len(layer.data)*2,np.float32)
        layer.data.foreach_get('uv',arr)
        uv[layer.name]=arr
    return ids,loops,sizes,edges,uv


def main():
    import bpy
    from mathutils import Matrix, Vector
    from mathutils.bvhtree import BVHTree
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('-o','--output',type=Path,required=True)
    p.add_argument('--iterations',type=int,default=20)
    p.add_argument('--smooth',type=float,default=2.)
    p.add_argument('--max-move',type=float,default=.07,help='Max total movement as fraction of height')
    p.add_argument('--distance',type=float,default=.06,help='Correspondence distance gate as fraction of height')
    p.add_argument('--overwrite',action='store_true')
    args=p.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else [])
    if not 1<=args.iterations<=100 or not .1<=args.smooth<=100 or not .005<=args.max_move<=.2 or not .005<=args.distance<=.2:
        p.error('Invalid iteration/smoothing/displacement settings')
    output=args.output.resolve()
    if output.suffix.lower()!='.blend' or output==Path(bpy.data.filepath).resolve():
        p.error('Use a different .blend output')
    if output.exists() and not args.overwrite:
        raise FileExistsError(f'{output} exists; use --overwrite')
    scene=bpy.context.scene
    src=scene.objects.get('Template_MPFb')
    tgt=scene.objects.get('Target_Pixal3D')
    if src is None or tgt is None or src.type!='MESH' or tgt.type!='MESH':
        raise RuntimeError('Load wrap_posed.blend made by match_pose.py')
    if src.modifiers or tgt.modifiers or src.data.shape_keys:
        raise RuntimeError('Expected evaluated, geometry-only pose-matched meshes')
    for ob in (src,tgt):
        if any(abs(ob.matrix_world[i][j]-Matrix.Identity(4)[i][j])>1e-6 for i in range(4) for j in range(4)):
            raise RuntimeError(f'{ob.name} is not in the baked common coordinate system')
    sig=signature(src.data)
    x0=coordinates(src.data)
    st=triangles(src.data)
    edges=sig[3].reshape(-1,2)
    tv=coordinates(tgt.data)
    tt=triangles(tgt.data)
    if min(len(st),len(tt),len(edges))==0 or not np.isfinite(x0).all() or not np.isfinite(tv).all():
        raise RuntimeError('Invalid mesh geometry')
    tree=BVHTree.FromPolygons([Vector(v) for v in tv],tt.tolist(),all_triangles=True)
    def query(x):
        q=np.empty_like(x); n=np.empty_like(x); d=np.empty(len(x))
        for i,v in enumerate(x):
            point,normal,_,dist=tree.find_nearest(Vector(v))
            if point is None:
                raise RuntimeError('Closest point query failed')
            q[i]=point; n[i]=normal; d[i]=dist
        return q,n,d
    print(f'Template: {len(x0):,} vertices; target: {len(tv):,} vertices',flush=True)
    x,report=fit(x0,st,edges,query,iterations=args.iterations,smooth=args.smooth,gate=args.distance,max_move=args.max_move)
    # Keep original mesh datablock untouched; copy UVs, groups and vertex IDs.
    wrapped=src.copy()
    wrapped.data=src.data.copy()
    wrapped.name='Wrapped_MPFb'
    wrapped.data.name='Wrapped_MPFb_mesh'
    scene.collection.objects.link(wrapped)
    wrapped.data.vertices.foreach_set('co',np.ascontiguousarray(x,dtype=np.float32).ravel())
    wrapped.data.update()
    after=signature(wrapped.data)
    if not all(np.array_equal(a,b) for a,b in zip(sig[:4],after[:4])) or sig[4].keys()!=after[4].keys() or any(not np.array_equal(sig[4][k],after[4][k]) for k in sig[4]):
        raise RuntimeError('Topology, IDs or UVs changed')
    print('PASS: vertex IDs, polygon connectivity, edges and UVs preserved')
    report['topology_preserved']=True
    report['source_vertices']=len(x0)
    report['target_vertices']=len(tv)
    report['method']='graph-regularized displacement ICP (not Amberg)'
    report['settings']=vars(args).copy();report['settings']['output']=str(output)
    print(json.dumps({k:v for k,v in report.items() if k!='history'},indent=2))
    if not report['iterations_accepted']:
        print('WARNING: no deformation accepted; inspect alignment before continuing')
    for ob in scene.objects:
        ob.select_set(False)
    for ob in (src,tgt):
        ob.hide_set(True);ob.hide_render=True
    wrapped.hide_set(False);wrapped.hide_render=False
    wrapped.display_type='SOLID';wrapped.show_in_front=False
    wrapped.color=(.65,.75,.85,1)
    wrapped.select_set(True);bpy.context.view_layer.objects.active=wrapped
    text=bpy.data.texts.get('mesh_wrap_report.json') or bpy.data.texts.new('mesh_wrap_report.json')
    text.clear();text.write(json.dumps(report,indent=2))
    output.parent.mkdir(parents=True,exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(output))
    print('Saved:',output)
    print('Geometry-only preview: no texture transfer, rig adaptation or animation validation yet.')


if __name__=='__main__':
    main()
