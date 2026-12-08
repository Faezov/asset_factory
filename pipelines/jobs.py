"""Build command and staged output conventions shared by local pipeline callers."""
import json
import sys

from config.paths import APP_ROOT, MIA_DIR, workspace_file


def staged_model(directory, job):
    raw = directory / "output"
    if job["kind"] == "prop":
        files = list(raw.glob("*.glb"))
        if len(files) > 1:
            raise ValueError("Generator produced multiple GLBs")
        return files[0] if files else None
    path = raw / "model.glb"
    return path if path.is_file() else None


def build_command(workspace, job, directory):
    """Return argv for a queued build using workspace-relative inputs and an absolute job directory."""
    params = job["params"]
    kind = job["kind"]
    cli = [sys.executable, "-u"]
    out = directory / "output"
    if "refinement" in params:
        return [*cli, "-m", "pipelines.refine", workspace_file(workspace, job["image"]),
                out / "model.glb", "--settings", json.dumps(params["refinement"])]
    if kind == "prop":
        return [
            *cli,
            APP_ROOT / "generate3d.py",
            workspace_file(workspace, job["image"]),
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
            APP_ROOT / "build_character.py",
            workspace_file(workspace, job["image"]),
            "--animation",
            workspace_file(workspace, params["motion"]),
            "--pose",
            params["pose"],
            "--normals",
            "--preserve-source",
            "--rig-repo",
            MIA_DIR,
            "--triangles",
            str(params["triangles"]),
            "-o",
            out / "model.glb",
        ]
    if kind != "equipment":
        raise ValueError(f"Unknown pipeline kind: {kind}")
    character = workspace_file(workspace, params["character"])
    if params["slot"] == "vest":
        return [
            *cli,
            APP_ROOT / "generate_equipment.py",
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
        APP_ROOT / "build_equipment.py",
        workspace_file(workspace, job["image"]),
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
            workspace_file(workspace, params["layer"]),
        ]
    elif params["slot"] == "legs":
        cmd.append("--no-vest")
    if params.get("body_mask"):
        cmd.append("--body-mask")
    return cmd
