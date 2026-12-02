FROM python:3.13-slim

# uv installs the locked dependencies so every build gets the same versions
COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /uvx /bin/

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_NO_DEV=1 \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app
RUN useradd --create-home --uid 10002 mock

COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen

# Copied files stay owned by root whatever their modes on the host
COPY --chmod=755 app.py gunicorn.conf.py ./

USER mock
EXPOSE 9000
CMD ["gunicorn", "-c", "gunicorn.conf.py", "app:app"]
