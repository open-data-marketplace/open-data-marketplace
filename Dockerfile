# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
FROM --platform=$BUILDPLATFORM node:24-bookworm-slim@sha256:f3690d9da7fcdea20facb2f14f08cbd0f6e442164d8b4bae44f11e850597b48f AS ui
WORKDIR /build
COPY client/package.json client/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY client/index.html client/tsconfig.json client/vite.config.ts ./
COPY client/src/ src/
COPY client/public/ public/
COPY client/scripts/check-payload.mjs scripts/
RUN npm run build

FROM ghcr.io/astral-sh/uv:0.13.8@sha256:5cc1805e2426484abca4ad46ea783bab281fdb225fd82d8ce6d66a81254bac85 AS uv

FROM python:3.12-slim-trixie@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS python-base
# Exact stable-security package versions close the fixable runtime findings on this base digest.
RUN apt-get update \
    && apt-get install -y --no-install-recommends --only-upgrade \
         libssl3t64=3.5.10-1~deb13u1 openssl=3.5.10-1~deb13u1 \
         openssl-provider-legacy=3.5.10-1~deb13u1 libzstd1=1.5.7+dfsg-1+deb13u1 \
    && rm -rf /var/lib/apt/lists/*

FROM python-base AS python-deps
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/opt/venv UV_LINK_MODE=copy
WORKDIR /build
COPY server/pyproject.toml server/uv.lock server/README.md ./
# Resolve the locked runtime without importing application modules or reading runtime settings.
RUN uv sync --locked --no-dev --no-install-project --no-build --no-cache \
    && /opt/venv/bin/python -c 'import json,importlib.metadata as m; print(json.dumps(sorted((d.metadata["Name"],d.version) for d in m.distributions()),indent=2))' > /dependency-manifest.json

FROM python-base
ARG ODM_VERSION=0.1.0
ARG ODM_REVISION=unknown
LABEL org.opencontainers.image.title="Open Data Marketplace" \
      org.opencontainers.image.source="https://github.com/open-data-marketplace/open-data-marketplace" \
      org.opencontainers.image.version=$ODM_VERSION \
      org.opencontainers.image.revision=$ODM_REVISION \
      org.opencontainers.image.licenses="MIT"
ENV PATH=/opt/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PYTHON_DOTENV_DISABLED=1 CLIENT_DIST_DIR=/opt/odm-ui
WORKDIR /opt/odm
RUN groupadd -g 10001 odm && useradd --no-log-init -u 10001 -g 10001 -d /nonexistent odm \
    && install -d -o 10001 -g 10001 -m 0700 /var/lib/odm/evidence
COPY --from=python-deps /opt/venv /opt/venv
COPY --from=python-deps /dependency-manifest.json /opt/odm/dependency-manifest.json
COPY --from=ui /build/dist /opt/odm-ui
COPY LICENSE ./
COPY server/alembic.ini ./
COPY server/app/ app/
COPY server/migrations/ migrations/
COPY server/scripts/sync_worker.py server/scripts/sync_scheduler.py server/scripts/sync_workers.py server/scripts/release_preflight.py server/scripts/ai_mapping_worker.py server/scripts/product_review_worker.py server/scripts/container_admin.py scripts/
COPY --chmod=0555 deploy/docker/entrypoint.sh /usr/local/bin/odm
USER 10001:10001
ENTRYPOINT ["/usr/local/bin/odm"]
CMD ["api"]
