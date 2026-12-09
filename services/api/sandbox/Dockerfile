FROM python:3.13-slim

COPY --from=ghcr.io/astral-sh/uv:0.12.22 /uv /usr/local/bin/uv

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PATH="/opt/qora/.venv/bin:$PATH"

WORKDIR /opt/qora
COPY pyproject.toml uv.lock README.md ./
COPY packages ./packages
COPY services ./services
COPY scripts ./scripts
RUN uv sync --locked --no-dev --no-editable \
    && useradd --no-create-home --uid 10001 --shell /usr/sbin/nologin sandbox

USER 10001:10001
WORKDIR /sandbox
