"""Brick Person Swap: detect people -> group -> crop to ~1MP -> (Flux Klein edit) -> stitch back.

Nodes
  BrickPersonGroupCrop    SEGS (person_yolov8m-seg) -> list of crops + group info
  BrickEthnicityPrompt    group info -> list of edit prompts (one per crop)
  BrickPersonGroupStitch  edited crops + group info -> full-res image

The crop node outputs Python lists, so every node between crop and stitch
(VAEEncode, CLIPTextEncode, sampler, VAEDecode ...) runs once per group.
"""

import math
import os
import random
import re
from collections import namedtuple

import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage
from ultralytics import YOLO

import comfy.utils
import folder_paths

GROUPS_TYPE = "BRICK_PERSON_GROUPS"


# ---------------------------------------------------------------- helpers

def _to_tensor_mask(m):
    if isinstance(m, np.ndarray):
        m = torch.from_numpy(m)
    m = m.float()
    while m.dim() > 2:
        m = m[0]
    return m


def _resize_img(img_hwc, w, h):
    """img (H,W,C) -> (h,w,C) lanczos."""
    s = img_hwc.unsqueeze(0).movedim(-1, 1)
    s = comfy.utils.common_upscale(s, w, h, "lanczos", "disabled")
    return s.movedim(1, -1)[0].clamp(0, 1)


def _resize_mask(m, w, h):
    return F.interpolate(m[None, None], size=(h, w), mode="bilinear", align_corners=False)[0, 0]


