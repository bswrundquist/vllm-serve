"""Typer CLI — primary interface for vllm-serve.

Usage:
    uv run vllm-serve --help
    uv run vllm-serve doctor
    uv run vllm-serve serve --model meta-llama/Llama-3.1-8B-Instruct
    uv run vllm-serve test
"""

import shutil
import subprocess
from typing import Optional  # noqa: UP035

import httpx
import typer
from rich.console import Console
from rich.table import Table

from vllm_serve.config import Config

console = Console()
app = typer.Typer(
    name="vllm-serve",
    help="Deploy and manage vLLM inference servers.",
    no_args_is_help=True,
)


# ── doctor ──────────────────────────────────────────────────
@app.command()
def doctor() -> None:
    """Check that all prerequisites are installed and configured."""
    table = Table(title="Prerequisite Check")
    table.add_column("Tool", style="bold")
    table.add_column("Status")
    table.add_column("Details")

    all_ok = True

    def _check(name: str, path: str | None, hint: str) -> bool:
        ok = path is not None
        status = "[green]OK[/green]" if ok else "[red]MISSING[/red]"
        table.add_row(name, status, path or hint)
        return ok

    all_ok = _check("uv", shutil.which("uv"), "curl -LsSf https://astral.sh/uv/install.sh | sh")

    gc = shutil.which("gcloud")
    all_ok = _check("gcloud", gc, "https://cloud.google.com/sdk/docs/install") and all_ok

    if gc:
        from vllm_serve.gcp.auth import check_gcloud_auth

        authed = check_gcloud_auth()
        status = "[green]OK[/green]" if authed else "[red]NOT AUTHENTICATED[/red]"
        table.add_row("gcloud auth", status, "" if authed else "Run: gcloud auth login")
        all_ok = all_ok and authed

    all_ok = _check(
        "pulumi", shutil.which("pulumi"), "https://www.pulumi.com/docs/install/"
    ) and all_ok

    dk = shutil.which("docker")
    all_ok = _check("docker", dk, "https://docs.docker.com/get-docker/") and all_ok

    if dk:
        dr = subprocess.run(["docker", "info"], capture_output=True)
        running = dr.returncode == 0
        status = "[green]OK[/green]" if running else "[yellow]NOT RUNNING[/yellow]"
        table.add_row("docker daemon", status, "" if running else "Start Docker Desktop")
        all_ok = all_ok and running

    dc = shutil.which("direnv")
    all_ok = _check("direnv", dc, "https://direnv.net/docs/installation.html") and all_ok

    table.add_row("", "", "")
    table.add_row(
        "[dim]Required GCP APIs[/dim]",
        "",
        "[dim]run, artifactregistry, iam, secretmanager[/dim]",
    )

    console.print(table)
    if all_ok:
        console.print("\n[green]All prerequisites met.[/green]")
    else:
        console.print(
            "\n[yellow]Some prerequisites are missing. Fix them before proceeding.[/yellow]"
        )
        raise typer.Exit(1)


# ── init ────────────────────────────────────────────────────
@app.command()
def init() -> None:
    """Create envs/config.env and .envrc for direnv."""
    from vllm_serve.templates.env_template import generate_env_files

    created = generate_env_files()
    if not created:
        console.print("All env files already exist. Delete them to regenerate.")
        return
    for p in created:
        console.print(f"[green]Created:[/green] {p}")
    console.print("\nNext steps:")
    console.print("  1. Edit [bold].envrc[/bold] with your GCP project ID")
    console.print("  2. Edit [bold]envs/config.env[/bold] with your model and resources")
    console.print("  3. Run: [bold]direnv allow[/bold]")
    console.print("  4. Run: [bold]make deploy[/bold]")


