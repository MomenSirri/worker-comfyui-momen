[CmdletBinding()]
param(
    [ValidateSet('generic-comfyui', 'ltx25-int8', 'ltx25-bf16', 'ltx25-cq-v2', 'ltx25-4k')]
    [string]$Target = 'generic-comfyui',
    [switch]$List,
    [switch]$Print,
    [switch]$Push,
    [string]$Version,
    [string]$Registry,
    [string]$GenericSource,
    [string]$LtxSource,
    [string]$HFTokenFile
)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$catalog = [ordered]@{
    'generic-comfyui' = 'Generic model-free ComfyUI worker (CUDA 12.8.1)'
    'ltx25-int8' = 'LTX 2.5 generation and enhancement, INT8 model bundle'
    'ltx25-bf16' = 'LTX 2.5 generation and enhancement, BF16 model bundle'
    'ltx25-cq-v2' = 'CQ Enhancer V2, dedicated model bundle and workflows'
    'ltx25-4k' = 'ComfyUI 4K qualification overlay, builds the INT8 base as needed'
}
if ($List) {
    $catalog.GetEnumerator() | ForEach-Object {
        [PSCustomObject]@{ Target = $_.Key; Purpose = $_.Value }
    } | Format-Table -AutoSize
    return
}
if ($Print -and $Push) { throw 'Choose -Print to preview or -Push to publish, not both.' }
$isLtx = $Target.StartsWith('ltx25-')
$source = if ($isLtx) {
    if ($LtxSource) { $LtxSource } elseif ($env:EXTRA_LTX_CONTEXT) { $env:EXTRA_LTX_CONTEXT }
    else { Join-Path (Split-Path -Parent $projectRoot) 'worker-comfyui-LTX-2.5' }
} else {
    if ($GenericSource) { $GenericSource } elseif ($env:EXTRA_GENERIC_CONTEXT) { $env:EXTRA_GENERIC_CONTEXT }
    else { Join-Path (Split-Path -Parent $projectRoot) 'worker-comfyui' }
}
# Resolve explicitly supplied relative source paths relative to the caller.
$sourcePath = (Resolve-Path -LiteralPath $source).Path
$dockerfile = if ($Target -eq 'ltx25-4k') { 'Dockerfile.4k' } else { 'Dockerfile' }
if (-not (Test-Path -LiteralPath (Join-Path $sourcePath $dockerfile) -PathType Leaf)) {
    throw "Missing $dockerfile in source repository: $sourcePath"
}
$dockerCommand = Get-Command docker -ErrorAction SilentlyContinue
if (-not $dockerCommand) { throw 'docker.exe is unavailable. Install Docker Desktop or add its CLI to PATH.' }
$arguments = @('buildx', 'bake', '-f', 'docker-bake.extra.hcl', $Target, '--progress', 'plain')
$contextVariable = if ($isLtx) { 'EXTRA_LTX_CONTEXT' } else { 'EXTRA_GENERIC_CONTEXT' }
$arguments += @('--var', "$contextVariable=$($sourcePath.Replace('\', '/'))")
if ($Version) {
    $versionVariable = if ($isLtx) { 'EXTRA_LTX_VERSION' } else { 'EXTRA_GENERIC_VERSION' }
    $arguments += @('--var', "$versionVariable=$Version")
}
if ($Registry) { $arguments += @('--var', "EXTRA_REGISTRY=$Registry") }
if ($isLtx -and $HFTokenFile) {
    $tokenPath = (Resolve-Path -LiteralPath $HFTokenFile).Path.Replace('\', '/')
    $arguments += @('--var', "EXTRA_HF_TOKEN_FILE=$tokenPath")
} elseif ($isLtx -and -not $Print -and -not $env:HF_TOKEN -and -not $env:EXTRA_HF_TOKEN_FILE) {
    throw 'Set HF_TOKEN privately or provide -HFTokenFile. LTX builds include gated model downloads.'
}
if ($Print) {
    $arguments += '--print'
} elseif ($Push) { $arguments += '--push' } else { $arguments += '--load' }

Push-Location -LiteralPath $projectRoot
try {
    & $dockerCommand.Source @arguments
    if ($LASTEXITCODE -ne 0) { throw "Docker Bake failed with exit code $LASTEXITCODE." }
} finally { Pop-Location }