def _grow(m, px):
    """Dilate a (H,W) mask by px. Separable max-pool; large radii run on a downscaled copy."""
    if px <= 0:
        return m
    t = m[None, None].float()
    h, w = t.shape[-2:]
    s = 1
    if px > 12:
        s = max(1, px // 6)
        t = F.adaptive_max_pool2d(t, (max(1, math.ceil(h / s)), max(1, math.ceil(w / s))))
        px = max(1, round(px / s))
    k = 2 * px + 1
    t = F.max_pool2d(t, (1, k), stride=1, padding=(0, px))
    t = F.max_pool2d(t, (k, 1), stride=1, padding=(px, 0))
    if s > 1:
        t = F.interpolate(t, size=(h, w), mode="nearest")
    return t[0, 0]


def _blur(m, sigma):
    if sigma <= 0:
        return m
    r = max(1, int(sigma * 3))
    x = torch.arange(-r, r + 1, dtype=torch.float32, device=m.device)
    g = torch.exp(-(x ** 2) / (2 * sigma ** 2))
    g = g / g.sum()
    t = m[None, None]
    t = F.conv2d(F.pad(t, (r, r, 0, 0), mode="replicate"), g.view(1, 1, 1, -1))
    t = F.conv2d(F.pad(t, (0, 0, r, r), mode="replicate"), g.view(1, 1, -1, 1))
    return t[0, 0]


def _mask_bbox(m):
    ys, xs = torch.nonzero(m > 0.5, as_tuple=True)
    if len(xs) == 0:
        return None
    return [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]


def _expand_region(box, factor, min_size, min_aspect, W, H):
    x0, y0, x1, y1 = box
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    w = max((x1 - x0) * factor, min_size)
    h = max((y1 - y0) * factor, min_size)
    # keep Klein's context from becoming a thin sliver
    if w < h * min_aspect:
        w = h * min_aspect
    if h < w * min_aspect:
        h = w * min_aspect
    w, h = min(w, W), min(h, H)
    rx0 = int(round(cx - w / 2))
    ry0 = int(round(cy - h / 2))
    rx0 = min(max(rx0, 0), W - int(w))
    ry0 = min(max(ry0, 0), H - int(h))
    return [rx0, ry0, rx0 + int(w), ry0 + int(h)]


# ---------------------------------------------------------------- detect

# same fields as Impact Pack's SEG, so the output also works with Impact SEGS nodes
SEG = namedtuple("SEG", ["cropped_image", "cropped_mask", "confidence", "crop_region", "bbox", "label", "control_net_wrapper"])


SEGM_DIR = os.path.join(folder_paths.models_dir, "ultralytics", "segm")


def _segm_models():
    return sorted(f for f in os.listdir(SEGM_DIR) if f.endswith(".pt")) if os.path.isdir(SEGM_DIR) else []


class BrickPersonDetect:
    @classmethod
    def INPUT_TYPES(cls):
        models = _segm_models()
        return {
            "required": {
                "image": ("IMAGE",),
                "model_name": (models, {"default": "person_yolov8m-seg.pt" if "person_yolov8m-seg.pt" in models else None}),
                "threshold": ("FLOAT", {"default": 0.35, "min": 0.05, "max": 1.0, "step": 0.01}),
                "detect_size": ([640, 1024, 1280, 1600, 2048], {"default": 1600,
                                "tooltip": "YOLO input size. 640 misses small background people on 5K renders; 1600-2048 finds them."}),
            }
        }

    RETURN_TYPES = ("SEGS",)
    FUNCTION = "run"
    CATEGORY = "Brick/PersonSwap"

    def run(self, image, model_name, threshold, detect_size):
        if model_name not in _segm_models():
            raise ValueError(f"Unknown segm model: {model_name}")
        model = YOLO(os.path.join(SEGM_DIR, model_name))
        img = image[0].cpu().numpy()
        H, W = img.shape[0], img.shape[1]
        pil = Image.fromarray((img[..., :3] * 255).astype(np.uint8))
        r = model.predict(pil, imgsz=detect_size, conf=threshold, classes=[0], retina_masks=False, verbose=False)[0]
        segs = []
        if r.masks is not None:
            for poly, box, conf in zip(r.masks.xy, r.boxes.xyxy.tolist(), r.boxes.conf.tolist()):
                if len(poly) < 3:
                    continue
                x0 = int(max(0, min(box[0], poly[:, 0].min())))
                y0 = int(max(0, min(box[1], poly[:, 1].min())))
                x1 = int(min(W, max(box[2], poly[:, 0].max()) + 1))
                y1 = int(min(H, max(box[3], poly[:, 1].max()) + 1))
                canvas = Image.new("L", (x1 - x0, y1 - y0), 0)
                ImageDraw.Draw(canvas).polygon([(float(x) - x0, float(y) - y0) for x, y in poly], fill=255)
                m = np.asarray(canvas).astype(np.float32) / 255.0
                segs.append(SEG(None, m, conf, [x0, y0, x1, y1], [int(v) for v in box], "person", None))
        return (((H, W), segs),)


# ---------------------------------------------------------------- crop

class BrickPersonGroupCrop:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "image": ("IMAGE",),
                "segs": ("SEGS", {"tooltip": "From SEGM Detector (SEGS) with person_yolov8m-seg. Use crop_factor 1 and dilation 0 there."}),
                "context_factor": ("FLOAT", {"default": 1.6, "min": 1.0, "max": 4.0, "step": 0.05,
                                             "tooltip": "Crop size around each group, relative to the people's bounding box. More context = better light/scale matching."}),
                "min_person_height": ("INT", {"default": 48, "min": 0, "max": 4096,
                                              "tooltip": "People shorter than this (in source pixels) are left untouched."}),
                "group_people": ("BOOLEAN", {"default": True,
                                             "tooltip": "People close to each other are cropped together and edited as one image at one resolution."}),
                "group_distance": ("FLOAT", {"default": 0.15, "min": 0.0, "max": 3.0, "step": 0.01,
                                             "tooltip": "Largest gap between two silhouettes, as a fraction of the shorter person's height, for them to share one crop."}),
                "group_distance_px": ("INT", {"default": 0, "min": 0, "max": 4096,
                                              "tooltip": "Largest gap in source pixels; the larger of this and group_distance is used."}),
                "max_size_ratio": ("FLOAT", {"default": 2.0, "min": 1.0, "max": 20.0, "step": 0.1,
                                             "tooltip": "People whose heights differ more than this are never grouped (a foreground person and a tiny one far behind)."}),
                "max_group_people": ("INT", {"default": 4, "min": 1, "max": 64,
                                             "tooltip": "Largest group; bigger groups get small faces in the 1 MP crop."}),
                "min_crop_size": ("INT", {"default": 256, "min": 64, "max": 4096,
                                          "tooltip": "Smallest crop side in source pixels; tiny people get extra context instead of a 10x upscale."}),
                "target_megapixels": ("FLOAT", {"default": 1.0, "min": 0.25, "max": 4.0, "step": 0.05}),
                "max_megapixels": ("FLOAT", {"default": 2.0, "min": 0.25, "max": 4.0, "step": 0.05,
                                             "tooltip": "Big crops are not shrunk below their own size until they exceed this, which keeps detail on near-camera people."}),
                "max_groups": ("INT", {"default": 64, "min": 1, "max": 512}),
                "exclude_groups": ("STRING", {"default": "",
                                              "tooltip": "Group numbers from the preview to leave untouched, e.g. reflections or posters: 3, 7, 12"}),
            }
        }

    RETURN_TYPES = ("IMAGE", "MASK", GROUPS_TYPE, "INT", "IMAGE")
    RETURN_NAMES = ("crops", "crop_masks", "groups", "count", "preview")
    OUTPUT_IS_LIST = (True, True, False, False, False)
    FUNCTION = "run"
    CATEGORY = "Brick/PersonSwap"

    def run(self, image, segs, context_factor, min_person_height, group_people, group_distance, group_distance_px,
            max_size_ratio, max_group_people, min_crop_size, target_megapixels, max_megapixels, max_groups, exclude_groups):
        img = image[0].float().cpu()
        H, W = img.shape[0], img.shape[1]

        # 1. person masks in full-image coordinates
        people = []
        for seg in segs[1]:
            cm = _to_tensor_mask(seg.cropped_mask).cpu()
            x0, y0, x1, y1 = [int(v) for v in seg.crop_region]
            full = torch.zeros((H, W), dtype=torch.float32)
            hh, ww = min(cm.shape[0], H - y0), min(cm.shape[1], W - x0)
            full[y0:y0 + hh, x0:x0 + ww] = cm[:hh, :ww]
            box = _mask_bbox(full) or [int(v) for v in seg.bbox]
            if box[3] - box[1] < min_person_height:
                continue
            people.append({"mask": full > 0.5, "box": box, "conf": float(seg.confidence)})

        # 2. group people whose silhouettes are within the allowed gap, closest pairs first
        n = len(people)
        parent = list(range(n))
        size = [1] * n

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        if group_people and n > 1:
            pairs = []
            for i in range(n):
                for j in range(i + 1, n):
                    a, b = people[i]["box"], people[j]["box"]
                    hi, hj = a[3] - a[1], b[3] - b[1]
                    ix = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
                    small = min((a[2] - a[0]) * hi, (b[2] - b[0]) * hj)
                    # a person largely inside the other's box (carried, held, overlapping) may be up to twice as
                    # small as max_size_ratio allows; a tiny far-away person behind someone still is not grouped
                    ratio = max_size_ratio * 2 if ix >= 0.4 * small else max_size_ratio
                    if max(hi, hj) > min(hi, hj) * ratio:
                        continue
                    gap = max(group_distance_px, group_distance * min(hi, hj))
                    box_gap = max(0, max(a[0], b[0]) - min(a[2], b[2]), max(a[1], b[1]) - min(a[3], b[3]))
                    if box_gap > gap:
                        continue
                    # boxes are close; check the silhouettes inside the shared window
                    r = max(1, int(gap))
                    x0, y0 = max(0, min(a[0], b[0]) - r), max(0, min(a[1], b[1]) - r)
                    x1, y1 = min(W, max(a[2], b[2]) + r), min(H, max(a[3], b[3]) + r)
                    mi = people[i]["mask"][y0:y1, x0:x1].float()
                    mj = people[j]["mask"][y0:y1, x0:x1].float()
                    if (_grow(mi, r) * mj).sum() > 0:
                        pairs.append((box_gap, i, j))
            for _, i, j in sorted(pairs):
                ri, rj = find(i), find(j)
                if ri != rj and size[ri] + size[rj] <= max_group_people:
                    parent[ri] = rj
                    size[rj] += size[ri]

        clusters = {}
        for i in range(n):
            clusters.setdefault(find(i), []).append(i)

        groups = []
        for idx in clusters.values():
            members = sorted((people[i] for i in idx), key=lambda p: (p["box"][0] + p["box"][2]) / 2)
            box = [min(p["box"][0] for p in members), min(p["box"][1] for p in members),
                   max(p["box"][2] for p in members), max(p["box"][3] for p in members)]
            mask = torch.zeros((H, W), dtype=torch.bool)
            for p in members:
                mask |= p["mask"]
            groups.append({"box": box, "mask": mask, "members": [p["box"] for p in members]})

        groups.sort(key=lambda g: (g["box"][3] - g["box"][1]), reverse=True)  # biggest first
        groups = groups[:max_groups]
        skip = {int(t) for t in exclude_groups.replace(";", ",").split(",") if t.strip().isdigit()}

        # 3. crop + resize to ~1MP
        crops, crop_masks, info = [], [], []
        for k, g in enumerate(groups):
            if k in skip:
                continue
            rx0, ry0, rx1, ry1 = _expand_region(g["box"], context_factor, min_crop_size, 0.75, W, H)
            rw, rh = rx1 - rx0, ry1 - ry0
            native_mp = rw * rh / 1e6
            mp = target_megapixels if native_mp <= target_megapixels else min(native_mp, max_megapixels)
            s = math.sqrt(mp * 1e6 / (rw * rh))
            gw = max(64, int(round(rw * s / 16)) * 16)
            gh = max(64, int(round(rh * s / 16)) * 16)
            crop = _resize_img(img[ry0:ry1, rx0:rx1], gw, gh)
            rmask = g["mask"][ry0:ry1, rx0:rx1].float()
            crops.append(crop.unsqueeze(0))
            crop_masks.append(_resize_mask(rmask, gw, gh).unsqueeze(0))
            # other people clearly visible in the crop: Klein counts them when the prompt says "second from the left".
            # Small background people are not counted, by Klein or here.
            others = []
            min_h = min(b[3] - b[1] for b in g["members"])
            for p in people:
                x0, y0, x1, y1 = p["box"]
                if p["box"] in g["members"] or y1 - y0 < 0.6 * min_h:
                    continue
                vis_w = min(x1, rx1) - max(x0, rx0)
                vis_h = min(y1, ry1) - max(y0, ry0)
                if vis_w >= 0.4 * (x1 - x0) and vis_h >= 0.5 * (y1 - y0):
                    others.append([max(x0, rx0), y0, min(x1, rx1), y1])
            info.append({"region": [rx0, ry0, rx1, ry1], "mask": rmask, "members": g["members"], "others": others,
                         "gen_size": [gw, gh], "index": k})

        group_data = {"size": [W, H], "image": img, "groups": info}

        # 4. preview: boxes on a downscaled copy
        pv_scale = min(1.0, 1600 / max(W, H))
        pil = Image.fromarray((img.numpy() * 255).astype(np.uint8)).resize(
            (max(1, int(W * pv_scale)), max(1, int(H * pv_scale))), Image.BILINEAR)
        d = ImageDraw.Draw(pil)
        font = ImageFont.load_default(size=max(14, int(1600 * 0.016)))
        for k, g in enumerate(groups):
            col = (255, 60, 60) if k in skip else (255, 200, 0)
            for mb in g["members"]:
                d.rectangle([v * pv_scale for v in mb], outline=col, width=2)
            x0, y0 = g["box"][0] * pv_scale, g["box"][1] * pv_scale
            d.text((x0, y0 - 2), f"{k}" + (" skip" if k in skip else ""), fill=col, font=font, anchor="lb",
                   stroke_width=2, stroke_fill=(0, 0, 0))
        preview = torch.from_numpy(np.asarray(pil).astype(np.float32) / 255.0)[None]

        if not crops:  # nothing found: pass a dummy so the graph still runs; stitch skips it
            crops = [img[:64, :64].unsqueeze(0).clone()]
            crop_masks = [torch.zeros((1, 64, 64))]
            group_data["empty"] = True

        print(f"[BrickPersonSwap] {len(people)} people -> {len(groups)} groups, {len(info)} edited")
        return (crops, crop_masks, group_data, len(info), preview)