# ── test ────────────────────────────────────────────────────
@app.command()
def test(
    prompt: str = typer.Option("Explain quantum computing in one sentence.", "--prompt"),
) -> None:
    """Send a test chat completion request to the deployed service.

    Reads VLLM_SERVE_* env vars (set by direnv) to find the service.
    """
    cfg = Config()
    if not cfg.project_id or not cfg.model_id:
        console.print("[red]VLLM_SERVE_PROJECT_ID and VLLM_SERVE_MODEL_ID are required[/red]")
        console.print("Run [bold]direnv allow[/bold] to load your environment.")
        raise typer.Exit(1)

    # Look up the service URL via gcloud
    result = subprocess.run(
        [
            "gcloud", "run", "services", "describe", cfg.cloud_run_service_name,
            "--region", cfg.region,
            "--project", cfg.project_id,
            "--format", "value(status.url)",
        ],
        capture_output=True,
        text=True,
    )
    url = result.stdout.strip() if result.returncode == 0 else None
    if not url:
        console.print("[red]Service URL not found. Is the service deployed?[/red]")
        raise typer.Exit(1)

    endpoint = f"{url}/v1/chat/completions"
    console.print(f"Sending request to [bold]{endpoint}[/bold] ...")

    payload = {
        "model": cfg.model_id,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 128,
        "temperature": 0.7,
    }

    headers = {"Content-Type": "application/json"}

    # If IAM-authenticated, get an identity token
    if not cfg.allow_unauthenticated:
        token_result = subprocess.run(
            ["gcloud", "auth", "print-identity-token"],
            capture_output=True,
            text=True,
        )
        if token_result.returncode == 0:
            headers["Authorization"] = f"Bearer {token_result.stdout.strip()}"

    try:
        resp = httpx.post(endpoint, json=payload, headers=headers, timeout=120)
        resp.raise_for_status()
        data = resp.json()
        choice = data.get("choices", [{}])[0]
        message = choice.get("message", {}).get("content", "")
        console.print(f"\n[bold green]Response:[/bold green]\n{message}")
        console.print(f"\n[dim]Usage: {data.get('usage', {})}[/dim]")
    except httpx.HTTPStatusError as e:
        console.print(f"[red]HTTP {e.response.status_code}:[/red] {e.response.text}")
        raise typer.Exit(1) from None
    except httpx.ConnectError:
        console.print("[red]Connection failed. Is the service running and ready?[/red]")
        raise typer.Exit(1) from None


# ── serve (vLLM server) ───────────────────────────────────
@app.command()
def serve(
    model: str = typer.Option(
        ..., envvar="MODEL_ID", help="HuggingFace model ID or local path."
    ),
    host: str = typer.Option(
        "0.0.0.0", envvar="VLLM_HOST", help="Bind address."
    ),
    port: int = typer.Option(
        8080, envvar="PORT", help="Bind port (Cloud Run expects 8080)."
    ),
    tensor_parallel_size: int = typer.Option(
        1, envvar="TENSOR_PARALLEL_SIZE", help="Tensor parallelism degree."
    ),
    gpu_memory_utilization: float = typer.Option(
        0.90, envvar="GPU_MEMORY_UTILIZATION", help="Fraction of GPU memory for KV cache."
    ),
    dtype: str = typer.Option(
        "auto", envvar="DTYPE", help="Model dtype: auto | float16 | bfloat16."
    ),
    max_model_len: Optional[int] = typer.Option(  # noqa: UP045
        None, envvar="MAX_MODEL_LEN", help="Maximum sequence length."
    ),
    quantization: Optional[str] = typer.Option(  # noqa: UP045
        None, envvar="QUANTIZATION", help="Quantization method: awq | gptq | squeezellm."
    ),
    trust_remote_code: bool = typer.Option(
        False, envvar="TRUST_REMOTE_CODE", help="Trust remote code from HuggingFace."
    ),
    enable_prefix_caching: bool = typer.Option(
        True, envvar="ENABLE_PREFIX_CACHING", help="Enable automatic prefix caching."
    ),
    max_num_batched_tokens: Optional[int] = typer.Option(  # noqa: UP045
        None, envvar="MAX_NUM_BATCHED_TOKENS", help="Max tokens per batch."
    ),
) -> None:
    """Start the vLLM OpenAI-compatible server.

    Runs inside a container. Reads config from environment variables
    set by the Docker image / Cloud Run service definition.
    """
    import os

    import structlog

    structlog.configure(
        processors=[
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.JSONRenderer(),
        ],
    )
    logger = structlog.get_logger()

    # Propagate HF token
    if hf_token := os.environ.get("HF_TOKEN"):
        os.environ.setdefault("HUGGING_FACE_HUB_TOKEN", hf_token)

    logger.info(
        "starting_vllm",
        model=model,
        port=port,
        dtype=dtype,
        tensor_parallel_size=tensor_parallel_size,
    )

    # Late-import vLLM so the module is only needed inside the container.
    from vllm.entrypoints.openai.cli_args import (
        make_arg_parser,
        validate_parsed_serve_args,
    )
    from vllm.utils.argparse_utils import FlexibleArgumentParser

    parser = make_arg_parser(FlexibleArgumentParser())
    args = parser.parse_args(["--model", model])

    args.host = host
    args.port = port
    args.tensor_parallel_size = tensor_parallel_size
    args.gpu_memory_utilization = gpu_memory_utilization
    args.dtype = dtype
    if max_model_len is not None:
        args.max_model_len = max_model_len
    if quantization is not None:
        args.quantization = quantization
    args.trust_remote_code = trust_remote_code
    args.enable_prefix_caching = enable_prefix_caching
    if max_num_batched_tokens is not None:
        args.max_num_batched_tokens = max_num_batched_tokens

    validate_parsed_serve_args(args)

    import uvloop
    from vllm.entrypoints.openai.api_server import run_server

    uvloop.run(run_server(args))
