# Linen shirt on the canonical walking male

Paired input/linen_shirt.png with the archived Pixal3D result. The source and green trousers are immutable inputs.
Retained source GLB b29ca172f9acbd6e7b6f0b9e0b7de3efda49a4f4c9ec9b5cefdff9cb1e6de4de.

Checkpointed direct_5525893d1762 with its skinned garment, dressed scene and fit measurements.
Validated direct_5525893d1762 on 32 walk frames and rebound its GLB to the original skeleton.
Published /home/bulat/app/AI/asset_factory/experiments/equipment/linen_shirt/shirt/first.glb from direct_5525893d1762.

First complete fit passed the GLB skin, clip, PBR and reattachment checks. Front, back, side and walk renders exposed unintended holes across the exterior hem folds and cuffs. The first candidate and its dressed scene are retained under direct_5525893d1762.
Retained source GLB b29ca172f9acbd6e7b6f0b9e0b7de3efda49a4f4c9ec9b5cefdff9cb1e6de4de.

Checkpointed direct_7ad66e4ac6ba with its skinned garment, dressed scene and fit measurements.
Validated direct_7ad66e4ac6ba on 32 walk frames and rebound its GLB to the original skeleton.
Published /home/bulat/app/AI/asset_factory/experiments/equipment/linen_shirt/shirt/refinement1.glb from direct_7ad66e4ac6ba.

Refinement 1 retained exterior cloth by checking visibility before cutting connected interior plugs. The 35 boundary loops became four; all 20 opening probes pass. Renders show complete hem and cuff folds. Residual biceps exposure in T-pose and underarm contact during the walk motivate the final refinement.
Retained source GLB b29ca172f9acbd6e7b6f0b9e0b7de3efda49a4f4c9ec9b5cefdff9cb1e6de4de.

Checkpointed direct_0436dc24ff98 with its skinned garment, dressed scene and fit measurements.
Validated direct_0436dc24ff98 on 32 walk frames and rebound its GLB to the original skeleton.
Published /home/bulat/app/AI/asset_factory/experiments/equipment/linen_shirt/shirt/refinement2.glb from direct_0436dc24ff98.

Refinement 2 added shape clearance and simultaneous rest/pose constraints. The contact count fell, but the saved T-pose and walking renders show peaked shoulders and bunched underarms. Normalized fit distortion p95 rose from 42.97% to 62.85%. Selected the first refinement, direct_7ad66e4ac6ba, for its clean shoulder outline and continuous sleeves. Both refinements and the first fit remain intact.
Retained source GLB b29ca172f9acbd6e7b6f0b9e0b7de3efda49a4f4c9ec9b5cefdff9cb1e6de4de.
Published /home/bulat/app/AI/asset_factory/equipment/linen_shirt/shirt.glb from direct_7ad66e4ac6ba.

## Selected release

The first refinement, `direct_7ad66e4ac6ba`, is the published shirt. The front lacing, turned collar, gathered sleeves and continuous hem remain readable at character scale. The first fit put holes through several visible folds. The final trial reduced intersections but introduced pointed shoulder seams and bunched underarm triangles in the T-pose; the peaks also show in walking views. The working builder uses the selected fit. Git checkpoints are `819b193` for the initial result, `4e6fe93` for the selected fitting code and `dfb5ff6` for the final trial. [Reference and fit comparison](comparison.jpg) · [Four garment views and walking poses](direct_7ad66e4ac6ba/preview.jpg) · [Godot walking frame](godot_outfit.png)

| Candidate | Boundary loops | Worst walking samples inside body | Greatest sampled depth | Peak shirt triangles crossing trousers | Shoulder / elbow p99 strain |
| --- | ---: | ---: | ---: | ---: | ---: |
| First fit | 35 | 3.08% | 16.76 mm | 81 | 77.81% / 43.15% |
| **Selected** | **4** | **3.71%** | **12.90 mm** | **78** | **82.42% / 45.13%** |
| Final trial | 4 | 2.27% | 27.18 mm | 75 | 85.70% / 47.44% |

Percentages use vertices plus triangle centres deeper than 0.2 mm. The selected shirt had a median rest clearance of 18.84 mm and a 5th percentile of 5.57 mm. At rest, 0.48% of samples were inside the body and no shirt triangle crossed the green trousers. During walking the selected garment's worst p99 edge strain was 46.85% overall. Body p99 was 61.81% around the shoulders and 45.13% around the elbows. Region measurements use a radius of 6.4% of rest body height around each left/right joint. The fitted shoulder and elbow values in the table are the worst per-frame percentiles over the full clip. The shirt retains small skin breakthroughs at the biceps and chest, along with intermittent contact at the waistband. The character mesh is fully present and unmasked.

The release has 23,219 triangles and four unbranched boundary loops. All five probes passed at each of the four openings. Blender reimport found one UV layer, one to four normalized influences per vertex, zero unweighted vertices and at most 0.028 mm deviation when attaching to the original skeleton. The body fingerprint matched and its sampled pose deviation was zero. The green trousers in the scene also match the original mesh, UVs, weights and embedded material images. [Layer check](layer_check.json) The original 4096² albedo and ORM and 2048² tangent normal map match the archived image payloads byte for byte. Godot 4.5 played the single 1.033-second walk and verified all three maps. The engine outfit test attached the green trousers and shirt to the live 22-bone character, hid the shirt independently and captured frame 8. [Fit measurements](direct_7ad66e4ac6ba/fit.json) · [Walking and reimport](direct_7ad66e4ac6ba/metrics.json) · [PBR verification](direct_7ad66e4ac6ba/material.json) · [Godot package test](godot.json) · [Godot outfit test](godot_outfit.json)

### Reproduce

From the repository root, verify the published release and its local checkpoints. The full image and archived-source CLI command is in [AGENTS.md](../../../../AGENTS.md#torso-shirts-and-outfit-layers).

```bash
E="$PWD/experiments/equipment/linen_shirt/shirt"
sha256sum --check "$E/checkpoints.sha256"

# Match the published bytes against the measured Blender candidate.
cmp "$E/direct_7ad66e4ac6ba/shirt.glb" equipment/linen_shirt/shirt.glb

# Run the selected algorithm in a separate, automatically derived workspace.
python3 build_equipment.py input/linen_shirt.png \
  --source-glb generated/archive/linen_shirt_1e9fbf21.glb \
  --character characters/human_male/bald_guy_walking.glb --slot torso \
  --trousers equipment/green_trousers/trousers.glb --triangles 24000 --clearance 0.010 \
  -o equipment/linen_shirt_repro/shirt.glb

# Capture the assembled outfit in the Godot compatibility renderer.
godot4 --rendering-method gl_compatibility --audio-driver Dummy \
  --path experiments/character_pipeline/godot --script "$E/check_outfit.gd" -- \
  "$PWD/characters/human_male/bald_guy_walking.glb" \
  "$PWD/equipment/green_trousers/trousers.glb" "$PWD/equipment/linen_shirt/shirt.glb" \
  "$E/godot_outfit.json" "$E/godot_outfit.png"
```

The selected GLB SHA-256 is `65f22f2e3ea36c13ddaa434cf584423e15e3a9ada488762b3b0057c3c8fd4fb9`. All garment binaries and renders are local files.
