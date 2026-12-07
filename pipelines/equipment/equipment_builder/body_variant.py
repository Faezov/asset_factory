"""Create a reversible original-rig body mesh variant by filtering GLB triangle indices only."""
import hashlib
import json
from pathlib import Path
import sys
import numpy as np
from scipy.spatial import cKDTree

sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
from shared.character_glb import Glb


def signature(uv):
    key=np.rint(uv*1e6)
    order=np.lexsort((key[:,:,1],key[:,:,0]),axis=1)
    return np.take_along_axis(uv,order[:,:,None],axis=1).reshape(-1,6)


def opaque(material):
    if material.get('alphaMode','OPAQUE') != 'OPAQUE':
        return False
    extensions=material.get('extensions',{})
    for name,factor,texture in (
        ('KHR_materials_transmission','transmissionFactor','transmissionTexture'),
        ('KHR_materials_diffuse_transmission','diffuseTransmissionFactor','diffuseTransmissionTexture')):
        extension=extensions.get(name,{})
        if extension.get(factor,0)>0 or texture in extension:
            return False
    return True


def variant(character, shirt, mapping, output, report):
    garment=Glb(shirt)
    if not all(opaque(m) for m in garment.doc['materials']):
        raise ValueError('Body masking requires opaque garment materials')
    source=Glb(character)
    mesh,=source.doc['meshes'];primitive,=mesh['primitives']
    indices=source.arr(primitive['indices']).ravel().reshape(-1,3)
    original=source.arr(primitive['attributes']['TEXCOORD_0'])[indices]
    with np.load(mapping) as data:
        hide=data['hide'];uv=data['uv']
    uv[:,:,1]=1-uv[:,:,1]
    if len(uv)!=len(original):raise ValueError('Canonical body triangle count changed')
    tree=cKDTree(signature(original))
    distance,matched=tree.query(signature(uv[hide]),k=2)
    if np.any(distance[:,0]>2e-6) or np.any(distance[:,1]<2e-6) or len(np.unique(matched[:,0]))!=hide.sum():
        raise ValueError('Body UV face correspondence is ambiguous')
    keep=np.ones(len(original),bool);keep[matched[:,0]]=False
    kept=np.ascontiguousarray(indices[keep].ravel())
    original_index=primitive['indices']
    accessor=dict(source.doc['accessors'][original_index])
    accessor.update(bufferView=source.append_view(kept.tobytes()),byteOffset=0,count=len(kept),
                    min=[int(kept.min())],max=[int(kept.max())])
    source.doc['bufferViews'][-1]['target']=34963
    primitive['indices']=len(source.doc['accessors'])
    source.doc['accessors'].append(accessor)
    source.save(output)
    clean=Glb(character);check=Glb(output)
    saved=check.arr(primitive['indices']).reshape(-1,3)
    if not np.array_equal(saved,indices[keep]) or not check.binary.startswith(clean.binary):
        raise ValueError('Body variant failed index or original payload verification')
    def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
    info=dict(body_sha256=sha(character),shirt_sha256=sha(shirt),variant_sha256=sha(output),
              original_triangles=len(keep),retained_triangles=int(keep.sum()),hidden_triangles=int(hide.sum()),
              uv_max_error=float(distance[:,0].max(initial=0)),original_binary_prefix_identical=True)
    Path(report).write_text(json.dumps(info,indent=2)+'\n')


if __name__=='__main__':variant(*map(Path,sys.argv[1:]))
