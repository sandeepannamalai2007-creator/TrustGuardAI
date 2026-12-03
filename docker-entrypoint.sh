#!/bin/sh
set -e

echo "[TrustGuard Startup] Running database migrations (alembic upgrade head)..."
alembic upgrade head

echo "[TrustGuard Startup] Starting Uvicorn production server..."
# Hosting platforms (e.g. Render) pass the port to bind in $PORT.
exec uvicorn main:app --app-dir backend --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers
