# The build context is the project root
FROM python:3.13-slim

# uv installs the locked dependencies so every build gets the same versions
COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /uvx /bin/

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_NO_DEV=1 \
    PATH="/app/backend/.venv/bin:$PATH"

WORKDIR /app/backend

# The backend and the seed run as this user that owns the backend key
RUN useradd --create-home --uid 10001 app

COPY backend/pyproject.toml backend/uv.lock backend/.python-version ./
RUN uv sync --frozen

# Copied files stay owned by root whatever their modes on the host
COPY --chmod=755 . /app

USER app
EXPOSE 8000

CMD ["gunicorn", "-c", "gunicorn.conf.py", "app:create_app()"]
