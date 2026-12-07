"""Blender workers for character rest registration and finished-asset verification."""
import hashlib
import json
import sys
from pathlib import Path
import bpy
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from pipelines.characters import optimized3d_v2 as opt

# glTF (X right, Y up) to Blender (X right, Z up).
BASIS = np.array([[1,0,0,0], [0,0,-1,0], [0,1,0,0], [0,0,0,1]])


def load(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.scene.render.fps = 30
    if Path(path).suffix.lower() == '.fbx':
        bpy.ops.import_scene.fbx(filepath=str(path))
    else:
        bpy.ops.import_scene.gltf(filepath=str(path), disable_bone_shape=True)
    bpy.context.scene.render.fps = 30
    bpy.context.view_layer.update()


def landmarks(path):
    load(path)
    mesh, = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    for rig in (o for o in bpy.context.scene.objects if o.type == 'ARMATURE'):
        rig.data.pose_position = 'REST'
    bpy.context.view_layer.update()
    positions = opt.world_vertices(mesh)
    uv = np.empty(len(mesh.data.loops)*2, np.float32)
    mesh.data.uv_layers.active.data.foreach_get('uv', uv)
    index = np.empty(len(mesh.data.loops), np.int32)
    mesh.data.loops.foreach_get('vertex_index', index)
    uv = np.rint(uv.reshape(-1,2).astype(float)*1e6).astype(np.int64)
    # Keys are pairs, so different UDIM tiles cannot alias through integer packing.
    keys, first, inverse = np.unique(uv, axis=0, return_index=True, return_inverse=True)
    inverse = inverse.ravel()
    points = positions[index[first]]
    ambiguous = np.zeros(len(keys), bool)
    np.logical_or.at(ambiguous, inverse, np.linalg.norm(positions[index]-points[inverse], axis=1) > 1e-5*np.ptp(positions[:,2]))
    keys = np.ascontiguousarray(keys[~ambiguous]).view([('u','i8'), ('v','i8')]).ravel()
    return keys, points[~ambiguous], positions


def registration(source, rigged):
    raw, reference, _ = landmarks(source)
    dst, rig, full = landmarks(rigged)
    keys, i, j = np.intersect1d(raw, dst, return_indices=True)
    if len(keys) < 3 or len(keys) < .95*max(len(raw),len(dst)):
        raise ValueError('Expected matching UV landmarks on the full pre-decimation assets')
    a, b = reference[i], rig[j]
    A, B = a-a.mean(0), b-b.mean(0)
    u, singular, vt = np.linalg.svd(B.T@A)
    rotation = u@vt
    if np.linalg.det(rotation) < 0 or singular[1] < singular[0]*1e-8:
        raise ValueError('Degenerate or reflected landmark registration')
    scale = singular.sum()/(B*B).sum()
    error = np.linalg.norm(B@rotation*scale - A, axis=1)/np.ptp(a[:,2])*100
    if np.percentile(error,95) > .1:
        raise ValueError('Rest meshes disagree after similarity registration')
    upright = full@rotation
    transform = np.eye(4)
    transform[:3,:3] = rotation.T
    transform[:3,3] = -np.array([np.mean([upright[:,0].min(),upright[:,0].max()]),
                                 np.mean([upright[:,1].min(),upright[:,1].max()]), upright[:,2].min()])
    return dict(matched_uvs=len(keys), source_unique_uvs=len(raw), rig_unique_uvs=len(dst),
                scale_rig_to_source=float(scale), rotation_degrees=float(np.degrees(np.arccos(np.clip((np.trace(rotation)-1)/2,-1,1)))),
                p95_rest_error_pct_height=float(np.percentile(error,95)), max_rest_error_pct_height=float(error.max()),
                source_sha256=hashlib.sha256(Path(source).read_bytes()).hexdigest(),
                glb_root_matrix=(BASIS.T@transform@BASIS).T.ravel().tolist())


def snapshots(path):
    load(path)
    rig, mesh = opt.get_character()
    over = opt.weights(mesh,rig)
    if over:
        raise ValueError('Finished character expects at most four influences per vertex')
    poses, bounds, motion = opt.snapshot(rig, mesh)
    lo,hi = opt.clip_range(rig)
    bones = sorted(b.name for b in rig.data.bones)
    rig.data.pose_position='REST'
    bpy.context.view_layer.update()
    rest = opt.world_vertices(mesh)
    rig.data.pose_position='POSE'
    bpy.context.view_layer.update()
    return rig, mesh, poses, bounds, motion, (lo,hi), bones, rest


def verify(model, finished, alignment, preview):
    _,_,before,_,_,frames,bones,rest = snapshots(model)
    rig, mesh, after, bounds, motion, times, new_bones, final_rest = snapshots(finished)
    transform = np.eye(4)
    if alignment != '-':
        matrix = np.asarray(json.loads(Path(alignment).read_text())['glb_root_matrix']).reshape(4,4).T
        transform = BASIS@matrix@BASIS.T
    R = transform[:3,:3]
    if not (np.allclose(R.T@R,np.eye(3),atol=1e-6) and abs(np.linalg.det(R)-1)<1e-6
            and np.allclose(transform[3], [0,0,0,1])):
        raise ValueError('Registration must be a proper rigid transform')
    if frames != times or bones != new_bones or before.shape != after.shape or rest.shape != final_rest.shape:
        raise ValueError('Changed clips, bones or vertices in reimport')
    posed_error = np.linalg.norm(before@R.T+transform[:3,3]-after, axis=-1).max()
    rest_error = np.linalg.norm(rest@R.T+transform[:3,3]-final_rest, axis=-1).max()
    height = np.ptp(final_rest[:,2])
    if max(posed_error,rest_error)>height*1e-5 or motion <= height*1e-6:
        raise ValueError(f'Pose verification failed: {posed_error=}, {rest_error=}, {motion=}')
    if preview != '-':
        opt.save_inspection_scene(rig,mesh,bounds,*times,preview)
    return dict(triangles=opt.triangle_count(mesh), bones=len(bones), reimport_vertices=len(rest),
                frames=list(frames), sampled_poses=len(before), sample_vertices_per_pose=before.shape[1],
                max_world_pose_error_m=float(posed_error), max_rest_error_m=float(rest_error),
                max_animated_displacement_m=motion, rest_height_m=float(height))


if __name__=='__main__':
    mode,*args=sys.argv[sys.argv.index('--')+1:]
    if mode=='align':
        source,rigged,out=args
        report=registration(source,rigged)
    elif mode=='verify':
        model,finished,alignment,out,preview=args
        report=verify(model,finished,alignment,preview)
    else:
        raise ValueError(mode)
    with Path(out).open('x') as stream:
        json.dump(report,stream,indent=2)
    print(json.dumps(report),flush=True)