# ---------------------------------------------------------------- age

VIEWS = {"front": "", "side": "seen from the side", "back": "seen from behind"}
AGE_SYSTEM = ("You look at one person in a photo and answer with four values separated by commas: AGE, GENDER, VIEW, KIND.\n"
              "AGE is the person's estimated age in years, as a number.\n"
              "GENDER is male or female.\n"
              "VIEW is front if the face is visible towards the camera, side if seen in profile, back if seen from behind.\n"
              "KIND is real for a real person standing in the space, or reflection, mannequin, poster, statue or screen.\n"
              "Example answer: 27, female, back, real")
# Upper limits in years. Qwen's numbers are right for children but cluster at 25-35 for any adult (a ~50-year-old
# got 35), so adults get no age word: "young woman" made Klein rejuvenate her; the KEEP sentence keeps the age.
AGE_BANDS = [(13, "child"), (20, "teenager"), (55, "adult")]
FAKE = ("reflection", "mannequin", "poster", "statue", "screen", "picture", "photo", "painting", "billboard", "dummy")
NOUNS = {  # (male, female) noun for each age
    "child": ("boy", "girl"), "teenager": ("teenage boy", "teenage girl"), "adult": ("man", "woman"),
    "elderly person": ("elderly man", "elderly woman"),
}


