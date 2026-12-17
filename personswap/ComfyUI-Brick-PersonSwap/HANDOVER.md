# Handover: Brick Person Swap

For the developer (or Claude) preparing this pack for production. Read `README.md` for what each node does and `MODELS.md` for downloads.

## What it is

A ComfyUI node pack and workflow that changes the ethnicity of people in large archviz renders (5K+) and leaves the rest of the image alone. Built and tested 2-3 December 2026. It is a working prototype: no automated tests, one developer, three test images.

```
Load image -> Person Detect (YOLO) -> Group Crop -> Age/Gender/View (Qwen3-VL) -> Ethnicity Prompt
  -> Klein 9B edit, once per group (4 steps, CFG 1, euler) -> Group Stitch -> Save
```

All nodes are in `__init__.py`. Group Crop and Ethnicity Prompt return lists, so ComfyUI runs the Klein part once per group.

## Environment it was built on

| | |
|---|---|
| OS / GPU | Windows 11, RTX 5090 32 GB, 128 GB RAM |
| Python | 3.12.10 |
| ComfyUI | 0.48.0, commit `c21722a1c` (the 2-3 December tests ran on an earlier build) |
| torch | 2.9.1+cu130 |
| ultralytics / scipy / numpy / Pillow | 8.4.14 / 1.16.3 / 2.2.6 / 11.3.0 |

Lower VRAM has not been tested. Besides this pack, the workflow uses only built-in ComfyUI nodes.

## Install

1. Put this folder in `ComfyUI/custom_nodes/` and keep the name `ComfyUI-Brick-PersonSwap`.
2. Install `requirements.txt` with the Python that runs ComfyUI. Check that it does not replace the CUDA build of torch.
3. Download the five models in `MODELS.md`.
4. Copy the files in `test_images/` (next to this repo in the handover package) to `ComfyUI/input/`.
5. If ComfyUI is started with `--whitelist-custom-nodes`, add `ComfyUI-Brick-PersonSwap`. The name is case-sensitive.
6. Restart ComfyUI and open `example_workflows/Brick_Person_Ethnicity_Swap_Klein.json`. `person_ethnicity_swap_api.json` is the same graph for the `/prompt` API.

## Check the install

Run the workflow with the settings below and compare with `reference_results/`. Everything not listed stays at the workflow's value. The PNGs also contain the exact graph that made them.

| Input | Ethnicity | Reference |
|---|---|---|
| `person_swap_kids.jpg` | Arab (Middle Eastern) | `kids_arab_nobeard_00001_.png` |
| `person_swap_kids.jpg` | Black African | `kids_african_8150new_00001_.png` * |
| `person_swap_kids.jpg` | East Asian | `kids_asian_8150new_00001_.png` * |
| `family_5k.png` | Arab (Middle Eastern) | `family_arab_keep_00001_.png` |
| `family_5k.png` | East Asian | `family_asian_keep_00001_.png` |
| `person_swap_example_mall.png` | Diversity (random mix) | `mall_div_final_00001_.png` * |

\* Made before the last prompt changes of 3 December, so expect small differences. Start with the first row.

The first row was run again on 2026-12-17 on ComfyUI 0.48.0, with the VAE file linked in `MODELS.md`. It took 17 s on the RTX 5090 and was almost identical to the reference (mean difference 0.2 out of 255). The other rows were not run again.

Compare by eye, not by pixel. `docs/reference/` has small before/after images; `kids_compare_8150new.jpg` shows the moustache problem before it was fixed, and `kids_arab_beard_fix_faces.jpg` shows the fix.

## Why it is built this way

Do not undo these without retesting:

- **Own detect node.** Impact Pack's detector runs YOLO at 640 and found 6 of 26 people on the mall render. `detect_size` 1600 fixes that.
- **Grouping by silhouette distance.** Grouping by overlapping boxes put a whole family in one crop, because a person close to the camera has a box that covers everyone.
- **Stitch also pastes changed pixels near the person.** YOLO masks stop at the box and left a hard seam across a forehead.
- **Gender and view labels in the prompt.** Without view, Klein turned people walking away to face the camera. Without gender, it swapped genders in groups.
- **Bystanders are counted.** A crop can show people from another group. The prompt names them ("stays exactly as they are") so "second from the left" matches what Klein sees.
- **Ages are asked in years.** With word categories, Qwen called 8-10 year olds teenagers.
- **Adults get no age word.** Qwen says 25-35 for nearly every adult, and words like "young" made Klein rejuvenate them.
- **"Smooth, beardless" line for children.** "Arab" alone gave 10-year-old boys stubble and moustaches.
- **`crop_size` 448 for the labels.** 896 was worse: real people were called statues or mannequins.
- **`_grow` is separable and downscaled.** Large CPU max-pool kernels hung the stitch.

Tried and dropped: age by decade, and a separate head crop for age. Both still said "30s" for a woman of about 50.

## Known problems

1. **Older adults look younger.** The "not a beauty retouch" line helps only a little. Stating the age outright ("a woman in her fifties") worked, so a manual per-person age input is the likely fix.
2. **Hairstyles change** even though the prompt says to keep them.
3. **Reflections, mannequins and posters** are skipped automatically, but not always. `exclude_groups` skips them by hand, using the numbers in the preview.
4. **People below `min_height` (110 px) get no labels**, so gender, age and facing direction are less reliable. Below `min_person_height` (48 px) they are not edited.

From reading the code, not yet tested:

5. Only the first image of a batch is processed.
6. Groups marked "skip" by the label node still go through Klein; the result is then thrown away.
7. YOLO is loaded from disk on every run.
8. Each person's mask is held at full image size, so RAM grows with people x resolution.
9. Groups beyond `max_groups` are dropped without a warning.

## To do before production

1. **Licences.** Klein 9B and its VAE are listed as non-commercial, and `ultralytics` is AGPL-3.0. See `MODELS.md`. This can force a model change, so settle it first.
2. **Use policy.** The tool changes the ethnicity of people, including children. Decide which images are allowed (renders and stock people, or photos of real people too), what consent is needed and who approves results.
3. **Human review.** Keep an approval step before anything goes to a client.
4. **Tests.** Cover at least the grouping, the answer parsing, the prompt text, stitch with no people found, and an unchanged image outside the mask.
5. **More test images.** Three are not enough: add crowds, night scenes, occluded people, reflections and older people.
6. **Errors.** Give clear messages for a missing model, no people found and out of memory.
7. **Ultralytics network access.** Check its settings for usage reporting and turn it off if company policy needs that (`yolo settings sync=False`).
8. **Pin versions** of ComfyUI and the Python packages for the production machine, and measure time and VRAM there.

Keep node class names, input names and their order the same, or saved workflows will break.
