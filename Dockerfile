# CPU queue worker for pod-au-chocolat on Runpod Serverless.
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.8.9 /uv /bin/uv

ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    HF_HOME=/tmp/hf \
    TMPDIR=/tmp \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

# Dependencies only, from the lockfile. The project itself runs from src/.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project && rm -rf /root/.cache

COPY src ./src
COPY handler.py ./

# No secrets here. Set RUNPOD_API_KEY and PAC_ENDPOINT_ID on the endpoint.
CMD ["python", "-u", "handler.py"]
