# Refinement Workshop compatibility check

Studio optimized copies of the canonical walking male and the green trousers in an isolated library. The Workshop resolved the new trousers on both character versions. It exported the optimized pair together with the original leather vest as three separate skinned meshes. The production workspace and its catalog were untouched.

| Mesh | Original triangles | Final triangles | Max weight-sum error | Largest displacement from frame 0 |
| --- | ---: | ---: | ---: | ---: |
| Character | 50,000 | 25,000 | 1.79 × 10⁻⁷ | 0.644 m |
| Green trousers | 16,328 | 8,164 | 1.20 × 10⁻⁷ | 0.452 m |
| Leather vest | 14,860 | 14,860 | Original vest | 0.102 m |

Blender 5.3.1 reimported both outfits with one 22-joint armature each. All three mesh objects used that armature. On every walking frame from 0 through 31 at 30 fps, every retained vertex had the same evaluated world-space position as its original counterpart. Vertices were matched by local position and named skin weights. Both optimized meshes had at most four influences, valid joint indices and zero unweighted vertices. Bind matrices, animation samples and embedded texture payloads matched byte for byte.

In the matched frame-15 renders, the trouser cuffs, waist and vest silhouette stayed aligned. Of 16,146 pixels covered by either silhouette at half opacity, 16,135 were shared (99.93% intersection over union). The mean absolute RGB channel difference over the shared area was 0.95 on a 0–255 scale. This is one view of one pose. A lower triangle count changes the surfaces between retained vertices. Fine folds and close-fitting layers still need visual inspection. [Walking comparison](../../.asset-factory/qa/refinement-compatibility/walking-comparison.png)

## Compatibility limits at the time of this check

Studio now resolves compatible rigs across mesh versions and can regenerate a mask for a selected body and torso. The following observations describe the earlier refinement checkpoint. [Current Workshop behavior](../../AGENTS.md#character-workshop)

- The checked outfit used discovered, rig-compatible garments and the embedded walk. Studio-generated equipment pinned to a specific character hash requires that exact body. Optimizing a character produces a different hash. Optional prepared clips in `animations/workshop/<character-sha256>/` are also specific to that character file.
- A material-only edit can retain a verified garment mask. Geometry optimization publishes the garment without a mask. A masked outfit containing reversible body indices must be optimized as individual parts. Recheck fit and produce a matching mask before using it on the new topology.
- The test covers dense embedded GLBs with ordinary triangle primitives. The simplifier rejects sparse accessors and unsupported extensions. Shared or interleaved streams may retain unused vertex data. Texture resolution and animation data are independent of the triangle budget.

## Reproduce

The local QA library retains the exports and the measurements in `geometry.json` and `walk.json`. Run the following from the checkout with a fresh destination to reproduce the check. The input fixture is the existing Character Workshop demonstration library.

```bash
qa=.asset-factory/qa/refinement-compatibility-new
~/miniconda3/envs/mia/bin/python -m experiments.refinement_workshop.verify \
  .asset-factory/qa/character-workshop "$qa"
blender -b --factory-startup --python-exit-code 1 \
  -P experiments/refinement_workshop/check_walk.py -- "$qa"
for outfit in reference optimized; do
  ~/miniconda3/envs/mia/bin/python render3d.py "$qa/$outfit.glb" \
    --preview --start 15 --end 15 --angle -65 --elevation 4 --lighting studio \
    --engine cycles --device cpu --samples 12 --size 512 -o "$qa/$outfit-render"
done
```
