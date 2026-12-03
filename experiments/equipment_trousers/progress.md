# Image-to-equipment trousers

The reference is a dark, weathered pair of drawstring trousers with a broad band, two metal eyelets, full thighs, folded calves and narrow cuffs. The supplied filename on disk had a trailing period. The documented input path now points to the same PNG bytes. Started the existing Pixal3D workflow and retained its log.

Pixal3D completed in 204 seconds. The immutable, full-resolution GLB is saved as source.glb with provenance in source.json. Repeat fitting from this checkpoint.

Inspected all four views of the generated 699,932-triangle garment. The frontal tie and eyelets are present, both cuffs are hollow, and there are small dark marks on one back thigh. The working proxy contains 17,820 triangles and retains the source corner UVs.

Checkpointed direct1 with its skinned garment, dressed scene and fit measurements.

Checkpointed template with its skinned garment, dressed scene and fit measurements.
Validated template on 32 walk frames and rebound its GLB to the original skeleton.
Validated direct1 on 32 walk frames and rebound its GLB to the original skeleton.

Compared the direct and procedural-transfer candidates under identical lighting. The direct candidate preserves the projecting drawstring and eyelets, individual cuff bands and folded silhouette. The independent template received all three projected PBR maps and has a clean outline but noticeably flatter folds, a painted-on tie and a stretched waist projection. Kept the direct candidate for refinements. Its first fit crosses the vest around most of the belt.

Checkpointed direct2 with its skinned garment, dressed scene and fit measurements.
Validated direct2 on 32 walk frames and rebound its GLB to the original skeleton.

The lower-crotch direct fit, with a vest-driven waist, removed all vest intersections across both rest and the complete walk. The nearest-normal contact test overestimated some ankle depths. A parity probe confirmed the worst ankle sample was outside. Using three-ray arbitration in the final audit and regularizing per-leg weights for the high-strain crotch.
Retained source GLB 7efeec1a1fe4ceabeb8b8843523d9c3a1d06a06e77c3eb768eb86e71ad991eb6.

Checkpointed direct_bb5eb43ebe2f with its skinned garment, dressed scene and fit measurements.
Validated direct_bb5eb43ebe2f on 32 walk frames and rebound its GLB to the original skeleton.
Published /home/bulat/app/AI/asset_factory/equipment/medieval_trousers/trousers.glb from direct_bb5eb43ebe2f.

## Published release, 4 December 2026

Selected **direct_bb5eb43ebe2f** after inspecting the saved source, template, fitted garment and walking views. The direct fit keeps the cord and eyelets in relief, the uneven folds at the calves and the separate cuff bands. The template flattens those features and smears the inner waistband. The generated material is lighter and greyer than the dark brown reference, and the rear thigh has small dark marks already visible on the generated mesh. [Reference](../../input/trousers.png) · [Generated garment](proxy_d7d8eca7d2d7/preview.jpg) · [Projected template](template/preview.jpg) · [Selected result](direct_bb5eb43ebe2f/preview.jpg)

| Saved fit | Triangles | Peak body-crossing triangles | Peak vest-crossing triangles | Worst per-frame p99 garment edge strain |
| --- | ---: | ---: | ---: | ---: |
| First direct fit | 17,820 | 240 | 1,019 | 68.11% |
| Projected template | 16,328 | 152 | 173 | 73.50% |
| direct2 | 17,820 | 179 | 0 | 81.24% |
| **Selected direct fit** | **17,820** | **417** | **0** | **62.03%** |

Counts use triangle intersection on all 32 walk frames. The two vest-tailored candidates also have zero vest crossings at rest. Between them, the selected candidate improved the extreme edge extension from 26.08× rest length to 3.01× and reduced p99 strain. The tradeoff was more body contact. The corresponding body region reached 53.18% p99 strain. Rest-to-fitted shape distortion, measured after removing median global scale, was 35.86% at p95. [Fit measurements](direct_bb5eb43ebe2f/fit.json) · [All frames](direct_bb5eb43ebe2f/metrics.json)

At rest, the 5th-percentile skin clearance was 12.01 mm and the median was 30.39 mm. Twenty-one garment triangles crossed the body, with 1.30 mm maximum sampled depth. Across the walk, up to 1.19% of 26,634 garment vertex and triangle-centre samples per frame lay more than 0.2 mm inside, and maximum sampled depth reached 21.77 mm. The selected run used ray parity to check distance signs. Earlier depth estimates used nearest normals alone. The waist and both cuffs passed all five aperture probes each. The garment has one UV layer and a closed shell with zero nonmanifold edges in the measured mesh.

The published GLB contains one garment mesh, one skin and one canonical walking clip on 22 joints. All vertices have one to four positive influences with maximum normalization error 1.18e-7. The base colour, ORM and normal image payloads match the generated source byte for byte. Blender reimport matched the saved dressed scene within 0.043 mm, both standalone and after attaching the trousers to the original skeleton at rest and frames 0, 8, 16, 23 and 31. The saved walk audit measured zero body pose change in its sampled vertices. Godot 4.5 played the 1.033-second clip and loaded all three maps. The publication step removed the extra vest-imported walk entry while preserving the measured binary chunk. The published buffer length includes its two existing zero padding bytes. No new fit, generation or render was needed on resume. [Published GLB](../../equipment/medieval_trousers/trousers.glb) · [Dressed Blender scene](direct_bb5eb43ebe2f/dressed_character.blend) · [Blender reimport](release_blender.json) · [Godot playback](release_godot.json)

### Reproduce from the saved candidate

Run from the project root. This is the exact release path and checksum.

```bash
python3 experiments/equipment_trousers/publish_selected.py -o equipment/medieval_trousers/trousers.glb
sha256sum --check experiments/equipment_trousers/checkpoints.sha256
```

Released SHA-256 is `e404cfbf96d14e7345f4101089c3b5fb3cc3e288fbc12ca34d8fa794ce4e8d83`. The measured candidate is preserved at its original SHA-256. [Packaging manifest](release.json) · [Builder algorithms and fresh-build commands](../../AGENTS.md#image-to-equipment-pipeline)
