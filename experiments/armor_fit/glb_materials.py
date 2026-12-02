"""Verify PBR channels, embedded texture pixels, and a common skin in the delivered GLB."""
import hashlib
import io
import json
import struct
import sys
from pathlib import Path
from PIL import Image

def load(path):
    with path.open('rb') as f:
        f.seek(12)
        n,_=struct.unpack('<II',f.read(8))
        doc=json.loads(f.read(n))
        f.read(8)
        data=f.read()
    def texture(info):
        idx=doc['textures'][info['index']]['source']
        v=doc['bufferViews'][doc['images'][idx]['bufferView']]
        start=v.get('byteOffset',0)
        return Image.open(io.BytesIO(data[start:start+v['byteLength']])).convert('RGB')
    return doc,texture

def channels(mat,tex):
    pbr=mat['pbrMetallicRoughness']
    orm=tex(pbr['metallicRoughnessTexture'])
    return {'baseColor':tex(pbr['baseColorTexture']), 'roughness':orm.getchannel('G'),
            'metallic':orm.getchannel('B'),'occlusion':tex(mat['occlusionTexture']).getchannel('R'),
            'normal':tex(mat['normalTexture'])}

def main():
    root=Path(__file__).resolve().parents[2]
    src,read_src=load(next((root/'generated').glob('leather_armor_*.glb')))
    dst,read_dst=load(Path(sys.argv[1]))
    parts=[n for n in dst['nodes'] if 'mesh' in n]
    assert len(parts)==2 and len({n['skin'] for n in parts})==1
    garment=next(n for n in parts if 'LeatherArmor' in n['name'])
    material=dst['meshes'][garment['mesh']]['primitives'][0]['material']
    a=channels(src['materials'][0],read_src)
    b=channels(dst['materials'][material],read_dst)
    results={}
    for name,img in a.items():
        assert img.size==b[name].size and img.tobytes()==b[name].tobytes(),name
        results[name]=dict(size=img.size,pixel_sha256=hashlib.sha256(img.tobytes()).hexdigest())
    out=Path(sys.argv[2])
    out.write_text(json.dumps(results,indent=2))
    print('All five armour PBR texture channels match source pixels.')

if __name__=='__main__':
    main()
