# vllm-serve

Deploy [vLLM](https://github.com/vllm-project/vllm) to **Google Cloud Run with GPU** support.

```
                        +---------------------+
  Client  ──────────►   | Cloud Run (GPU)     |
  (curl / SDK)          |                     |
                        |  vLLM server :8080  |
                        |   /health           |
                        |   /v1/chat/completions
                        |   /v1/completions   |
                        |   /v1/models        |
                        +---------------------+
                                  │
                   ┌──────────────┼──────────────┐
                   ▼              ▼               ▼
            Artifact         Secret           Cloud
            Registry         Manager          Logging
            (images)         (HF token)       (structured)
```

`server.py` calls vLLM's `run_server()` directly in-process — no subprocess,
no proxy layer. vLLM's built-in FastAPI app serves everything on port 8080.

## How GPU Cloud Run differs from CPU

| Aspect | CPU | GPU |
|---|---|---|
| **Startup** | Seconds | 2-10 min (model download + CUDA init) |
| **Cost** | ~$0.05/hr | ~$1-4/hr (L4/A100) |
| **Performance** | Very slow inference | Production-grade throughput |
| **Scale-to-zero** | Fast resume | Cold start penalty; consider `min_instances=1` |
| **Node selector** | None | `nvidia-l4`, `nvidia-a100-80gb`, etc. |
| **Resources** | Flexible | Must match GPU memory to model size |

GPU Cloud Run requires:
- `cpu_throttling = false`
- A `node_selector` with the accelerator type
- `nvidia.com/gpu` in resource limits

## Quick Start

### Prerequisites

```bash
# Install uv (Python package manager)
curl -LsSf https://astral.sh/uv/install.sh | sh

# Install gcloud CLI
# https://cloud.google.com/sdk/docs/install

# Install Terraform
# https://developer.hashicorp.com/terraform/install

# Install Docker
# https://docs.docker.com/get-docker/
```

### Bootstrap

```bash
# Clone and install
git clone <repo-url> && cd vllm-serve
uv sync

# Verify prerequisites
uv run vllm-serve doctor

# Authenticate with GCP
gcloud auth login
gcloud auth application-default login

# Initialize env files
uv run vllm-serve init
```

### Configure

Edit `.env.dev` with your GCP project and model:

```bash
# Required
VLLM_SERVE_PROJECT_ID=my-gcp-project
VLLM_SERVE_MODEL_ID=microsoft/Phi-3-mini-4k-instruct

# Optional: private model
VLLM_SERVE_HF_TOKEN_SECRET_NAME=hf-token
```

Set active environment:

```bash
uv run vllm-serve env set --env dev
```

### Deploy

```bash
# Full deploy (build + push + terraform)
uv run vllm-serve deploy --env dev --flavor gpu --model microsoft/Phi-3-mini-4k-instruct
```

Or step-by-step:

```bash
# 1. Infrastructure
uv run vllm-serve terraform init --env dev
uv run vllm-serve terraform plan --env dev
uv run vllm-serve terraform apply --env dev

# 2. Image
uv run vllm-serve image build --flavor gpu
uv run vllm-serve image push

# 3. Verify
uv run vllm-serve status --env dev
uv run vllm-serve logs --env dev
```

### Test

```bash
# Send a test request
uv run vllm-serve test --env dev

# Or curl directly
SERVICE_URL=$(gcloud run services describe vllm-dev-gpu \
  --region us-central1 --format 'value(status.url)')

curl -X POST "$SERVICE_URL/v1/chat/completions" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "microsoft/Phi-3-mini-4k-instruct",
    "messages": [{"role": "user", "content": "Hello!"}],
    "max_tokens": 64
  }'
```

### Tear Down

```bash
uv run vllm-serve destroy --env dev
```

## CLI Reference

```
uv run vllm-serve --help

Commands:
  doctor                  Check prerequisites
  init                    Create .env files from templates
  env set --env <env>     Set active environment
  terraform init|plan|apply|destroy --env <env>
  image build --flavor <gpu|cpu>
  image push
  deploy --env <env> --flavor <gpu|cpu> [--model <id>]
  status --env <env>
  logs --env <env>
  test --env <env> [--prompt "..."]
  destroy --env <env>
```

### Example commands

```bash
uv run vllm-serve init
uv run vllm-serve env set --env dev
uv run vllm-serve terraform plan --env dev
uv run vllm-serve deploy --env dev --flavor gpu --model microsoft/Phi-3-mini-4k-instruct
uv run vllm-serve logs --env dev
uv run vllm-serve status --env dev
uv run vllm-serve destroy --env dev
```

## Choosing Models

### Small models for dev/testing (GPU)

| Model | Size | GPU Memory | Notes |
|---|---|---|---|
| `microsoft/Phi-3-mini-4k-instruct` | 3.8B | ~8 GB | Fast, good for testing |
| `Qwen/Qwen2.5-3B-Instruct` | 3B | ~7 GB | Small and capable |
| `google/gemma-2-2b-it` | 2B | ~5 GB | Tiny, fastest cold start |

### Production models (GPU)

| Model | Size | GPU Memory | Recommended GPU |
|---|---|---|---|
| `meta-llama/Llama-3.1-8B-Instruct` | 8B | ~17 GB | L4 (24 GB) |
| `meta-llama/Llama-3.1-70B-Instruct` | 70B | ~140 GB | 2x A100 80 GB |
| `mistralai/Mistral-7B-Instruct-v0.3` | 7B | ~15 GB | L4 |

### Private / gated models

1. Create a Hugging Face token at https://huggingface.co/settings/tokens
2. Store it in GCP Secret Manager:
   ```bash
   echo -n "hf_xxx..." | gcloud secrets create hf-token --data-file=-
   ```
3. Set in `.env.dev`:
   ```
   VLLM_SERVE_HF_TOKEN_SECRET_NAME=hf-token
   ```

### Models from GCS

```
VLLM_SERVE_MODEL_ID=/models/my-model
VLLM_SERVE_GCS_MODEL_PATH=gs://my-bucket/my-model
```

## Operational Knobs

| Variable | Default | Description |
|---|---|---|
| `VLLM_SERVE_MAX_INSTANCES` | 3 | Max Cloud Run instances |
| `VLLM_SERVE_MIN_INSTANCES` | 0 | Min instances (set >0 to avoid cold starts) |
| `VLLM_SERVE_CONCURRENCY` | 10 | Max concurrent requests per instance |
| `VLLM_SERVE_TIMEOUT_SECONDS` | 300 | Request timeout |
| `VLLM_SERVE_GPU_MEMORY_UTILIZATION` | 0.90 | vLLM GPU memory fraction |
| `VLLM_SERVE_TENSOR_PARALLEL_SIZE` | 1 | Tensor parallelism (multi-GPU) |
| `VLLM_SERVE_ENABLE_PREFIX_CACHING` | true | KV cache reuse for shared prefixes |
| `VLLM_SERVE_DTYPE` | auto | Model dtype (auto/float16/bfloat16) |
| `VLLM_SERVE_QUANTIZATION` | (none) | Quantization method (awq/gptq) |

### Scale-to-zero

Set `VLLM_SERVE_MIN_INSTANCES=0` (default) to scale to zero when idle. This saves cost
but introduces cold start latency (2-10 minutes for GPU). For production, consider
`VLLM_SERVE_MIN_INSTANCES=1`.

### Concurrency tuning

vLLM handles batching internally. Set `VLLM_SERVE_CONCURRENCY` to 10-80 depending on
model size and expected request patterns. Higher concurrency = fewer instances but
more queuing.

## Cost Awareness

| GPU | Hourly (approx) | Monthly (24/7) | Monthly (8hr/day) |
|---|---|---|---|
| NVIDIA L4 | ~$1.00 | ~$730 | ~$240 |
| NVIDIA A100 80GB | ~$3.80 | ~$2,770 | ~$920 |

**Cost reduction strategies:**
- Use `min_instances=0` for non-production (scale-to-zero)
- Use quantization (AWQ/GPTQ) to fit models on smaller GPUs
- Set `max_instances` conservatively
- Use `internal` ingress if the service is only accessed from other GCP services
- Monitor with `uv run vllm-serve logs --env <env>` to spot idle instances

## Auth & Ingress

### Public (unauthenticated)

```
VLLM_SERVE_ALLOW_UNAUTHENTICATED=true
VLLM_SERVE_INGRESS=all
```

### IAM-only (authenticated)

```
VLLM_SERVE_ALLOW_UNAUTHENTICATED=false
VLLM_SERVE_INGRESS=all
```

Callers must include an identity token:

```bash
TOKEN=$(gcloud auth print-identity-token)
curl -H "Authorization: Bearer $TOKEN" "$URL/v1/chat/completions" ...
```

### Internal only

```
VLLM_SERVE_INGRESS=internal
```

Only accessible from within the same VPC / GCP project.

## Project Structure

```
vllm-serve/
├── src/vllm_serve/            # Python package
│   ├── cli.py              # Typer CLI entrypoint
│   ├── config.py           # Pydantic Settings
│   ├── server.py           # Calls vLLM run_server() in-process
│   ├── gcp/                # GCP helpers
│   │   ├── auth.py         # gcloud auth
│   │   ├── terraform.py    # Terraform orchestration
│   │   └── cloudrun.py     # Cloud Run status/logs
│   ├── docker/
│   │   └── build.py        # Docker build/push
│   └── templates/
│       └── env_template.py # .env file generator
├── infra/                  # Terraform
│   ├── modules/
│   │   ├── cloudrun_service/
│   │   ├── artifact_registry/
│   │   ├── iam/
│   │   └── storage/
│   └── envs/
│       ├── dev/
│       ├── staging/
│       └── prod/
├── tests/
├── Dockerfile              # GPU flavor
├── Dockerfile.cpu          # CPU flavor
├── Makefile
├── pyproject.toml
└── .env.example
```

## Troubleshooting

### GPU not available

```
ERROR: GPU node selector not available in region
```

- Not all regions support GPU Cloud Run. Try `us-central1` or `us-east4`.
- Verify GPU quota: `gcloud compute regions describe us-central1`
- Check supported accelerators: `gcloud compute accelerator-types list --filter="zone:us-central1"`

### OOM / model too big

```
torch.cuda.OutOfMemoryError: CUDA out of memory
```

- Reduce `GPU_MEMORY_UTILIZATION` (e.g., 0.85)
- Use quantization: `VLLM_SERVE_QUANTIZATION=awq`
- Set `MAX_MODEL_LEN` to a smaller value
- Use a larger GPU: `VLLM_SERVE_GPU_TYPE=nvidia-a100-80gb`
- Choose a smaller model

### Slow cold starts

- Cold starts for GPU models take 2-10 minutes (model download + CUDA init)
- Set `VLLM_SERVE_MIN_INSTANCES=1` to keep one instance warm
- Use a smaller model for dev
- Pre-cache models in a GCS bucket closer to the region

### 403 / 401 auth issues

- If `allow_unauthenticated=false`, include identity token in requests
- Verify the service account has `roles/run.invoker`
- Check ingress setting matches your access pattern

### Secret Manager permission denied

```
Permission denied on secret [hf-token]
```

- Terraform creates the IAM binding, but verify:
  ```bash
  gcloud secrets get-iam-policy hf-token
  ```
- Ensure the secret exists:
  ```bash
  gcloud secrets describe hf-token
  ```

### Container fails health checks

- vLLM's `/health` returns 200 once the model is loaded and the engine is ready
- Cloud Run startup probe uses `/health` with generous timeout (10 min)
- If failing, check logs: `uv run vllm-serve logs --env dev`
- Common cause: model too large for available GPU memory

### Terraform errors

```bash
# Re-initialize if modules changed
uv run vllm-serve terraform init --env dev

# Check state
cd infra/envs/dev && terraform state list
```

## License

MIT
