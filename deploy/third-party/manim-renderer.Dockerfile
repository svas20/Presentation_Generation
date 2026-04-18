FROM python:3.11-slim

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    dvisvgm \
    libcairo2-dev \
    curl \
    ffmpeg \
    git \
    libpango1.0-dev \
    pkg-config \
    texlive \
    texlive-latex-extra \
    && rm -rf /var/lib/apt/lists/*

RUN python -m pip install --upgrade pip setuptools wheel

RUN mkdir -p /manim/output /manim/uploads /manim/temp

WORKDIR /manim

RUN git clone --depth 1 https://github.com/wstcpyt/manim-mcp.git /tmp/wst-manim-mcp \
    && pip install --no-cache-dir pycairo manim fastapi uvicorn pydantic python-multipart "fastapi-mcp>=0.3.0" \
    && cp -R /tmp/wst-manim-mcp/app /manim/app \
    && rm -rf /tmp/wst-manim-mcp

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
