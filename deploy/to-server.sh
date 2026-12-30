#!/bin/sh
# Puts JobPilot on a server, or brings a new version there. Run it on your own computer, in the
# JobPilot folder, with the user and address of the server:
#   sh deploy/to-server.sh ubuntu@203.0.113.7
# If the server wants a key file instead of a password, such as at Oracle, add it at the end:
#   sh deploy/to-server.sh ubuntu@203.0.113.7 ~/Downloads/ssh-key.key
# The first time, it can also move the accounts, resumes and applications of this computer.
set -eu
umask 077
case "${1:-}" in
  ?*@?*) server=$1 ;;
  *) echo "Usage: sh deploy/to-server.sh ubuntu@ADDRESS-OF-THE-SERVER [KEY-FILE]" >&2; exit 1 ;;
esac
key=
if [ $# -gt 1 ]; then
  [ -f "$2" ] || { echo "There is no file $2" >&2; exit 1; }
  key=$(cd "$(dirname "$2")" && pwd)/$(basename "$2")
  chmod 600 "$key"  # ssh refuses a key that others could read
fi
cd "$(dirname "$0")/.."

work=$(mktemp -d /tmp/jobpilot.XXXXXX)
# One connection for everything, so that the password is asked only once.
remote() {
  ssh -o ControlMaster=auto -o ControlPath="$work/ssh" -o ControlPersist=60m \
    -o ServerAliveInterval=30 ${key:+-i "$key"} "$@"
}
finish() {
  remote -O exit "$server" 2>/dev/null || true
  rm -rf "$work"
}
trap finish EXIT
trap 'exit 1' INT TERM

echo "Connecting to $server ..."
state=$(remote "$server" 'if [ -f jobpilot-ai/.installed ]; then echo installed
  elif [ -d jobpilot-ai/incoming ]; then echo moving; else echo new; fi')

moved=no
if [ "$state" = new ]; then
  echo
  echo "Move your accounts, resumes and applications from this computer to the server?"
  echo "JobPilot on this computer is stopped for that. Its data here is not deleted."
  while :; do
    printf 'Type yes to move them, or no to start with an empty site: '
    read -r answer
    case "$answer" in yes | no) break ;; esac
  done
  if [ "$answer" = yes ]; then
    docker info > /dev/null 2>&1 || { echo "Start Docker Desktop first, then run this again." >&2; exit 1; }
    grep -E '^(ENCRYPTION_KEYS|ANTHROPIC_API_KEY)=.' .env > "$work/settings" 2>/dev/null || true
    grep -q '^ENCRYPTION_KEYS=' "$work/settings" || {
      echo "There is no .env with ENCRYPTION_KEYS here. Run this in the folder where JobPilot runs." >&2; exit 1; }
    [ -n "$(docker compose ps -a -q postgres)" ] || {
      echo "JobPilot has never run from this folder. Run this in the folder where it runs." >&2; exit 1; }
    echo "Copying your data. JobPilot on this computer stops now ..."
    docker compose stop -t 120 frontend beat worker backend
    docker compose up -d --wait postgres
    docker compose exec -T postgres pg_dump -U jobpilot -Fc jobpilot < /dev/null > "$work/moved.dump"
    docker compose run --rm --no-deps -T backend \
      sh -c 'mkdir -p /data/storage && tar -C /data -czf - storage' < /dev/null > "$work/moved.files.tar.gz"
    moved=yes
  fi
fi

echo "Copying the program to the server ..."
# Only what the server needs. The .env file of this computer is never part of it.
COPYFILE_DISABLE=1 tar -czf - --exclude node_modules --exclude .next --exclude .venv \
  --exclude var --exclude __pycache__ --exclude '.env' --exclude test-results \
  backend frontend deploy docker-compose.prod.yml .env.production.example |
  remote "$server" 'set -e; umask 022; mkdir -p jobpilot-ai; cd jobpilot-ai; rm -rf new; mkdir new
    tar --warning=no-unknown-keyword -xzf - -C new
    rm -rf backend frontend deploy; mv new/backend new/frontend new/deploy .
    mv new/docker-compose.prod.yml new/.env.production.example .; rm -rf new'
if [ "$moved" = yes ]; then
  echo "Copying your data to the server ..."
  # Under another name first, so that a broken connection never leaves half of it.
  tar -C "$work" -cf - settings moved.dump moved.files.tar.gz |
    remote "$server" 'set -e; umask 077; cd jobpilot-ai; rm -rf incoming.part; mkdir incoming.part
      tar --warning=no-unknown-keyword -xf - -C incoming.part; mv incoming.part incoming'
fi

remote -t "$server" "cd jobpilot-ai && sudo sh deploy/install.sh '${server##*@}'"

if [ "$moved" = yes ] || [ "$state" = moving ]; then
  # Two copies must never apply for the same jobs.
  docker compose up -d --wait postgres
  docker compose exec -T postgres psql -U jobpilot -d jobpilot -q \
    -c 'UPDATE apply_settings SET automatic = false' < /dev/null
  docker compose stop
  echo
  echo "Your data is on the server now. From now on use only the website, and do not start"
  echo "JobPilot on this computer again: what you change here does not reach the website."
fi
