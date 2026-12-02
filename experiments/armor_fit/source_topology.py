"""Count open/nonmanifold edges after identifying coincident UV-seam vertices."""
import json
from pathlib import Path
import numpy as np
root=Path(__file__).resolve().parent
data=np.load(root/'source_geometry.npz')
p,t=data['pos'],data['tri']
points,index=np.unique(p.astype(np.float32),axis=0,return_inverse=True)
faces=index.ravel()[t]
edges=np.concatenate((faces[:,[0,1]],faces[:,[1,2]],faces[:,[2,0]]))
edges.sort(axis=1)
_,degree=np.unique(edges,axis=0,return_counts=True)
poly=points[faces]
area=np.linalg.norm(np.cross(poly[:,1]-poly[:,0],poly[:,2]-poly[:,0]),axis=1)*.5
out=dict(vertices=len(p),unique_positions=len(points),triangles=len(t),boundary_edges=int(np.sum(degree==1)),
         over_two_incident_faces=int(np.sum(degree>2)),zero_area_faces=int(np.sum(area<1e-14)))
(root/'source_topology.json').write_text(json.dumps(out,indent=2))
print(out)
