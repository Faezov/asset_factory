# Shirt fitting experiment

The original direct linen shirt and the first cage runs remain available. The two first cage scenes are under experiments/equipment/linen_shirt_cage/shirt/cage_ac9e769e0613 and experiments/equipment/belted_shirt_cage/shirt/cage_2b01ea2b5979. Their Blender geometry, reimport, four-view coverage and Godot checks are complete. The archived linen source and the cached belted source are pinned by the respective source.json files. The second image used a manually outlined cutout before generation. The fitter has no image-specific marks.

## Resumed experiment

The long shirt passes all 20 aperture probes. The belted source contains generated hands, a plugged neckline and two trouser stubs below the belt. Its first fitted mesh passes only 3/20 aperture probes. Use the existing sources and proxy scenes. Keep failed geometry and diagnostics for comparison. Report physical intersections separately from masked, on-screen visibility.

The first geometry repair check on the retained belted proxy removed 356 disconnected vertices. The four automatic cuts yielded four simple boundary loops, zero nonmanifold edges, and clear passages in both sleeves and the hem. The neckline still intercepted two pre-fit probes. A curved front neckline and a cage displacement smoothing pass are being tested in the dressed scenes.

Both refined garments were checkpointed and rebound to the original skeleton. Each skin has at most four normalized influences and each garment passes all 20 opening probes. Both retain the three original embedded PBR images. The new sidecars change only the canonical body's triangle index list. The Blender Equipped switch successfully restored all 50,000 triangles. Across 56 states and four cameras per shirt the final mask caused zero new background, unguarded skin or trouser pixels. Fixed-camera ID tests and packed, switchable Blender scenes are under each candidate's pose_review directory.

## Published selection

- **Long linen.** equipment/linen_shirt_refined/shirt.glb, with 23,219 garment triangles. The sleeve length, hem slits, lacing and original folds remain visible. The repaired fitter accepted the existing four openings without additional trimming. The refined cage brought p95 rest edge distortion down from 34.0% to 31.3%. The upper-sleeve contour variation fell from 8.07 to 7.48 mm. The mask hides 4,399 of 50,000 body triangles.
- **Short belted.** equipment/belted_shirt_refined/shirt.glb, with 14,809 garment triangles. Both cuffs now read as fabric around the character's own forearms. The buckle and front lacing survive. Compared with the original generated fabric the sleeves and hem are shorter, the rolled cuffs are thinner and a flesh-toned patch remains near the inner neckline. The repaired mesh has four simple boundaries and 20/20 clear probes, compared with seven boundary components, two nonmanifold edges and 3/20 clear probes on the previous candidate. The mask hides 3,407 body triangles.

The table gives worst visible guarded-skin pixels at 384×384 across four views and every frame in each group. Columns are previous cage, refined garment alone on the full body, and the published refined outfit with body mask. Camera alignment, resolution and body animation are matched. The belt repair changes sleeve length, so its coverage region changes too.

| Shirt | Pose group | Previous | Refined, full body | Equipped |
| --- | --- | ---: | ---: | ---: |
| Linen | Rest | 65 | 67 | 67 |
| Linen | Walk | 80 | 88 | 20 |
| Linen | Run | 212 | 214 | 87 |
| Linen | Arms raised | 68 | 59 | 12 |
| Linen | Forward reach | 162 | 179 | 128 |
| Linen | Elbows flexed | 192 | 201 | 127 |
| Belted | Rest | 198 | 51 | 44 |
| Belted | Walk | 148 | 89 | 2 |
| Belted | Run | 226 | 188 | 79 |
| Belted | Arms raised | 211 | 46 | 0 |
| Belted | Forward reach | 145 | 91 | 60 |
| Belted | Elbows flexed | 144 | 36 | 0 |

The long-shirt comparison with the *same mask policy on the previous cage* scored 21 walking pixels, 75 running, 10 raised, 127 reaching and 125 in elbow flexion. Select the refined linen version for the slightly smoother shoulder contour and lower rest distortion with essentially equivalent walking coverage. The previous geometry remains useful for a running-heavy wardrobe. Some material-ID residuals around the wrist and hand are ordinary skin visible down an open sleeve; the ID maps colour guarded visible skin pink. Other persistent exposures on the running torso and underarm are genuine.

For linen, worst rest/walk penetration depth increased from 17.3 to 19.1 mm. For belted, it decreased from 89.8 to 22.7 mm, while p95 rest distortion fell from 95.3% to 34.7%. Running elbow p99 strain improved from 94.3% to 54.7% on the belted shirt, while running shoulder p99 strain increased from 75.8% to 87.4%. Edge sets and region coverage change with the belted cut. Extreme poses still bunch the sleeves and expose skin near the underarm. Masking has no mechanical effect on these values.

Both GPU-rendered Godot outfits use three independent meshes on one 22-bone skeleton. Godot verified the hashes and tested equipping, removal and re-equipping at runtime. Blender verified exact restoration of all original body faces when unequipped, zero unweighted vertices and maximum attachment errors under 0.033 mm after garment reimport. The running mesh imported with the motion FBX is excluded from the textured previews. The four viewpoints and known motions inform the mask safety veto, so the zero detected collateral pixels apply to this validation set.

[Textured comparison](comparison.jpg) · [Numerical comparison](comparison.json) · [Previous linen cage with the same masking policy](validation/linen_mask_control/masked/visibility.json). Reproduce the two outfits with the commands in [AGENTS.md](../../AGENTS.md). Run `python3 experiments/shirt_cage/compare.py` to rebuild the comparison from checkpoints. The binary assets are stored locally and remain gitignored; verify copies with `sha256sum --check experiments/shirt_cage/checkpoints.sha256`.

A scratch publication of the belted fit through the public CLI reproduced shirt.glb, shirt.body.glb and shirt.body.json byte for byte from the saved fit checkpoint. Put a scratch directory under the project when running Blender or Godot installed via Snap, since the host and snap can have different /tmp directories. A separate check reproduced both body variants exactly and exercised rejection of masked, blended and transmissive garment materials.
