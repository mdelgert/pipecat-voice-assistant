# The official image, with Python for the sample project's tests and the sample itself.
FROM docker/docker-agent:1.174.0
USER root
RUN apk add --no-cache python3
COPY --chown=docker-agent sample/ /work/
USER docker-agent
ENV PYTHONDONTWRITEBYTECODE=1
