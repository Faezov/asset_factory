"""Fixed-camera opaque material-ID comparison and optional conservative face selection."""
import json
from pathlib import Path
import sys
import numpy as np
from numba import njit
from scipy.ndimage import label
from scipy.spatial import cKDTree
from PIL import Image

PALETTE=np.array([[40,44,48],[180,142,112],[238,222,186],[91,108,64],[250,30,105]],np.uint8)
VIEWS={'front':0,'quarter':32,'side':90,'back':180}


@njit
def raster(vertices,faces,materials,body_count,size):
    zbuf=np.full((size,size),-np.inf)
    ids=np.zeros((size,size),np.uint8)
    indices=np.full((size,size),-1,np.int32)
    expected=0
    for i in range(len(faces)):
        if i==body_count:expected=np.count_nonzero(ids==4)
        if materials[i]==0:continue
        a,b,c=vertices[faces[i,0]],vertices[faces[i,1]],vertices[faces[i,2]]
        ux,uy=b[0]-a[0],b[1]-a[1];vx,vy=c[0]-a[0],c[1]-a[1]
        det=ux*vy-uy*vx
        if abs(det)<1e-8:continue
        for y in range(max(0,int(np.ceil(min(a[1],b[1],c[1])))),min(size-1,int(np.floor(max(a[1],b[1],c[1]))))+1):
            for x in range(max(0,int(np.ceil(min(a[0],b[0],c[0])))),min(size-1,int(np.floor(max(a[0],b[0],c[0]))))+1):
                du=((x-a[0])*vy-(y-a[1])*vx)/det
                dv=(ux*(y-a[1])-uy*(x-a[0]))/det
                if du<0 or dv<0 or du+dv>1:continue
                z=a[2]+du*(b[2]-a[2])+dv*(c[2]-a[2])
                if z>zbuf[y,x]:
                    zbuf[y,x]=z;ids[y,x]=materials[i];indices[y,x]=i
    return ids,expected,indices


def projected(folder, t, states, size):
    for state in states:
        p=np.load(folder/(state+'.npy'))-t['center']
        for view,angle in VIEWS.items():
            theta=np.deg2rad(angle)
            camera=np.array([[np.cos(theta),np.sin(theta),0],[0,0,-1],[np.sin(theta),-np.cos(theta),0]])
            q=p@camera.T
            q[:,:2]=q[:,:2]*size/(1.17*float(t['height']))+(size-1)/2
            yield state,view,q


def select_mask(folder,t,states,size):
    body=np.load(folder/'body.npz')
    count=int(t['body_faces'])
    faces,types=t['faces'],t['labels']
    observed=np.zeros(count,bool);unsafe=observed.copy()
    walks=[k for k in states if k.startswith('walk_')]
    training={'rest_000',*(walks[i] for i in np.linspace(0,len(walks)-1,8).round().astype(int))}
    for state,_,q in projected(folder,t,states,size):
        raw,_,fid=raster(q,faces,types,count,size)
        layers,_,_=raster(q,faces[count:],types[count:],0,size)
        visible=raw==4
        if state in training:observed[fid[visible & (layers==2)]]=True
        unsafe[fid[visible & (layers!=2)]]=True
    seeds=observed & body['eligible']
    hide=np.zeros(count,bool)
    if seeds.any():
        distance,_=cKDTree(body['centres'][seeds]).query(body['centres'])
        hide=(distance<.027*float(t['height'])) & body['eligible'] & ~unsafe
    # Peeling a covered face can also expose an unguarded body surface in front of
    # the fabric. Restore the front triangle in every pixel where that happens.
    trial=types.copy();trial[np.flatnonzero(hide)]=0
    restore=np.zeros(count,bool)
    for _,_,q in projected(folder,t,states,size):
        raw,_,fid=raster(q,faces,types,count,size)
        masked,_,_=raster(q,faces,trial,count,size)
        wrong=(raw==4) & ((masked==0)|(masked==1)|(masked==3))
        restore[fid[wrong]]=True
    hide &= ~restore
    return hide,dict(additional_veto_faces=int(restore.sum()),guarded_faces=int(body['eligible'].sum()),observed_seeds=int(seeds.sum()),
                     vetoed_nearby_faces=int(np.count_nonzero((distance<.027*float(t['height'])) & body['eligible'] & unsafe)) if seeds.any() else 0,
                     hidden_faces=int(hide.sum()),total_body_faces=count)


def score(ids,state,view,expected,summary,scores,out):
    clip=state.split('_')[0]
    parts,n=label(ids==4)
    largest=int(np.bincount(parts.ravel())[1:].max()) if n else 0
    visible=int(np.count_nonzero(ids==4))
    scores.setdefault(state,{})[view]=dict(visible_pixels=visible,largest_patch_px=largest,covered_body_px=int(expected))
    stat=summary.setdefault(clip,{}).setdefault(view,dict(peak_px=-1,largest_patch_px=0,
        worst_frame=None,peak_fraction=0.,longest_streak_frames=0,streak=0))
    stat['streak']=stat['streak']+1 if largest>=4 else 0
    stat['longest_streak_frames']=max(stat['streak'],stat['longest_streak_frames'])
    stat['largest_patch_px']=max(largest,stat['largest_patch_px'])
    stat['peak_fraction']=max(stat['peak_fraction'],visible/max(1,expected))
    if visible>stat['peak_px']:
        stat.update(peak_px=visible,worst_frame=state)
        Image.fromarray(PALETTE[ids]).save(out/f'{clip}_{view}_worst.png')


def evaluate(folder,out):
    with np.load(folder/'topology.npz') as packed:t=dict(packed)
    data=json.loads((folder/'poses.json').read_text())
    size=384
    states=data['states']
    outputs=[out]
    labels=[t['labels']]
    reports=[dict(summary={},frames={})]
    safety={}
    if (folder/'body.npz').exists():
        hide,safety=select_mask(folder,t,states,size)
        np.save(out/'hidden_faces.npy',np.flatnonzero(hide))
        np.savez_compressed(folder/'mapping.npz',hide=hide,uv=np.load(folder/'body.npz')['uv'])
        masked=t['labels'].copy();masked[np.flatnonzero(hide)]=0
        labels.append(masked);outputs.append(out/'masked')
        outputs[-1].mkdir(exist_ok=True)
        reports.append(dict(summary={},frames={}))
        safety.update(lost_silhouette_pixels=0,new_exposed_skin_pixels=0,new_trousers_pixels=0)
    for state,view,q in projected(folder,t,states,size):
        for i,types in enumerate(labels):
            ids,naked,_=raster(q,t['faces'],types,int(t['body_faces']),size)
            if i==0:
                reference=ids;expected=naked
            else:
                changed=(ids!=reference)
                safety['lost_silhouette_pixels']+=int(np.sum(changed & (ids==0)))
                safety['new_exposed_skin_pixels']+=int(np.sum(changed & (ids==1)))
                safety['new_trousers_pixels']+=int(np.sum(changed & (ids==3)))
            score(ids,state,view,expected,reports[i]['summary'],reports[i]['frames'],outputs[i])
    for report,destination in zip(reports,outputs):
        for views in report['summary'].values():
            for stat in views.values():del stat['streak']
        report.update(resolution=size,outline_local_peak_mm=data['outline_local_peak_mm'],strain_p99=states)
        (destination/'visibility.json').write_text(json.dumps(report,indent=2)+'\n')
    if safety:(out/'mask.json').write_text(json.dumps(safety,indent=2)+'\n')


if __name__=='__main__':evaluate(*map(Path,sys.argv[1:]))
