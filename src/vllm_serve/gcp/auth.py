"""GCP authentication helpers."""

from __future__ import annotations

import subprocess

from rich.console import Console

console = Console()


def check_gcloud_auth() -> bool:
    """Return True if gcloud is authenticated."""
    result = subprocess.run(
        ["gcloud", "auth", "print-access-token"],
        capture_output=True,
        text=True,
    )
    return result.returncode == 0


def get_current_project() -> str | None:
    result = subprocess.run(
        ["gcloud", "config", "get-value", "project"],
        capture_output=True,
        text=True,
    )
    if result.returncode == 0:
        value = result.stdout.strip()
        return value if value and value != "(unset)" else None
    return None


def configure_docker_auth(region: str) -> None:
    """Configure Docker credential helper for Artifact Registry."""
    host = f"{region}-docker.pkg.dev"
    console.print(f"Configuring Docker auth for [bold]{host}[/bold]")
    subprocess.run(
        ["gcloud", "auth", "configure-docker", host, "--quiet"],
        check=True,
    )
