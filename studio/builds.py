"""Translate Studio jobs into the existing local build commands."""

from pathlib import Path
import sys

TOOLS = Path(__file__).resolve().parents[1]
CATEGORIES = {"prop": "Props", "character": "Characters", "equipment": "Equipment"}
FOLDERS = {"prop": "props", "character": "characters", "equipment": "equipment"}
STAGES = {
    "prop": "Generating mesh and textures",
    "character": "Building animated character",
    "equipment": "Fitting and validating equipment",
}


def publication(job):
    return Path(FOLDERS[job["kind"]]) / job["asset"] / (job["id"] + ".glb")


def staged_model(directory, job):
    raw = directory / "output"
    if job["kind"] == "prop":
        files = list(raw.glob("*.glb"))
        if len(files) > 1:
            raise ValueError("Generator produced multiple GLBs")
        return files[0] if files else None
    path = raw / "model.glb"
    return path if path.is_file() else None


def command(catalog, job, directory):
    params = job["params"]
    kind = job["kind"]
    cli = [sys.executable, "-u"]
    out = directory / "output"
    if kind == "prop":
        return [
            *cli,
            TOOLS / "generate3d.py",
            catalog.file(job["image"]),
            "--output-dir",
            out,
            "--progress-file",
            directory / "progress.json",
            "--triangles",
            str(params["triangles"]),
            "--steps",
            str(params["steps"]),
            "--seed",
            str(params["seed"]),
        ]
    if kind == "character":
        return [
            *cli,
            TOOLS / "build_character.py",
            catalog.file(job["image"]),
            "--animation",
            catalog.file(params["motion"]),
            "--pose",
            params["pose"],
            "--normals",
            "--preserve-source",
            "--rig-repo",
            TOOLS.parent / "Make-It-Animatable",
            "--triangles",
            str(params["triangles"]),
            "-o",
            out / "model.glb",
        ]
    character = catalog.file(params["character"])
    if params["slot"] == "vest":
        return [
            *cli,
            TOOLS / "generate_equipment.py",
            character,
            "--clearance",
            str(params["clearance"]),
            "--output-dir",
            directory / "vest",
            "--experiment-dir",
            directory / "review",
        ]
    cmd = [
        *cli,
        TOOLS / "build_equipment.py",
        catalog.file(job["image"]),
        "--character",
        character,
        "--slot",
        params["slot"],
        "--method",
        params["method"],
        "--clearance",
        str(params["clearance"]),
        "--triangles",
        str(params["triangles"]),
        "--work-dir",
        directory / "fit",
        "-o",
        out / "model.glb",
    ]
    if params.get("layer"):
        cmd += [
            "--vest" if params["slot"] == "legs" else "--trousers",
            catalog.file(params["layer"]),
        ]
    elif params["slot"] == "legs":
        cmd.append("--no-vest")
    if params.get("body_mask"):
        cmd.append("--body-mask")
    return cmd
