.PHONY: help install dev doctor init test lint check \
       image-build image-push deploy status logs \
       infra-init infra-up infra-down infra-plan \
       docker-auth

SHELL  := /bin/zsh

# ── Branch detection ──────────────────────────────────────────────
# Branch name is used in all resource names for easy identification.
_BRANCH      = $(shell git rev-parse --abbrev-ref HEAD 2>/dev/null || echo unknown)
_BRANCH_SAFE = $(shell echo "$(_BRANCH)" | sed 's|/|-|g')

# From direnv (.envrc sets VLLM_SERVE_PROJECT_ID + sources envs/config.env)
-include envs/config.env

# ── Derived values ───────────────────────────────────────────────
_SERVICE    = $(or $(VLLM_SERVE_SERVICE_NAME),vllm)-$(_BRANCH_SAFE)
_REPO       = $(or $(VLLM_SERVE_SERVICE_NAME),vllm)-repo
_REGION     = $(or $(VLLM_SERVE_REGION),us-central1)
_PROJECT    = $(VLLM_SERVE_PROJECT_ID)
_ACCEL      = $(or $(VLLM_SERVE_ACCELERATOR_TYPE),nvidia-l4)
_IMAGE      = $(_REGION)-docker.pkg.dev/$(_PROJECT)/$(_REPO)/$(_SERVICE)
_GIT_SHA    = $(shell git rev-parse --short HEAD 2>/dev/null || echo unknown)
_TAG        = $(_IMAGE):$(_BRANCH_SAFE)-$(_GIT_SHA)
_TAG_LATEST = $(_IMAGE):latest
_STACK      = $(_BRANCH_SAFE)

# Export branch for Pulumi / Python config
export VLLM_SERVE_BRANCH = $(_BRANCH_SAFE)

# ── Help ─────────────────────────────────────────────────────────
help: ## Show this help
	@grep -Eh '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
	  awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

# ── Setup ────────────────────────────────────────────────────────
install: ## Install the project
	uv sync --extra infra

dev: ## Install with all extras
	uv sync --extra dev --extra server --extra infra

# ── CLI ──────────────────────────────────────────────────────────
doctor: ## Check prerequisites
	uv run vllm-serve doctor

init: ## Generate env files and .envrc
	uv run vllm-serve init

test: ## Send test inference request
	uv run vllm-serve test

# ── Docker ───────────────────────────────────────────────────────
image-build: ## Build Docker image
	docker build \
	  -f $(if $(filter none,$(_ACCEL)),Dockerfile.cpu,Dockerfile) \
	  -t $(_TAG) \
	  -t $(_TAG_LATEST) \
	  .
	@echo "Built: $(_TAG)"

docker-auth: ## Configure Docker auth for Artifact Registry
	gcloud auth configure-docker $(_REGION)-docker.pkg.dev --quiet

image-push: docker-auth ## Push image to Artifact Registry
	docker push $(_TAG)
	docker push $(_TAG_LATEST)

# ── Infrastructure (Pulumi) ──────────────────────────────────────
infra-init: ## Initialize Pulumi stack for current branch
	cd infra && pulumi stack select --create $(_STACK)

infra-plan: ## Preview infrastructure changes
	cd infra && pulumi preview --stack $(_STACK)

infra-up: ## Deploy infrastructure
	cd infra && pulumi up --stack $(_STACK) --yes

infra-down: ## Tear down infrastructure
	cd infra && pulumi destroy --stack $(_STACK) --yes

# ── Deploy (full pipeline) ───────────────────────────────────────
deploy: image-build image-push infra-up ## Build, push, and deploy
	@echo ""
	@echo "Deployed $(_SERVICE) — checking URL..."
	@gcloud run services describe $(_SERVICE) \
	  --region $(_REGION) --project $(_PROJECT) \
	  --format 'value(status.url)' 2>/dev/null || echo "(URL not available yet)"

# ── Operations ───────────────────────────────────────────────────
status: ## Show Cloud Run service status
	gcloud run services describe $(_SERVICE) \
	  --region $(_REGION) --project $(_PROJECT) \
	  --format yaml

logs: ## Tail Cloud Run service logs
	gcloud run services logs tail $(_SERVICE) \
	  --region $(_REGION) --project $(_PROJECT)

# ── Quality ──────────────────────────────────────────────────────
lint: ## Run ruff linter
	uv run ruff check src/ tests/

check: lint ## Run lint + tests
	uv run pytest -q
