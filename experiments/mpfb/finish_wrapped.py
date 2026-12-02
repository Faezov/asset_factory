#!/usr/bin/env python3
"""Finish a wrap_mesh.py result into an animated, textured game GLB.

Run in ordinary Python. Uses Blender and the existing generate_human.py.
The wrap result and original MPFB template remain untouched. Base-color
projection is experimental; inspect the output for seam/ray artifacts.
"""
import argparse
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def path(x):
    return Path(x).expanduser().resolve()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--wrap', type=path, default=path('generated/wrap_result_v2.blend'))
    p.add_argument('--template', type=path, help='Override original MPFB .blend recorded by match_pose.py')
    p.add_argument('--animations', nargs='+', type=path, required=True)
    p.add_argument('--preview', default='walking')
    p.add_argument('--resolution', type=int, default=2048, choices=(512,1024,2048,4096))
    p.add_argument('--ray-distance', type=float, default=.10, help='Maximum bake ray distance / body height')
    p.add_argument('--cage', type=float, default=.035, help='Bake cage extrusion / body height')
    p.add_argument('--blender', default=os.environ.get('BLENDER_BIN','blender'))
    p.add_argument('--generator', type=path, default=path(Path(__file__).with_name('generate_human.py')))
    p.add_argument('--overwrite', action='store_true')
    p.add_argument('-o','--output', type=path, required=True)
    a=p.parse_args()
    if a.wrap.suffix.lower()!='.blend' or not a.wrap.is_file():
        p.error(f'Missing wrap result: {a.wrap}')
    if a.template and (not a.template.is_file() or a.template.suffix.lower()!='.blend'):
        p.error('Invalid template .blend')
    if a.output.suffix.lower()!='.glb':
        p.error('Output must end in .glb')
    if not a.generator.is_file():
        p.error(f'Missing existing generator: {a.generator}')
    if not 0<a.cage<a.ray_distance<=.3:
        p.error('Require 0 < cage < ray-distance <= 0.3')
    if any(not f.is_file() or f.suffix.lower()!='.fbx' for f in a.animations):
        p.error('All animation FBX files must exist')
    names=[f.stem for f in a.animations]
    if len(set(names))!=len(names) or a.preview not in names:
        p.error('Use unique animation stems; preview must match one of them')
    exe=shutil.which(a.blender)
    if not exe:
        p.error('Blender not found')
    companion=a.output.with_suffix('.blend')
    rigged=a.output.with_name(a.output.stem+'_rest.blend')
    report=a.output.with_name(a.output.stem+'_wrap_report.json')
    outputs=(a.output,companion,rigged,report)
    if a.wrap in outputs or a.template in outputs:
        p.error('Output cannot overwrite an input')
    if not a.overwrite and any(f.exists() for f in outputs):
        p.error('Output already exists; use another name or --overwrite')
    a.output.parent.mkdir(parents=True,exist_ok=True)
    # Stage the entire build. Publish only after the existing export audit succeeds.
    with tempfile.TemporaryDirectory(prefix='.wrapped_finish_',dir=a.output.parent) as tmp:
        tmp=Path(tmp)
        cfg=tmp/'config.json'; base=tmp/'rest.blend'; info=tmp/'report.json'
        cfg.write_text(json.dumps(dict(template=str(a.template) if a.template else None,
            resolution=a.resolution,ray_distance=a.ray_distance,cage=a.cage,
            base=str(base),report=str(info),protected=[str(f) for f in outputs])))
        print('=== Stage 1: texture projection and canonical rig ===',flush=True)
        subprocess.run([exe,'--background',str(a.wrap),'--python-exit-code','1','--python',
                        str(Path(__file__).resolve()),'--','--worker',str(cfg)],check=True)
        if not base.is_file() or not info.is_file():
            raise RuntimeError('No prepared rig was saved')
        glb=tmp/'character.glb'
        print('=== Stage 2: animation baking, GLB export and round-trip audit ===',flush=True)
        subprocess.run([sys.executable,str(a.generator),'--base',str(base),'--animations',
                        *map(str,a.animations),'--preview',a.preview,'--keep-blend',
                        '--blender',exe,'-o',str(glb)],check=True)
        if not glb.is_file() or not glb.with_suffix('.blend').is_file():
            raise RuntimeError('Generator did not produce both files')
        if not a.overwrite and any(f.exists() for f in outputs):
            raise FileExistsError('An output appeared during the build')
        for src,dst in zip((glb,glb.with_suffix('.blend'),base,info),outputs):
            os.replace(src,dst)
    print('\n=== Finished wrapped character ===')
    for f in outputs:
        print(f)
    print('Inspect texture projection, shoulders, fingers and gait visually before using in production.')


