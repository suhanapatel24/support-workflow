#!/bin/sh
# Run the database, refund service and API in containers: scripts/local.sh up|down|logs
# Needs Docker, and Ollama on this computer. Set OTEL_EXPORTER_OTLP_ENDPOINT to send traces.
set -eu
cd "$(dirname "$0")/.."
down() { docker rm -f wf-api wf-payments wf-db >/dev/null 2>&1 || true; docker network rm wf-net >/dev/null 2>&1 || true; }
case "${1:-up}" in
down) down ;;
logs) docker logs wf-api ;;
up)
  down
  if [ ! -f .env.local ]; then
    random() { python3 -c "import secrets; print(secrets.token_urlsafe(24))"; }
    (umask 077; printf 'DB_PASSWORD=%s\nSERVICE_TOKEN=%s\nALICE_TOKEN=%s\nSTAFF_TOKEN=%s\n' \
      "$(random)" "$(random)" "$(random)" "$(random)" > .env.local)
  fi
  . ./.env.local
  db="postgresql://support:$DB_PASSWORD@wf-db:5432/support"
  docker build -q -t support-workflow . >/dev/null
  docker network create wf-net >/dev/null
  docker run -d --name wf-db --network wf-net -e POSTGRES_USER=support -e POSTGRES_PASSWORD="$DB_PASSWORD" \
    postgres:17-alpine >/dev/null
  until docker exec wf-db pg_isready -q -h 127.0.0.1 -U support; do sleep 1; done
  docker run -d --name wf-payments --network wf-net -e DATABASE_URL="$db" -e SERVICE_TOKEN="$SERVICE_TOKEN" \
    support-workflow uvicorn payments.app:create_app --factory --host 0.0.0.0 --port 8001 >/dev/null
  until docker exec wf-payments python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8001/health')" 2>/dev/null; do sleep 1; done
  docker exec -e DATABASE_URL="$db" wf-payments python -m payments.seed
  docker run -d --name wf-api --network wf-net -p 127.0.0.1:8080:8080 \
    -e DATABASE_URL="$db" -e SERVICE_TOKEN="$SERVICE_TOKEN" -e PAYMENTS_URL=http://wf-payments:8001 \
    -e API_TOKENS="$ALICE_TOKEN:alice:customer,$STAFF_TOKEN:sam:approver" \
    -e OLLAMA_URL="${OLLAMA_URL:-http://host.docker.internal:11434}" \
    -e OTEL_EXPORTER_OTLP_ENDPOINT="${OTEL_EXPORTER_OTLP_ENDPOINT:-}" support-workflow >/dev/null
  until curl -sf http://127.0.0.1:8080/health >/dev/null; do sleep 1; done
  echo "API on http://127.0.0.1:8080 (tokens are in .env.local)" ;;
esac
