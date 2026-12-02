# Plant Copilot: pilot image. Build from the repo root:
#   docker compose -f deploy/docker-compose.yml build
# Written and syntax-checked only; not built or run yet (see docs/DEPLOYMENT.md).
FROM python:3.12.8-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dependencies first (cached layer). The list is read from pyproject.toml, so there is one source.
# The package itself is not pip-installed: the code finds web/, data/ and evals/ next to src/.
COPY pyproject.toml ./
RUN python -c "import tomllib; print('\n'.join(tomllib.load(open('pyproject.toml','rb'))['project']['dependencies']))" \
        > /tmp/requirements.txt \
    && pip install -r /tmp/requirements.txt

COPY src ./src
COPY web ./web
COPY evals ./evals
COPY data ./data

# Non-root user. Runtime state (historian copy, audit log, sessions, keys) goes to /app/var,
# never into the image; uploaded documents to the docs folder (a named volume in compose).
RUN useradd --system --uid 10001 --user-group --home-dir /app --shell /usr/sbin/nologin plant \
    && mkdir -p /app/var /app/backups \
    && chown -R plant:plant /app/var /app/backups /app/data/docs

ENV PYTHONPATH=/app/src \
    PLANT_HOST=0.0.0.0 \
    PLANT_DATA_DIR=/app/var \
    PLANT_MANUAL=/app/data/om_manual.md \
    PLANT_BACKUP_DIR=/app/backups

USER plant
EXPOSE 8600
VOLUME ["/app/var", "/app/backups"]

# Liveness only: /healthz answers when the process does. /readyz is for the load balancer.
HEALTHCHECK --interval=30s --timeout=5s --start-period=180s --retries=3 \
    CMD python -c "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8600/healthz', timeout=4).status == 200 else 1)"

CMD ["python", "-m", "plant_copilot", "web", "8600"]
