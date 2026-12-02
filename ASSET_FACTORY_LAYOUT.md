# Asset Factory — project layout

The root contains the established MPFB-independent asset pipeline. The experimental
MPFB hybrid and armour-fitting work is retained separately; no fitting algorithm
has been rewritten or promoted to production.

## Active tools (run from the project root)

| Script | Purpose |
| --- | --- |
| `generate3d.py` | Pixal3D / ComfyUI image-to-3D |
| `rig3d.py` | MIA automatic rigging and animation |
| `optimized3d_v2.py` | Skinned mesh optimization and GLB validation |
| `build_character.py` | Image/GLB → rigged, optimized character (one animation) |
| `render3d.py` | Asset previews and sprite sheets |
| `generate_music.py` | ACE-Step music |
| `generate_sfx.py` | MOSS sound effects |
| `generate_terrain.py` | Forest path/terrain |
| `generate_tree.py` | Sapling trees |
| `generate_birch.py` | Procedural silver birch |

`workflows/workflow.json` is the Pixal3D workflow used by `generate3d.py`.
`workflows/ace_xl_sft.json` is retained as a reference; `generate_music.py`
constructs its graph in code. `logs/` contains the prior ComfyUI log and is
the destination for subsequent Pixal3D server logs.

## Experiments

- `experiments/mpfb/`: `generate_human.py` (including the useful multi-clip
  baking and validated GLB export), `prepare_wrap.py`, `match_pose.py`,
  `wrap_mesh.py`, `finish_wrapped.py`, `fit_equipment.py`.
  The wrapping helper imports and generator lookup still work because the
  related scripts are kept together. For example:

  ```bash
  python3 experiments/mpfb/generate_human.py --base generated/hybrid_male.blend --export-only --clips idle walking running -o generated/hybrid_export.glb
  ```

- `experiments/armor_fit/fit_armor_v3.py`: latest Codex prototype, retained for
  further development. It is **not a general fitter**: it expects the original
  13,380-vertex, 52-bone hybrid and the specific source cuirass
  `generated/leather_armor_37d9d3ab.glb`. Its root lookup has been adjusted
  for its new location. Existing renders, metrics, and intermediate .blend
  files in `experiments/armor_fit/` on the workstation must be preserved.
  Example reproduction using the sixth iteration and a new output name:

  ```bash
  blender --background generated/hybrid_male.blend --python-exit-code 1 --python experiments/armor_fit/fit_armor_v3.py -- --iteration 6 --output generated/armor_iter06_repro.blend
  ```

## Archive

- `archive/armor_fit/`: fitting prototypes v1 and v2.
- `archive/modular_body/`: split-body and torso-swap prototypes.
- `archive/mpfb/`: previous `generate_human.py.bak`.

Archive files are preserved byte-for-byte. Their historical commands may
need the new script paths if revisited.

## Next direction

Use the original Pixal3D human directly as a canonical character. Preserve
its appearance, UVs and textures; reuse MIA rigging and the existing optimizer.
Develop a general, topology-independent equipment fitter in a new experiment.
Later, consider extracting the multi-animation GLB exporter from the MPFB
experiment. Do not create a new canonical topology unless a concrete need
(e.g. shared morph targets) justifies it.

## Scope and verification

The source ZIP contained scripts, JSON workflows, and one log only. It did
not include local models, `input/`, `generated/`, `animations/`, installed
environments, or Codex's intermediate experiment outputs. The cleanup does
not remove or replace those workstation files.

All 25 original files are retained (23 byte-for-byte, two with path-only
adjustments). Python syntax and archive integrity were checked; Blender,
ComfyUI and MIA were not run as part of this cleanup.

For an existing checkout, use the companion `cleanup_asset_factory.py`
migration script from the project root. It previews moves by default; add
`--apply` to perform them. Do not merely unzip over an existing checkout:
that would leave the old root-level copies behind.
