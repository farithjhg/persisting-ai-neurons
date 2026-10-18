# The neurons brain server (python -m neurons.server): one container serves one brain.
#
# The brain directory is /data/brain, a volume (an EFS access point on AWS, see docs/DEPLOY_AWS.md). The tokens come
# only from the environment at run time, NEURONS_BRAIN_TOKEN and NEURONS_ADMIN_TOKEN (ECS injects them from Secrets
# Manager); never pass them as build args or bake them into ENV. Without a token every route answers 403.
#
#   podman build -t neurons-server:dev .
#   podman run --rm -p 8000:8000 -e NEURONS_BRAIN_TOKEN -e NEURONS_ADMIN_TOKEN -v brain:/data/brain \
#     neurons-server:dev --name tutor
FROM docker.io/library/python:3.12.12-slim-trixie

LABEL org.opencontainers.image.source="https://github.com/farithjhg/persisting-ai-neurons" \
      org.opencontainers.image.title="neurons-server" \
      org.opencontainers.image.description="The neurons episode API and admin API over HTTP, one brain per container" \
      org.opencontainers.image.version="0.3.0"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

# uid/gid 10001: the EFS access point (infra/terraform/modules/storage) uses the same numbers.
RUN groupadd --system --gid 10001 neurons \
 && useradd --system --uid 10001 --gid 10001 --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin neurons

WORKDIR /app
# Root-owned, so the app user can read the code but not change it. The package is standard library only.
COPY neurons/ /app/neurons/

RUN mkdir -p /data/brain && chown 10001:10001 /data/brain && chmod 0750 /data/brain

USER 10001:10001
EXPOSE 8000

# Exec form: no shell, so SIGTERM reaches the server (it finishes in-flight requests and flushes the brain).
ENTRYPOINT ["python", "-m", "neurons.server", "--host", "0.0.0.0", "--port", "8000", "--brain", "/data/brain"]
