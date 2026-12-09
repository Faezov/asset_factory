# Asset Factory

Asset Factory is a standalone local application. Use the source and workspace map when changing a pipeline or moving a library. [Project layout and interfaces](ASSET_FACTORY_LAYOUT.md)

## Run Asset Factory Studio

```bash
cd ~/app/AI/asset_factory
~/miniconda3/envs/mia/bin/python -m studio
```

Open [the local Studio](http://127.0.0.1:8000). Use `--port 8001` if the default port is occupied. This checkout opens its existing asset library by default. Pass `--workspace /path/to/workspace` to select another library. A clean checkout defaults to the user data directory. The existing `mia` environment has the web dependencies. To install them in a fresh environment, run `python -m pip install -r studio/requirements.txt` with that environment's interpreter.

Choose **Generate asset** and select an **Asset type**. Open **Job queue** for subprocess logs and progress. The plus button in the inspector creates another version of the selected prop, character or equipment asset. Select a version to preview, play its animation or export its GLB.

| Asset type | Inputs and output |
| --- | --- |
| Prop | Upload a PNG, JPEG or WebP. Set the triangle target, sampling steps and seed for Pixal3D. |
| Animated character | Upload a reference image or an unrigged textured GLB, or select an unrigged library version. Choose a motion from the workspace’s `animations/*.fbx`, a source pose and a triangle budget. `build_character.py` rigs and optimizes with normals and `--preserve-source`. Each GLB contains one animation. Subject-specific atlas repair is available through the CLI. |
| Fitted equipment | Choose a skinned, animated target from **Fit to character**. The canonical walking male is preselected when available. Trousers use the existing automatic fitting method with an optional vest layer. Shirts use the cage fitter with an optional trouser layer and reversible opaque-shirt mask. Both accept an image, an uploaded unrigged GLB or an unrigged library version. The procedural leather vest needs only the target character and clearance. |

A completed Studio equipment version offers **View fitted preview** for the builder’s review sheet. The viewport shows the independently removable garment. For masked shirts, export the garment, masked body GLB and mask manifest together. The pinned target body, shirt and body variant must match the hashes in that manifest.

To curate the library, click **Remove** on the asset's thumbnail or **Remove from library** in its inspector. Confirm the asset name in the dialog. The action covers all versions. The GLBs stay in their original locations. Studio remembers the choice across rescans and restarts. Open **Removed assets** in the sidebar and choose **Restore** to bring the asset back with its version history. If a queued job finishes after removal, its output becomes available when you restore the asset.

To free disk space, choose **Delete permanently** beside **Restore**. Verify the name, GLB path and version count, then confirm. This deletes every cataloged GLB version at its workspace path, including discovered originals, and clears its Studio thumbnails. Source images, sibling files and generation logs are retained. Deletion becomes available when the asset's generation jobs finish. If disk cleanup is interrupted, use **Finish deletion** in Removed assets to retry.

| Component | Responsibility |
| --- | --- |
| `studio/server.py`, `studio/catalog.py` | Serve the loopback FastAPI app and index GLBs under `characters/`, `equipment/`, `generated/` and `props/`. Discovery runs at startup, every 30 seconds and on manual rescan. |
| `studio/static/` | Browser UI and bundled Three.js viewer. The viewer loads from the local server. |
| `pipelines/jobs.py`, `studio/worker.py`, `backends/progress.py` | Dispatch `generate3d.py`, `build_character.py`, `build_equipment.py` and `generate_equipment.py` in subprocesses. `render3d.py` creates thumbnails. A local lock serializes Studio GPU jobs. Generation uses the existing ComfyUI and Pixal3D installation. After an interruption the worker can publish a staged GLB or mark the job for retry in the job queue. |
| `.asset-factory/`, `props/`, `characters/`, `equipment/` | Studio stores its SQLite queue, pinned inputs, fitting checkpoints, logs and previews under `.asset-factory/`. Each published GLB has its own `<category-folder>/<asset-id>/<job-id>.glb`. Keep these directories together when moving a library. Raw Pixal3D output, the equipment source cache and generation logs follow the selected workspace. |

The saved Studio smoke test generated a 34,986-triangle UAZ-452 prop from a 35,000-triangle request. Browser checks covered orbit, zoom, character animation, job logs, two versioned exports and the mobile layout. Results and screenshots are in `.asset-factory/qa/`. Run `~/miniconda3/envs/mia/bin/python -m unittest discover -s tests -v` for the Studio and workspace regressions.

The Studio integration check used a separate workspace and copied releases. Chrome queued a character and a layered, masked shirt, played both published animations and verified both downloads byte for byte. The character job recovered the validated staged 50k GLB. The real equipment builder reused the saved cage and pose-review checkpoints and published a 23,219-triangle garment, matching body variant, manifest and fitted preview. The local results are in `.asset-factory/qa/studio-build-integration.json`.

## Asset Refinement Workshop

Launch Studio with the command above and open **Asset refinement** in the sidebar. Pick an asset, a reference version on the left and a candidate on the right. Drag in either view to orbit, pan or zoom both models. **Frame both views** fits their combined bounds. Both views use the same lighting and display the imported pose.

- **Save optimized version** targets a lower triangle count on the candidate. The CPU simplifier processes each material primitive on its original vertices. Retained vertices keep their UVs, normals, skin weights and morph data. The triangle budget is approximate. Shared vertex streams can limit file-size savings. The current path supports uncompressed, dense triangle geometry in embedded GLBs. It rejects assembled outfits with reversible index masks. For an optimized opaque shirt, select its body and torso versions in Character Workshop and choose **Generate body mask**. Review the fit with the mask toggled.
- **Save material version** changes the chosen material's base-color tint, roughness or metallic factor. Tint multiplies the existing texture. Studio converts the color picker's sRGB channels to linear factors and retains alpha. Embedded texture payloads stay byte-identical. Material-only edits to a garment with a valid mask copy the masked body and update its manifest.
- **Regenerate version** runs the original prop, character or equipment pipeline with its pinned source inputs. Change the controls available for that generator. Regeneration starts from the recorded inputs, including when reviewing an edited descendant. **Choose new inputs…** opens the existing build form for an imported asset or a replacement source. Environment assets support comparison, geometry and material edits. Studio has no environment generation form.
- **Approve candidate** makes the reviewed version the library default, including after later builds or a restart. Every edit publishes a separate numbered GLB. The Job queue contains progress, errors and logs. Approval is tied to the file's modification stamp and expires when discovery sees a changed file.

Geometry optimization uses NumPy and the installed `libmeshoptimizer` (including the Blender Snap copy on this workstation). Set `ASSET_FACTORY_MESHOPT` to its shared-library path for another installation. The browser smoke check used an isolated library. It compared the original 699,574-triangle UAZ-452 with a tinted 49,998-triangle version, approved it and verified that preference after publishing another version. The regeneration check verified the submitted seed and reused a staged GLB to exercise publication. [Local comparison screenshot](.asset-factory/qa/refinement-workshop.png)

The 25,000-triangle male and 8,164-triangle green trousers passed Blender reimport and all 32 walking frames alongside the leather vest. Optimized bodies can use equipment with matching joints, hierarchy and rest pose, along with motions for the same skeleton. Each body mask remains specific to the exact body and shirt files. The published verification covers the embedded walk and rig-compatible discovered garments. [Compatibility measurements, limits and reproduction commands](experiments/refinement_workshop/README.md)

## Animation Workshop

Open **Animation Workshop** and choose a character version. Click a library clip to preview it. The viewport supports play, pause, scrubbing and speed. Change **In** and **Out** in seconds to preview a range. **Loop playback** repeats that range or stops at its end. **Save as new clip** stores the range, name and loop setting while retaining its source. Use the library checkboxes and **Export selected clips as GLB** to download the character with the selected animations in library order.

**Import motion** accepts a workspace FBX, an uploaded FBX or an animated GLB. FBX import runs the existing Blender retargeter in a separate CPU process, maps matching bone names after namespace removal, and bakes the active action as in-place rotations. Each target joint needs a matching donor. GLB import accepts the same rest skeleton, including compatible mesh-optimized versions. For a multi-clip GLB, specify the zero-based source clip index. Translation, rotation and scale tracks support linear and step interpolation. Fractional trim boundaries use quaternion spherical interpolation for rotation and preserve step holds. The loop flag is stored in glTF animation extras. Set playback policy in engines that ignore these extras. Looping repeats the selected range and can reveal a seam between dissimilar end poses.

Library clips are available immediately in **Character Workshop** for compatible characters and their removable equipment. Archive and restore manage imported or edited clips. Source files and embedded clips stay available. Saved outfits pin the selected external clip content so archiving another clip cannot change the motion they play.

The isolated sample has the original and optimized characters, a fitted shirt, prepared motions and imported clips. Start it from the checkout:

```bash
~/miniconda3/envs/mia/bin/python -m studio --workspace .asset-factory/qa/animation-workshop
```

Chrome exported Walking, Idle and a trimmed 0.4-second Running cycle. Blender 5.3.1 reimported all three on one 22-joint armature and evaluated movement on each clip. To rerun the check on the preserved browser download:

```bash
blender -b --factory-startup --python-exit-code 1 \
  -P experiments/animation_workshop/check_export.py -- .asset-factory/qa/animation-workshop/export.glb
```

## Start here

The original Ubuntu workstation keeps its checkout and historical library in `~/app/AI/asset_factory`. The reproduction commands below assume this in-place layout. Read `experiments/character_pipeline/progress.md` before running a character job. The selected character is `characters/human_male/bald_guy_walking.glb`. Its generation, rig, budget comparison, reference-guided texture repair and walking review are complete. The local release can be reconstructed from three assets and a registration JSON in seconds.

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

The root launchers retain their original CLI and import names. Character and equipment algorithms live under `pipelines/`, external model launchers under `backends/`, and common GLB and Blender code under `shared/`. The bundled workflows and Godot project template live under `config/`. Tree, terrain, music and sound-effect launchers have their own CLIs. Inspect `--help` before running a different stage.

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

## Image-to-equipment pipeline

The supported slots are `legs` and `torso`. The published medieval trousers asset is [medieval_trousers/trousers.glb](equipment/medieval_trousers/trousers.glb). To see it on the walking character, open the [packed Blender scene](experiments/equipment_trousers/direct_bb5eb43ebe2f/dressed_character.blend) and play frames 0–31. The mesh named `Medieval Trousers` can be hidden or removed. The vest and body have their own meshes on the same armature. [Rendered views](experiments/equipment_trousers/direct_bb5eb43ebe2f/preview.jpg) · [Selection and limitations](experiments/equipment_trousers/progress.md)

### Reproduce the published trousers

Run from the repository root. This command uses the saved, measured candidate and also works when the verified release is already in place. The checksum list covers local binary assets, visual evidence and reports. Keep the ignored binaries when moving the workspace.

```bash
python3 experiments/equipment_trousers/publish_selected.py \
  -o equipment/medieval_trousers/trousers.glb
sha256sum --check experiments/equipment_trousers/checkpoints.sha256
```

The selected fit is `direct_bb5eb43ebe2f`. Its original equipment export also listed an action imported with the vest. The publisher keeps the canonical walk and verifies the entire GLB binary chunk, including the skin, UVs and all embedded images, against the measured file. The published buffer length includes its two existing zero padding bytes. The release SHA-256 is `e404cfbf96d14e7345f4101089c3b5fb3cc3e288fbc12ca34d8fa794ce4e8d83`. The current attachment helper removes the incoming equipment rig and its imported actions after rebinding the mesh. The equipment reviewer checks the serialized joint and clip inventory. [Release manifest](experiments/equipment_trousers/release.json)

### Build from an image or existing garment

`build_equipment.py` runs with system Python and Pillow. Blender workers use Blender's NumPy, its native decimator and BVHs. Image generation additionally uses the existing Pixal3D service. The cache key for the raw GLB includes both input image and workflow hashes. The CLI checkpoints separate source, fit, dressed scene and validation files in its work directory and requires an unused output filename. These commands are for fresh builds.

```bash
python3 build_equipment.py input/trousers.png \
  --character characters/human_male/bald_guy_walking.glb \
  --slot legs --triangles 18000 --clearance 0.010 \
  --work-dir experiments/equipment_trousers_repro \
  -o equipment/medieval_trousers_repro/trousers.glb

python3 build_equipment.py experiments/equipment_trousers/source.glb \
  --character characters/human_male/bald_guy_walking.glb \
  --slot legs --triangles 18000 --clearance 0.010 --method direct \
  --work-dir experiments/equipment_trousers_repro_glb \
  -o equipment/medieval_trousers_repro/from_glb.glb
```

**Source and anatomical rules.** The supported garment is a single unrigged mesh with one embedded PBR material and UV0. The canonical character has a single skinned body, named hips/leg/foot joints and one walk. `equipment_builder/source.py` orients and normalizes a working copy, welds coincident vertices within 1e-7 of normalized height and applies a triangulating collapse to 99% of budget with per-corner UVs. `legs.py` finds the garment's long and lateral axes by principal directions, then tests the gap between legs at each end to identify the cuffs. Front/back follows the source basis with an optional `--yaw 180` correction. Unusual poses or fused legs can defeat these heuristics.

**Direct fit.** The leg rules align hips, knees and ankles in a skeleton-derived frame and cut the garment and character at 77 heights. Persistent separation of the left/right sections locates the crotch. Smoothed cross-section centres and widths map each leg separately, blending into a joint pelvis section. Knee and crotch heights are mapped separately. The target envelope allows room for the original folds. With the existing vest, the waistband follows the hem using a smoothed angular profile and radial clearance. The direct path uses the original PBR material graph and embedded images after export.

**Skin and clearance.** `common.py` transfers distance-weighted skin from ten nearby body vertices. The leg rules limit donors to the hips, lower spine and legs, blend anatomical weight bands across the knees and crotch, and use vest weights at the waistband. The strongest four weights are renormalized. The rest solver smooths distance corrections across neighbouring triangles. `motion.py` evaluates 12 walk poses, maps contact corrections back through the transpose of the blended skinning transform and smooths them on a lattice. Rest displacement in this pass is capped at 35 mm. Requested clearance is a fitting target. Final measurements use the evaluated surfaces.

**Alternative and selection.** `--method template` constructs two leg tubes joined at a crotch seam, with a waist and two cuffs. `appearance.py` projects surface samples to independent 1024² UV charts and converts the source normal map into their tangent frames. Fine geometry such as the dangling cord becomes painted detail. In automatic mode the builder tries this alternative if an aperture passes fewer than three of five probes, or if the direct score exceeds 2.5. The score adds the worst inside-sample percentage to 0.3 times the worst percentage of garment triangles crossing the body. A blocked source aperture or a lower alternative score selects the template. The published trousers were also reviewed visually. [Source views](experiments/equipment_trousers/proxy_d7d8eca7d2d7/preview.jpg) · [Template views](experiments/equipment_trousers/template/preview.jpg)

**Validation.** `review.py` measures garment vertices and triangle centres against the body at rest and every integer walk frame, with an inside threshold of 0.2 mm. A ray-parity check resolves ambiguous nearest-normal signs. BVH overlap separately counts garment triangles crossing the body or vest. Edge strain measures absolute change relative to rest, and body comparison uses the garment's height interval. These checks cover this walk at 30 fps. For the published package, Blender additionally compared rest and five posed geometries after standalone import and reattachment. Godot 4.5 loaded the skin and three PBR maps and played the canonical walk. [Per-frame measurements](experiments/equipment_trousers/direct_bb5eb43ebe2f/metrics.json) · [Blender reimport](experiments/equipment_trousers/release_blender.json) · [Godot playback](experiments/equipment_trousers/release_godot.json)

### Torso shirts and outfit layers

The [linen shirt GLB](equipment/linen_shirt/shirt.glb) contains the shirt, its transport skin and the canonical walking clip. The [packed Blender scene](experiments/equipment/linen_shirt/shirt/direct_7ad66e4ac6ba/dressed_character.blend) has three removable/independent meshes on one rig: body, green trousers and linen shirt. Play frames 0–31. The saved Godot test loads all three library GLBs, attaches both garments to the canonical skeleton and toggles the shirt independently. [Blender views](experiments/equipment/linen_shirt/shirt/direct_7ad66e4ac6ba/preview.jpg) · [Godot walking view](experiments/equipment/linen_shirt/shirt/godot_outfit.png) · [Fit comparison](experiments/equipment/linen_shirt/shirt/comparison.jpg)

From the repository root, the exact release build is:

```bash
python3 build_equipment.py input/linen_shirt.png \
  --source-glb generated/archive/linen_shirt_1e9fbf21.glb \
  --character characters/human_male/bald_guy_walking.glb \
  --slot torso --trousers equipment/green_trousers/trousers.glb \
  --triangles 24000 --clearance 0.010 \
  -o equipment/linen_shirt/shirt.glb
```

The release is already published locally. Use `sha256sum --check experiments/equipment/linen_shirt/shirt/checkpoints.sha256` to verify it. For a fresh build in its own workspace, use the same command with `-o equipment/linen_shirt_repro/shirt.glb`. The builder requires a fresh output name. The archived source matches the retained ComfyUI output byte for byte and visually matches the named image. Its historical workflow hash is unavailable. For a new image, omit `--source-glb` to use the existing Pixal3D launcher and cache. An existing unrigged GLB is also accepted as the positional input.

By default, `equipment/<path>/<file>.glb` uses `experiments/equipment/<path>/<file>/` for its source, proxy, candidate scenes, measurements and renders. An output outside the equipment library uses a sibling `<file>.work/` directory. An explicit `--work-dir` continues to select a particular historical checkpoint. Leg builds retain their vest and direct/template defaults. Shirt builds use the direct fit. Supply the lower layer with `--trousers` or omit it to fit the shirt to the character alone.

**Shirt geometry.** `equipment_builder/torso.py` assumes an upright shirt with two laterally extended sleeves. It finds the horizontal sleeve axis using PCA and locates each sleeve root where transverse mesh sections cease including the lower torso. Smoothed cross-sections provide independent sleeve lengths, centres and radii. A skeleton frame from the upper arms, forearms, hands, neck, head and hips maps the chest and each sleeve to the body. A smooth blend spans each shoulder. The solver clips recessed generated plugs at the collar, hem and cuffs using an implicit contour. Radial visibility tests protect the exterior folds, and connected components isolate the plug. Inserted edge vertices interpolate UV0 independently on each original face. The exporter restores the source material and all three embedded PBR images. The sleeve reach and cut are geometry-driven. Hanging sleeves overlapping the trunk, asymmetric poses and different skeleton conventions are untested.

**Skin and layering.** Nearby skin donors drive the torso. Smooth upper-arm/forearm weights span each elbow, with wrist blending at the cuff and a four-influence cap throughout. At the hem, radial queries against the chosen trousers establish a waistband envelope. Rest clearance and corrections from 12 walking poses reposition the shirt. Validation checks all 32 frames, tests all four fitted openings, measures shoulder and elbow edge strain, fingerprints the body and rebinds the exported garment in a fresh Blender scene. The selected release retains some upper-arm/chest exposure and intermittent waist intersections. [Per-frame metrics](experiments/equipment/linen_shirt/shirt/direct_7ad66e4ac6ba/metrics.json) · [Release decision and verification commands](experiments/equipment/linen_shirt/shirt/progress.md)

### Repaired shirts and reversible body masking

The refined linen and belted shirts are the selected equipped versions for this character. Open [the linen outfit](experiments/equipment/linen_shirt_refined/shirt/cage_65143a451042/pose_review/equipped.blend) or [the belted outfit](experiments/equipment/belted_shirt_refined/shirt/cage_024ecb9ffb43/pose_review/equipped.blend) in Blender. Play the timeline or toggle the shirt object's **Equipped** custom property to remove the garment and restore the complete body together. The ordinary outliner eye only controls object visibility. Each candidate also has an unmasked dressed_character.blend for collision inspection. [Matched pose renders](experiments/shirt_cage/comparison.jpg) · [Measurements and tradeoffs](experiments/shirt_cage/progress.md)

Reproduce from the retained GLBs in the repository root. These commands use fresh output names. The original releases live under equipment/linen_shirt_refined/ and equipment/belted_shirt_refined/. The pose analysis uses the existing mia environment. Godot's optional renderer check needs a display.

```bash
for cut in linen belted; do
  if [ "$cut" = linen ]; then
    source_glb=generated/archive/linen_shirt_1e9fbf21.glb
  else
    source_glb=generated/belted_shirt_4592d4bf.glb
  fi
  python3 build_equipment.py "$source_glb" \
    --character characters/human_male/bald_guy_walking.glb \
    --slot torso --method cage --triangles 24000 --clearance 0.010 \
    --trousers equipment/green_trousers/trousers.glb \
    --body-mask --running animations/running.fbx --godot-check \
    -o "equipment/${cut}_shirt_repro_mask/shirt.glb" || break
done
sha256sum --quiet --check experiments/shirt_cage/checkpoints.sha256
```

**Repair.** The torso cage path first attempts the existing UV-interpolated cap removal on the triangulated proxy. If a passage has fewer than four of five clear axial probes or the boundary inventory is irregular, the repair worker returns to the pristine proxy. For a suspect end it sweeps transverse planes inwards, groups intersected edges by connected contour, and ranks the dominant ring by competing ring area, plausible sleeve or torso span, difference from nearby fabric chromaticity and brightness, and amount of trim. The neckline plane dips at the front centre. It clips the source triangles along the chosen contours, interpolates UVs per original face, keeps the main connected garment and fills small additional boundary loops. It then remeasures the trimmed garment before fitting. This heuristic can shorten a hem or remove a detached ornament. Skin-coloured cloth and skin baked into a neckline can be difficult to separate. The publication gate requires four nonbranching openings, consistent edge winding, zero nonmanifold edges and at least four clear probes at every end. Inspect repair.json and the garment-only views for new cuts.

**Control cage.** The solver builds a 24-sector torso, cuts two armholes and sews sleeve rings with additional sections around each elbow. The named canonical joints and measured cross sections determine cage size and sleeve reach. Each detailed vertex attaches to a nearest cage triangle using barycentric coordinates and a residual in the triangle's local frame. Displacement on the cage handles rest clearance, a lower trouser envelope and collisions sampled in eight walking poses. Ten bounded iterations diffuse the control displacement and weakly couple anatomically corresponding left/right displacements. This retains asymmetric details in the residuals. Smoothed cage skin weights are interpolated onto the detailed shirt, pruned to four and normalized. Inspect control_surface.npz and fit.json for the binding, displacement, construction error and distortion. Fitted deformation and walking intersections remain measurable with masking disabled.

**Mask.** With --body-mask, the build accepts an opaque material, a single triangulated canonical body primitive and unambiguous UV0 triangle correspondence. Body triangles must lie in a skeleton-derived interior region. All three vertices must be over 2.3% of body height from the nearest garment boundary vertex, and a short outward ray from each must intersect the fabric with sufficient incidence. Rest and eight walking poses seed the mask from visible skin with shirt fabric behind it. A 2.7%-of-height neighbourhood connects small patches inside the guarded area. Four fixed views of every validation state veto triangles that would expose background, uncovered skin or trousers. The mask is therefore calibrated for these cameras and poses. Its geometric validity on unseen motions or at a different neckline is unverified.

The separately exported shirt.glb has one skinned garment and the original walk. The optional shirt.body.glb is a full canonical-character container with a filtered body index accessor. All original binary payloads remain intact. This costs about one extra character GLB per outfit. The shirt.body.json manifest binds the three files by SHA-256. In Godot load the variant mesh resource, keep the character's existing body node, Skin and Skeleton3D, and switch the body mesh and shirt visibility together using [the runtime helper](equipment_builder/shirt_mask.gd). The [outfit verifier](equipment_builder/check_outfit.gd) verifies all three hashes before swapping and tests restoration of the original mesh resource. These sidecars currently cover one opaque shirt at a time.

**Validation.** The torso cage path reimports the garment and measures all walking frames against the full canonical body. Its pose review rasterizes opaque material IDs at 384×384 from 0°, 32°, 90° and 180°. It records visible guarded skin pixels, connected patch sizes and persistence. Refined outputs include unmasked and masked reports, worst-frame ID maps, and textured running and arm-pose renders. The running FBX is retargeted in place by bone-name rest-rotation deltas. Running and synthetic raised, forward-reach and flexed-elbow poses are validation motions. Only the canonical walk is shipped in the GLB. Pixel counts use the cuff- and neckline-dependent coverage estimate. A cuff viewed straight down the arm can contribute legitimate skin to this measure. Use the textured render and raw triangle/depth metrics alongside it.

## Workspace selection

`python -m studio --workspace DIR` selects a data directory explicitly. The production CLIs and Studio also accept `ASSET_FACTORY_WORKSPACE`. Existing checkouts containing a library keep their current workspace by default. Clean checkouts use `$XDG_DATA_HOME/asset-factory` or `~/.local/share/asset-factory`. Backend installations can be configured independently with `ASSET_FACTORY_COMFYUI`, `ASSET_FACTORY_COMFYUI_SFX`, `ASSET_FACTORY_MIA` and `ASSET_FACTORY_CONDA`.


Studio and CLI default outputs follow the selected library. Explicit paths follow the calling directory. Use `pipelines.jobs.build_command` when adding a local job caller and `shared.assets` for GLB inventory, version paths and discovery IDs. Keep generator-specific arguments in their existing CLIs. Keep new research under the workspace's `experiments/`. Production modules import their reusable helpers from the source packages.

During the source-layout migration, Blender reproduced the canonical 50k character byte for byte from its saved checkpoints. All 1,068 inventoried asset and working files matched their pre-migration hashes. The character checksum list passed. The historical trousers, linen-shirt and shirt-cage lists referenced seven distinct files already absent on this workstation. Read the applicable progress file and verify local inputs before using those release commands.

## Character Workshop

Open **Character Workshop** in Studio's sidebar. Choose a character and select a shirt or vest for the torso and trousers for the legs. **Unequipped** restores that slot. A verified opaque-shirt mask can be toggled while the animation plays. For a newly optimized body or shirt, **Generate body mask** runs the existing guard-band, ray coverage, multi-view visibility and UV face mapping on the selected pair. The mask worker uses Blender and the existing MIA analysis environment (NumPy, SciPy and Numba). It checks rest, the embedded walk and three arm poses. The pair-specific variant and manifest are cached under `.asset-factory/masks/`. The 25k validation body and reduced linen shirt hid 2,105 triangles and exported both the full and filtered index streams. Other motions and camera angles still merit a visual check. The viewer can switch between rest and embedded clips, pause, scrub and change speed. Save a named outfit to recall its asset versions, mask, clip and speed in the same workspace.

Workshop queries the active library. A saved configuration checks source hashes again before loading or exporting. The local demonstration workspace contains copies of validated fittings and a saved **Village scout** outfit. Launch it with:

```bash
~/miniconda3/envs/mia/bin/python -m studio --workspace .asset-factory/qa/character-workshop
```

To create a fresh demonstration library from the retained workstation checkpoints, run `python3 experiments/character_workshop/prepare_demo.py /path/to/new-demo`. It requires a new destination. To prepare additional in-place rotation clips for a compatible character, use the existing FBXs and a fresh clip name:

```bash
blender -b --factory-startup --python-exit-code 1 -P pipelines/characters/workshop_motions.py -- characters/human_male/bald_guy_walking.glb animations/idle.fbx animations/running.fbx
```

**Export GLB** contains the character's joints, one removable node per garment and each garment's original inverse bind matrices. **Outfit ZIP** also contains the original part GLBs, configuration and active mask sidecars. The masked export retains the full and filtered index accessors in the body's mesh extras under `assetFactoryBodyIndices`. An engine removing the shirt from a masked export must restore the full indices or switch back to the bundled full body. The current assembly supports fitted single-mesh skinned parts with core glTF PBR materials. Existing fit defects can remain visible, particularly at the thigh during running.
