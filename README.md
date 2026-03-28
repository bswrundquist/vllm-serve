# vllm-serve

Deploy [vLLM](https://github.com/vllm-project/vllm) to **Google Cloud Run with GPU** support.

```
                    +---------------------+
Client -----------> | Cloud Run (GPU)     |
(curl / SDK)        |                     |
                    |  vLLM server :8080  |
                    |   /health           |
                    |   /v1/chat/completions
                    |   /v1/completions   |
                    |   /v1/models        |
                    +---------------------+
                              |
                +-------------+-------------+
                |             |             |
                v             v             v
          Artifact       Secret         Cloud
          Registry       Manager        Logging
```

`vllm-serve serve` calls vLLM's OpenAI server in-process (no subprocess proxy).

## What this repo includes

- A Typer CLI to check prerequisites, initialize local templates, and run the in-container server.
- Direct Make targets for image and infrastructure workflows (`image-build`, `image-push`, `infra-*`).
- Terraform infrastructure for Cloud Run v2, Artifact Registry, IAM, and optional secrets/GCS wiring.
- GPU and CPU Dockerfiles.
- Branch-aware naming so each branch deploys isolated resources.
- Immutable image deploys (`<branch>-<git-sha>`) to force deterministic revisions.

## Prerequisites

- `uv`
- `gcloud` CLI
- `terraform`
- `docker`
- `direnv` (recommended)

Quick check:

```bash
uv run vllm-serve doctor
```

## Quick Start

```bash
git clone <repo-url> && cd vllm-serve
uv sync --extra server

# Create .envrc and infra/terraform.tfvars from examples if missing
uv run vllm-serve init

# Edit infra/terraform.tfvars, then optionally load .envrc
direnv allow
```

Edit `infra/terraform.tfvars`:

```bash
project_id       = "my-gcp-project"
region           = "us-central1"
service_name     = "vllm"
model_id         = "microsoft/Phi-3-mini-4k-instruct"
accelerator_type = "nvidia-l4"

# Optional private/gated model
# hf_token_secret_name = "hf-token"
```

Deploy:

```bash
make image-build
make image-push
make infra-up
```

`image-build` uses `IMAGE_FLAVOR` (`gpu` or `cpu`). By default, it derives from `accelerator_type` in `infra/terraform.tfvars`.

If you only want a quick smoke test and do not have GPU quota yet:

```bash
make image-build IMAGE_FLAVOR=cpu
make image-push IMAGE_FLAVOR=cpu
make infra-up-cpu
```

Test:

```bash
make infra-test
```

## Deployment flows

### Step-by-step

```bash
make image-build
make image-push
make infra-plan
make infra-up
make infra-outputs
```

Destroy:

```bash
make infra-destroy
```

## CLI Reference

```bash
uv run vllm-serve --help

Commands:
  doctor
  init
  serve
```

## Terraform layout

Canonical Terraform files live in `infra/`:

```
infra/
|- main.tf
|- outputs.tf
|- providers.tf
|- variables.tf
`- versions.tf
```

The Terraform stack provisions:

- Required APIs (`run`, `artifactregistry`, `iam`, `secretmanager`, `logging`, `compute`, `iap`, `dns`)
- Artifact Registry Docker repo
- Service account + least-privilege IAM
- Cloud Run v2 service with startup/liveness probes
- Optional HTTPS Load Balancer + IAP front door for laptop-only access
- Optional HF token secret injection
- Optional GCS path env wiring + bucket

## Terraform variables

Set infrastructure/runtime variables in `infra/terraform.tfvars`.

Important keys include `project_id`, `region`, `service_name`, `model_id`, `accelerator_type`, sizing/scaling, and optional IAP + secret settings.

Use `.envrc` only for optional local shell defaults (for example `GOOGLE_CLOUD_PROJECT` and `IMAGE_FLAVOR`).

## GPU notes

GPU Cloud Run usually needs:

- `cpu_idle = false` (no CPU throttling)
- `node_selector.accelerator = <gpu-type>`
- resource limit `nvidia.com/gpu`

All three are configured by Terraform when `accelerator_type != none`.

For `accelerator_type="nvidia-rtx-pro-6000"`, this repo auto-uses Cloud Run-compatible defaults (`CPU=20`, `MEMORY=80Gi`) and sets Cloud Run launch stage to `BETA`.

Cold starts can take minutes for large models. For production, keep at least one warm instance:

```bash
MIN_INSTANCES=1
```

## Security defaults

- Set `ALLOW_UNAUTHENTICATED=false` and `INGRESS=internal-and-cloud-load-balancing`.
- For laptop-only access, set `ENABLE_IAP_LAPTOP_ACCESS=true` and configure IAP vars.
- If IAM auth is enabled, callers must send an identity token.

### Laptop-only hardened mode (recommended)

Use Cloud Run behind HTTPS Load Balancer + IAP:

```bash
export INGRESS=internal-and-cloud-load-balancing
export ALLOW_UNAUTHENTICATED=false
export ENABLE_IAP_LAPTOP_ACCESS=true

export DOMAIN_NAME=llm.example.com
export IAP_OAUTH_CLIENT_ID=<oauth-client-id>
export IAP_OAUTH_CLIENT_SECRET=<oauth-client-secret>
export IAP_USER_EMAIL=you@example.com

# Optional extra hardening (if your laptop egress IP is stable)
# export LAPTOP_IPV4_CIDR=203.0.113.10/32
# Optional Cloud DNS managed zone to auto-create A record
# export DNS_MANAGED_ZONE=example-com
```

Then deploy:

```bash
make infra-up
```

After apply, use `make infra-outputs` and open `https://<DOMAIN_NAME>` in a browser.

Example:

```bash
TOKEN=$(gcloud auth print-identity-token)
curl -H "Authorization: Bearer $TOKEN" "$URL/v1/chat/completions" ...
```

## Image tagging strategy

The deploy pipeline builds and pushes:

- Immutable tag: `<branch>-<git-sha>-<flavor>`
- Convenience tag: `<flavor>-latest`

Terraform deploys using the immutable tag, so each apply points to an exact image revision.

## Make targets

```bash
make help
```

Terraform lifecycle targets call `terraform` directly from Make (not through Python wrappers).

Common targets:

- `make image-build`
- `make image-push`
- `make infra-init`
- `make infra-plan`
- `make infra-plan-cpu`
- `make infra-up`
- `make infra-up-cpu`
- `make infra-outputs`
- `make infra-status`
- `make infra-logs`
- `make infra-test`
- `make infra-destroy`

Useful overrides:

- `IMAGE_FLAVOR=gpu|cpu` for image build/push
- `TF_VARS_FILE=infra/<name>.tfvars` to select a different Terraform var file

## CI

GitHub Actions runs:

- Ruff + pytest
- Terraform format/validate
- CPU Docker image build

## Troubleshooting

### GPU type unavailable in region

- Try `us-central1` or `us-east4`.
- Confirm quotas and supported accelerator types.

### GPU quota errors

- Cloud Run GPU deploys require GPU quota in your project.
- For initial end-to-end validation, run `make infra-up-cpu`.
- For real GPU deploys, request quota at `g.co/cloudrun/gpu-quota`.

### RTX Pro 6000 validation errors

- RTX Pro 6000 on Cloud Run requires launch stage `BETA` and specific CPU/memory sizing.
- This repo applies those defaults automatically when `accelerator_type="nvidia-rtx-pro-6000"`.

### OOM during model load

- Reduce `GPU_MEMORY_UTILIZATION`.
- Enable quantization (`QUANTIZATION=awq` or `gptq`).
- Use a smaller model or larger GPU.

### Slow cold starts

- Expected for GPU startup/model download.
- Set `MIN_INSTANCES=1` for lower latency.

### 401/403

- If `ALLOW_UNAUTHENTICATED=false`, include an identity token.
- Verify invoker IAM and ingress settings.

## Project structure

```
vllm-serve/
|- src/vllm_serve/
|  |- cli.py
|  `- config.py
|- infra/
|  |- main.tf
|  |- outputs.tf
|  |- providers.tf
|  |- variables.tf
|  `- versions.tf
|- .envrc.example
|- Dockerfile
|- Dockerfile.cpu
|- Makefile
`- .github/workflows/ci.yml
```

## License

MIT
