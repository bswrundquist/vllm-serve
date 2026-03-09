# ============================================================
# Dockerfile — GPU flavor (NVIDIA CUDA + vLLM)
# ============================================================
# Build: uv run vllm-serve image build --flavor gpu
# ============================================================

FROM nvidia/cuda:12.4.1-runtime-ubuntu22.04 AS base

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy

# Install Python 3.11 and minimal deps
RUN apt-get update && apt-get install -y --no-install-recommends \
        python3.11 python3.11-venv python3.11-dev curl ca-certificates && \
    update-alternatives --install /usr/bin/python3 python3 /usr/bin/python3.11 1 && \
    rm -rf /var/lib/apt/lists/*

# Install uv
COPY --from=ghcr.io/astral-sh/uv:0.5 /uv /usr/local/bin/uv

WORKDIR /app

# Create virtualenv
RUN uv venv --python python3.11
ENV PATH="/app/.venv/bin:$PATH" \
    VIRTUAL_ENV="/app/.venv"

# Install vLLM (heavy — separate layer for caching)
RUN uv pip install "vllm>=0.6"

# Install our server package
COPY pyproject.toml ./
COPY src/ src/
RUN uv pip install ".[server]"

# Cloud Run expects port 8080
ENV PORT=8080
EXPOSE 8080

# Entrypoint is the installed console script
ENTRYPOINT ["vllm-serve", "serve"]