def worker(config):
    import bpy
    import numpy as np
    from mathutils import Matrix, Vector
    from mathutils.bvhtree import BVHTree
    c=json.loads(Path(config).read_text())
    scene=bpy.context.scene
    def get_report(name):
        text=bpy.data.texts.get(name)
        if text is None:
            raise RuntimeError(f'Missing {name}; use output of match_pose.py and wrap_mesh.py')
        return json.loads(text.as_string())
    meta=get_report('pose_match_report.json')
    wrap_report=get_report('mesh_wrap_report.json')
    template=path(c['template'] or meta['template'])
    if not template.is_file():
        raise FileNotFoundError(f'Original MPFB template not found: {template}; use --template')
    if str(template) in c['protected'] or meta.get('target') in c['protected']:
        raise RuntimeError('An output would overwrite an original character')
    body=scene.objects.get('Wrapped_MPFb')
    source=scene.objects.get('Target_Pixal3D')
    posed=scene.objects.get('Template_MPFb')
    if not all(o is not None and o.type=='MESH' for o in (body,source,posed)):
        raise RuntimeError('Expected Wrapped_MPFb, Target_Pixal3D and Template_MPFb')
    if not wrap_report.get('topology_preserved'):
        raise RuntimeError('Wrapping did not preserve topology')
    def coords(mesh):
        x=np.empty(len(mesh.vertices)*3,np.float32);mesh.vertices.foreach_get('co',x)
        return x.reshape(-1,3).astype(np.float64)
    def vertex_ids(mesh):
        attr=mesh.attributes.get('template_vertex_id')
        if attr is None or attr.domain!='POINT' or attr.data_type!='INT':
            raise RuntimeError('Missing template vertex IDs')
        x=np.empty(len(mesh.vertices),np.int32);attr.data.foreach_get('value',x)
        return x
    ids=vertex_ids(body.data)
    if len(np.unique(ids))!=len(ids) or not np.array_equal(ids,vertex_ids(posed.data)):
        raise RuntimeError('Wrapped vertex correspondence invalid')
    if body.modifiers or body.data.shape_keys:
        raise RuntimeError('Expected a static wrapped surface')
    for o in (body,source,posed):
        if max(abs(o.matrix_world[i][j]-Matrix.Identity(4)[i][j]) for i in range(4) for j in range(4))>1e-6:
            raise RuntimeError('Expected common baked world coordinates')
    x=coords(body.data);height=float(np.ptp(x[:,2]))
    if not np.isfinite(x).all() or height<=0:
        raise RuntimeError('Invalid wrapped geometry')
    if not body.data.uv_layers or not source.data.uv_layers:
        raise RuntimeError('Both wrapped template and source require UVs')
    uv=body.data.uv_layers.active.name
    def activate(o):
        if bpy.context.object and bpy.context.object.mode!='OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        for obj in scene.objects:
            obj.select_set(False)
        o.hide_viewport=False;o.hide_render=False;o.hide_set(False)
        o.select_set(True);bpy.context.view_layer.objects.active=o
    # Restore a clean rig and original deform weights by original vertex IDs.
    # The visible wrapped surface has already had MPFB helper faces masked out.
    with bpy.data.libraries.load(str(template),link=False) as (src,dst):
        dst.objects=list(src.objects)
    imported=[o for o in dst.objects if o is not None]
    rigs=[o for o in imported if o.type=='ARMATURE']
    if len(rigs)!=1:
        raise RuntimeError('Original template must contain one rig')
    rig=rigs[0]
    candidates=[o for o in imported if o.type=='MESH' and any(m.type=='ARMATURE' and m.object==rig for m in o.modifiers)]
    if len(candidates)!=1:
        raise RuntimeError('Original template must be undressed with one skinned body')
    original=candidates[0]
    if ids.min()<0 or ids.max()>=len(original.data.vertices):
        raise RuntimeError('Template vertex IDs exceed original mesh size')
    if set(meta['rest_bone_matrices'])!=set(rig.data.bones.keys()):
        raise RuntimeError('Original skeleton differs from recorded pose match')
    if max(abs(rig.data.bones[n].matrix_local[i][j]-m[i][j]) for n,m in meta['rest_bone_matrices'].items() for i in range(4) for j in range(4))>1e-5:
        raise RuntimeError('Original skeleton rest matrices differ; use the original template')
    deform={b.name for b in rig.data.bones if b.use_deform}
    groups={g.index:g.name for g in original.vertex_groups if g.name in deform}
    weights=[]
    for idx in ids:
        row=[(groups[g.group],float(g.weight)) for g in original.data.vertices[int(idx)].groups
             if g.group in groups and g.weight>1e-8]
        # Match the existing GLB export's four-influence policy, explicitly.
        row=sorted(row,key=lambda z:z[1],reverse=True)[:4]
        s=sum(w for _,w in row)
        if s<=0:
            raise RuntimeError(f'Original template vertex {idx} has no deform weights')
        weights.append([(n,w/s) for n,w in row])
    # Texture projection BEFORE the armature is attached. Copy materials so
    # modifications cannot affect any original saved inputs.
    activate(body)
    source.hide_viewport=False;source.hide_render=False;source.hide_set(False)
    posed.hide_set(True);posed.hide_render=True
    textured=0
    for i,mat in enumerate(list(source.data.materials)):
        if mat is None or not mat.node_tree:
            raise RuntimeError('Pixal3D source material has no shader graph')
        mat=mat.copy();source.data.materials[i]=mat
        nodes=mat.node_tree.nodes;links=mat.node_tree.links
        bsdf=next((n for n in nodes if n.type=='BSDF_PRINCIPLED'),None)
        if bsdf is None:
            raise RuntimeError('Expected a Principled BSDF on the Pixal3D target')
        base=bsdf.inputs['Base Color']
        if base.is_linked and any(n.type=='TEX_IMAGE' and n.image for n in nodes):
            textured+=1
        emission=nodes.new('ShaderNodeEmission')
        if base.is_linked:
            links.new(base.links[0].from_socket,emission.inputs['Color'])
        else:
            emission.inputs['Color'].default_value=base.default_value
        out=next((n for n in nodes if n.type=='OUTPUT_MATERIAL' and n.is_active_output),None)
        if out is None:
            out=nodes.new('ShaderNodeOutputMaterial');out.is_active_output=True
        links.new(emission.outputs[0],out.inputs['Surface'])
    if not textured:
        raise RuntimeError('No linked Pixal3D base-color texture survived the preview extraction. Check source material in wrap_result.')
    image=bpy.data.images.new('Wrapped_BaseColor',width=c['resolution'],height=c['resolution'],alpha=True)
    image.generated_color=(0,0,0,0)
    image.colorspace_settings.name='sRGB'
    mat=bpy.data.materials.new('Wrapped_Skin');mat.use_nodes=True
    nodes=mat.node_tree.nodes;links=mat.node_tree.links
    tex=nodes.new('ShaderNodeTexImage');tex.image=image
    for n in nodes:n.select=False
    tex.select=True;nodes.active=tex
    body.data.materials.clear();body.data.materials.append(mat)
    for poly in body.data.polygons:poly.material_index=0
    scene.render.engine='CYCLES';scene.cycles.device='CPU';scene.cycles.samples=8
    source.select_set(True)
    print(f'Baking {c["resolution"]}² base color on MPFB UVs (CPU Cycles)',flush=True)
    result=bpy.ops.object.bake(type='EMIT',use_selected_to_active=True,
        cage_extrusion=c['cage']*height,max_ray_distance=c['ray_distance']*height,
        margin=16,use_clear=True,uv_layer=uv)
    if 'FINISHED' not in result:
        raise RuntimeError('Color bake failed')
    pixels=np.empty(len(image.pixels),np.float32);image.pixels.foreach_get(pixels)
    rgba=pixels.reshape(-1,4)
    if not np.isfinite(rgba).all() or np.max(rgba[:,:3])<.01 or np.std(rgba[:,:3])<1e-4:
        raise RuntimeError('Baked image appears empty or invalid')
    # Alpha is not used as material transparency; some rays may still miss.
    image.pack()
    bsdf=next(n for n in nodes if n.type=='BSDF_PRINCIPLED')
    links.new(tex.outputs['Color'],bsdf.inputs['Base Color'])
    bsdf.inputs['Roughness'].default_value=.65
    print('PASS: base color baked and packed (visual coverage not guaranteed)',flush=True)
    # Keep the original armature object/properties so MPFB's mapper recognizes it.
    # Change the bone rest pose to the recorded pose-matched T pose. We do not
    # stretch bone lengths or recalculate joints from the wrapped surface yet.
    scene.collection.objects.link(rig)
    rig.parent=None;rig.matrix_world=Matrix(meta['template_rig_world'])
    rig.animation_data_clear();rig.data.pose_position='POSE'
    for b in rig.pose.bones:
        if b.constraints:
            raise RuntimeError('Original rig must be unconstrained')
        b.custom_shape=None
    activate(rig)
    bpy.ops.object.mode_set(mode='EDIT')
    try:
        # Preserve connections; disconnect temporarily so setting a child head
        # cannot move a parent tail. Restore only truly coincident connections.
        connected={b.name:b.use_connect for b in rig.data.edit_bones}
        lengths={b.name:b.length for b in rig.data.edit_bones}
        for b in rig.data.edit_bones:b.use_connect=False
        for b in rig.data.edit_bones:
            b.matrix=Matrix(meta['posed_bone_matrices'][b.name])
            b.length=lengths[b.name]
        for b in rig.data.edit_bones:
            if connected[b.name] and b.parent and (b.head-b.parent.tail).length<1e-6:
                b.use_connect=True
    finally:
        bpy.ops.object.mode_set(mode='OBJECT')
    for b in rig.pose.bones:b.matrix_basis=Matrix.Identity(4)
    bpy.context.view_layer.update()
    error=max(abs(rig.data.bones[n].matrix_local[i][j]-m[i][j]) for n,m in meta['posed_bone_matrices'].items() for i in range(4) for j in range(4))
    if not math.isfinite(error) or error>1e-4:
        raise RuntimeError(f'New rest pose differs from recorded pose: {error}')
    # Remove original and preview objects, retain only the new body and rig.
    for o in list(scene.objects):
        if o not in (rig,body):bpy.data.objects.remove(o,do_unlink=True)
    for o in imported:
        if o!=rig and o.name in bpy.data.objects:bpy.data.objects.remove(o,do_unlink=True)
    body.name='Human';rig.name='Human.rig'
    body.vertex_groups.clear()
    new_groups={n:body.vertex_groups.new(name=n) for n in sorted(deform)}
    for i,row in enumerate(weights):
        for n,w in row:new_groups[n].add([i],w,'REPLACE')
    # Avoid changing world geometry when parenting to a nonidentity rig.
    world=body.matrix_world.copy();body.parent=rig;body.matrix_world=world
    arm=body.modifiers.new('Armature','ARMATURE');arm.object=rig
    arm.use_deform_preserve_volume=False
    bpy.context.view_layer.update()
    ev=body.evaluated_get(bpy.context.evaluated_depsgraph_get())
    y=coords(ev.data);m=np.asarray(ev.matrix_world,dtype=float);y=y@m[:3,:3].T+m[:3,3]
    rest_error=float(np.max(np.linalg.norm(y-x,axis=1)))
    if rest_error>max(1e-5,height*1e-5):
        raise RuntimeError(f'Binding changed the rest surface: {rest_error}')
    # Test an actual arm rotation to ensure the mesh is bound.
    test=rig.pose.bones.get('mixamorig:LeftArm') or next((b for b in rig.pose.bones if b.name.endswith('LeftArm')),None)
    if test is None:raise RuntimeError('No left upper arm for deformation test')
    from mathutils import Quaternion
    test.rotation_mode='QUATERNION';test.rotation_quaternion=Quaternion((1,0,0),math.radians(15))
    bpy.context.view_layer.update()
    moved=body.evaluated_get(bpy.context.evaluated_depsgraph_get());z=coords(moved.data)
    mm=np.asarray(moved.matrix_world,dtype=float);z=z@mm[:3,:3].T+mm[:3,3]
    motion=float(np.max(np.linalg.norm(z-y,axis=1)))
    test.matrix_basis=Matrix.Identity(4);bpy.context.view_layer.update()
    if not math.isfinite(motion) or motion<height*.005:
        raise RuntimeError('Armature test did not move the wrapped mesh')
    # Remove irrelevant saved actions, ensure no stale names collide with new clips.
    for a in list(bpy.data.actions):bpy.data.actions.remove(a,do_unlink=True)
    activate(body)
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type=='VIEW_3D':
                shading=area.spaces.active.shading
                shading.type='MATERIAL'
    bpy.ops.file.pack_all()
    info=dict(vertices=len(ids),bones=len(rig.data.bones),rest_pose_matrix_error=error,
        bind_error=rest_error,test_arm_motion=motion,texture_resolution=c['resolution'],
        ray_distance_fraction=c['ray_distance'],cage_fraction=c['cage'],
        wrap_metrics=wrap_report.get('after'),limitations=['Base color only; visual bake coverage not verified',
        'Pose-matched rest joints retained; no new joint-length fit','No equipment fit or MPFB helper geometry in this prototype'])
    print(json.dumps(info,indent=2),flush=True)
    bpy.ops.wm.save_as_mainfile(filepath=c['base'],relative_remap=False)
    Path(c['report']).write_text(json.dumps(info,indent=2))


if __name__=='__main__':
    if '--' in sys.argv and '--worker' in sys.argv[sys.argv.index('--')+1:]:
        args=sys.argv[sys.argv.index('--')+1:]
        worker(args[1])
    else:
        main()
