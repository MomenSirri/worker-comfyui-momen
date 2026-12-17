# Kandinsky ImageSR 2.0 with FLUX.2 Klein 9B

This add-on uses the CUDA setup from `momensirribrick/flux2-klein9b:v05` and adds Kandinsky Lab's [official ComfyUI nodes](https://github.com/kandinskylab/kandinsky-image-sr/tree/main/comfyui), the public BF16 model and VAE, and the private `bvcine_v9_step4500.safetensors` LoRA. Kandinsky requires an NVIDIA GPU with native BF16 support. The BF16 bundle adds about 7.5 GiB of weights before Docker and dependency overhead.

Create a fine-grained [Hugging Face token](https://huggingface.co/settings/tokens) with read access to `momensirri/bvcine-klein9b`. Run this in PowerShell and paste the token into the masked prompt. The token file lives outside the repository and can be removed after the build.

```powershell
$tokenFile = Join-Path $env:LOCALAPPDATA 'Codex\secrets\bvcine-hf-token'
New-Item -ItemType Directory -Force (Split-Path -Parent $tokenFile) | Out-Null
$token = Read-Host 'Hugging Face read token' -AsSecureString
[IO.File]::WriteAllText($tokenFile, [System.Net.NetworkCredential]::new('', $token).Password.Trim())
$token.Dispose()
```

From the repository root, build and run the local image. Docker mounts the token only during the private download. The resulting image contains the private LoRA itself, so share it only with people authorized to access those weights.

```powershell
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    $env:Path += ";$env:LOCALAPPDATA\Programs\DockerDesktop\resources\bin"
}
$tokenFile = Join-Path $env:LOCALAPPDATA 'Codex\secrets\bvcine-hf-token'
docker buildx build --platform linux/amd64 --load -f Dockerfile.kandinsky `
  --secret "id=hf_token,src=$tokenFile" -t flux2-klein9b:kandinsky-bvcine-local .
if ($LASTEXITCODE -ne 0) { throw 'Kandinsky image build failed.' }
docker compose -f docker-compose.yml -f docker-compose.kandinsky.override.yml up -d
```

In ComfyUI, load `bvcine_v9_step4500.safetensors` with a LoRA loader in the Klein workflow. Connect the workflow's decoded `IMAGE` output to **Upscale with Kandinsky ImageSR 2.0**. Set the **Load Kandinsky ImageSR 2.0** model to `/comfyui/models/kandinsky/imagesr-2.0-bf16`, connect its `imagesr_model` output, and choose `x2` or `x4`. The bundled Kandinsky example workflow already points to this local path.

## Local build dashboard

The monitor reads `build.log` and `state.json` from a build run directory and serves the phase, download progress, and latest log lines on localhost. To reopen the dashboard for the December 10 local build, run this from the repository root and visit [the local monitor](http://127.0.0.1:8765/).

```powershell
$buildState = Join-Path $env:LOCALAPPDATA 'Codex\kandinsky-build\2026-12-10-local'
python scripts/kandinsky-build-monitor.py $buildState --port 8765
```

## Temporary Runpod build

Use a new Secure Cloud CPU5 compute Pod with 24 vCPUs, 48 GB RAM and a 360 GB temporary container disk. The Runpod catalog listed this CPU flavor in `EU-RO-1` with standard network volume availability when checked. Recheck availability before provisioning. Set the Pod's automatic stop time to four hours after creation and terminate the Pod after verifying the output. [Runpod CPU types](https://docs.runpod.io/references/cpu-types)

The quoted CPU rate is $0.84/hour. Temporary disk adds about $0.05/hour, for about $3.60 over four hours. A separate 100 GB standard Runpod network volume keeps the finished image private at $7/month, billed hourly. Budget $11 before tax for the build attempt and one month of storage. GPU inference testing is separate. [Runpod Pod and storage pricing](https://docs.runpod.io/pods/pricing)

On the temporary Pod, run the preflight for [Runpod Weld](https://github.com/kodxana/Runpod-Weld) before pulling Klein. Weld builds standard OCI images, but this full base image has not been tested with it. For the v0.1.0 release, download the private LoRA on the Pod using the saved Hugging Face token and verify its SHA-256 before building. Use a temporary Dockerfile derived from `Dockerfile.kandinsky` with a plain `RUN` for the public model download and `COPY` for the verified LoRA. Keep the token outside the build context and the persistent volume.

Keep build working files on the temporary disk and export the layered OCI image to the new private network volume. Verify the manifest and image blobs before terminating the builder. The retained image includes the private LoRA and should stay on that volume until an authorized destination is available. Neither the existing Runpod workers nor the Momi production PC are needed for the build.
