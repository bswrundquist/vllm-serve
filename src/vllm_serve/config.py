"""Pydantic Settings configuration — reads from environment variables.

With direnv, variables are loaded automatically via the .envrc file.
No manual file loading needed.
"""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Config(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="VLLM_SERVE_",
        extra="ignore",
    )

    # GCP
    project_id: str = ""
    region: str = "us-central1"
    service_name: str = "vllm"

    # Branch — sanitized git branch name (e.g. "main", "feat-add-login")
    branch: str = "main"
    accelerator_type: str = "nvidia-l4"

    # Model
    model_id: str = ""

    # Auth
    allow_unauthenticated: bool = True

    # Derived helpers ────────────────────────────────────────
    @property
    def is_gpu(self) -> bool:
        return self.accelerator_type != "none"

    @property
    def cloud_run_service_name(self) -> str:
        return f"{self.service_name}-{self.branch}"
