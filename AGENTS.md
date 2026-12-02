# Asset Factory

## Start here

Work in `~/app/AI/asset_factory` on Ubuntu. Read `experiments/character_pipeline/progress.md` before running a character job. The selected character is `characters/human_male/bald_guy_walking.glb`. Its generation, rig, budget comparison, reference-guided texture repair and walking review are complete. The local release can be reconstructed from three assets and a registration JSON in seconds.

## Architecture and environment

The character path is Pixal3D → Make-It-Animatable (MIA) → Blender rest-mesh decimation → GLB material restoration and rigid registration → Blender and Godot validation. It uses the original Pixal3D body, its UV atlas and the MIA skeleton. Each build carries one motion.

| Component | Responsibility |
| --- | --- |
| `generate3d.py`, `workflows/workflow.json` | Submit a reference image to the sibling `../ComfyUI` in the existing `asset3d` Conda environment. The launcher reports its uniquely named source GLB. |
| `rig3d.py` | Use `../Make-It-Animatable` and the `mia` Conda environment to infer joints and skin weights, then retarget the supplied Mixamo FBX. Keep this full-resolution, animated FBX when comparing budgets. |
| `repair_character_atlas.py` | Optional, profile-driven local repair of the source base colour. Uses the existing MIA environment's NumPy, SciPy, Numba and Pillow. |
| `optimized3d_v2.py` | Simplify a copy of the unposed mesh with Blender, normalize the skin and reimport the export in a second Blender process. `--weld-seams` reconnects split borders before collapse. |
| `finish_character.py`, `character_glb.py`, `character_registration.py` | Restore the source PBR material, optionally substitute the corrected atlas and add a rigid parent. Audit binary payloads and reimport in Blender before publishing. The launcher uses Python 3 with Pillow. Numerical registration runs inside Blender. |
| `build_character.py` | Orchestrate generation or an existing GLB, rigging, optimization and optional finishing. Use `--preserve-source` for this character path. `--corrected-albedo` and `--atlas-profile` each enable it. |
| `render3d.py`, `experiments/character_pipeline/review.py`, `experiments/character_pipeline/godot/` | General previews, matched multi-view Blender renders with deformation measurements, and the small Godot runtime verification project. |

Blender 5.3 is available as `blender`. The workstation has a 12 GB RTX 5070 Ti Laptop GPU and 64 GB RAM. Conda environments live under `~/miniconda3/envs/`. Run heavy inference jobs serially. The runtime check used Godot 4.5 and the OpenGL compatibility renderer.

| Directory | Contents |
| --- | --- |
| `input/`, `animations/` | Original images and motion FBXs. Retain as immutable inputs. |
| `workflows/`, `generated/`, `logs/`, `debug/` | Workflow definitions, raw generated assets, service logs and diagnostics respectively. |
| `experiments/character_pipeline/` | Saved source, high-resolution animated FBX, candidate GLBs, calibration, images, numerical results, release checksums and progress. |
| `characters/`, `equipment/` | Selected game assets. Publish to a new name. |
| `experiments/mpfb/`, `experiments/armor_fit/`, `archive/`, `mpfb_packs/` | Historical hybrid and armour work and asset packs. They are independent of the character path. |

Root-level tree, terrain, music and sound-effect launchers have their own CLIs. Inspect `--help` before running a different stage.

## Reproduce the selected release

From the repository root, check the local checkpoints and create an unused output directory. The checksum file covers the release, its inputs, the budget candidates and principal visual evidence. The large assets and renders are local and gitignored.

```bash
cd ~/app/AI/asset_factory
E="$PWD/experiments/character_pipeline"
R=$(mktemp -d "$E/reproduce.XXXXXX")
sha256sum --check "$E/checkpoints.sha256"
python3 finish_character.py "$E/walk_50k_seams.glb" \
  --source "$E/source.glb" --albedo "$E/corrected_albedo.png" \
  --alignment "$E/release_registration.json" --report "$R/validation.json" \
  -o "$R/bald_guy_walking.glb"
cmp "$R/bald_guy_walking.glb" characters/human_male/bald_guy_walking.glb
```

The expected SHA-256 is `ecd0f9ba489989a0f2c111bdacf201822a74cd483170fa2ed69555a571e9f8b4`. The saved registration includes the original source hash. It contains the same matrix as the first experiment's `alignment.json`. To derive the matrix during finishing, replace `--alignment "$E/release_registration.json"` with `--rigged-fbx "$E/walking.fbx"`. For a packed inspection scene of the **finished** character, add `--preview-blend` to a build with a fresh output name.

The following commands review a new release. Use a fresh `R` for each review. The Godot command opens a render window, samples the walk, saves a 680×680 viewport image and exits. For a runtime-only check, use `--headless` and omit the PNG argument.

