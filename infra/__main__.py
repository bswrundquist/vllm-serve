"""Pulumi infrastructure for vLLM inference servers on GCP Cloud Run.

All configuration is read from VLLM_SERVE_* environment variables,
loaded via direnv. The git branch name is embedded in all resource
names so each branch gets isolated infra that is easy to find and tear down.

Resources created:
  - GCP API enablement (Cloud Run, Artifact Registry, IAM, etc.)
  - Artifact Registry Docker repository
  - Service account with least-privilege IAM bindings
  - Cloud Run v2 service (GPU or CPU) with health probes
  - Optional: GCS bucket for model caching
  - Optional: Secret Manager access for HF token
"""

import pulumi
import pulumi_gcp as gcp
from pydantic_settings import BaseSettings, SettingsConfigDict


# ── Configuration ────────────────────────────────────────────────


class InfraConfig(BaseSettings):
    """Validated infrastructure config from VLLM_SERVE_* env vars."""

    model_config = SettingsConfigDict(env_prefix="VLLM_SERVE_", extra="ignore")

    # GCP
    project_id: str
    region: str = "us-central1"

    # Deploy target — branch is the sanitized git branch name
    branch: str = "main"
    service_name: str = "vllm"
    model_id: str

    # Accelerator — "none" means CPU-only
    accelerator_type: str = "nvidia-l4"
    gpu_count: int = 1

    # Resources
    cpu: str = "8"
    memory: str = "32Gi"
    max_instances: int = 3
    min_instances: int = 0
    concurrency: int = 10
    timeout_seconds: int = 300

    # Auth
    ingress: str = "all"
    allow_unauthenticated: bool = True

    # Optional features
    hf_token_secret_name: str = ""
    gcs_model_path: str = ""

    # vLLM tuning
    tensor_parallel_size: int = 1
    gpu_memory_utilization: float = 0.90
    max_model_len: str = ""
    dtype: str = "auto"
    quantization: str = ""
    trust_remote_code: bool = False
    enable_prefix_caching: bool = True
    max_num_batched_tokens: str = ""

    @property
    def is_gpu(self) -> bool:
        return self.accelerator_type != "none"

    @property
    def full_service_name(self) -> str:
        return f"{self.service_name}-{self.branch}"

    @property
    def repo_name(self) -> str:
        return f"{self.service_name}-repo"

    @property
    def sa_id(self) -> str:
        return f"{self.service_name}-{self.branch}-sa"

    @property
    def image(self) -> str:
        return (
            f"{self.region}-docker.pkg.dev/"
            f"{self.project_id}/{self.repo_name}/{self.full_service_name}:latest"
        )

    @property
    def ingress_value(self) -> str:
        return {
            "all": "INGRESS_TRAFFIC_ALL",
            "internal": "INGRESS_TRAFFIC_INTERNAL_ONLY",
            "internal-and-cloud-load-balancing": (
                "INGRESS_TRAFFIC_INTERNAL_AND_CLOUD_LOAD_BALANCING"
            ),
        }.get(self.ingress, "INGRESS_TRAFFIC_ALL")


cfg = InfraConfig()  # type: ignore[call-arg]


# ── GCP APIs ─────────────────────────────────────────────────────

REQUIRED_APIS = [
    "run.googleapis.com",
    "artifactregistry.googleapis.com",
    "iam.googleapis.com",
    "secretmanager.googleapis.com",
    "logging.googleapis.com",
]

enabled_apis = [
    gcp.projects.Service(
        f"api-{api.split('.')[0]}",
        service=api,
        disable_on_destroy=False,
    )
    for api in REQUIRED_APIS
]


# ── Artifact Registry ───────────────────────────────────────────

