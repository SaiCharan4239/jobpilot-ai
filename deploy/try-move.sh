#!/bin/bash
# Tries deploy/to-server.sh from start to end. ONLY for a machine that is thrown away afterwards,
# such as GitHub's: it plays the user's computer and the server at once, and changes /etc/hosts,
# the firewall and the trusted certificates. Mailpit stands in for Gmail.
set -euo pipefail
[ "${CI:-}" = true ] || { echo "Only for a machine that is thrown away." >&2; exit 1; }
cd "$(dirname "$0")/.."
site=https://jobpilot.internal
me=$(hostname -I | cut -d' ' -f1)
ok() { echo "ok    $*"; }
fail() { echo "FAILED $*" >&2; exit 1; }

sudo fuser -k 80/tcp 443/tcp || true
sudo apt-get install -y -q expect openssh-server > /dev/null
echo "$me jobpilot.internal" | sudo tee -a /etc/hosts > /dev/null
echo "127.0.0.1 smtp.gmail.com" | sudo tee -a /etc/hosts > /dev/null
mkdir -p ~/.ssh && ssh-keygen -q -t ed25519 -N '' -f ~/try-key && cat ~/try-key.pub >> ~/.ssh/authorized_keys
chmod 700 ~/.ssh; chmod 600 ~/.ssh/authorized_keys; chmod go-w ~; chmod 644 ~/try-key
sudo systemctl start ssh; ssh-keyscan "$me" 2> /dev/null >> ~/.ssh/known_hosts

# Oracle's Ubuntu lets nothing in but ssh. Published ports of Docker have to work all the same.
sudo iptables -A INPUT -m state --state RELATED,ESTABLISHED -j ACCEPT
sudo iptables -A INPUT -i lo -j ACCEPT
sudo iptables -A INPUT -p tcp --dport 22 -j ACCEPT
sudo iptables -A INPUT -s "$me" -j ACCEPT  # this machine is the visitor as well
sudo iptables -A INPUT -j REJECT --reject-with icmp-host-prohibited
sudo iptables -A FORWARD -j REJECT --reject-with icmp-host-prohibited

mkdir /tmp/mail && openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj /CN=smtp.gmail.com \
  -addext subjectAltName=DNS:smtp.gmail.com -keyout /tmp/mail/key.pem -out /tmp/mail/cert.pem 2> /dev/null
