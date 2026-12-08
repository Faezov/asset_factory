"""Embedded, uncompressed GLB 2.0 resources used by the direct character pipeline."""
import io
import json
import struct
from pathlib import Path



class Glb:
    def __init__(self, path):
        path = Path(path)
        with path.open('rb') as stream:
            magic, version, length = struct.unpack('<4sII', stream.read(12))
            if (magic, version, length) != (b'glTF', 2, path.stat().st_size):
                raise ValueError(f'Invalid GLB header in {path}')
            size, kind = struct.unpack('<I4s', stream.read(8))
            if kind != b'JSON':
                raise ValueError(f'Missing JSON in {path}')
            self.doc = json.loads(stream.read(size))
            size, kind = struct.unpack('<I4s', stream.read(8))
            self.binary = stream.read(size)
            if kind != b'BIN\0' or len(self.binary) != size or stream.read(1):
                raise ValueError(f'Expected one complete embedded buffer in {path}')

    def view(self, index):
        view = self.doc['bufferViews'][index]
        start = view.get('byteOffset', 0)
        end = start + view['byteLength']
        if view.get('buffer', 0) != 0 or start < 0 or end > len(self.binary):
            raise ValueError('Invalid embedded buffer view')
        return memoryview(self.binary)[start:end]

    def arr(self, index):
        # Numerical experiments run in the MIA environment. Material assembly
        # only needs Pillow and works with the ordinary launcher interpreter.
        import numpy as np
        accessor = self.doc['accessors'][index]
        dtype = np.dtype({5120:'i1', 5121:'u1', 5122:'<i2', 5123:'<u2', 5125:'<u4', 5126:'<f4'}[accessor['componentType']])
        width = {'VEC2':2, 'VEC3':3, 'VEC4':4, 'SCALAR':1}[accessor['type']]
        stride = self.doc['bufferViews'][accessor['bufferView']].get('byteStride', width*dtype.itemsize)
        return np.ndarray((accessor['count'], width), dtype, self.view(accessor['bufferView']),
                          offset=accessor.get('byteOffset', 0), strides=(stride, dtype.itemsize))

    def img(self, index):
        from PIL import Image
        data = self.view(self.doc['images'][index]['bufferView'])
        with Image.open(io.BytesIO(data)) as im:
            return im.convert('RGB')

    def append_view(self, data):
        padding = (-len(self.binary)) % 4
        start = len(self.binary) + padding
        self.binary += bytes(padding) + bytes(data)
        self.doc['bufferViews'].append(dict(buffer=0, byteOffset=start, byteLength=len(data)))
        return len(self.doc['bufferViews']) - 1

    def save(self, path):
        self.doc['buffers'][0]['byteLength'] = len(self.binary)
        doc = json.dumps(self.doc, separators=(',', ':')).encode()
        doc += b' ' * ((-len(doc)) % 4)
        buf = self.binary + bytes((-len(self.binary)) % 4)
        with Path(path).open('xb') as stream:
            stream.write(struct.pack('<4sIII4s', b'glTF', 2, 28+len(doc)+len(buf), len(doc), b'JSON'))
            stream.write(doc)
            stream.write(struct.pack('<I4s', len(buf), b'BIN\0'))
            stream.write(buf)
