.PHONY: help install dev doctor init test lint check \
	image-build image-push \
	infra-init infra-plan infra-plan-cpu infra-up infra-up-cpu infra-destroy infra-outputs infra-status infra-logs infra-test \
	docker-auth ensure-tfvars ensure-project ensure-config ensure-image-flavor ensure-accel-flavor

SHELL := /bin/bash

TF_VARS_FILE ?= infra/terraform.tfvars

# Branch name is used in resource names for isolation.
_BRANCH_RAW  = $(or $(BRANCH),$(shell git rev-parse --abbrev-ref HEAD 2>/dev/null || echo unknown))
_BRANCH_SAFE = $(shell echo "$(_BRANCH_RAW)" | sed 's|/|-|g')

define tfvar
$(strip $(shell awk -F= '/^[[:space:]]*$(1)[[:space:]]*=/{v=$$2; sub(/#.*/,"",v); gsub(/^[[:space:]]+|[[:space:]]+$$/,"",v); gsub(/^"|"$$/,"",v); print v; exit}' "$(TF_VARS_FILE)" 2>/dev/null))
endef

_PROJECT      = $(call tfvar,project_id)
_REGION       = $(or $(call tfvar,region),us-central1)
_SERVICE_BASE = $(or $(call tfvar,service_name),vllm)
_MODEL        = $(call tfvar,model_id)
_ACCEL        = $(or $(call tfvar,accelerator_type),nvidia-l4)
_ALLOW_UNAUTH = $(or $(call tfvar,allow_unauthenticated),true)

_IMAGE_FLAVOR    = $(or $(IMAGE_FLAVOR),$(if $(filter none,$(_ACCEL)),cpu,gpu))
_ACCEL_EFFECTIVE = $(or $(ACCELERATOR_OVERRIDE),$(_ACCEL))

_IMAGE      = $(_REGION)-docker.pkg.dev/$(_PROJECT)/$(_SERVICE_BASE)-repo/$(_SERVICE_BASE)-$(_BRANCH_SAFE)
_GIT_SHA    = $(shell git rev-parse --short HEAD 2>/dev/null || echo unknown)
_TAG        = $(_IMAGE):$(_BRANCH_SAFE)-$(_GIT_SHA)-$(_IMAGE_FLAVOR)
_TAG_LATEST = $(_IMAGE):$(_IMAGE_FLAVOR)-latest

TF_CMD             = terraform -chdir=infra
TF_VARS_FILE_LOCAL = $(patsubst infra/%,%,$(TF_VARS_FILE))
TF_BASE_ARGS       = -var-file="$(TF_VARS_FILE_LOCAL)" -var "branch=$(_BRANCH_SAFE)" -var "image=$(_TAG)"
TF_ACCEL_ARG       = $(if $(ACCELERATOR_OVERRIDE),-var "accelerator_type=$(ACCELERATOR_OVERRIDE)",)

# Keep this exported for Python code paths that still read VLLM_SERVE_BRANCH.
export VLLM_SERVE_BRANCH := $(_BRANCH_SAFE)

help: ## Show this help
	@grep -Eh '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
	  awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

install: ## Install the project
	uv sync --extra server

dev: ## Install with all extras
	uv sync --extra dev --extra server

doctor: ## Check prerequisites
	uv run vllm-serve doctor

init: ## Create .envrc and tfvars from examples
	uv run vllm-serve init

test: ## Run unit tests
	uv run pytest -q

ensure-tfvars:
	@test -f "$(TF_VARS_FILE)" || (echo "Missing $(TF_VARS_FILE). Copy infra/terraform.tfvars.example first." && exit 1)

ensure-project: ensure-tfvars
	@test -n "$(_PROJECT)" || (echo "project_id is required in $(TF_VARS_FILE)" && exit 1)

ensure-config: ensure-project
	@test -n "$(_MODEL)" || (echo "model_id is required in $(TF_VARS_FILE)" && exit 1)

ensure-image-flavor:
	@test "$(_IMAGE_FLAVOR)" = "gpu" || test "$(_IMAGE_FLAVOR)" = "cpu" || (echo "IMAGE_FLAVOR must be 'gpu' or 'cpu'" && exit 1)