repo = gcp.artifactregistry.Repository(
    "docker-repo",
    location=cfg.region,
    repository_id=cfg.repo_name,
    description="Docker repository for vLLM Cloud Run images",
    format="DOCKER",
    cleanup_policy_dry_run=False,
    cleanup_policies=[
        gcp.artifactregistry.RepositoryCleanupPolicyArgs(
            id="keep-recent",
            action="KEEP",
            most_recent_versions=gcp.artifactregistry.RepositoryCleanupPolicyMostRecentVersionsArgs(
                keep_count=10,
            ),
        ),
    ],
    opts=pulumi.ResourceOptions(depends_on=enabled_apis),
)


# ── Service Account + IAM ───────────────────────────────────────

sa = gcp.serviceaccount.Account(
    "cloudrun-sa",
    account_id=cfg.sa_id,
    display_name=f"Cloud Run vLLM SA ({cfg.branch})",
    opts=pulumi.ResourceOptions(depends_on=enabled_apis),
)

# Base roles every Cloud Run service needs
for role in [
    "roles/logging.logWriter",
    "roles/monitoring.metricWriter",
    "roles/artifactregistry.reader",
]:
    gcp.projects.IAMMember(
        f"sa-{role.split('/')[-1]}",
        project=cfg.project_id,
        role=role,
        member=sa.email.apply(lambda email: f"serviceAccount:{email}"),
    )

# Secret Manager access — only if HF token is configured
if cfg.hf_token_secret_name:
    gcp.projects.IAMMember(
        "sa-secretAccessor",
        project=cfg.project_id,
        role="roles/secretmanager.secretAccessor",
        member=sa.email.apply(lambda email: f"serviceAccount:{email}"),
    )

# GCS access — only if model cache path is configured
if cfg.gcs_model_path:
    gcp.projects.IAMMember(
        "sa-storageViewer",
        project=cfg.project_id,
        role="roles/storage.objectViewer",
        member=sa.email.apply(lambda email: f"serviceAccount:{email}"),
    )


# ── Storage (optional) ──────────────────────────────────────────

if cfg.gcs_model_path:
    bucket = gcp.storage.Bucket(
        "model-cache",
        name=f"{cfg.project_id}-vllm-models-{cfg.branch}",
        location=cfg.region,
        uniform_bucket_level_access=True,
        lifecycle_rules=[
            gcp.storage.BucketLifecycleRuleArgs(
                condition=gcp.storage.BucketLifecycleRuleConditionArgs(age=30),
                action=gcp.storage.BucketLifecycleRuleActionArgs(type="Delete"),
            ),
        ],
    )
    pulumi.export("bucket_name", bucket.name)


# ── Cloud Run v2 Service ────────────────────────────────────────

# Container environment variables
env_vars: list[gcp.cloudrunv2.ServiceTemplateContainerEnvArgs] = [
    gcp.cloudrunv2.ServiceTemplateContainerEnvArgs(name="MODEL_ID", value=cfg.model_id),
    gcp.cloudrunv2.ServiceTemplateContainerEnvArgs(name="PORT", value="8080"),
    gcp.cloudrunv2.ServiceTemplateContainerEnvArgs(
        name="TENSOR_PARALLEL_SIZE", value=str(cfg.tensor_parallel_size)
    ),
    gcp.cloudrunv2.ServiceTemplateContainerEnvArgs(
        name="GPU_MEMORY_UTILIZATION", value=str(cfg.gpu_memory_utilization)
    ),
    gcp.cloudrunv2.ServiceTemplateContainerEnvArgs(name="DTYPE", value=cfg.dtype),
    gcp.cloudrunv2.ServiceTemplateContainerEnvArgs(
        name="TRUST_REMOTE_CODE", value=str(cfg.trust_remote_code).lower()
    ),
    gcp.cloudrunv2.ServiceTemplateContainerEnvArgs(
        name="ENABLE_PREFIX_CACHING", value=str(cfg.enable_prefix_caching).lower()
    ),
]

# Optional env vars — only added when set
for name, value in [
    ("MAX_MODEL_LEN", cfg.max_model_len),
    ("QUANTIZATION", cfg.quantization),
    ("MAX_NUM_BATCHED_TOKENS", cfg.max_num_batched_tokens),
    ("GCS_MODEL_PATH", cfg.gcs_model_path),
]:
    if value:
        env_vars.append(
            gcp.cloudrunv2.ServiceTemplateContainerEnvArgs(name=name, value=value)
        )

