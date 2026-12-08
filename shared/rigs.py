"""Rest skeleton identities for motion libraries, independent of mesh and texture payloads."""
from functools import lru_cache
import hashlib
import json

from shared.assets import glb_document


@lru_cache(maxsize=256)
def _document(path, inode, stamp, size):
    doc = glb_document(path)
    return {"nodes": doc["nodes"], "skins": doc["skins"]}


def rig_document(path):
    st = path.stat()
    return _document(path, st.st_ino, st.st_ctime_ns, st.st_size)


def skeleton_id(doc):
    nodes = doc["nodes"]
    joints = doc["skins"][0]["joints"]
    parents = {c:i for i,n in enumerate(nodes) for c in n.get("children", [])}
    # Include non-joint ancestors: their basis affects rotation retargeting too.
    def lineage(i):
        chain = []
        while i is not None:
            n = nodes[i]
            rotation = n.get("rotation", [0,0,0,1])
            sign = -1 if rotation[max(range(4), key=lambda k: abs(rotation[k]))] < 0 else 1
            transform = n.get("matrix") or [*n.get("translation", [0,0,0]), *(x*sign for x in rotation), *n.get("scale", [1,1,1])]
            chain.append([n.get("name") if i in joints else None, [round(float(x),6) or 0 for x in transform]])
            i = parents.get(i)
            if len(chain) > len(nodes):
                raise ValueError("Invalid joint hierarchy")
        return chain
    data = sorted((nodes[i]["name"], lineage(i)) for i in joints)
    return hashlib.sha256(json.dumps(data,separators=(",",":")).encode()).hexdigest()