```bash
blender -b --factory-startup --python-exit-code 1 -P "$E/review.py" -- \
  "$R/bald_guy_walking.glb" "$R/blender"
godot4 --rendering-method gl_compatibility --audio-driver Dummy \
  --path "$E/godot" --script res://verify_godot.gd -- \
  "$R/bald_guy_walking.glb" "$R/godot.json" "$R/godot_walk.png"
```

## Rebuild an earlier stage only when its inputs change

For a **new** image, this command runs the complete appearance-preserving build. Use the source's actual rest pose. A new image or regenerated mesh with visible texture defects needs its own calibrated profile. The supplied bald-guy profile binds both input files by SHA-256.

```bash
python3 build_character.py input/bald-guy.png --preserve-source \
  --rig-repo ../Make-It-Animatable --pose T-pose --normals \
  --animation animations/walking.fbx --triangles 50000 -o "$R/new_character.glb"
```

For the **saved** source, the combined build also supports automatic texture correction. This longer route runs MIA and decimation. The checkpoint command above skips those completed stages.

```bash
python3 build_character.py "$E/source.glb" --atlas-profile "$E/bald_guy_atlas.json" \
  --reference input/bald-guy.png --rig-repo ../Make-It-Animatable --pose T-pose \
  --normals --animation animations/walking.fbx --triangles 50000 -o "$R/profiled.glb"
```

To retain individual intermediates, choose the stages you need. The generation launcher stores its output and manifest and refuses to repeat a completed generation. For the original experiment each budget used the same rig and walk.

```bash
python3 "$E/generate_source.py"
python3 rig3d.py "$E/source.glb" --repo ../Make-It-Animatable --pose T-pose \
  --normals --animation animations/walking.fbx -o "$R/walking.fbx"
"$HOME/miniconda3/envs/mia/bin/python" repair_character_atlas.py \
  --source "$E/source.glb" --reference input/bald-guy.png --profile "$E/bald_guy_atlas.json" \
  --output "$R/corrected.png" --metrics "$R/atlas_metrics.json"
python3 optimized3d_v2.py "$R/walking.fbx" --triangles 50000 --weld-seams -o "$R/walk_50k.glb"
python3 finish_character.py "$R/walk_50k.glb" --source "$E/source.glb" \
  --albedo "$R/corrected.png" --rigged-fbx "$R/walking.fbx" \
  --report "$R/from_stages.json" -o "$R/from_stages.glb"
```

## Algorithms and limits

**Local colour repair.** Rasterize the original indexed triangles in UV0 at texel centres, barycentrically interpolating the original glTF XYZ at each covered texel. The profile specifies bilateral ellipses in `(abs(X), Y)`, a minimum forward Z and photo calibration in pixels. For a normalized ellipse radius `r`, blend by `smoothstep(clamp((1-r)/feather,0,1))`. Sample RGB bilinearly at `px = x_origin + sign(X)*(x_offset + x_scale*(abs(X)-x_anchor))` and `py = y_origin - y_scale*(Y-y_anchor)`. Match each channel by the median original-to-sampled ratio on the feather rim with alpha below 0.65, source red above 80 and sampled red above 65. The two calibrated regions cover eyes and chest.

For upper-arm and sole regions, take texels below red 83 within 0.006 source units of a dark sample below red 48. Interpolate 12 clean neighbours in **3D** with weights `1/max(distance,0.0003)^2`. The tree uses every fourth clean donor and every sixth dark sample in raster order. Blend by smoothstep of `(83-red)/30`. Extend changed edge colours into the nearest five uncovered padding texels. This changed 3.03% of the atlas and 4.91% of covered texels. All numerical landmarks and thresholds are in `bald_guy_atlas.json`. The method assumes a square, single-primitive, opaque atlas in UV0, consistent source units and a registered frontal view. Occluded details such as the soles are estimates. New characters require reviewed regions and photo calibration.

**Orientation.** In Blender rest space, match per-corner UV pairs rounded to 1e-6. Exclude a UV key if it represents positions farther apart than 1e-5 of body height. Require at least 95% overlap of the remaining keys. Fit the proper rotation by SVD of the centred rig-to-source cross-covariance. A uniform scale is estimated only to measure the rest residual. Reject a reflection, degeneracy or a p95 residual above 0.1% of source height. Rotate the whole rig at its existing scale, centre its rest XY bounds and place the lowest rest point at Z=0. Convert the matrix from Blender to glTF basis and parent the original scene roots under it. This matched 387,392 UVs and corrected 18.620722°. The same operation preserves the animated root and inverse binds. It assumes the source orientation is the desired one and the high-resolution FBX shares the source UVs. Grounding uses rest bounds and provides no foot locking.

