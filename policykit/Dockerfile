# Build from the repository root: docker build -f policykit/Dockerfile .
# Shared image for Django, governance workers, and the coding-agent worker.
FROM python:3.11-slim AS dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    git build-essential libffi-dev libpq-dev \
    && rm -rf /var/lib/apt/lists/*
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
WORKDIR /build
COPY requirements-local.txt ./
COPY policykit/coding_agent/requirements.txt policykit/coding_agent/requirements.txt
COPY vendor/metagov/ vendor/metagov/
RUN pip install --no-cache-dir -r requirements-local.txt

FROM python:3.11-slim
ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DJANGO_SETTINGS_MODULE=policykit.local_settings \
    POLICYKIT_STATIC_ROOT=/var/lib/policykit/static \
    LOG_FILE=/var/lib/policykit/django.log
RUN groupadd --gid 10001 policykit \
    && useradd --uid 10001 --gid policykit --create-home policykit \
    && mkdir -p /var/lib/policykit/beat \
    && chown -R policykit:policykit /var/lib/policykit
COPY --from=dependencies /opt/venv /opt/venv
WORKDIR /app/policykit
COPY policykit/ ./
COPY vendor/metagov/ /app/vendor/metagov/
COPY docker/start-backend.sh /usr/local/bin/start-backend
RUN chmod +x /usr/local/bin/start-backend
USER policykit
EXPOSE 8000
CMD ["start-backend"]
