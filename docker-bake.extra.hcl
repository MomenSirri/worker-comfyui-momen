# Optional ComfyUI-only local builds from sibling source repositories.
# Run from this repository, or use scripts/build-extra.ps1 from any directory.
# This file is intentionally separate from the existing release/CI targets.
variable "EXTRA_GENERIC_CONTEXT" {
  default = "../worker-comfyui"
}

variable "EXTRA_LTX_CONTEXT" {
  default = "../worker-comfyui-LTX-2.5"
}

variable "EXTRA_REGISTRY" {
  default = "momensirribrick"
}

variable "EXTRA_GENERIC_VERSION" {
  default = "dev"
}

variable "EXTRA_LTX_VERSION" {
  default = "dev"
}

variable "EXTRA_HF_TOKEN_FILE" {
  default = ""
}

# An unqualified invocation builds only the smaller model-free generic worker.
group "default" {
  targets = ["generic-comfyui"]
}

target "generic-comfyui" {
  description = "Model-free ComfyUI worker from the sibling worker-comfyui repository"
  context = "${EXTRA_GENERIC_CONTEXT}"
  dockerfile = "Dockerfile"
  target = "final"
  platforms = ["linux/amd64"]
  tags = ["${EXTRA_REGISTRY}/comfyui-generic:${EXTRA_GENERIC_VERSION}-cu128"]
}

target "ltx25-int8" {
  description = "Complete LTX 2.5 INT8 generation and enhancement worker"
  context = "${EXTRA_LTX_CONTEXT}"
  dockerfile = "Dockerfile"
  target = "final"
  platforms = ["linux/amd64"]
  args = { MODEL_PROFILE = "int8" }
  secret = EXTRA_HF_TOKEN_FILE != "" ? ["id=hf_token,src=${EXTRA_HF_TOKEN_FILE}"] : ["id=hf_token,env=HF_TOKEN"]
  tags = ["${EXTRA_REGISTRY}/worker-comfyui-ltx25:${EXTRA_LTX_VERSION}-int8"]
}

target "ltx25-bf16" {
  description = "Complete LTX 2.5 BF16 worker with its own model profile"
  inherits = ["ltx25-int8"]
  args = { MODEL_PROFILE = "bf16" }
  tags = ["${EXTRA_REGISTRY}/worker-comfyui-ltx25:${EXTRA_LTX_VERSION}-bf16"]
}

target "ltx25-cq-v2" {
  description = "LTX CQ Enhancer V2 with its dedicated models and workflow catalog"
  inherits = ["ltx25-int8"]
  args = { MODEL_PROFILE = "cq-v2" }
  tags = ["${EXTRA_REGISTRY}/worker-comfyui-ltx25:${EXTRA_LTX_VERSION}-cq-v2"]
}

target "ltx25-4k" {
  description = "ComfyUI 4K qualification overlay on the complete INT8 bundle"
  context = "${EXTRA_LTX_CONTEXT}"
  dockerfile = "Dockerfile.4k"
  platforms = ["linux/amd64"]
  # BuildKit resolves this named context from the INT8 build, without requiring
  # a previously loaded local image. The source Dockerfile remains unchanged.
  contexts = { ltx25-model-base = "target:ltx25-int8" }
  args = { BASE_IMAGE = "ltx25-model-base" }
  tags = ["${EXTRA_REGISTRY}/worker-comfyui-ltx25:${EXTRA_LTX_VERSION}-4k"]
}
