# The same application as the native install, in a container. See docs/DOCKER.md.
FROM node:26-bookworm-slim AS client
WORKDIR /client
COPY client/package.json client/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY client/ ./
RUN npm run build

FROM python:3.14-slim-bookworm
COPY --from=ghcr.io/astral-sh/uv:0.13.12 /uv /uvx /usr/local/bin/
# Libraries the audio and video packages load; curl is for the model downloads.
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl libgl1 libglib2.0-0 libgomp1 && rm -rf /var/lib/apt/lists/*
RUN useradd --create-home --uid 1000 app \
  && mkdir -p /app /data/config /data/chats \
  && chown -R app:app /app /data && chmod 700 /data/config /data/chats
USER app
WORKDIR /app/server
ENV UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy
COPY --chown=app:app server/pyproject.toml server/uv.lock server/.python-version ./
RUN uv sync --frozen --no-dev --python /usr/local/bin/python3 && rm -rf /home/app/.cache/uv
# The clock every new install starts with (mcp.example.json), so its first use is quick.
RUN uvx mcp-server-time==2026.12.25 --help >/dev/null
WORKDIR /app
COPY --chown=app:app env.sh VERSION LICENSE THIRD_PARTY_NOTICES.md ./
# License texts that the packages in this image leave out. See compliance/README.md.
COPY --chown=app:app compliance/ compliance/
COPY --chown=app:app scripts/ scripts/
COPY --chown=app:app server/*.py server/
COPY --chown=app:app --from=client /client/dist client/dist
RUN mkdir -p models logs
ENV VOICE_CONFIG=/data/config/config.env VOICE_CONFIG_DIR=/data/config \
    VOICE_DATA_DIR=/data/chats PYTHONUNBUFFERED=1
# Last, so that a new commit does not rebuild anything above.
ARG VOICE_COMMIT=""
ENV VOICE_COMMIT=$VOICE_COMMIT
LABEL org.opencontainers.image.revision=$VOICE_COMMIT
HEALTHCHECK --interval=30s --start-period=15m \
  CMD bash -c 'source /app/env.sh; curl -s -o /dev/null "http://$LOCAL_HOST:$PORT/client/"'
ENTRYPOINT ["/app/scripts/docker_entry.sh"]