def _parse_gender(text):
    t = text.lower()
    if "female" in t or "woman" in t or "girl" in t:
        return "female"
    if "male" in t or "man" in t or "boy" in t:
        return "male"
    return None


def _parse_view(text):
    t = text.lower()
    for v in ("back", "behind", "side", "profile", "front"):
        if v in t:
            return {"behind": "back", "profile": "side"}.get(v, v)
    return None


def _parse_age(text):
    t = text.lower()
    m = re.search(r"\d+", t)
    if m:  # a number is better calibrated than the model's own band words: it called 9-year-olds "teenager"
        years = int(m.group())
        return next((a for limit, a in AGE_BANDS if years < limit), "elderly person")
    if "teen" in t:
        return "teenager"
    if any(w in t for w in ("child", "kid", "boy", "girl", "baby", "toddler")):
        return "child"
    if any(w in t for w in ("elderly", "old", "senior")):
        return "elderly person"
    return "adult" if "adult" in t else None


class BrickPersonAge:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "groups": (GROUPS_TYPE,),
                "clip": ("CLIP", {"tooltip": "Qwen3-VL from a Load CLIP node: qwen3vl_8b_int8_convrot.safetensors, type stable_diffusion."}),
                "crop_size": ("INT", {"default": 448, "min": 128, "max": 1024, "step": 32,
                                      "tooltip": "Each person is shown to the model at this size (long side)."}),
                "min_height": ("INT", {"default": 110, "min": 0, "max": 4096,
                                       "tooltip": "People shorter than this (source px) get no age/view label: too small to judge, and a wrong 'child' label makes Klein shrink an adult."}),
            }
        }

    RETURN_TYPES = (GROUPS_TYPE, "STRING")
    RETURN_NAMES = ("groups", "labels")
    FUNCTION = "run"
    CATEGORY = "Brick/PersonSwap"

    def run(self, groups, clip, crop_size, min_height):
        img = groups["image"]
        H, W = img.shape[0], img.shape[1]
        out = dict(groups)
        out["groups"] = []
        lines = []
        for g in groups["groups"]:
            ages, genders, views, fake = [], [], [], []
            for x0, y0, x1, y1 in g["members"]:
                if y1 - y0 < min_height:
                    ages.append(None)
                    genders.append(None)
                    views.append(None)
                    fake.append(False)
                    continue
                pad = int((y1 - y0) * 0.15)
                cx0, cy0 = max(0, x0 - pad), max(0, y0 - pad)
                cx1, cy1 = min(W, x1 + pad), min(H, y1 + pad)
                s = crop_size / max(cx1 - cx0, cy1 - cy0)
                cw = max(32, int(round((cx1 - cx0) * s / 16)) * 16)
                ch = max(32, int(round((cy1 - cy0) * s / 16)) * 16)
                crop = _resize_img(img[cy0:cy1, cx0:cx1], cw, ch)[None]
                tokens = clip.tokenize("The person in the centre of this picture: AGE, GENDER, VIEW, KIND?",
                                       image=crop, skip_template=False, min_length=1, thinking=False, system_prompt=AGE_SYSTEM)
                text = clip.decode(clip.generate(tokens, do_sample=False, max_length=24, seed=0))
                text = text.partition("</think>")[2] or text
                ages.append(_parse_age(text))
                genders.append(_parse_gender(text))
                views.append(_parse_view(text))
                fake.append(next((f for f in FAKE if f in text.lower()), False))
            skip = all(fake)  # reflections, mannequins, posters: left untouched
            out["groups"].append(dict(g, ages=ages, genders=genders, views=views, skip=skip))
            lines.append(f"[{g['index']}] " + ("SKIP " + "/".join(sorted(set(fake))) if skip else
                                                ", ".join(_who(a, gd, v) or "?" for a, gd, v in zip(ages, genders, views))))
        return (out, "\n".join(lines))


