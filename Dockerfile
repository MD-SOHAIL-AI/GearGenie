# Build the web app
FROM node:24-slim AS web
RUN npm install -g pnpm@11
WORKDIR /web
COPY frontend/package.json frontend/pnpm-lock.yaml ./
RUN printf 'allowBuilds:\n  sharp: false\n' > pnpm-workspace.yaml && pnpm install --frozen-lockfile
COPY frontend/ ./
RUN rm -f pnpm-workspace.yaml.local && pnpm run build

# API server, which also serves the built web app
FROM python:3.12-slim
RUN pip install --no-cache-dir uv
WORKDIR /srv/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --locked --no-dev
COPY backend/app ./app
COPY eval /srv/eval
COPY --from=web /web/out /srv/frontend/out
# Download the search models at build time so the first question is fast.
RUN DATA_DIR=/srv/data .venv/bin/python -c "from app.search import FastEmbedder, FastReranker; FastEmbedder(); FastReranker()"
RUN useradd --create-home app && chown -R app /srv/data
USER app
ENV DATA_DIR=/srv/data
EXPOSE 8000
CMD ["sh", "-c", ".venv/bin/uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
