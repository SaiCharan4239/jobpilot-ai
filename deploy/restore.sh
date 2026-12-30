#!/bin/sh
# Puts a backup back: sh deploy/restore.sh backups/jobpilot-20261230-020000
# Replaces everything in the database and the stored files. The app is off meanwhile.
set -eu
[ $# -eq 1 ] || { echo "Usage: sh deploy/restore.sh backups/jobpilot-DATE-TIME" >&2; exit 1; }
name=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
[ -s "$name.dump" ] && [ -s "$name.files.tar.gz" ] || { echo "$1 has no .dump and .files.tar.gz" >&2; exit 1; }
cd "$(dirname "$0")/.."
printf 'This replaces ALL current data with the backup. Type "restore" to go on: '
read -r answer
[ "$answer" = restore ] || { echo "Nothing was changed."; exit 1; }

compose() { sh deploy/compose.sh "$@"; }
compose stop caddy frontend backend worker beat
compose up -d --wait postgres
compose exec -T postgres pg_restore -U jobpilot -d jobpilot --clean --if-exists --single-transaction < "$name.dump"
# Applications may have been sent after the backup was made, and the restored data does not know.
# So automatic applying is switched off, and those under way are for the user to check.
# With MOVED=1 nothing was sent since, as the old copy was stopped first. So only those that were
# interrupted need a check, and the ones that wait for an answer go on waiting.
if [ "${MOVED:-}" = 1 ]; then open="'running', 'needs_you'"; else open="'queued', 'running', 'needs_you', 'needs_info'"; fi
compose exec -T postgres psql -U jobpilot -d jobpilot -v ON_ERROR_STOP=1 -q <<SQL
UPDATE apply_settings SET automatic = false;
UPDATE applications SET status = 'unclear', lease_until = NULL,
  message = 'The data was restored from a backup. Check with the company whether this arrived.'
  WHERE status IN ($open);
SQL
compose run --rm --no-deps -T backend sh -c 'rm -rf /data/storage && tar -C /data -xzf -' < "$name.files.tar.gz"
compose up -d --wait
echo "Restored $1. Automatic applying is off for everyone until they switch it on again."
