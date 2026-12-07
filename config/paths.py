"""Resolve application resources, workspace data and external installations separately."""
import os
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ENV = "ASSET_FACTORY_WORKSPACE"


def workspace_path(explicit=None):
    selected = explicit or os.environ.get(WORKSPACE_ENV)
    if selected:
        return Path(selected).expanduser().resolve()
    # Existing installations keep their catalog, relative paths and release history.
    legacy_dirs = (".asset-factory", "input", "animations", "generated", "characters", "equipment", "props")
    if any((APP_ROOT / name).is_dir() for name in legacy_dirs):
        return APP_ROOT
    data = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share"
    return (Path(data).expanduser() / "asset-factory").resolve()


def workspace_file(root, relative):
    """Resolve a catalog or job input inside its workspace, including symlink targets."""
    root = Path(root).resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError("Path outside workspace")
    return path


def configured_path(name, default):
    return Path(os.environ.get(name) or default).expanduser().resolve()


COMFY_DIR = configured_path("ASSET_FACTORY_COMFYUI", APP_ROOT.parent / "ComfyUI")
SFX_DIR = configured_path("ASSET_FACTORY_COMFYUI_SFX", APP_ROOT.parent / "ComfyUI-sfx")
CONDA_ROOT = configured_path("ASSET_FACTORY_CONDA", Path.home() / "miniconda3")
_legacy_mia = Path.home() / "AI/Make-It-Animatable"
_sibling_mia = APP_ROOT.parent / "Make-It-Animatable"
MIA_DIR = configured_path("ASSET_FACTORY_MIA", _sibling_mia if _sibling_mia.exists() or not _legacy_mia.exists() else _legacy_mia)


def pixal_workflow():
    """Use the bundled API workflow, or the workspace copy recovered from ComfyUI."""
    bundled = APP_ROOT / "config/workflows/workflow.json"
    return bundled if bundled.is_file() else workspace_path() / ".asset-factory/workflows/workflow.json"
