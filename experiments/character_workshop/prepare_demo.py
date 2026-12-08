"""Make an independent Workshop test library from the recorded, validated local releases."""
import argparse
import json
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from config.paths import workspace_path
from shared.files import digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="New, empty workspace to create")
    args = parser.parse_args()
    root = workspace_path()
    pack = json.loads(Path(__file__).with_name("demo.json").read_text())
    character = Path("characters/human_male/bald_guy_walking.glb")
    files = [(character, character, pack["character_sha256"])]
    for part in pack["fittings"]:
        source = Path(part["path"])
        folder = part["name"].split(" ·")[0].lower().replace(" ", "_")
        dest = Path("equipment") / folder / (folder + ".glb")
        files.append((source, dest, part["sha256"]))
        if "manifest" in part:
            manifest = Path(part["manifest"])
            hashes = json.loads((root / manifest).read_text())
            if hashes["body_sha256"] != pack["character_sha256"] or hashes["shirt_sha256"] != part["sha256"]:
                raise ValueError(f"Unexpected mask manifest for {part['name']}")
            files.extend([(Path(part["variant"]), dest.with_suffix(".body.glb"), hashes["variant_sha256"]),
                          (manifest, dest.with_suffix(".body.json"), None)])
    clips = root / "animations/workshop" / pack["character_sha256"]
    files.extend((p.relative_to(root), p.relative_to(root), None) for p in clips.glob("*.glb"))
    for source, _, expected in files:
        if not (root / source).is_file() or (expected and digest(root / source) != expected):
            raise ValueError(f"Missing or changed release file: {source}")
    out = args.destination.expanduser().resolve()
    # A fresh directory prevents this fixture from restoring anything to a live library.
    out.mkdir(parents=True, exist_ok=False)
    for source, dest, _ in files:
        (out / dest).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / source, out / dest)
    print(f"Created Workshop demo workspace at {out}")


if __name__ == "__main__":
    main()
