"""Builds the UI workflow + API prompt for the person ethnicity swap.

python make_workflow.py <server_url> <out_ui.json> <out_api.json> [image_name]
Reads /object_info from the server so sockets and widget order match the installed nodes.
"""
import json
import sys
import urllib.request

server, out_ui, out_api = sys.argv[1], sys.argv[2], sys.argv[3]
image_name = sys.argv[4] if len(sys.argv) > 4 else "example.png"
info = json.load(urllib.request.urlopen(server + "/object_info"))

SOCKET_TYPES = None


def is_widget(spec):
    t = spec[0]
    return isinstance(t, list) or t in ("INT", "FLOAT", "STRING", "BOOLEAN", "COMBO")


# id: (class, pos, {widget: value}, {input: (src_id, slot)}, title)
N = {}


def node(i, cls, pos, widgets=None, links=None, title=None, size=None, color=None):
    N[i] = dict(cls=cls, pos=pos, widgets=widgets or {}, links=links or {}, title=title, size=size, color=color)


SEED = 20261202
# --- input + detection
node(1, "LoadImage", [0, 0], {"image": image_name, "upload": "image"}, title="Load 5K render", size=[340, 420])
node(3, "BrickPersonDetect", [380, 0], {"model_name": "person_yolov8m-seg.pt", "threshold": 0.35, "detect_size": 1600},
     {"image": (1, 0)}, title="Detect people (person_yolov8m-seg)", size=[320, 150], color="#335")
node(4, "BrickPersonGroupCrop", [380, 220],
     {"context_factor": 1.6, "min_person_height": 48, "group_people": True, "group_distance": 0.15, "group_distance_px": 0,
      "max_size_ratio": 2.0, "max_group_people": 4,
      "min_crop_size": 256, "target_megapixels": 1.0, "max_megapixels": 2.0, "max_groups": 64, "exclude_groups": ""},
     {"image": (1, 0), "segs": (3, 0)}, size=[320, 420], color="#335")
node(27, "CLIPLoader", [380, 680], {"clip_name": "qwen3vl_8b_int8_convrot.safetensors", "type": "stable_diffusion", "device": "default"},
     title="Qwen3-VL 8B (age)")
node(28, "BrickPersonAge", [380, 820], {"crop_size": 448, "min_height": 110}, {"groups": (4, 2), "clip": (27, 0)},
     title="Age, gender, facing per person (bypass = none)", size=[320, 100], color="#335")
node(5, "BrickEthnicityPrompt", [740, 0],
     {"groups": None, "ethnicity": "Arab (Middle Eastern)",
      "diversity_pool": "Arab (Middle Eastern), Black African, East Asian, South Asian, Caucasian (European), Latino / Hispanic",
      "seed": 7, "traditional_attire": False, "extra_instructions": ""},
     {"groups": (28, 0)}, title="Ethnicity  <- choose here", size=[380, 300], color="#353")
node(29, "PreviewAny", [740, 820], {}, {"source": (28, 1)}, title="Age, gender, facing per group", size=[380, 160])
node(30, "PreviewAny", [740, 1000], {}, {"source": (5, 1)}, title="Ethnicity per group", size=[380, 160])
node(24, "PreviewImage", [740, 360], {}, {"images": (4, 4)}, title="Detected groups", size=[380, 420])

