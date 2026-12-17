# Brick Person Swap

Change the ethnicity of every person in a large render (5K+) with Flux 2 Klein 9B, without touching the rest of the image.

Workflow: `example_workflows/Brick_Person_Ethnicity_Swap_Klein.json` (also in the workflows menu as `Brick_Person_Ethnicity_Swap_Klein`).

```
Load image → Person Detect (person_yolov8m-seg) → Group Crop → Age/Gender/View (Qwen3-VL 8B) → Ethnicity Prompt
   → [per group: Klein 9B distilled edit, 4 steps] → Group Stitch → Save
```

## Nodes

- **Brick Person Detect (YOLO seg)**: runs `models/ultralytics/segm/person_yolov8m-seg.pt` at `detect_size` (default 1600; 640 misses small background people on 5K renders). Outputs Impact-compatible SEGS.
- **Brick Person Group Crop**: people whose silhouettes are closer than `group_distance` × the shorter person's height (or `group_distance_px`, whichever is larger) share one crop and are edited as one image at one resolution (~1 MP, up to `max_megapixels` for big foreground people).
  - Closest pairs are merged first, up to `max_group_people` (4).
  - People whose heights differ more than `max_size_ratio` are not grouped, unless one sits mostly inside the other's box (a kid on someone's back).
  - The `preview` output numbers every group; `exclude_groups` skips groups by number.
- **Brick Person Age/Gender/View (Qwen3-VL)**: uses `qwen3vl_8b_int8_convrot.safetensors` (Load CLIP, type `stable_diffusion`) to label each person: child / teenager / adult / elderly, male / female, and front / side / back.
  - Groups that are only reflections, mannequins, posters or screens are skipped automatically.
  - People under `min_height` px get no label: too small to judge, and a wrong "girl" or "child" label changes the person.
  - Bypass the node to run without labels.
- **Brick Ethnicity Prompt**: one Klein instruction per group, naming each person ("the second person from the left (a young man seen from behind) becomes ..."). Options are Arab, Black African, East Asian, South Asian, Caucasian, Latino, or *Diversity* (shuffled mix from `diversity_pool`; change `seed` for another mix). `traditional_attire` also changes clothes.
- **Brick Person Group Stitch**: scales each edit back and pastes it inside the person mask, plus anything Klein changed right around the person (hair, head tops the YOLO mask cut off). It colour-matches to the original using the background around the person.

## Notes

- Without the view label Klein turns people walking away to face the camera; without gender it swaps genders in mixed groups.
- Klein often changes the hairstyle along with the ethnicity; the stitch mask follows that change.
- `make_workflow.py <server> <ui.json> <api.json> [image]` regenerates the workflow from the server's `/object_info`.