ensure-accel-flavor: ensure-image-flavor
	@if [ "$(_ACCEL_EFFECTIVE)" = "none" ] && [ "$(_IMAGE_FLAVOR)" != "cpu" ]; then \
	  echo "accelerator_type=none requires IMAGE_FLAVOR=cpu"; \
	  exit 1; \
	fi
	@if [ "$(_ACCEL_EFFECTIVE)" != "none" ] && [ "$(_IMAGE_FLAVOR)" != "gpu" ]; then \
	  echo "GPU accelerator_type requires IMAGE_FLAVOR=gpu"; \
	  exit 1; \
	fi

image-build: ensure-project ensure-image-flavor ## Build Docker image
	docker build \
	  -f $(if $(filter cpu,$(_IMAGE_FLAVOR)),Dockerfile.cpu,Dockerfile) \
	  -t $(_TAG) \
	  -t $(_TAG_LATEST) \
	  .
	@echo "Built $(_IMAGE_FLAVOR) image: $(_TAG)"

docker-auth: ensure-project ## Configure Docker auth for Artifact Registry
	gcloud auth configure-docker $(_REGION)-docker.pkg.dev --quiet

image-push: docker-auth ensure-image-flavor ## Push image to Artifact Registry
	docker push $(_TAG)
	docker push $(_TAG_LATEST)

infra-init: ensure-tfvars ## Initialize Terraform
	$(TF_CMD) init

infra-plan: ensure-config ensure-accel-flavor infra-init ## Preview Terraform changes
	$(TF_CMD) plan $(TF_BASE_ARGS) $(TF_ACCEL_ARG) -var "model_id=$(_MODEL)"

infra-plan-cpu: ## Preview Terraform changes in CPU mode
	$(MAKE) infra-plan IMAGE_FLAVOR=cpu ACCELERATOR_OVERRIDE=none

infra-up: ensure-config ensure-accel-flavor infra-init ## Apply Terraform changes
	$(TF_CMD) apply -auto-approve $(TF_BASE_ARGS) $(TF_ACCEL_ARG) -var "model_id=$(_MODEL)"

infra-up-cpu: ## Apply Terraform changes in CPU mode
	$(MAKE) infra-up IMAGE_FLAVOR=cpu ACCELERATOR_OVERRIDE=none

infra-destroy: ensure-project infra-init ## Destroy Terraform-managed resources
	$(TF_CMD) destroy -auto-approve $(TF_BASE_ARGS) -var "model_id=$(or $(_MODEL),placeholder/model)"

infra-outputs: infra-init ## Show Terraform outputs
	$(TF_CMD) output

infra-status: ensure-project ## Show Cloud Run service status
	gcloud run services describe "$(_SERVICE_BASE)-$(_BRANCH_SAFE)" \
	  --region "$(_REGION)" --project "$(_PROJECT)" --quiet \
	  --format yaml

infra-logs: ensure-project ## Tail Cloud Run service logs
	gcloud run services logs tail "$(_SERVICE_BASE)-$(_BRANCH_SAFE)" \
	  --region "$(_REGION)" --project "$(_PROJECT)" --quiet

infra-test: ensure-config ensure-project ## Send test chat completion request
	@set -euo pipefail; \
	SERVICE="$(_SERVICE_BASE)-$(_BRANCH_SAFE)"; \
	URL=$$(gcloud run services describe "$$SERVICE" --region "$(_REGION)" --project "$(_PROJECT)" --quiet --format 'value(status.url)' || true); \
	if [ -z "$$URL" ]; then \
	  echo "Service URL not found for $$SERVICE. Ensure infra-up has run and Cloud Run API is enabled."; \
	  exit 1; \
	fi; \
	PAYLOAD='{"model":"$(_MODEL)","messages":[{"role":"user","content":"Explain quantum computing in one sentence."}],"max_tokens":128,"temperature":0.7}'; \
	if [ "$(_ALLOW_UNAUTH)" = "false" ]; then \
	  TOKEN=$$(gcloud auth print-identity-token); \
	  curl -sS -X POST "$$URL/v1/chat/completions" \
	    -H "Content-Type: application/json" \
	    -H "Authorization: Bearer $$TOKEN" \
	    -d "$$PAYLOAD"; \
	else \
	  curl -sS -X POST "$$URL/v1/chat/completions" \
	    -H "Content-Type: application/json" \
	    -d "$$PAYLOAD"; \
	fi

lint: ## Run ruff linter
	uv run ruff check src/ tests/

check: lint ## Run lint + tests
	uv run pytest -q
