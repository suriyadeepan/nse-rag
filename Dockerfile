# syntax=docker/dockerfile:1
FROM python:3.14-slim AS builder
RUN apt-get update && apt-get install -y --no-install-recommends build-essential && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir uv
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --no-install-project
COPY src ./src
RUN uv sync --locked --no-dev

FROM python:3.14-slim AS runtime
RUN groupadd -r app && useradd -r -g app app
WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
# Serving only: no PDF parsing on AWS, so drop PyMuPDF from the runtime image.
RUN rm -rf /app/.venv/lib/python3*/site-packages/pymupdf* /app/.venv/lib/python3*/site-packages/fitz* 2>/dev/null || true
COPY src ./src
COPY infra/ec2/load_secrets.py infra/ec2/container_entrypoint.py infra/ec2/ui.html ./infra/ec2/
ENV PATH="/app/.venv/bin:$PATH" PYTHONPATH="/app/src" VIRTUAL_ENV="/app/.venv"
USER app
EXPOSE 8000
ENTRYPOINT ["/app/.venv/bin/python", "infra/ec2/container_entrypoint.py"]
