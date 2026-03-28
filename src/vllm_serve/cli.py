"""Typer CLI for vllm-serve runtime and local bootstrap.

Operational deploy/log/status/test flows run through Make targets.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

console = Console()
ROOT_DIR = Path(__file__).resolve().parents[2]
ENVRC_PATH = ROOT_DIR / ".envrc"
ENVRC_EXAMPLE_PATH = ROOT_DIR / ".envrc.example"
TFVARS_PATH = ROOT_DIR / "infra" / "terraform.tfvars"
TFVARS_EXAMPLE_PATH = ROOT_DIR / "infra" / "terraform.tfvars.example"

app = typer.Typer(
    name="vllm-serve",
    help="Serve vLLM models and bootstrap local config.",
    no_args_is_help=True,
)


@app.command()
def doctor() -> None:
    """Check local prerequisites."""
    table = Table(title="Prerequisite Check")
    table.add_column("Tool", style="bold")
    table.add_column("Status")
    table.add_column("Details")

    all_ok = True

    def _check(name: str, hint: str) -> None:
        nonlocal all_ok
        path = shutil.which(name)
        ok = path is not None
        all_ok = all_ok and ok
        table.add_row(name, "[green]OK[/green]" if ok else "[red]MISSING[/red]", path or hint)

    _check("uv", "curl -LsSf https://astral.sh/uv/install.sh | sh")
    _check("gcloud", "https://cloud.google.com/sdk/docs/install")
    _check("terraform", "https://developer.hashicorp.com/terraform/install")
    _check("docker", "https://docs.docker.com/get-docker/")
    _check("direnv", "https://direnv.net/docs/installation.html")

    table.add_row("", "", "")
    table.add_row(
        "[dim]Required GCP APIs[/dim]",
        "",
        "[dim]run, artifactregistry, iam, secretmanager, logging[/dim]",
    )
    console.print(table)

    if all_ok:
        console.print("\n[green]All prerequisites found.[/green]")
        return

    console.print("\n[yellow]Missing prerequisites. Install them and run again.[/yellow]")
    raise typer.Exit(1)


@app.command()
def init() -> None:
    """Create .envrc and terraform.tfvars from examples when missing."""
    created: list[Path] = []

    if not ENVRC_EXAMPLE_PATH.exists():
        console.print(f"[red]Missing template:[/red] {ENVRC_EXAMPLE_PATH}")
        raise typer.Exit(1)

    if not TFVARS_EXAMPLE_PATH.exists():
        console.print(f"[red]Missing template:[/red] {TFVARS_EXAMPLE_PATH}")
        raise typer.Exit(1)

    if not ENVRC_PATH.exists():
        ENVRC_PATH.write_text(ENVRC_EXAMPLE_PATH.read_text())
        created.append(ENVRC_PATH)

    if not TFVARS_PATH.exists():
        TFVARS_PATH.write_text(TFVARS_EXAMPLE_PATH.read_text())
        created.append(TFVARS_PATH)

    if not created:
        console.print(".envrc and infra/terraform.tfvars already exist. Edit them directly.")
        return

    for path in created:
        console.print(f"[green]Created:[/green] {path}")

    console.print("\nNext steps:")
    console.print("  1. Edit [bold]infra/terraform.tfvars[/bold] for infra settings")
    console.print("  2. Optionally edit [bold].envrc[/bold] for local shell defaults")
    console.print("  3. Run: [bold]direnv allow[/bold]")
    console.print("  4. Run: [bold]make image-build[/bold]")
    console.print("  5. Run: [bold]make image-push[/bold]")
    console.print("  6. Run: [bold]make infra-up[/bold]")


@app.command()
def serve(
    model: str = typer.Option(..., envvar="MODEL_ID", help="HuggingFace model ID or local path."),
    host: str = typer.Option("0.0.0.0", envvar="VLLM_HOST", help="Bind address."),
    port: int = typer.Option(8080, envvar="PORT", help="Bind port (Cloud Run expects 8080)."),
    tensor_parallel_size: int = typer.Option(
        1, envvar="TENSOR_PARALLEL_SIZE", help="Tensor parallelism degree."
    ),
    gpu_memory_utilization: float = typer.Option(
        0.90,
        envvar="GPU_MEMORY_UTILIZATION",
        help="Fraction of GPU memory for KV cache.",
    ),
    dtype: str = typer.Option(
        "auto", envvar="DTYPE", help="Model dtype: auto | float16 | bfloat16."
    ),
    max_model_len: int | None = typer.Option(
        None, envvar="MAX_MODEL_LEN", help="Maximum sequence length."
    ),
    quantization: str | None = typer.Option(
        None,
        envvar="QUANTIZATION",
        help="Quantization method: awq | gptq | squeezellm.",
    ),
    trust_remote_code: bool = typer.Option(
        False,
        envvar="TRUST_REMOTE_CODE",
        help="Trust remote code from HuggingFace.",
    ),
    enable_prefix_caching: bool = typer.Option(
        True,
        envvar="ENABLE_PREFIX_CACHING",
        help="Enable automatic prefix caching.",
    ),
    max_num_batched_tokens: int | None = typer.Option(
        None,
        envvar="MAX_NUM_BATCHED_TOKENS",
        help="Max tokens per batch.",
    ),
) -> None:
    """Start the vLLM OpenAI-compatible server."""
    import structlog

    structlog.configure(
        processors=[
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.JSONRenderer(),
        ],
    )
    logger = structlog.get_logger()

    if hf_token := os.environ.get("HF_TOKEN"):
        os.environ.setdefault("HUGGING_FACE_HUB_TOKEN", hf_token)

    logger.info(
        "starting_vllm",
        model=model,
        port=port,
        dtype=dtype,
        tensor_parallel_size=tensor_parallel_size,
    )

    from vllm.entrypoints.openai.cli_args import make_arg_parser, validate_parsed_serve_args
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
