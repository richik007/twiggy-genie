#!/bin/sh
# What the container runs on start: bring the database schema up to date, then start the web server.
set -e  # stop at the first failing command, so a failed migration never starts a broken server

if [ "${RUN_MIGRATIONS_ON_START:-true}" = "true" ]; then
    alembic upgrade head
fi

# exec replaces this shell with uvicorn, so stop signals from Docker/Kubernetes reach the server directly.
exec uvicorn app.main:twiggy_commerce_api \
    --host 0.0.0.0 \
    --port "${PORT:-8000}" \
    --proxy-headers \
    --forwarded-allow-ips "*" \
    --timeout-lame-duck 5 \
    --timeout-graceful-shutdown 25
# When asked to stop: 5 more seconds of normal service, because load balancers need a moment to notice, while telling every
# browser to open its next connection elsewhere. Then up to 25 seconds to finish replies that are still being written.
