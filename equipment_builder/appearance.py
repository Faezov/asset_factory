"""Project a source material to the independent UV charts of a fitting template."""
import bpy
import numpy as np
from .common import triangles,tree,opt


def layout(ob):
    mesh=ob.data
    mesh.calc_loop_triangles()
    loops=np.array([t.loops[:] for t in mesh.loop_triangles])
    uv=np.array([v.uv[:] for v in mesh.uv_layers.active.data])
    return opt.world_vertices(ob)[triangles(ob)],uv[loops]


def tangent_frame(tri,uv):
    e1,e2=tri[:,1]-tri[:,0],tri[:,2]-tri[:,0]
    a,b=uv[:,1]-uv[:,0],uv[:,2]-uv[:,0]
    det=a[:,0]*b[:,1]-b[:,0]*a[:,1]
    def normalized(v):return v/np.maximum(np.linalg.norm(v,axis=1)[:,None],1e-12)
    n=normalized(np.cross(e1,e2))
    t=normalized((e1*b[:,1,None]-e2*a[:,1,None])*np.where(det>=0,1,-1)[:,None])
    return np.stack([t,np.cross(n,t)*np.where(det>=0,1,-1)[:,None],n],axis=1)


def transfer(source,target,folder,size=1024):
    src,suv=layout(source);dst,duv=layout(target)
    ids=np.full((size,size),-1,np.int32)
    pos=np.zeros((size,size,3),np.float32)
    for i,poly in enumerate(duv*size-.5):
        a,b,c=poly
        lo=np.maximum(np.ceil(poly.min(0)).astype(int),0);hi=np.minimum(np.floor(poly.max(0)).astype(int),size-1)
        yy,xx=np.mgrid[lo[1]:hi[1]+1,lo[0]:hi[0]+1]
        u,v=b-a,c-a;det=u[0]*v[1]-u[1]*v[0]
        if abs(det)<1e-9:continue
        dx,dy=xx-a[0],yy-a[1]
        w1=(dx*v[1]-dy*v[0])/det;w2=(dy*u[0]-dx*u[1])/det
        keep=(w1>=-1e-7)&(w2>=-1e-7)&(w1+w2<=1+1e-7)
        x,y=xx[keep],yy[keep]
        ids[y,x]=i
        pos[y,x]=dst[i,0]+w1[keep,None]*(dst[i,1]-dst[i,0])+w2[keep,None]*(dst[i,2]-dst[i,0])
    mask=ids>=0;face=ids[mask];points=pos[mask]
    axes=tangent_frame(dst,duv);normals=axes[face,2]
    bvh=tree(opt.world_vertices(source),triangles(source))
    hits=np.empty_like(points);ix=np.empty(len(points),int)
    for k,(p,n) in enumerate(zip(points,normals)):
        hit,normal,i,_=bvh.ray_cast(p+.075*n,-n,.16)
        if hit is None:hit,normal,i,_=bvh.find_nearest(p)
        hits[k]=hit;ix[k]=i
    e=src[ix,1]-src[ix,0];f=src[ix,2]-src[ix,0];delta=hits-src[ix,0]
    dot=lambda a,b:np.einsum('ij,ij->i',a,b)
    ee,ff,ef=dot(e,e),dot(f,f),dot(e,f)
    det=np.maximum(ee*ff-ef*ef,1e-20)
    a=(ff*dot(delta,e)-ef*dot(delta,f))/det;b=(ee*dot(delta,f)-ef*dot(delta,e))/det
    tex=suv[ix,0]+a[:,None]*(suv[ix,1]-suv[ix,0])+b[:,None]*(suv[ix,2]-suv[ix,0])
    src_axes=tangent_frame(src,suv)[ix]
    mat=source.data.materials[0].copy()
    mat.name='Transferred trouser fabric'
    target.data.materials.append(mat)
    mapped={}
    for node in mat.node_tree.nodes:
        if node.type!='TEX_IMAGE' or not node.image:continue
        old=node.image
        if old.name in mapped:
            node.image=mapped[old.name];continue
        width,height=old.size
        pixels=np.empty(width*height*4,np.float32);old.pixels.foreach_get(pixels)
        pixels=pixels.reshape(height,width,4)
        coord=tex*[width,height]-.5
        left=np.floor(coord).astype(int);frac=coord-left
        rgb=np.zeros((len(ix),3),np.float32)
        for x,y in ((0,0),(1,0),(0,1),(1,1)):
            factor=np.where(x,frac[:,0],1-frac[:,0])*np.where(y,frac[:,1],1-frac[:,1])
            rgb+=factor[:,None]*pixels[(left[:,1]+y)%height,(left[:,0]+x)%width,:3]
        normal_map=any(link.to_node.type=='NORMAL_MAP' for out in node.outputs for link in out.links)
        if normal_map:
            world=np.einsum('ni,nij->nj',2*rgb-1,src_axes)
            local=np.einsum('nj,nij->ni',world,axes[face])
            local[:,2]=np.maximum(local[:,2],.025)
            rgb=.5+.5*local/np.maximum(np.linalg.norm(local,axis=1)[:,None],1e-8)
        canvas=np.ones((size,size,4),np.float32);canvas[mask,:3]=rgb
        covered=mask.copy()
        for _ in range(6):
            expanded=covered.copy()
            for dy,dx in [(0,1),(0,-1),(1,0),(-1,0)]:
                edge=np.roll(covered,(dy,dx),(0,1))&~expanded
                canvas[edge]=np.roll(canvas,(dy,dx),(0,1))[edge]
                expanded|=edge
            covered=expanded
        image=bpy.data.images.new('Projected '+old.name,width=size,height=size,alpha=False,
                                  is_data=old.colorspace_settings.is_data)
        image.colorspace_settings.name=old.colorspace_settings.name
        image.pixels.foreach_set(canvas.ravel())
        image.filepath_raw=str(folder/(image.name+'.png'));image.file_format='PNG';image.save();image.pack()
        mapped[old.name]=image;node.image=image
