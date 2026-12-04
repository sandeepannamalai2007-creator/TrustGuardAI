# Multi-Stage Production Dockerfile for TrustGuard AI

# -----------------------------------------------------------------------------
# Stage 1: Build & Dependencies Compiler Stage
# -----------------------------------------------------------------------------
FROM python:3.11-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Install build tools required to compile C extensions (e.g. psycopg2)
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build

COPY requirements.txt /build/requirements.txt
RUN pip install --no-cache-dir --prefix=/install -r /build/requirements.txt


# -----------------------------------------------------------------------------
# Stage 1b: Proctor console (React) - only the built static files reach the image
# -----------------------------------------------------------------------------
FROM node:22-slim AS console

WORKDIR /web
COPY web/package.json web/package-lock.json /web/
RUN npm ci --no-audit --no-fund
COPY web /web
RUN npm run build


# -----------------------------------------------------------------------------
# Stage 2: Final Lean Production Runtime Stage
# -----------------------------------------------------------------------------
FROM python:3.11-slim AS runtime

# /app on the path so backend modules can import the shared `ml` package
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

# Install only essential runtime packages (curl for healthcheck, libpq5 for PostgreSQL driver).
# `apt-get upgrade` pulls in Debian security fixes released after the base image was built.
# pip/setuptools/wheel are only needed to build, and their vendored copies (jaraco.context,
# pip's pkg_resources from setuptools 70.3.0) fail the Trivy gate, so they are removed here.
RUN apt-get update && apt-get upgrade -y \
    && apt-get install -y --no-install-recommends \
    curl \
    libpq5 \
    && rm -rf /var/lib/apt/lists/* \
    && python -m pip uninstall -y pip setuptools wheel \
    && rm -rf /usr/local/lib/python3.11/ensurepip

# Copy compiled Python packages from builder stage
COPY --from=builder /install /usr/local

# Create dedicated non-root user and group
RUN groupadd -r trustguard && useradd -r -g trustguard -m -d /home/trustguard trustguard

WORKDIR /app

RUN chown -R trustguard:trustguard /app

# Copy application source, migrations, and entrypoint script
COPY --chown=trustguard:trustguard backend /app/backend
COPY --chown=trustguard:trustguard ml /app/ml
COPY --chown=trustguard:trustguard frontend /app/frontend
COPY --from=console --chown=trustguard:trustguard /web/dist /app/web/dist
COPY --chown=trustguard:trustguard alembic /app/alembic
COPY --chown=trustguard:trustguard alembic.ini /app/alembic.ini
COPY --chown=trustguard:trustguard docker-entrypoint.sh /app/docker-entrypoint.sh

RUN chmod +x /app/docker-entrypoint.sh

# Container Healthcheck using /live probe
HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -f "http://localhost:${PORT:-8000}/live" || exit 1

EXPOSE 8000

# Run container under non-root user
USER trustguard

ENTRYPOINT ["/app/docker-entrypoint.sh"]
