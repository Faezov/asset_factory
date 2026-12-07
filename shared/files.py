"""File fingerprints and JSON records used for pipeline checkpoints."""
import hashlib
import json

def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def record(path,data):
    path.write_text(json.dumps(data,indent=2)+'\n')


def read(path):
    return json.loads(path.read_text())
