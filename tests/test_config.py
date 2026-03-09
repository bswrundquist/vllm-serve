"""Tests for configuration loading."""

import pytest

from vllm_serve.config import Config


def test_defaults():
    cfg = Config(project_id="test-project", model_id="test/model")
    assert cfg.region == "us-central1"
    assert cfg.accelerator_type == "nvidia-l4"
    assert cfg.branch == "main"
    assert cfg.allow_unauthenticated is True


def test_is_gpu():
    cfg = Config(project_id="p", model_id="m", accelerator_type="nvidia-l4")
    assert cfg.is_gpu is True


def test_is_not_gpu():
    cfg = Config(project_id="p", model_id="m", accelerator_type="none")
    assert cfg.is_gpu is False


def test_cloud_run_service_name_main():
    cfg = Config(project_id="p", model_id="m", service_name="vllm", branch="main")
    assert cfg.cloud_run_service_name == "vllm-main"


def test_cloud_run_service_name_feature_branch():
    cfg = Config(project_id="p", model_id="m", service_name="vllm", branch="feat-add-login")
    assert cfg.cloud_run_service_name == "vllm-feat-add-login"


def test_extra_fields_ignored():
    """Config ignores extra VLLM_SERVE_ fields not in the model."""
    cfg = Config(
        project_id="p",
        model_id="m",
        gpu_count="1",  # not a Config field
    )
    assert cfg.project_id == "p"


def test_reads_from_env(monkeypatch: pytest.MonkeyPatch):
    """Config picks up VLLM_SERVE_* env vars."""
    monkeypatch.setenv("VLLM_SERVE_PROJECT_ID", "env-project")
    monkeypatch.setenv("VLLM_SERVE_MODEL_ID", "env/model")
    monkeypatch.setenv("VLLM_SERVE_REGION", "europe-west1")
    monkeypatch.setenv("VLLM_SERVE_BRANCH", "feat-signup")
    cfg = Config()
    assert cfg.project_id == "env-project"
    assert cfg.model_id == "env/model"
    assert cfg.region == "europe-west1"
    assert cfg.branch == "feat-signup"
