FROM nvidia/cuda:12.4.1-runtime-ubuntu22.04

ENV DEBIAN_FRONTEND=noninteractive
ENV PYTHONUNBUFFERED=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ffmpeg \
        git \
        python3.11 \
        python3.11-venv \
        python3-pip \
        wget \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

RUN git clone --depth 1 https://github.com/ruslanmv/avatar-renderer-mcp.git /tmp/avatar-renderer-mcp \
    && python3.11 -m venv /app/.venv \
    && /app/.venv/bin/pip install --no-cache-dir --upgrade pip setuptools wheel \
    && /app/.venv/bin/pip install --no-cache-dir /tmp/avatar-renderer-mcp \
    && cp -R /tmp/avatar-renderer-mcp/app /app/app \
    && rm -rf /tmp/avatar-renderer-mcp

ENV PATH="/app/.venv/bin:${PATH}"

EXPOSE 8080

CMD ["uvicorn", "app.api:app", "--host", "0.0.0.0", "--port", "8080"]
