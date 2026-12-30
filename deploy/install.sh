#!/bin/sh
# Sets up JobPilot on an Ubuntu server, or updates it. deploy/to-server.sh runs this on the server:
#   sudo sh deploy/install.sh [PUBLIC-ADDRESS]
# It asks for what it needs, the first time only. If it stops, it can simply be run again.
set -eu
[ "$(id -u)" = 0 ] || { echo "Run this with sudo." >&2; exit 1; }
cd "$(dirname "$0")/.."
folder=$(pwd)

ask() { # puts the line that is typed in $answer
  printf '%s ' "$1"
  read -r answer || { echo "No input." >&2; exit 1; }
}
is_email() { printf '%s' "$1" | grep -Eq '^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$'; }

if ! docker compose version > /dev/null 2>&1; then
  . /etc/os-release
  [ "$ID" = ubuntu ] || { echo "Choose Ubuntu 24.04 for the server, or install Docker yourself first." >&2; exit 1; }
  echo "Installing Docker. This takes some minutes ..."
  export DEBIAN_FRONTEND=noninteractive
  # A new server may still be busy with its own first updates.
  apt-get -o DPkg::Lock::Timeout=600 update -q
  apt-get -o DPkg::Lock::Timeout=600 install -y -q docker.io docker-buildx docker-compose-v2 fail2ban
fi

# Building the app needs more memory for a moment than running it.
if [ "$(awk '/MemTotal/ {print int($2 / 1024)}' /proc/meminfo)" -lt 6000 ] && [ -z "$(swapon --show --noheadings)" ]; then
  echo "Adding 4 GB of swap ..."
  fallocate -l 4G /swapfile && chmod 600 /swapfile && mkswap /swapfile > /dev/null && swapon /swapfile &&
    echo '/swapfile none swap sw 0 0' >> /etc/fstab || echo "No swap could be added. Going on without."
fi

if [ ! -f .env.production ]; then
  # The address that visitors use. Some servers, such as Oracle's, only know an inner one.
  here=$(printf '%s' "${1:-}" | grep -E '^[0-9]+(\.[0-9]+){3}$') ||
    here=$(curl -fsS -m 20 https://checkip.amazonaws.com)
  echo
  echo "1 of 3: the address of your website"
  while :; do
    ask "Address, for example my-jobs.duckdns.org:"
    domain=$(printf '%s' "$answer" | tr 'A-Z' 'a-z' | sed 's#^ *https*://##; s#[/ ].*##')
    printf '%s' "$domain" | grep -Eq '^[a-z0-9-]+(\.[a-z0-9-]+)+$' || { echo "That is not an address."; continue; }
    found=$(getent ahostsv4 "$domain" | awk 'NR == 1 {print $1}') || true
    [ "$found" != "$here" ] || break
    echo "$domain leads to ${found:-nothing yet}, but this server is $here."
    echo "Set it to $here, wait a minute, and enter the address again."
  done

  echo
  echo "2 of 3: the Gmail account that sends the emails of the website"
  while :; do
    ask "Gmail address:"
    gmail=$answer
    is_email "$gmail" || { echo "That is not an email address."; continue; }
    echo "Paste its app password (16 letters, from https://myaccount.google.com/apppasswords)."
    echo "It stays invisible while you paste. Then press Enter."
    stty -echo 2>/dev/null || true
    ask "App password:"
    stty echo 2>/dev/null || true
    echo
    app_password=$(printf '%s' "$answer" | tr -cd 'A-Za-z0-9')
    printf '%s\n%s\n' "$gmail" "$app_password" | python3 -c '
import smtplib, ssl, sys
user, password = sys.stdin.read().split("\n")[:2]
try:
    with smtplib.SMTP("smtp.gmail.com", 587, timeout=20) as s:
        s.starttls(context=ssl.create_default_context())
        s.login(user, password)
except smtplib.SMTPAuthenticationError:
    sys.exit("Gmail does not accept this address with this app password. Try again.")
except OSError as problem:
    sys.exit(f"Gmail cannot be reached from this server: {problem}")
' && break
  done
  echo "Gmail accepts it."

  echo
  echo "3 of 3: who may sign up"
  while :; do
    ask "Email addresses, separated by commas:"
    invited=$(printf '%s' "$answer" | tr -d ' ')
    fine=yes
    for email in $(printf '%s' "$invited" | tr ',' ' '); do
      is_email "$email" || { echo "$email is not an email address."; fine=no; }
    done
    [ -z "$invited" ] || [ "$fine" = no ] || break
  done

  setting() { [ ! -f incoming/settings ] || sed -n "s/^$1=//p" incoming/settings | tail -n 1; }
  # Data that was moved here can only be read with the key that it was written with.
  keys=$(setting ENCRYPTION_KEYS)
  [ -n "$keys" ] || keys=$(openssl rand -base64 32 | tr '+/' '-_')
  (
    umask 077
    cat > .env.production.part <<END
DOMAIN=$domain
POSTGRES_PASSWORD=$(openssl rand -hex 24)
REDIS_PASSWORD=$(openssl rand -hex 24)
ENCRYPTION_KEYS=$keys
INVITED_EMAILS=$invited
EMAIL_PROVIDER=smtp
EMAIL_FROM=JobPilot AI <$gmail>
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USERNAME=$gmail
SMTP_PASSWORD=$app_password
ANTHROPIC_API_KEY=$(setting ANTHROPIC_API_KEY)
END
  )
  mv .env.production.part .env.production
elif [ -f .installed ]; then
  echo "Making a backup before the update ..."
  sh deploy/backup.sh
fi

echo
echo "Building the app. This takes 5 to 15 minutes ..."
sh deploy/compose.sh build
if [ -d incoming ]; then
  echo "Putting your data in place ..."
  echo restore | MOVED=1 sh deploy/restore.sh incoming/moved
fi
echo "Starting ..."
sh deploy/compose.sh up -d --wait --remove-orphans
touch .installed
rm -rf incoming
docker image prune -f > /dev/null

# A backup every night at 2:00, kept for 14 days.
printf '%s\n' "0 2 * * * root cd '$folder' && sh deploy/backup.sh >> backup.log 2>&1" > /etc/cron.d/jobpilot
chmod 644 /etc/cron.d/jobpilot

domain=$(sed -n 's/^DOMAIN=//p' .env.production)
tries=0
until curl -fsS -m 10 "https://$domain/api/health" > /dev/null 2>&1; do
  tries=$((tries + 1))
  [ $tries -lt 24 ] || { echo "The certificate is not ready yet. Try the address again in some minutes."; break; }
  sleep 5
done
echo
echo "JobPilot is at https://$domain"
