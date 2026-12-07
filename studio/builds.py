"""Compatibility API for Studio's original build adapters."""
from config.paths import APP_ROOT as TOOLS
from pipelines.jobs import build_command, staged_model
from shared.assets import CATEGORIES, FOLDERS, publication

STAGES = {
    "prop": "Generating mesh and textures",
    "character": "Building animated character",
    "equipment": "Fitting and validating equipment",
}


def command(catalog, job, directory):
    return build_command(catalog.root, job, directory)
