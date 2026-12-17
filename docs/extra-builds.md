# Additional ComfyUI build options

The optional `docker-bake.extra.hcl` menu builds five ComfyUI-based options from two independent sibling projects
using their original Dockerfiles. It does not combine their packages, models, or
handlers with this repository's existing images.

| Target | Source | Recipe | Purpose |
| --- | --- | --- | --- |
| `generic-comfyui` | `D:\worker-comfyui` | `Dockerfile`, stage `final` | Model-free ComfyUI with the source project's CUDA 12.8.1 defaults. Supply models through the configured volume. |
| `ltx25-int8` | `D:\worker-comfyui-LTX-2.5` | `Dockerfile`, profile `int8` | Complete INT8 generation/enhancement worker. |
| `ltx25-bf16` | Same LTX source | `Dockerfile`, profile `bf16` | Complete BF16 generation/enhancement worker. |
| `ltx25-cq-v2` | Same LTX source | `Dockerfile`, profile `cq-v2` | Dedicated CQ Enhancer V2 model bundle and workflow catalog. |
| `ltx25-4k` | Same LTX source | `Dockerfile.4k` | ComfyUI 4K qualification overlay; depends on `ltx25-int8`. |

All five targets run workflows through ComfyUI and use `linux/amd64`. A resolved
build plan does not establish validated GPU inference. Consult the source
project's `README.md` and `docs/4k.md` for the recorded validation and hardware
requirements.

## List, preview, and build

From PowerShell:

```powershell
Set-Location D:\worker-comfyui-momen
.\scripts\build-extra.ps1 -List
.\scripts\build-extra.ps1 -Target generic-comfyui -Print
.\scripts\build-extra.ps1 -Target ltx25-int8 -Print
```

`-Print` resolves the build configuration without building, downloading models,
or requiring a running Docker daemon. It shows secret references, never token
values. The helper also works when called by absolute path from another directory.

Build and load one image locally:

```powershell
.\scripts\build-extra.ps1 -Target generic-comfyui -Version v01
.\scripts\build-extra.ps1 -Target ltx25-int8 -Version v01 -HFTokenFile C:\secure\hf-token.txt
```

LTX builds require an existing private token file or an `HF_TOKEN` environment
variable with access to the gated model repositories. Tokens are passed through
BuildKit secrets. Generic ComfyUI's default image does not download model weights.

Add `-Push` only when intentionally publishing. `-Registry` changes the Docker Hub
namespace. Default development tags are:

- `momensirribrick/comfyui-generic:dev-cu128`
- `momensirribrick/worker-comfyui-ltx25:dev-int8`, `dev-bf16`, `dev-cq-v2`, `dev-4k`

Use a new release version for updates and record the resulting digest in your
deployment settings. Development tags are mutable and do not identify a tested
release.

## Source locations and maintenance

The two source directories remain authoritative. Update code, dependency locks,
models, and workflows in the corresponding source repository; this menu selects
their builds. No source trees or model weights are duplicated here.

Override locations when the projects are stored elsewhere:

```powershell
.\scripts\build-extra.ps1 -Target generic-comfyui -GenericSource E:\projects\worker-comfyui -Print
.\scripts\build-extra.ps1 -Target ltx25-int8 -LtxSource E:\projects\worker-comfyui-LTX-2.5 -Print
```

Direct Bake usage from this repository is also supported:

```powershell
docker buildx bake -f docker-bake.extra.hcl --list=targets
docker buildx bake -f docker-bake.extra.hcl ltx25-4k --print
```

The optional file's default group contains only `generic-comfyui`; select LTX
targets explicitly. The original `docker-bake.hcl`, its 18 configured builds, and
existing release workflows remain separate. This is a local integration: a cloud
runner must explicitly check out both source repositories and supply their paths
before these targets can be added to CI. Local sibling folders are not uploaded
automatically by checking out this repository.
