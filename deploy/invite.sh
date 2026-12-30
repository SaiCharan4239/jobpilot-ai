#!/bin/sh
# Lets one more person sign up. On the server: sudo sh deploy/invite.sh name@example.com
set -eu
cd "$(dirname "$0")/.."
email=${1:-}
printf '%s' "$email" | grep -Eq '^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$' || {
  echo "Usage: sudo sh deploy/invite.sh name@example.com" >&2; exit 1; }
now=$(sed -n 's/^INVITED_EMAILS=//p' .env.production)
[ -n "$now" ] || { echo "Sign-up is open to everyone, as INVITED_EMAILS is empty."; exit 0; }
case ",$now," in *",$email,"*) echo "$email is invited already."; exit 0 ;; esac
sed -i "s/^INVITED_EMAILS=.*/INVITED_EMAILS=$now,$email/" .env.production
sh deploy/compose.sh up -d --wait
echo "$email can sign up now."
