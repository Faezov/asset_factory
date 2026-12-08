"""Resolve and atomically publish reversible masks for an exact character/torso pair."""
import fcntl
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from config.paths import APP_ROOT


def directory(c, body_hash, shirt_hash):
    return c.file(c.home / "masks" / body_hash / shirt_hash)


def matching(c, shirt, body_hash, shirt_hash):
    cached = directory(c, body_hash, shirt_hash)
    for manifest, variant in [(cached / "body.json", cached / "body.glb"),
                              (shirt.get("manifest"), shirt.get("variant"))]:
        if manifest and manifest.is_file() and variant.is_file():
            record = json.loads(manifest.read_text())
            if record.get("body_sha256") == body_hash and record.get("shirt_sha256") == shirt_hash:
                return dict(manifest=manifest, variant=variant)
    return {}


def generate(c, body, shirt, body_hash, shirt_hash):
    dest = directory(c, body_hash, shirt_hash)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not dest.exists():
            with tempfile.TemporaryDirectory(dir=dest.parent) as scratch:
                work = Path(scratch)
                proc = subprocess.run([sys.executable,"-m","pipelines.equipment.workshop_mask",body,shirt,work],
                                      cwd=APP_ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,text=True)
                if proc.returncode:
                    raise ValueError("Mask generation failed. " + proc.stdout.strip().splitlines()[-1])
                result = work / "result"
                record = json.loads((result / "body.json").read_text())
                if (record["body_sha256"],record["shirt_sha256"]) != (body_hash,shirt_hash):
                    raise ValueError("Inputs changed during mask generation")
                result.rename(dest)
    return json.loads((dest / "body.json").read_text())