# ---------------------------------------------------------------- prompts

ETHNICITIES = {
    "Arab (Middle Eastern)": "Arab Middle Eastern, with olive to warm tan skin, Middle Eastern facial features, dark hair and dark brown eyes",
    "Black African": "Black African, with deep brown skin, African facial features and black hair",
    "East Asian": "East Asian, with light warm skin, East Asian facial features and black hair",
    "South Asian": "South Asian Indian, with medium brown skin, South Asian facial features, black hair and dark eyes",
    "Caucasian (European)": "white European Caucasian, with fair skin, European facial features and light brown or blond hair",
    "Latino / Hispanic": "Latino Hispanic, with warm tan skin, Latin American facial features and dark brown hair",
}
ATTIRE = {
    "Arab (Middle Eastern)": "men in a white thobe with a white ghutra, women in a black abaya with a black shayla headscarf",
    "South Asian": "men in a light kurta, women in a colourful saree or salwar kameez",
    "Black African": "in modern clothing with colourful African wax-print patterns",
    "East Asian": "in modern smart-casual clothing",
    "Caucasian (European)": "in modern smart-casual clothing",
    "Latino / Hispanic": "in modern smart-casual clothing",
}
ORDINALS = ["first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth"]
def _who(age, gender, view):
    """'a girl seen from behind' / 'a young man' / None when nothing is known."""
    if not age and not gender and not view:
        return None
    if age and gender:
        noun = NOUNS[age][gender == "female"]
    else:
        noun = age or {"male": "man", "female": "woman"}.get(gender, "person")
    text = ("an " if noun[0] in "aeiou" else "a ") + noun
    return text + (f" {VIEWS[view]}" if view and VIEWS[view] else "")