# HF token from Secret Manager
if cfg.hf_token_secret_name:
    env_vars.append(
        gcp.cloudrunv2.ServiceTemplateContainerEnvArgs(
            name="HF_TOKEN",
            value_source=gcp.cloudrunv2.ServiceTemplateContainerEnvValueSourceArgs(
                secret_key_ref=gcp.cloudrunv2.ServiceTemplateContainerEnvValueSourceSecretKeyRefArgs(
                    secret=cfg.hf_token_secret_name,
                    version="latest",
                ),
            ),
        ),
    )

# Resource limits
resource_limits: dict[str, str] = {"cpu": cfg.cpu, "memory": cfg.memory}
if cfg.is_gpu:
    resource_limits["nvidia.com/gpu"] = str(cfg.gpu_count)

# The service
service = gcp.cloudrunv2.Service(
    "vllm-service",
    name=cfg.full_service_name,
    location=cfg.region,
    ingress=cfg.ingress_value,
    template=gcp.cloudrunv2.ServiceTemplateArgs(
        service_account=sa.email,
        timeout=f"{cfg.timeout_seconds}s",
        max_instance_request_concurrency=cfg.concurrency,
        scaling=gcp.cloudrunv2.ServiceTemplateScalingArgs(
            min_instance_count=cfg.min_instances,
            max_instance_count=cfg.max_instances,
        ),
        # GPU node selector — only for GPU accelerator
        node_selector=(
            gcp.cloudrunv2.ServiceTemplateNodeSelectorArgs(accelerator=cfg.accelerator_type)
            if cfg.is_gpu
            else None
        ),
        containers=[
            gcp.cloudrunv2.ServiceTemplateContainerArgs(
                image=cfg.image,
                ports=[
                    gcp.cloudrunv2.ServiceTemplateContainerPortArgs(container_port=8080)
                ],
                resources=gcp.cloudrunv2.ServiceTemplateContainerResourcesArgs(
                    limits=resource_limits,
                    cpu_idle=False,
                    startup_cpu_boost=True,
                ),
                envs=env_vars,
                startup_probe=gcp.cloudrunv2.ServiceTemplateContainerStartupProbeArgs(
                    http_get=gcp.cloudrunv2.ServiceTemplateContainerStartupProbeHttpGetArgs(
                        path="/health",
                        port=8080,
                    ),
                    initial_delay_seconds=10,
                    period_seconds=10,
                    timeout_seconds=5,
                    failure_threshold=60,  # up to ~10 min for model load
                ),
                liveness_probe=gcp.cloudrunv2.ServiceTemplateContainerLivenessProbeArgs(
                    http_get=gcp.cloudrunv2.ServiceTemplateContainerLivenessProbeHttpGetArgs(
                        path="/health",
                        port=8080,
                    ),
                    period_seconds=30,
                    timeout_seconds=5,
                    failure_threshold=3,
                ),
            ),
        ],
    ),
    opts=pulumi.ResourceOptions(
        depends_on=[repo, sa, *enabled_apis],
        ignore_changes=["client", "client_version"],
    ),
)

# Allow unauthenticated access
if cfg.allow_unauthenticated:
    gcp.cloudrunv2.ServiceIamMember(
        "public-access",
        location=service.location,
        name=service.name,
        role="roles/run.invoker",
        member="allUsers",
    )


# ── Outputs ──────────────────────────────────────────────────────

pulumi.export("service_url", service.uri)
pulumi.export("service_name", service.name)
pulumi.export("service_account_email", sa.email)
pulumi.export("branch", cfg.branch)
pulumi.export(
    "artifact_registry_url",
    pulumi.Output.concat(
        cfg.region, "-docker.pkg.dev/", cfg.project_id, "/", cfg.repo_name
    ),
)
