# Models

The weights are not in this package. Download them into the ComfyUI `models/` folder with exactly these file names.

| File | Folder | Size | Used for | Link |
|---|---|---|---|---|
| `flux-2-klein-9b-fp8.safetensors` | `models/diffusion_models/` | 9.43 GB | the edit | https://huggingface.co/black-forest-labs/FLUX.2-klein-9b-fp8/resolve/main/flux-2-klein-9b-fp8.safetensors |
| `qwen_3_8b_fp8mixed.safetensors` | `models/text_encoders/` | 8.66 GB | Klein's text encoder | https://huggingface.co/Comfy-Org/flux2-klein-9B/resolve/main/split_files/text_encoders/qwen_3_8b_fp8mixed.safetensors |
| `flux2-vae.safetensors` | `models/vae/` | 0.34 GB | VAE | https://huggingface.co/Comfy-Org/flux2-dev/resolve/main/split_files/vae/flux2-vae.safetensors |
| `qwen3vl_8b_int8_convrot.safetensors` | `models/text_encoders/` | 9.35 GB | age / gender / view labels | https://huggingface.co/Comfy-Org/Qwen3-VL/resolve/main/text_encoders/qwen3vl_8b_int8_convrot.safetensors |
| `person_yolov8m-seg.pt` | `models/ultralytics/segm/` | 0.05 GB | person detection | https://huggingface.co/Bingsu/adetailer/resolve/main/person_yolov8m-seg.pt |

- The Klein 9B repo is gated: a person must log in to Hugging Face and accept the licence at https://huggingface.co/black-forest-labs/FLUX.2-klein-9b-fp8 before the link works. The other four download without login.
- Use the distilled `flux-2-klein-9b-fp8`, not `flux-2-klein-base-9b-fp8`. The workflow runs 4 steps at CFG 1.
- `.pt` files are Python pickles and can run code when loaded. Only use the one linked here.

SHA256 published by Hugging Face:

```
865ba09f5b4c3cbd3468a4bd3acb9fcb2f8740c54317482f0bcd4ed1d3655cee  flux-2-klein-9b-fp8.safetensors
abad16806e0cbabc54e0325d6565847443fe396d5f0be38bb3cd3fe75a1201d6  qwen_3_8b_fp8mixed.safetensors
d64f3a68e1cc4f9f4e29b6e0da38a0204fe9a49f2d4053f0ec1fa1ca02f9c4b5  flux2-vae.safetensors
8bfd0f6e12abf2d2d697ecc888e5e90b0d6741d6708f05799f53afa560452e8f  qwen3vl_8b_int8_convrot.safetensors
c8ab26f517173b1fe8342d336a09f443eb61cb08dcbfc78d53fff4c2547ae81e  person_yolov8m-seg.pt
```

## Licences (as listed on Hugging Face and PyPI, 2026-12-17)

| Part | Licence |
|---|---|
| FLUX.2 Klein 9B | `flux-non-commercial-license` |
| `flux2-vae` (from the Flux-2-Dev repo) | `flux-1-dev-non-commercial-license` |
| `qwen_3_8b_fp8mixed` (from the Flux-2-Klein-9B repo) | repo is listed as `flux-non-commercial-license` |
| Qwen3-VL repack | Apache 2.0 |
| `person_yolov8m-seg.pt` | repo is listed as Apache 2.0 |
| `ultralytics` Python package | AGPL-3.0 |

Someone responsible must clear these for commercial use before production. This is not legal advice.
