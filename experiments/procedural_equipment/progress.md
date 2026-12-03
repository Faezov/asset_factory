# Procedural leather vest
Read the validated character checkpoint and inspected its GLB and the leather reference. The character has 22 Mixamo joints, one skinned body and a walking clip. The reference shows bound openings, overlapping chest panels and three brass front buckles. Building a separate garment from the rest torso and its original rig.

Pass 1 is saved in `pass1/`, including the dressed blend, standalone vest files, six renders and per-frame validation. The vest has four openings, zero unweighted vertices and a verified clip. Inspection of the back and side showed long inverted folds caused by upper-body rays crossing the open crop. There were 121 crossing outer triangles at rest. The first refinement replaces the open crop with closed sagittal envelopes and corrects painted panel layering.
Pass 2 is saved in `pass2/`. The closed sagittal envelopes removed the long folds and reduced rest intersections from 121 to 5 outer triangles. The maximum sampled depth during walking was about 22 mm. Inspecting the penetrated face centres against their closest body triangles identified the upper arms brushing the lateral pattern at approximately 40–70% of its height. The last refinement reshapes the armscyes and stabilizes the panel rows across the chest.

Pass 3 is selected and published to `equipment/leather_vest/`. The dressed scene, preview sheet and per-frame metrics are saved in this directory. The final GLB was independently reimported, its transport rig was removed, and its mesh was rebound to the original animated character rig. The maximum sampled discrepancy was 0.00663 mm. Character and production files were preserved. Geometry development stopped after the second refinement.

## Selected prototype

Open `dressed_character.blend` to inspect the equipped character or play frames 0–31 at 30 fps. Hide or remove the **Leather Vest** object to unequip it. The scene has one armature. `../../equipment/leather_vest/vest.blend` and `vest.glb` each contain the vest and the matching rig for standalone inspection. In a character scene, parent the imported mesh to the existing armature while preserving its world transform, point the Armature modifier at that rig, then discard the imported rig. The validation script exercises this exact attachment.

[Six views](preview.jpg) · [First working version](pass1/preview.jpg) · [First refinement](pass2/preview.jpg) · [Final walking view](pass3/walk_quarter.png) · [Per-frame metrics](metrics.json)

| Pass | Rest outer triangles crossing the body | Worst walking frame, outer triangles crossing | Worst walking frame, sampled outer points inside | Largest sampled depth during walking |
| --- | ---: | ---: | ---: | ---: |
| 1 | 121 | 239 | 2.516% | 101.13 mm |
| 2 | 5 | 116 | 1.345% | 22.98 mm |
| 3 | 3 | 27 | 0.160% | 13.05 mm |

## Construction

The generator measures a body frame from the hips, feet, neck and bilateral upper-arm joints in the input rig's rest pose. Lower torso rows follow radial body sections taken about the spine. Each upper panel turns over the shoulder on a convex sagittal envelope built from local body samples. Shaping the cut in pattern space leaves a waist, a neckline and two armscyes. The two panels share geometric vertices along the side and shoulder seams and have separate front/back UV charts. A smoothed shell has a configurable 10 mm target inner clearance and 4 mm thickness. The inner surface and cut edges are explicit mesh faces.

The skin transfer blends the 16 nearest body vertices in rest space, redistributing limb influences to torso or clavicle groups. Each vertex keeps its four strongest weights after normalization. The buckles, tongues and rivets belong to the same removable mesh. Seeded leather colour, panel seams and grain use separate embedded colour and tangent-space normal maps. The straps and stitch lines are textured details. The input reference informed the cut, warm chestnut leather and three brass closures. The generator derives its geometry from the body and skeleton and needs neither a pre-made armour mesh nor MPFB.

## Validation and limitations

- The final asset contains 14,860 triangles, four pattern openings, zero bare edges on the thick shell and hardware, and zero degenerate rest triangles. Exterior panels have independent, nondegenerate UVs. The untextured lining and hardware reuse UV space. The six small buckle-tongue end caps have reversed winding along 48 metal edges. The fabric shell is consistently wound.
- Blender's fresh GLB import found two embedded garment maps, three materials, the 22 original bone names, a 0–31 frame clip, no unweighted vertices and at most four influences. The reimported standalone mesh followed the original skeleton within 0.0067 mm over five walking poses. The dressed body's positions, UVs, weights and three packed image hashes matched a fresh import of the input. The five sampled body poses had zero measured deviation.
- For each fabric face, check its centre and vertices against the closest oriented body triangle. Report depths beyond 0.2 mm. Separately check triangle-pair overlap against the full body, including limbs, on the exterior, lining, cut edges and hardware. There are 6,260 sample points on each fabric surface at rest and at each of 32 integer walk frames. Positive sampled clearance can coexist with triangle crossings between samples. At rest the outer surface had zero penetrated samples and three crossing triangles. The median inner clearance was 10.0 mm. In motion at most 10 exterior samples penetrated in a frame. Local contact persists, and the hardware had zero crossing triangles throughout. The check covers this walk at its sampled frames.
- Strain compares absolute edge-length change from rest. The underlying body region comprises edges with rest midpoints within 2.4% of body height of an exterior vest vertex. Both comparisons exclude edges below 0.001% of body height. The worst per-frame p99 was 18.86% on the fabric and 33.79% on the underlying body.
- The final armholes expose more of the lateral ribcage than the leather reference. The upper front still follows the pectoral contour and some shoulder stitching compresses around the crown. The prototype assumes a roughly upright, arms-out rest pose, a single body mesh and the documented Mixamo-style torso landmarks.

## Reproduction

From the repository root, run this command with unused destinations. Blender, NumPy inside Blender, and Pillow in the launcher environment are sufficient. The existing character review helper supplies the studio lighting. The validated input SHA-256 is `ecd0f9ba489989a0f2c111bdacf201822a74cd483170fa2ed69555a571e9f8b4`.

```bash
python3 generate_equipment.py characters/human_male/bald_guy_walking.glb \
  --clearance 0.010 --thickness 0.004 \
  --output-dir equipment/leather_vest_repro \
  --experiment-dir experiments/procedural_equipment/repro
```

The default destinations are the published paths. Existing deliverables are protected. The first working vest and the two refinements remain in `pass1/`, `pass2/` and `pass3/`. The published `metrics.json` also includes the final character-integrity, full-garment contact and winding audit.
