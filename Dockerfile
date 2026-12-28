FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend ./
RUN npm run build

FROM python:3.12-slim AS build
WORKDIR /src
COPY pyproject.toml README.md ./
COPY src ./src
RUN python -m venv /venv && /venv/bin/pip install --no-cache-dir ".[langchain]"

FROM python:3.12-slim
RUN useradd --uid 10001 --create-home app && mkdir /data && chown app:app /data
COPY --from=build /venv /venv
COPY --from=web /web/dist /srv/web
ENV PATH=/venv/bin:$PATH PYTHONUNBUFFERED=1 DATA_DIR=/data FRONTEND_DIR=/srv/web
USER app
WORKDIR /home/app
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=20s \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2)"]
CMD ["pr-review", "serve", "--host", "0.0.0.0"]