**UV seams and skin.** On an isolated rest-mesh copy, cluster boundary vertices within 1e-6 of the largest boundary extent using a KD-tree. Key open edges by the unordered pair of endpoint clusters. Where exactly two edges share a key, union their corresponding vertices. Sum and normalize the seam group's bone weights before welding. Blender keeps UVs per face corner. Apply native Collapse Decimate with triangulation and a target ratio of budget/original count. Keep the four strongest positive deform influences and renormalize before export. This permits UV vertex splits at export. All 9,419 multi-UV positions in this release have identical per-bone weights at their duplicates. Ambiguous coincident edges remain untouched. Simplification can still introduce interpolation artifacts inside a UV island or across a collapsed triangle.

**Materials and animation.** Check that the optimized input's decoded base-colour pixels match the full source. Copy the source PBR material, texture slots, samplers and embedded images. Substitute only the designated corrected base image. The original 4096² occlusion/roughness/metallic (ORM) image and 2048² tangent-space normal image remain byte-identical. Preserve all optimized accessor payloads when remapping buffer views and adding the parent. The finisher audits these bytes, skin and animation descriptors, then checks all rest vertices and up to 12,000 vertices in five poses in a fresh Blender import. Maximum allowed deviation from the expected rigid transform is 1e-5 of character height. It supports core, embedded, uncompressed, single-mesh, single-material GLBs using UV0, dense accessors and one clip on one armature. The runtime verification project expects this particular 22-bone character and its three PBR maps.

## Visual review and release decision

The original contains black islands around the eyes, chest and arms, also present in the decoder's vertex-colour preview. The MIA FBX retained the base colour but lost the ORM and normal maps and introduced a forward tilt. Plain decimation opened visible facial cracks. The restored release is upright, has a readable face and continuous full-body silhouette in the Blender and Godot walking views. [Before/after](experiments/character_pipeline/final_comparison.jpg) · [Four views](experiments/character_pipeline/final_views.jpg) · [Walking sequence](experiments/character_pipeline/final_walk.jpg) · [Godot frame](experiments/character_pipeline/final/godot_walk.png)

| Welded budget | Exported vertices | Open geometric edges | Worst p95 surface offset, % of height |
| --- | ---: | ---: | ---: |
| 25,000 | 20,055 | 0 | 0.02157 |
| **50,000** | **35,661** | **0** | **0.01239** |
| 100,000 | 64,845 | 0 | 0.00718 |

Surface offsets use 6,500 area-weighted samples per direction against the high-resolution skinned mesh, at rest and four walking poses. Each value is the worst directional p95 across those states. The selected 50k asset is 16.37 MiB and 1.8335 m tall at rest. It has zero unweighted vertices, zero edges incident to more than two faces under the geometric edge check, and one 0–31 frame walk sampled at 30 fps. Mean signed trunk pitch went from 19.43° to 0.83° against 1.18° in the input motion. Blender's maximum sampled round-trip pose deviation after registration was 0.000000316 m. Godot verified the skin binding, three maps and 0.600 m maximum world-space joint movement between 12% and 62% of the clip.

Strain is `100 * abs(posed_length/rest_length - 1)` for edges longer than 1e-5 of rest height. Joint regions use edge midpoints within 5.8% of height of the corresponding left or right rest joint. Across all 32 frames, the worst per-frame p99 was 42.31% overall, 64.36% at shoulders, 46.59% at elbows, 47.41% at hips and 63.19% at knees. At the worst frame for extension, 0.343% of edges exceeded 1.5× rest length. The single largest extension was 3.95×, compared with 3.96× on the full-resolution MIA character. These measures include the large rest-to-walk change in arm pose. [Frame metrics](experiments/character_pipeline/final/metrics.json) · [Surface comparisons](experiments/character_pipeline/surfaces.json)

A small triangular colour discontinuity remains in the medial eyebrow in a face close-up. The 100k variant reduces it slightly for twice the triangles. The projected eyelids look soft, the face and fingers lack independent animation, and there is residual shoulder and knee pinching. Use 50k for the current gameplay baseline. For portrait use, first test protecting facial UVs during collapse. For movement quality, inspect local MIA weights around the shoulders and knees against the full-resolution rig. [50k face](experiments/character_pipeline/final/face_front.png) · [100k face](experiments/character_pipeline/hero/face_front.png)

## Working practices

Keep originals and successful checkpoints. Prefer native Blender tools, NumPy and the installed environments. Make a narrow change at a demonstrated failure point and compare it with the saved baseline under matched cameras and lighting. Inspect the face at native render size alongside the full-body view and a moving pose. Record the command, input hashes, findings and paths in the experiment's progress file as each stage passes. A candidate is ready for publication after visual review, skin and deformation checks, and reimport. Use the engine viewport when validating engine appearance.
