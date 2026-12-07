"""Interpolate sampled garment corrections over a regular lattice."""
import numpy as np

def lattice_field(samples,vectors,points,step=.018):
    # Local averages extended over a smooth grid. This applies a common
    # correction to the inner and outer skins, straps and buckle relief.
    origin=np.minimum(points.min(0),samples.min(0))-3*step
    lim=np.maximum(points.max(0),samples.max(0))+3*step
    size=np.ceil((lim-origin)/step).astype(int)+1
    index=np.rint((samples-origin)/step).astype(int).T
    grid=np.zeros((*size,4))
    np.add.at(grid,tuple(index),np.column_stack((vectors,np.ones(len(samples)))))
    for axis in range(3):
        for _ in range(2):
            grid=(np.roll(grid,1,axis)+2*grid+np.roll(grid,-1,axis))*.25
    grid=grid[:,:,:,:3]/np.maximum(grid[:,:,:,3:],1e-9)
    coord=(points-origin)/step
    base=coord.astype(int)
    f=coord-base
    out=np.zeros_like(points)
    for off in np.ndindex(2,2,2):
        idx=tuple((base+off).T)
        out+=grid[idx]*np.where(off,f,1-f).prod(1)[:,None]
    return out
