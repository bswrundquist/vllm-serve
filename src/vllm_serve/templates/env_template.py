"""Generate config env file and .envrc for direnv."""

from __future__ import annotations

from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent
ENVS_DIR = ROOT_DIR / "envs"

CONFIG_TEMPLATE = """\
# === Model (required) ===
VLLM_SERVE_MODEL_ID=microsoft/Phi-3-mini-4k-instruct
VLLM_SERVE_SERVICE_NAME=vllm

# === Accelerator ===
VLLM_SERVE_ACCELERATOR_TYPE=nvidia-l4
VLLM_SERVE_GPU_COUNT=1

# === Resources ===
VLLM_SERVE_CPU=8
VLLM_SERVE_MEMORY=32Gi
VLLM_SERVE_MAX_INSTANCES=3
VLLM_SERVE_MIN_INSTANCES=0
VLLM_SERVE_CONCURRENCY=10
VLLM_SERVE_TIMEOUT_SECONDS=300

# === Auth ===
VLLM_SERVE_INGRESS=all
VLLM_SERVE_ALLOW_UNAUTHENTICATED=true

# === Secrets (optional) ===
# VLLM_SERVE_HF_TOKEN_SECRET_NAME=hf-token
# VLLM_SERVE_GCS_MODEL_PATH=gs://bucket/model

# === vLLM Tuning ===
VLLM_SERVE_TENSOR_PARALLEL_SIZE=1
VLLM_SERVE_GPU_MEMORY_UTILIZATION=0.90
VLLM_SERVE_DTYPE=auto
VLLM_SERVE_ENABLE_PREFIX_CACHING=true
# VLLM_SERVE_MAX_MODEL_LEN=
# VLLM_SERVE_QUANTIZATION=
# VLLM_SERVE_TRUST_REMOTE_CODE=false
# VLLM_SERVE_MAX_NUM_BATCHED_TOKENS=
"""

ENVRC_TEMPLATE = """\
# direnv configuration — run "direnv allow" after editing.

# === GCP project (required) ===
export VLLM_SERVE_PROJECT_ID=my-gcp-project
export VLLM_SERVE_REGION=us-central1

# Auto-detect branch for resource naming (feat/add-login → feat-add-login)
export VLLM_SERVE_BRANCH=$(git rev-parse --abbrev-ref HEAD 2>/dev/null | sed 's|/|-|g')

# Load shared config
dotenv envs/config.env
"""


def generate_env_files() -> list[Path]:
    """Create envs/config.env and .envrc from templates."""
    ENVS_DIR.mkdir(exist_ok=True)
    created: list[Path] = []

    config_path = ENVS_DIR / "config.env"
    if not config_path.exists():
        config_path.write_text(CONFIG_TEMPLATE)
        created.append(config_path)

    envrc_path = ROOT_DIR / ".envrc"
    if not envrc_path.exists():
        envrc_path.write_text(ENVRC_TEMPLATE)
        created.append(envrc_path)

    return created
