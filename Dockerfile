FROM python:3.12-slim-bookworm AS runtime

COPY --from=ghcr.io/astral-sh/uv:0.13.12 /uv /usr/local/bin/uv

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-cache \
    && useradd --create-home --uid 10001 appuser

COPY sdk_app.py sdk_settings.py sdk_tasks.py sdk_worker.py ./

USER appuser

EXPOSE 8000

CMD ["/app/.venv/bin/uvicorn", "sdk_app:app", "--host", "0.0.0.0", "--port", "8000"]

FROM runtime AS test

USER root
RUN uv sync --locked --no-install-project --no-cache
COPY tests/test_durable_integration.py tests/test_durable_integration.py

USER appuser
CMD ["/app/.venv/bin/python", "-m", "pytest", "tests/test_durable_integration.py", "-q"]

FROM runtime AS production
