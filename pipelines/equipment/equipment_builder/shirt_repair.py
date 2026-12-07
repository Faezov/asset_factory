"""Find a fabric section just inside a generated cuff, collar or hem obstruction."""
import numpy as np
import bpy
import bmesh
from .torso import open_plugs
from .common import opt, triangles
from pipelines.equipment.procedural_vest.review import surface_topology


def vertex_colours(mesh):
    data = mesh.data
    shader = next(n for n in data.materials[0].node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    sockets = shader.inputs['Base Color'].links
    if not sockets or sockets[0].from_node.type != 'TEX_IMAGE':
        raise ValueError('Automatic shirt repair needs a UV-mapped base colour')
    image = sockets[0].from_node.image
    width, height = image.size
    rgba = np.empty(width * height * 4, np.float32)
    image.pixels.foreach_get(rgba)
    uv = np.empty(len(data.loops)*2, np.float32)
    data.uv_layers.active.data.foreach_get('uv', uv)
    xy = (uv.reshape(-1, 2) % 1 * [width, height]).astype(int)
    linear = rgba.reshape(height, width, 4)[xy[:, 1], xy[:, 0], :3]
    rgb = np.where(linear <= .0031308, 12.92*linear, 1.055*linear**(1/2.4)-.055)
    ids = np.empty(len(data.loops), np.int32)
    data.loops.foreach_get('vertex_index', ids)
    colours = np.zeros((len(data.vertices), 3))
    np.add.at(colours, ids, rgb)
    return colours / np.maximum(np.bincount(ids, minlength=len(colours)), 1)[:, None]


def boundary_quality(p, f, colours, rule, name):
    # March a plane inwards. Retain the outermost substantial, fabric-coloured,
    # approximately tubular section. Disconnected fingers or legs yield multiple rings.
    axis, sign = {'right_cuff':(0, -1), 'left_cuff':(0, 1), 'neck':(2, 1), 'hem':(2, -1)}[name]
    coord = sign*p[:,axis]
    if axis == 0:
        arm = rule.sleeves[int(sign > 0)]
        span = arm[2] - arm[1]
        levels = arm[2] - np.linspace(.06,.55,52)*span
        fabric = (coord > arm[1]+.20*span) & (coord < arm[1]+.47*span)
        expected = 2*np.median(arm[4][8:18,2:],axis=0)
    else:
        levels = np.linspace(.965,.875,40) if name=='neck' else -np.linspace(.02,.19,60)
        fabric = (p[:,2]>.41)&(p[:,2]<.66)&(abs(p[:,0])<rule.root*.8)
        expected = None
    base = np.median(colours[fabric],axis=0)
    chroma = colours / np.maximum(colours.sum(1)[:,None],.01)
    base_chroma = base/base.sum()
    edges, inv = np.unique(np.sort(f[:,[0,1,1,2,2,0]].reshape(-1,2),axis=1),axis=0,return_inverse=True)
    inv=inv.reshape(-1,3)
    best=None
    for order,level in enumerate(levels):
        hit=(coord[edges[:,0]]<level)!=(coord[edges[:,1]]<level)
        links=inv[hit[inv]].reshape(-1,2)
        neighbors={}
        for a,b in links:
            neighbors.setdefault(a,[]).append(b);neighbors.setdefault(b,[]).append(a)
        groups=[]
        while neighbors:
            stack=[next(iter(neighbors))];ids=[]
            while stack:
                i=stack.pop()
                if i in neighbors:
                    ids.append(i);stack.extend(neighbors.pop(i))
            e=edges[ids];frac=(level-coord[e[:,0]])/(coord[e[:,1]]-coord[e[:,0]])
            points=p[e[:,0]]+(p[e[:,1]]-p[e[:,0]])*frac[:,None]
            radius=np.ptp(np.delete(points,axis,axis=1),axis=0)
            groups.append((float(np.prod(radius)),e,radius))
        if not groups:continue
        groups.sort(key=lambda g:-g[0])
        area,e,radius=groups[0]
        if area<1e-7:continue
        color_error=np.linalg.norm(chroma[e].mean(1)-base_chroma,axis=1)
        brightness=colours[e].mean((1,2))/base.mean()
        cloth=np.mean((color_error<.022)&(brightness>.79))
        other=sum(g[0] for g in groups[1:])/area
        if axis==0:
            shape=np.maximum(radius/expected-1.25,0).sum()+np.maximum(.65-radius/expected,0).sum()
        elif name=='hem':
            shape=max(0,1-radius[0]/(1.8*rule.root))
        else:
            shape=max(0,radius[0]/(.95*rule.root)-1)
        loss=(1-cloth)+min(other,2)+shape+.11*order/len(levels)
        if best is None or loss<best[0]:best=(loss,level,float(cloth))
    if best is None:raise ValueError(f'Could not locate the {name} fabric boundary')
    field = best[1] - coord
    if name == 'neck':
        # A shirtfront opens lower than the back collar. Remove the remnant under the
        # lacing along the centre line while retaining the raised sides of the collar.
        top = p[p[:,2] > levels[0]-.02]
        centre = np.median(top[:,:2], axis=0)
        width = max(np.ptp(top[:,0])*.53, .02)
        front = np.clip((centre[1]-p[:,1]) / width, 0, 1)
        field -= .09*front*np.exp(-((p[:,0]-centre[0])/width)**2)
    return field,dict(plane=float(best[1]),cloth_fraction=best[2],cost=float(best[0]))


def clean(mesh):
    bm=bmesh.new();bm.from_mesh(mesh.data)
    # Plane cuts can isolate fingers and small pockets without affecting the garment component.
    pending=set(bm.verts);groups=[]
    while pending:
        first=pending.pop();group=[first];stack=[first]
        while stack:
            for e in stack.pop().link_edges:
                for v in e.verts:
                    if v in pending:pending.remove(v);group.append(v);stack.append(v)
        groups.append(group)
    main=max(groups,key=len)
    rest=[v for g in groups if g is not main for v in g]
    if rest:bmesh.ops.delete(bm,geom=rest,context='VERTS')
    # Fill only incidental small loops. Leave the four substantial openings untouched.
    edges={e for e in bm.edges if e.is_boundary}
    loops=[]
    while edges:
        group=[edges.pop()];stack=group[:]
        while stack:
            for v in stack.pop().verts:
                for e in v.link_edges:
                    if e in edges:edges.remove(e);group.append(e);stack.append(e)
        loops.append(group)
    loops.sort(key=lambda g:-sum(e.calc_length() for e in g))
    for g in loops[4:]:
        if sum(e.calc_length() for e in g) < .24*sum(e.calc_length() for e in loops[3]):
            res=bmesh.ops.holes_fill(bm,edges=g,sides=0)
            # Copy adjacent UV corners onto the small patch.
            uv=bm.loops.layers.uv.active
            for face in res.get('faces',[]):
                for loop in face.loops:
                    near=next((l for l in loop.vert.link_loops if l.face!=face),None)
                    if near is not None:loop[uv].uv=near[uv].uv
    bmesh.ops.triangulate(bm,faces=[f for f in bm.faces if len(f.verts)>3])
    bm.to_mesh(mesh.data);bm.free();mesh.data.update()
    return len(rest)


def prepare(source, raw, faces, rule):
    original=source.data.copy()
    colour=vertex_colours(source)
    opened=open_plugs(source,raw,rule.opening_field(raw,faces))
    before=rule.apertures(rule.map(opened),triangles(source))
    bad=[n for n,v in before.items() if v['clear_probes']<4]
    topo=surface_topology(triangles(source).tolist())
    audit=dict(before=before,initial_topology=topo,cuts={})
    if not bad and topo['opening_loops']==4 and not topo['branched_boundary']:
        bpy.data.meshes.remove(original)
        return opened,audit,False
    # Rebuild from the pristine triangles. Keep the ordinary cut at every healthy end.
    old=source.data;source.data=original;bpy.data.meshes.remove(old)
    field=rule.opening_field(raw,faces)
    fields=[]
    for name in bad:
        clip,report=boundary_quality(raw,faces,colour,rule,name)
        fields.append(clip);audit['cuts'][name]=report
    # Contaminated topology can obstruct short axial probes only after the fit.
    # An irregular hem with multiple basal cross sections is also a candidate.
    if bad and 'hem' not in bad and topo['opening_loops']!=4:
        clip,report=boundary_quality(raw,faces,colour,rule,'hem')
        fields.append(clip);audit['cuts']['hem']=report
    # Use pristine triangles around replacement planes, preserving clean cap cuts elsewhere.
    for name in audit['cuts']:
        if name=='neck':mask=raw[:,2]>.53
        elif name=='hem':mask=raw[:,2]<.36
        else:
            arm=rule.sleeves[int(name=='left_cuff')]
            mask=arm[0]*raw[:,0]>arm[1]+.38*(arm[2]-arm[1])
        field[mask]=1
    open_plugs(source,raw,np.minimum.reduce([field,*fields]))
    audit['detached_vertices_removed']=clean(source)
    points=opt.world_vertices(source)
    # Torso registration expects source height to span [0,1] after removing stubs.
    points[:,2]-=points[:,2].min()
    points/=np.ptp(points[:,2])
    return points,audit,True
