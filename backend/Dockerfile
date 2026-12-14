# syntax=docker/dockerfile:1
# Every base is pinned by digest. KICS and Trivy images were tampered with in
# 2026, so tags alone are not trusted. See docs/THREAT_MODEL.md.
FROM checkmarx/kics@sha256:49ccc54b6ae7f5d5fc95e96f8f95c18c57f3bba047ab611a03d80792bdff6757 AS kics
FROM aquasec/trivy@sha256:8f6bb947dbc528902e11f2f5be52f7b519f6a39d5d148f41166f2040499768fb AS trivy

FROM python@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS base
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin cloudguard
WORKDIR /srv

# --- Scan worker: scanners, no AI SDKs, meant to run without network access ---
FROM base AS scanner-tools
COPY backend/requirements-checkov.lock /tmp/checkov.lock
RUN python -m venv /opt/checkov && /opt/checkov/bin/pip install --no-deps -r /tmp/checkov.lock
COPY --from=kics /app/bin/kics /opt/kics/kics
COPY --from=kics /app/bin/assets /opt/kics/assets
COPY --from=trivy /usr/local/bin/trivy /usr/local/bin/trivy
RUN chmod -R a+rX /opt/kics && chmod 0755 /opt/kics/kics

FROM scanner-tools AS scanner
COPY backend/requirements-core.lock /tmp/core.lock
RUN pip install -r /tmp/core.lock
COPY backend/app ./app
USER cloudguard
CMD ["python", "-m", "app.worker", "--kinds", "scan"]

# --- API and AI worker: no scanners ---
FROM base AS app
COPY backend/requirements.lock /tmp/requirements.lock
RUN pip install -r /tmp/requirements.lock
ENV FASTEMBED_CACHE_PATH=/opt/models HF_HUB_DISABLE_TELEMETRY=1
RUN python -c "from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-small-en-v1.5')" && chmod -R a+rX /opt/models
ENV HF_HUB_OFFLINE=1
COPY backend/ ./
COPY knowledge ./knowledge
COPY datasets ./datasets
RUN mkdir -p /data && chown cloudguard /data
USER cloudguard
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-server-header", "--no-access-log", "--proxy-headers", "--forwarded-allow-ips", "*"]

FROM app AS test
USER root
COPY backend/requirements-dev.txt /tmp/
RUN cd /tmp && cp /srv/requirements*.txt /tmp/ && pip install -r /tmp/requirements-dev.txt
USER cloudguard

FROM scanner AS scanner-test
USER root
RUN pip install "pytest>=8,<10"
COPY backend/pyproject.toml ./
COPY backend/tests ./tests
COPY datasets ./datasets
USER cloudguard
CMD ["pytest", "-p", "no:cacheprovider", "tests/scanners"]
