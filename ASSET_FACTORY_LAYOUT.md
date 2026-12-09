# Asset Factory layout

Asset Factory runs locally from a source checkout. One checkout can serve several independent asset libraries. The checkout supplies the application, Blender workers and workflow definitions. Each workspace holds its inputs, outputs and Studio catalog.

## Source tree

| Location | Responsibility |
| --- | --- |
| `studio/` | FastAPI routes, SQLite catalog and queue, subprocess supervision, and the bundled Three.js client under `static/`. |
| `pipelines/jobs.py` | Convert a prop, character or equipment job into CLI arguments and locate the staged GLB. |
| `studio/refinement.py`, `pipelines/refine.py`, `pipelines/geometry.py` | Resolve visible source versions, queue new versions, edit embedded GLB materials and simplify geometry. Regeneration uses the existing generator's saved inputs. |
| `pipelines/characters/` | Character orchestration, optimization, registration, atlas correction and material restoration. |
| `pipelines/equipment/` | Image-to-equipment builds, procedural vests and pose review. `equipment_builder/` holds garment fitting and validation. `procedural_vest/` holds vest geometry and materials. |
| `pipelines/environment/`, `pipelines/render3d.py` | Procedural birch, Sapling trees, terrain and GLB previews. |
| `backends/` | Local Pixal3D, Make-It-Animatable, ACE-Step and MOSS launchers and the ComfyUI progress reader. Model installations and weights live outside the checkout. |
| `shared/` | GLB metadata and binary payloads, file fingerprints, subprocess execution, the deformation lattice and the Blender review scene. |
| `config/` | Path resolution, bundled ComfyUI workflows and the Godot validation project template. |
| `tests/` | Workspace, CLI and Studio regressions runnable with Python's standard unittest runner. |
| `experiments/`, `archive/` | Historical research scripts, reports, release receipts and archived prototypes. See each experiment's progress file for its inputs and release state. |

The root Python scripts remain the public CLI entry points. For example, `python build_character.py --help` and `python -m pipelines.characters.build_character --help` use the same implementation. Historical paths under `equipment_builder/`, `procedural_vest/` and `workflows/` are relative links to the source tree. Edit the implementation in its package.

## Workspace and backend configuration

Run these commands from the checkout to select a library for Studio and CLI jobs.

```bash
export ASSET_FACTORY_WORKSPACE="$HOME/AssetFactory/library"
~/miniconda3/envs/mia/bin/python -m studio
```

Studio's `--workspace DIR` takes precedence over the environment. With neither setting, an existing checkout with a catalog or library directories uses its original files in place. A fresh checkout uses `$XDG_DATA_HOME/asset-factory`, falling back to `~/.local/share/asset-factory`. Explicit positional input paths and output flags resolve from the caller's working directory. Tools that historically place an output beside their input, such as the standalone rigging CLI, retain that convention.

| Workspace path | Contents |
| --- | --- |
| `input/`, `animations/` | Reference images and motion files. Studio lists FBXs from the selected workspace. |
| `generated/` | Raw Pixal3D results, equipment source cache, environment models and audio outputs. |
| `characters/`, `equipment/`, `props/` | Asset library and published GLBs. Body variants and mask manifests belong with the garment. |
| `.asset-factory/` | Studio database, pinned inputs, jobs, logs, thumbnails and previews. |
| `experiments/`, `logs/`, `debug/` | Build checkpoints, rendered comparisons and diagnostics. Historical research can coexist with these outputs in a legacy checkout. |

`ASSET_FACTORY_COMFYUI`, `ASSET_FACTORY_COMFYUI_SFX`, `ASSET_FACTORY_MIA` and `ASSET_FACTORY_CONDA` select the corresponding backend installations. The defaults use sibling ComfyUI checkouts, a sibling or existing legacy MIA installation, and `~/miniconda3`. ComfyUI uses its own input/output directories during execution. The launcher publishes the result into the workspace or the explicit output directory. Godot outfit checks stage the project and scripts in the review directory so the installed Godot snap can see them.

## Metadata, versions and pipeline interfaces

- `shared.assets.glb_info(path)` reads the GLB JSON chunk for triangle, mesh, skin and material counts, clip names and byte size. Both discovery and publication use this inventory. Character and garment builders still perform their own deformation, material and reimport checks.
- Discovered files use the first 24 hexadecimal characters of SHA-256 of the workspace-relative path as their initial asset and version ID. Rescanning a changed file at that path updates the inventory. A Studio build creates a new version under `<folder>/<asset-id>/<job-id>.glb`. The version number is assigned on publication. The SQLite catalog retains version history, removal state and job provenance.
- `pipelines.jobs.build_command(workspace, job, directory)` returns an argument list for a builder subprocess. Pass the resolved workspace and an absolute job directory. The job supplies `kind`, workspace-relative `image` and kind-specific `params`. Studio pins its inputs before queuing a build and passes the workspace to subprocesses through `ASSET_FACTORY_WORKSPACE`. The existing CLIs define each pipeline's options.
- To move a Studio library, close Studio and let active jobs finish before copying the library folders and their matching `.asset-factory/` together. Some historical fit recipes, Blender scenes and research reports record absolute paths. A new workspace can use their verified GLBs directly. Moving checkpoints alone does not relocate those references.
- Equipment source caches use image and workflow digests. Fits also fingerprint worker source files. A code change can select a fresh candidate directory. Existing published versions and previous candidate directories keep their original identifiers.
- Studio stores the reviewed version and its file stamp in `preferred_versions`. Refinement jobs record the source version and originating generation job where available. Material and geometry workers run on the CPU. The linked comparison viewport lives in `studio/static/compare.js`, with version selection and edit controls in `studio/static/refinement.js`.

## Run the regressions

```bash
~/miniconda3/envs/mia/bin/python -m unittest discover -s tests -v
```

The original `python -m unittest studio.test_studio -v` command still runs the Studio suite. The tests use temporary libraries. Character release checks, equipment checksums, backend prerequisites and reproduction commands are in [AGENTS.md](AGENTS.md).

Character Workshop uses `studio/workshop.py` for active-library lookup, SQLite outfit configurations and downloads. `pipelines/characters/outfit.py` assembles the original mesh payloads onto shared character joints. New CLI bakes live in `animations/rigs/<skeleton-id>/`. Studio can also discover legacy `animations/workshop/<character-sha256>/` clips using an available character of the same rig. `shared/rigs.py` computes the rest skeleton identity. Outfit and body-mask receipts still bind exact asset contents. Generated mask pairs live in `.asset-factory/masks/<body-sha256>/<shirt-sha256>/`. The isolated demonstration fixture is under `experiments/character_workshop/`.


Animation Workshop uses `studio/animations.py` for local imports, clip selection, archive/restore and exports. The SQLite `motion_clips` table stores rig identity, provenance, path and archive state. `animations/library/<id>/` holds each immutable edited clip and, for imports, its original source. Copy these folders with the catalog when moving a workspace. `pipelines/characters/workshop_motions.py` retargets FBX. `pipelines/characters/motion_clip.py` extracts precisely timed GLB tracks. Both workshops assemble exports through `pipelines/characters/outfit.py` and use the same Three.js playback controls.
