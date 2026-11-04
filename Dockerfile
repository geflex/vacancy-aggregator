# --- frontend build -------------------------------------------------------------------------------
FROM node:22-alpine AS frontend
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# --- backend: api and worker -----------------------------------------------------------------------
# Playwright base image ships Chromium and its system deps; its tag must match the version of
# `patchright` (Playwright fork) in uv.lock.
FROM mcr.microsoft.com/playwright/python:v1.64.1-noble

# LuaLaTeX and the Tinos font for LaTeX resume templates (spec 010 §9). Its own layer before the
# dependencies and the code: changing them does not download TeX again.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        texlive-luatex texlive-latex-recommended texlive-latex-extra texlive-pictures \
        texlive-fonts-recommended fonts-croscore \
    && rm -rf /var/lib/apt/lists/* \
    && luaotfload-tool --update  # the font cache, or the first resume build waits for it

COPY --from=ghcr.io/astral-sh/uv:0.12.21 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_INSTALL_DIR=/opt/python \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY pyproject.toml uv.lock .python-version README.md ./
RUN uv sync --frozen --no-dev --no-install-project

# Sites see a real Google Chrome, headed on a private virtual display (spec 003 §4).
RUN apt-get update \
    && apt-get install -y --no-install-recommends xvfb \
    && patchright install --with-deps chrome \
    && rm -rf /var/lib/apt/lists/*

# pg_dump/pg_restore for backups before migrations (spec 019 §5): the major version must not be
# older than the server's (postgres:17); Ubuntu noble has only 16, so the PGDG repository.
RUN apt-get update \
    && apt-get install -y --no-install-recommends postgresql-common \
    && /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh -y \
    && apt-get install -y --no-install-recommends postgresql-client-17 \
    && rm -rf /var/lib/apt/lists/*

COPY src ./src
RUN uv sync --frozen --no-dev
COPY --from=frontend /frontend/dist ./frontend/dist

CMD ["va", "--help"]