KEEP = ("Keep exactly the same gender, age, pose, body shape, {clothes}hairstyle, hair length, facial expression, "
        "lighting, shadows, perspective and framing. Do not change the background or any other object. "
        "This is not a beauty retouch: an older person keeps their age lines, sagging and skin texture. "
        "Photorealistic, natural skin texture.")


class BrickEthnicityPrompt:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "groups": (GROUPS_TYPE,),
                "ethnicity": (list(ETHNICITIES.keys()) + ["Diversity (random mix)"],),
                "diversity_pool": ("STRING", {"default": ", ".join(ETHNICITIES.keys()),
                                              "tooltip": "Used by Diversity mode. Comma-separated names from the ethnicity list."}),
                "seed": ("INT", {"default": 0, "min": 0, "max": 0xFFFFFFFF, "control_after_generate": True}),
                "traditional_attire": ("BOOLEAN", {"default": False,
                                                   "tooltip": "Off: clothing is kept. On: clothing changes to the culture's attire."}),
                "extra_instructions": ("STRING", {"default": "", "multiline": True}),
            }
        }

    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("prompts", "summary")
    OUTPUT_IS_LIST = (True, False)
    FUNCTION = "run"
    CATEGORY = "Brick/PersonSwap"

    def run(self, groups, ethnicity, diversity_pool, seed, traditional_attire, extra_instructions):
        rng = random.Random(seed)
        pool = [p.strip() for p in diversity_pool.split(",") if p.strip() in ETHNICITIES] or list(ETHNICITIES)
        bag = []

        def pick():
            nonlocal bag
            if not bag:  # shuffled bag: even spread across the pool
                bag = pool[:]
                rng.shuffle(bag)
            return bag.pop()

        clothes = "" if traditional_attire else "clothing, "
        keep = KEEP.format(clothes=clothes)
        extra = (" " + extra_instructions.strip()) if extra_instructions.strip() else ""
        prompts, lines = [], []
        for k, g in enumerate(groups["groups"]):
            n = len(g["members"])
            if g.get("skip"):
                prompts.append("Keep image 1 unchanged.")
                lines.append(f"[{g['index']}] skipped (not a real person)")
                continue
            if ethnicity.startswith("Diversity"):
                eths = [pick() for _ in range(n)]
            else:
                eths = [ethnicity] * n

            who = [_who(a, gd, v) for a, gd, v in zip(g.get("ages") or [None] * n, g.get("genders") or [None] * n,
                                                      g.get("views") or [None] * n)]
            if g.get("others"):
                # count everyone visible in the crop, so the ordinals match what Klein sees
                seen = sorted([(b, i) for i, b in enumerate(g["members"])] + [(b, None) for b in g["others"]],
                              key=lambda t: t[0][0] + t[0][2])
                parts = []
                for o, (_, i) in enumerate(seen):
                    o = ORDINALS[o] if o < len(ORDINALS) else f"#{o + 1}"
                    if i is None:
                        parts.append(f"the {o} person from the left stays exactly as they are")
                    else:
                        parts.append(f"the {o} person from the left" + (f" ({who[i]})" if who[i] else "")
                                     + f" becomes {ETHNICITIES[eths[i]]}" + (f", {ATTIRE[eths[i]]}" if traditional_attire else ""))
                txt = (f"Image 1 shows {len(seen)} people. Change only the ethnicity of {n} of them, from left to right: "
                       + "; ".join(parts) + ".")
            elif n == 1:
                txt = f"Change only the ethnicity of {who[0] or 'the person'} in image 1: make them {ETHNICITIES[eths[0]]}."
                if traditional_attire:
                    txt += f" Dress them {ATTIRE[eths[0]]}."
            elif len(set(eths)) == 1:
                listed = f" (from left to right: {'; '.join(w or 'a person' for w in who)})" if any(who) else ""
                txt = (f"Change only the ethnicity of the {n} people in image 1{listed}: "
                       f"make all of them {ETHNICITIES[eths[0]]}.")
                if traditional_attire:
                    txt += f" Dress them {ATTIRE[eths[0]]}."
            else:
                parts = []
                for i, e in enumerate(eths):
                    o = ORDINALS[i] if i < len(ORDINALS) else f"#{i + 1}"
                    parts.append(f"the {o} person from the left" + (f" ({who[i]})" if who[i] else "")
                                 + f" becomes {ETHNICITIES[e]}" + (f", {ATTIRE[e]}" if traditional_attire else ""))
                txt = (f"Change only the ethnicity of the {n} people in image 1, from left to right: "
                       + "; ".join(parts) + ".")
            if any(v == "back" for v in g.get("views") or []):
                txt += " People seen from behind stay facing away from the camera; nobody turns around."
            if any(a in ("child", "teenager") for a in g.get("ages") or []):
                # "Arab" alone gave 10-year-old boys stubble and mustaches
                txt += " The children stay children: smooth, beardless young faces with no facial hair and no mustache."
            txt += " " + keep + extra
            prompts.append(txt)
            lines.append(f"[{g['index']}] " + ", ".join(f"{e} ({w})" if w else e for e, w in zip(eths, who)))

        if not prompts:
            prompts = ["Keep the image unchanged."]
        return (prompts, "\n".join(lines))