chmod 755 /tmp/mail; chmod 644 /tmp/mail/*
sudo cp /tmp/mail/cert.pem /usr/local/share/ca-certificates/try.crt && sudo update-ca-certificates > /dev/null
docker run -d --name gmail -p 127.0.0.1:587:1025 -v /tmp/mail:/mail:ro -e MP_SMTP_TLS_CERT=/mail/cert.pem \
  -e MP_SMTP_TLS_KEY=/mail/key.pem -e MP_SMTP_AUTH="me@gmail.com:abcdefghijklmnop" axllent/mailpit > /dev/null

# --- The user's computer: the app with an account and a resume ---------------------------------
mkdir -p /tmp/mac && git archive --prefix=jobpilot-ai-main/ HEAD | tar -xf - -C /tmp/mac
cd /tmp/mac/jobpilot-ai-main
sed "s|^ENCRYPTION_KEYS=.*|ENCRYPTION_KEYS=$(openssl rand -base64 32 | tr '+/' '-_')|" .env.example > .env
docker compose up -d --build --wait --quiet-pull > /tmp/local.log 2>&1 || { tail -50 /tmp/local.log; fail "local start"; }
local=http://localhost:3000
json=(-H 'Content-Type: application/json')
person='{"email":"me@gmail.com","password":"correct horse battery"}'
curl -fsS "${json[@]}" -H "Origin: $local" -d "$person" $local/api/auth/register > /dev/null
sleep 5
id=$(curl -fsS localhost:8025/api/v1/messages | jq -r '.messages[0].ID')
token=$(curl -fsS "localhost:8025/api/v1/message/$id" | jq -r .Text | grep -o 'token=[A-Za-z0-9_-]*' | head -1 | cut -c7-)
curl -fsS -c /tmp/local.jar "${json[@]}" -H "Origin: $local" \
  -d "{\"token\":\"$token\",\"password\":\"correct horse battery\"}" $local/api/auth/verify-email
curl -fsS -b /tmp/local.jar -H "Origin: $local" -F 'file=@frontend/e2e/sample-resume.pdf;type=application/pdf' \
  $local/api/resumes > /dev/null
sql() { docker compose exec -T postgres psql -U jobpilot -d jobpilot -Atqc "$1" < /dev/null; }
curl -fsS -b /tmp/local.jar $local/api/apply-settings > /dev/null  # makes the row
sql "UPDATE apply_settings SET automatic = true"
ok "the app runs on the user's computer, with an account and a resume"

# Take away all memory but 4 GB, the size that DEPLOYMENT.md advises.
sudo python3 -c "
import ctypes, mmap, time
size = $(awk '/MemTotal/ {print $2}' /proc/meminfo) * 1024 - 4 * 2**30
held = mmap.mmap(-1, size)
assert ctypes.CDLL(None, use_errno=True).mlockall(3) == 0
print('holding', size >> 20, 'MB', flush=True)
time.sleep(7200)" &
sleep 20; free -m
docker builder prune -af > /dev/null  # so that the server builds everything itself

# --- The move ----------------------------------------------------------------------------------
cat > /tmp/move.exp <<END
set timeout 2400
spawn sh deploy/to-server.sh $USER@$me $HOME/try-key
expect {
  "Type yes to move" { send "yes\r"; exp_continue }
  "Address, for example" { send "https://JobPilot.internal/\r"; exp_continue }
  "Gmail address:" { send "me@gmail.com\r"; exp_continue }
  "App password:" { if {[incr n] == 1} { send "wrong\r" } else { send "abcd efgh ijkl mnop\r" }; exp_continue }
  "Email addresses, separated" { send "me@gmail.com, her@gmail.com\r"; exp_continue }
  timeout { exit 9 }
  eof
}
exit [lindex [wait] 3]
END
expect /tmp/move.exp | tee /tmp/move.log | grep -v '^#' | cut -c1-200
grep -q "does not accept this address" /tmp/move.log || fail "a wrong app password is noticed"
grep -q "Your data is on the server now" /tmp/move.log || fail "the move"
ok "the move went through"
[ "$(docker compose ps -q --status running | wc -l)" = 0 ] || fail "the old copy is stopped"

server=~/jobpilot-ai
visit() { curl -ksS --retry 5 --retry-all-errors -H "Origin: $site" "$@"; }
check_data() {
  visit -f -c /tmp/server.jar "${json[@]}" -d "$person" $site/api/auth/login
  resume=$(visit -f -b /tmp/server.jar $site/api/resumes | jq -r '.[0].id')
  visit -f -b /tmp/server.jar "$site/api/resumes/$resume/versions/1/download" | head -c 4 | grep -q '%PDF'
}
check_data && ok "the account and the resume are on the server"
[ "$(visit -b /tmp/server.jar $site/api/apply-settings | jq .automatic)" = false ] && ok "automatic applying is off"
status() { visit -o /dev/null -w '%{http_code}' "${json[@]}" \
  -d "{\"email\":\"$1\",\"password\":\"correct horse battery\"}" $site/api/auth/register; }
[ "$(status eve@gmail.com)" = 403 ] && [ "$(status her@gmail.com)" = 202 ] && ok "only invited people can sign up"
(cd $server && sudo sh deploy/invite.sh eve@gmail.com > /dev/null)
[ "$(status eve@gmail.com)" = 202 ] && ok "a new person can be invited"
[ -z "$(ls -d $server/incoming* 2> /dev/null)" ] && [ "$(sudo stat -c %a $server/.env.production)" = 600 ] && ok "no copies are left, and the settings are private"
sudo ip netns add visitor && sudo ip link add v0 type veth peer name v1 netns visitor
sudo ip addr add 10.99.0.1/24 dev v0 && sudo ip link set v0 up
sudo ip netns exec visitor sh -c 'ip addr add 10.99.0.2/24 dev v1; ip link set v1 up; ip route add default via 10.99.0.1'
sudo ip netns exec visitor curl -kfsS -m 20 --resolve "jobpilot.internal:443:$me" $site/api/health > /dev/null && ok "visitors get past Oracle's firewall rules"

# --- What it needs ------------------------------------------------------------------------------
inside() { (cd $server && sudo sh deploy/compose.sh exec -T "$@" < /dev/null); }
inside worker python -c "
from app.ai import embeddings
print('embedding', len(embeddings.embed(['Backend engineer'])[0]))
" && ok "the language model runs"
use() { sudo docker stats --no-stream --format '{{.Name}} {{.MemUsage}}' | grep production; free -m | head -2; }
echo "--- idle"; use
pages=()
for i in 1 2 3 4; do
  inside worker python -c "
import time
from app.browser.page import open_page
with open_page() as page:
    page.goto('https://job-boards.greenhouse.io/anthropic'); print(page.title()); time.sleep(40)" &
  pages+=($!)
done
sleep 30; echo "--- with 4 pages open"; use; wait "${pages[@]}"
df -h / | tail -1; uname -m

echo "--- the same command again is an update"
expect /tmp/move.exp > /tmp/again.log || { tail -40 /tmp/again.log; fail "update"; }
grep -q "Making a backup before" /tmp/again.log || fail "a backup before the update"
check_data && ok "an update keeps the data"
echo "Moving to a server works."