# --- Klein 9B distilled edit (runs once per group)
node(6, "UNETLoader", [1160, 0], {"unet_name": "flux-2-klein-9b-fp8.safetensors", "weight_dtype": "default"})
node(7, "CLIPLoader", [1160, 130], {"clip_name": "qwen_3_8b_fp8mixed.safetensors", "type": "flux2", "device": "default"})
node(8, "VAELoader", [1160, 280], {"vae_name": "flux2-vae.safetensors"})
node(9, "CLIPTextEncode", [1520, 0], {"text": ""}, {"clip": (7, 0), "text": (5, 0)}, size=[300, 120])
node(10, "ConditioningZeroOut", [1520, 170], {}, {"conditioning": (9, 0)})
node(11, "VAEEncode", [1520, 260], {}, {"pixels": (4, 0), "vae": (8, 0)})
node(12, "ReferenceLatent", [1860, 0], {}, {"conditioning": (9, 0), "latent": (11, 0)})
node(13, "ReferenceLatent", [1860, 110], {}, {"conditioning": (10, 0), "latent": (11, 0)})
node(14, "GetImageSize", [1520, 360], {}, {"image": (4, 0)})
node(15, "EmptyFlux2LatentImage", [1860, 220], {"width": 1024, "height": 1024, "batch_size": 1},
     {"width": (14, 0), "height": (14, 1)})
node(16, "Flux2Scheduler", [1860, 380], {"steps": 4, "width": 1024, "height": 1024},
     {"width": (14, 0), "height": (14, 1)})
node(17, "CFGGuider", [2200, 0], {"cfg": 1.0}, {"model": (6, 0), "positive": (12, 0), "negative": (13, 0)})
node(18, "KSamplerSelect", [2200, 130], {"sampler_name": "euler"})
node(19, "RandomNoise", [2200, 230], {"noise_seed": SEED})
node(20, "SamplerCustomAdvanced", [2200, 340], {},
     {"noise": (19, 0), "guider": (17, 0), "sampler": (18, 0), "sigmas": (16, 0), "latent_image": (15, 0)})
node(21, "VAEDecode", [2540, 0], {}, {"samples": (20, 0), "vae": (8, 0)})
node(25, "PreviewImage", [2540, 100], {}, {"images": (21, 0)}, title="Edited crops", size=[360, 420])

# --- stitch
node(22, "BrickPersonGroupStitch", [2940, 0], {"mask_grow": 4, "feather": 2.0, "color_correct": True, "include_changes": True, "change_threshold": 0.06},
     {"groups": (28, 0), "edited": (21, 0)}, size=[300, 160], color="#335")
node(26, "MaskPreview", [3260, 0], {}, {"mask": (22, 1)}, title="Pasted area", size=[300, 300])
node(23, "SaveImage", [2940, 220], {"filename_prefix": "PersonSwap/ethnicity"}, {"images": (22, 0)}, size=[420, 480])


def spec_inputs(cls):
    d = info[cls]["input"]
    order = info[cls].get("input_order") or {k: list(v.keys()) for k, v in d.items() if k != "hidden"}
    out = []
    for sect in ("required", "optional"):
        for name in order.get(sect, []):
            out.append((name, d[sect][name]))
    return out


# ---------------- UI format
nodes, links = [], []
link_id = 0
out_links = {}  # (node, slot) -> [link ids]
in_link = {}    # (node, input) -> link id
for tid, n in N.items():
    for inp, (sid, slot) in n["links"].items():
        link_id += 1
        out_type = info[N[sid]["cls"]]["output"][slot]
        links.append([link_id, sid, slot, tid, None, out_type])  # target slot filled below
        out_links.setdefault((sid, slot), []).append(link_id)
        in_link[(tid, inp)] = link_id

