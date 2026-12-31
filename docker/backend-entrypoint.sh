#!/bin/sh
set -eu
echo "[entrypoint] applying database migrations"
alembic upgrade head
echo "[entrypoint] starting uvicorn"
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 \
  --proxy-headers --forwarded-allow-ips="*" \
  --ws-max-size 65536 --no-server-header --log-level warning