# ---------------------------------------------------------------- stitch

class BrickPersonGroupStitch:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "groups": (GROUPS_TYPE, {"tooltip": "From the Age node (so reflections/mannequins it found are skipped) or straight from Group Crop."}),
                "edited": ("IMAGE",),
                "mask_grow": ("INT", {"default": 4, "min": 0, "max": 128,
                                      "tooltip": "Grow the person mask (source px) to cover hair edges / small shape changes."}),
                "feather": ("FLOAT", {"default": 2.0, "min": 0.0, "max": 64.0, "step": 0.5,
                                      "tooltip": "Edge softness (source px, gaussian sigma)."}),
                "color_correct": ("BOOLEAN", {"default": True,
                                              "tooltip": "Match each edited crop's grade to the original using the background around the person (skin change is kept)."}),
                "include_changes": ("BOOLEAN", {"default": True,
                                                "tooltip": "Also paste pixels Klein changed just outside the detected silhouette (hair, cut-off head tops)."}),
                "change_threshold": ("FLOAT", {"default": 0.06, "min": 0.01, "max": 0.5, "step": 0.01,
                                               "tooltip": "Lower = more of Klein's changes around the person are pasted."}),
            }
        }

    INPUT_IS_LIST = True
    RETURN_TYPES = ("IMAGE", "MASK")
    RETURN_NAMES = ("image", "mask")
    FUNCTION = "run"
    CATEGORY = "Brick/PersonSwap"

    def run(self, groups, edited, mask_grow, feather, color_correct, include_changes, change_threshold):
        gd = groups[0]
        mask_grow, feather, color_correct = mask_grow[0], feather[0], color_correct[0]
        include_changes, change_threshold = include_changes[0], change_threshold[0]
        out = gd["image"].clone()
        W, H = gd["size"]
        total = torch.zeros((H, W), dtype=torch.float32)
        if gd.get("empty"):
            return (out[None], total[None])

        # edited may come as a list of single images or a single batch
        ed = []
        for e in edited:
            ed.extend([e[i] for i in range(e.shape[0])])

        for k, g in enumerate(gd["groups"]):
            if k >= len(ed):
                break
            if g.get("skip"):
                continue
            rx0, ry0, rx1, ry1 = g["region"]
            rw, rh = rx1 - rx0, ry1 - ry0
            new = _resize_img(ed[k].float().cpu()[..., :3], rw, rh)
            orig = out[ry0:ry1, rx0:rx1]
            m = _grow(g["mask"], mask_grow)

            if color_correct:
                bg = (_grow(g["mask"], max(8, rh // 20)) < 0.5)
                if bg.sum() > 500:
                    o, e = orig[bg], new[bg]
                    mo, so = o.mean(0), o.std(0)
                    me, se = e.mean(0), e.std(0)
                    scale = (so / se.clamp(min=1e-4)).clamp(0.7, 1.4)
                    new = ((new - me) * scale + mo).clamp(0, 1)

            if include_changes:
                # the YOLO mask is clipped to its box (often cuts the top of the head); take what Klein
                # actually changed near each person: 15% of their height above the box (hair), 8% at the sides
                diff = _blur((new - orig).abs().mean(-1), max(1.0, rh / 400))
                near = torch.zeros_like(m)
                for bx0, by0, bx1, by1 in g["members"]:
                    ph = by1 - by0
                    top, side, bottom = int(ph * 0.15), int(ph * 0.08), int(ph * 0.02)
                    near[max(0, by0 - ry0 - top):max(0, by1 - ry0 + bottom), max(0, bx0 - rx0 - side):max(0, bx1 - rx0 + side)] = 1
                change = _grow((diff > change_threshold).float() * near, max(1, rh // 300))
                # keep only changed blobs attached to the person; loose blobs are Klein re-drawing the background
                labels, _ = ndimage.label(change.numpy() > 0.5)
                touching = np.unique(labels[(m.numpy() > 0.5) & (labels > 0)])
                change = torch.from_numpy(np.isin(labels, touching).astype(np.float32))
                m = torch.maximum(m, change)

            m = _blur(m, feather).clamp(0, 1)
            out[ry0:ry1, rx0:rx1] = orig * (1 - m[..., None]) + new * m[..., None]
            total[ry0:ry1, rx0:rx1] = torch.maximum(total[ry0:ry1, rx0:rx1], m)

        return (out[None], total[None])


NODE_CLASS_MAPPINGS = {
    "BrickPersonDetect": BrickPersonDetect,
    "BrickPersonAge": BrickPersonAge,
    "BrickPersonGroupCrop": BrickPersonGroupCrop,
    "BrickEthnicityPrompt": BrickEthnicityPrompt,
    "BrickPersonGroupStitch": BrickPersonGroupStitch,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    "BrickPersonDetect": "Brick Person Detect (YOLO seg)",
    "BrickPersonAge": "Brick Person Age/Gender/View (Qwen3-VL)",
    "BrickPersonGroupCrop": "Brick Person Group Crop",
    "BrickEthnicityPrompt": "Brick Ethnicity Prompt",
    "BrickPersonGroupStitch": "Brick Person Group Stitch",
}