link_by_id = {l[0]: l for l in links}
for order_i, (nid, n) in enumerate(N.items()):
    cls = n["cls"]
    inputs, wvals = [], []
    for name, spec in spec_inputs(cls):
        w = is_widget(spec)
        if w:
            val = n["widgets"].get(name, spec[1].get("default") if len(spec) > 1 and isinstance(spec[1], dict) else None)
            if val is None and isinstance(spec[0], list):
                val = spec[0][0]
            wvals.append(val)
            if len(spec) > 1 and isinstance(spec[1], dict) and spec[1].get("control_after_generate"):
                wvals.append("fixed")
            if name == "image" and cls == "LoadImage":
                wvals.append("image")
            if (nid, name) in in_link:
                lid = in_link[(nid, name)]
                link_by_id[lid][4] = len(inputs)
                inputs.append({"name": name, "type": spec[0] if isinstance(spec[0], str) else "COMBO",
                               "widget": {"name": name}, "link": lid})
        else:
            lid = in_link.get((nid, name))
            if lid:
                link_by_id[lid][4] = len(inputs)
            inputs.append({"name": name, "type": spec[0], "link": lid})
    outputs = []
    for s, (t, nm) in enumerate(zip(info[cls]["output"], info[cls]["output_name"])):
        o = {"name": nm, "type": t, "links": out_links.get((nid, s), []), "slot_index": s}
        if info[cls].get("output_is_list", [False] * 99)[s]:
            o["shape"] = 6
        outputs.append(o)
    nd = {"id": nid, "type": cls, "pos": n["pos"], "size": n["size"] or [300, 100], "flags": {}, "order": order_i,
          "mode": 0, "inputs": inputs, "outputs": outputs, "properties": {"Node name for S&R": cls},
          "widgets_values": wvals}
    if n["title"]:
        nd["title"] = n["title"]
    if n["color"]:
        nd["color"], nd["bgcolor"] = n["color"], n["color"]
    nodes.append(nd)

notes = {
    "id": 99, "type": "MarkdownNote", "pos": [0, 980], "size": [700, 300], "flags": {}, "order": 99, "mode": 0,
    "inputs": [], "outputs": [], "properties": {},
    "widgets_values": [
        "## Brick Person Ethnicity Swap (Klein 9B)\n"
        "1. Load the render (any size, 5K ok).\n"
        "2. person_yolov8m-seg finds every person (detect_size 1600 so small background people are found); **Brick Person Group Crop** puts people "
        "closer than `group_distance` x height (or `group_distance_px`) into one crop, edited as one image at one resolution (~1 MP).\n"
        "   **Age** (Qwen3-VL 8B) labels everyone child / teenager / adult / elderly so Klein keeps the age.\n"
        "3. Pick the ethnicity in **Brick Ethnicity Prompt** (or *Diversity* = shuffled mix, change seed for a new mix).\n"
        "4. Klein 9B distilled edits every crop (4 steps), **Stitch** pastes them back only inside the person masks.\n\n"
        "Tips: `min_person_height` skips tiny background people; raise `context_factor` if the light on "
        "edited people doesn't match; turn `traditional_attire` on to change clothes too."]}
nodes.append(notes)
ui = {"id": "brick-person-ethnicity-swap", "revision": 0, "last_node_id": 99, "last_link_id": link_id,
      "nodes": nodes, "links": links, "groups": [
          {"id": 1, "title": "1  Detect + group people", "bounding": [-20, -60, 1160, 1380], "color": "#3f5f8a", "flags": {}},
          {"id": 2, "title": "2  Flux 2 Klein 9B edit (once per group)", "bounding": [1140, -60, 1780, 940], "color": "#5f8a3f", "flags": {}},
          {"id": 3, "title": "3  Stitch back", "bounding": [2920, -60, 470, 800], "color": "#3f5f8a", "flags": {}}],
      "config": {}, "extra": {"ds": {"scale": 0.55, "offset": [40, 120]}}, "version": 0.4}
json.dump(ui, open(out_ui, "w", encoding="utf8"), indent=1)

# ---------------- API format
api = {}
for nid, n in N.items():
    cls = n["cls"]
    ins = {}
    for name, spec in spec_inputs(cls):
        if name in n["links"]:
            sid, slot = n["links"][name]
            ins[name] = [str(sid), slot]
        elif is_widget(spec) and name in n["widgets"] and n["widgets"][name] is not None:
            ins[name] = n["widgets"][name]
    api[str(nid)] = {"class_type": cls, "inputs": ins}
json.dump(api, open(out_api, "w", encoding="utf8"), indent=1)
print("ok", len(nodes), "nodes", link_id, "links")
