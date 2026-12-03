"""Publish the measured trouser checkpoint without rerunning generation or fitting."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from character_glb import Glb

SELECTED = HERE / 'direct_bb5eb43ebe2f'
CHARACTER = ROOT / 'characters/human_male/bald_guy_walking.glb'
VEST = ROOT / 'equipment/leather_vest/vest.glb'
SOURCE = HERE / 'source.glb'
RELEASE = ROOT / 'equipment/medieval_trousers/trousers.glb'


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def read(path):
    return json.loads(path.read_text())


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('-o', '--output', type=Path, required=True)
    out = cli.parse_args().output.resolve()
    measured = SELECTED / 'trousers.glb'
    metrics = read(SELECTED / 'metrics.json')
    material = read(SELECTED / 'material.json')
    recipe = read(SELECTED / 'recipe.json')
    expected = {measured: metrics['sha256'], CHARACTER: recipe['character'],
                VEST: recipe['vest'], SOURCE: recipe['source']}
    if material['source_sha256'] != recipe['source'] or any(sha(p) != h for p, h in expected.items()):
        raise ValueError('Selected garment or reference checksum changed')
    if out in expected or out.suffix != '.glb':
        raise ValueError('Choose a separate GLB destination')

    candidate = Glb(measured)
    wanted, = [a['name'] for a in Glb(CHARACTER).doc['animations']]
    keep = [a for a in candidate.doc['animations'] if a['name'] == wanted]
    discarded = [a['name'] for a in candidate.doc['animations'] if a['name'] != wanted]
    if len(keep) != 1 or discarded != [wanted + '.001']:
        raise ValueError('Unexpected animation inventory in checkpoint')
    candidate.doc['animations'] = keep
    buffer, = candidate.doc['buffers']
    data_length = buffer['byteLength']
    if not 0 <= len(candidate.binary) - data_length <= 3 or any(candidate.binary[data_length:]):
        raise ValueError('Unexpected GLB binary padding')
    # Glb.save includes the existing end padding in the declared buffer length.
    expected_doc = dict(candidate.doc, buffers=[dict(buffer, byteLength=len(candidate.binary))])
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        staged = Path(tmp) / 'one-clip.glb'
        candidate.save(staged)
        saved = Glb(staged)
        if saved.doc != expected_doc or saved.binary != candidate.binary:
            raise ValueError('Packaged GLB differs from the selected animation and buffer layout')
        package_hash = sha(staged)
        if out.exists():
            current = sha(out)
            if current != package_hash:
                if out != RELEASE or current != expected[measured]:
                    raise FileExistsError(out)
                os.replace(staged, out)
        else:
            out.hardlink_to(staged)
    if out == RELEASE:
        rel = lambda p: str(p.relative_to(ROOT))
        manifest = dict(output=rel(out), candidate=rel(SELECTED), source=rel(SOURCE),
                        method='direct', glb_sha256=package_hash, scene=rel(SELECTED / 'dressed_character.blend'),
                        measured_glb_sha256=expected[measured], binary_chunk_sha256=hashlib.sha256(saved.binary).hexdigest(),
                        retained_clip=wanted, removed_clips=discarded,
                        declared_buffer_padding_bytes=len(saved.binary) - data_length,
                        validation=[rel(HERE / report) for report in ('release_blender.json', 'release_godot.json')])
        with tempfile.NamedTemporaryFile(mode='w', dir=HERE, delete=False) as stream:
            stream.write(json.dumps(manifest, indent=2) + '\n')
        os.replace(stream.name, HERE / 'release.json')
    print(package_hash, out)


if __name__ == '__main__':
    main()
