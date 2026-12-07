"""Add an equipped switch and a face-domain visibility modifier to a new Blender outfit scene."""
import sys
from pathlib import Path
import bpy
import numpy as np


def driver(owner,prop,shirt,expression):
    fcurve=owner.driver_add(prop)
    var=fcurve.driver.variables.new();var.name='equipped';var.type='SINGLE_PROP'
    var.targets[0].id=shirt;var.targets[0].data_path='["Equipped"]'
    fcurve.driver.expression=expression


def save(scene,indices,output):
    bpy.ops.wm.open_mainfile(filepath=str(scene))
    shirt=bpy.data.objects['Linen Shirt']
    body,=[o for o in bpy.context.scene.objects if o.type=='MESH' and o!=shirt and o.name!='Outfit Trousers']
    m=body.data
    m.calc_loop_triangles()
    hide=np.load(indices)
    poly=np.zeros(len(m.polygons),bool)
    if len(m.polygons)!=len(m.loop_triangles):raise ValueError('Expected triangulated character')
    for i in hide:poly[m.loop_triangles[int(i)].polygon_index]=True
    attr=m.attributes.new('covered_by_shirt','BOOLEAN','FACE')
    attr.data.foreach_set('value',poly)
    nodes=bpy.data.node_groups.new('Covered body faces','GeometryNodeTree')
    for io in ('INPUT','OUTPUT'):
        nodes.interface.new_socket(name='Geometry',in_out=io,socket_type='NodeSocketGeometry')
    src=nodes.nodes.new('NodeGroupInput');dst=nodes.nodes.new('NodeGroupOutput')
    field=nodes.nodes.new('GeometryNodeInputNamedAttribute');field.data_type='BOOLEAN'
    field.inputs['Name'].default_value=attr.name
    delete=nodes.nodes.new('GeometryNodeDeleteGeometry');delete.domain='FACE'
    nodes.links.new(src.outputs['Geometry'],delete.inputs['Geometry'])
    nodes.links.new(field.outputs['Attribute'],delete.inputs['Selection'])
    nodes.links.new(delete.outputs['Geometry'],dst.inputs['Geometry'])
    modifier=body.modifiers.new('Hide skin under equipped shirt','NODES');modifier.node_group=nodes
    shirt['Equipped']=True
    for prop in ('show_viewport','show_render'):driver(modifier,prop,shirt,'equipped')
    for prop in ('hide_viewport','hide_render'):driver(shirt,prop,shirt,'not equipped')
    def face_count(setting):
        shirt['Equipped']=setting;shirt.update_tag();bpy.context.view_layer.update()
        deps=bpy.context.evaluated_depsgraph_get()
        return len(body.evaluated_get(deps).data.polygons)
    full=face_count(False);subset=face_count(True)
    if full!=len(m.polygons) or full-subset!=len(hide) or shirt.hide_render:
        raise ValueError(f'Equipped switch mismatch: {full}, {subset}, removed {len(hide)}')
    bpy.context.preferences.filepaths.save_version=0
    bpy.ops.wm.save_as_mainfile(filepath=str(output))


if __name__=='__main__':save(*map(Path,sys.argv[sys.argv.index('--')+1:]))
