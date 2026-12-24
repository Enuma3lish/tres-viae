FROM ghcr.io/astral-sh/uv:0.14.0 AS uv
FROM python:3.12-slim
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /opt/check
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-install-project --no-cache
ENV PATH="/opt/check/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1
WORKDIR /work
USER 65534:65534
CMD ["sh", "-ec", "ruff check --no-cache . && ruff format --check --no-cache . && pytest -q -p no:cacheprovider"]
