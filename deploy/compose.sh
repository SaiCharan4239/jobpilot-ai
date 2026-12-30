#!/bin/sh
# Docker Compose for production. Examples:
#   sh deploy/compose.sh up -d --build
#   sh deploy/compose.sh logs -f worker
# deploy/try.py sets ENV_FILE and EXTRA_FILE for its trial.
cd "$(dirname "$0")/.." || exit 1
ENV_FILE=${ENV_FILE:-.env.production}
export ENV_FILE
if [ ! -f "$ENV_FILE" ]; then
  echo "First copy .env.production.example to .env.production and fill it in." >&2
  exit 1
fi
exec docker compose --env-file "$ENV_FILE" -f docker-compose.prod.yml ${EXTRA_FILE:+-f "$EXTRA_FILE"} "$@"
