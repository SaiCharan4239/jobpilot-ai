# Putting JobPilot AI online

**You do not need this to use the app on your own computer.** For that, follow the [README](README.md).

This guide runs everything on one Linux server with Docker, which is enough for a small group. Nothing here has been
put online yet. The files were tried on a local machine at `https://localhost`, with a test inbox instead of real email.

## What you need

| | Notes |
|---|---|
| A server | 4 GB of memory and 40 GB of disk, with Ubuntu or Debian and [Docker](https://docs.docker.com/engine/install/). 2 GB is tight, because the worker runs a browser. |
| A domain | An `A` record that points to the server. |
| An email provider | Resend, SendGrid, Amazon SES or SMTP, with your domain verified there. Without it nobody can confirm an account. |
| Claude API key | Optional, paid by use. |

Free plans of web hosts usually put a service to sleep. Searches, emails and applications need the worker all the time.

## First start

```sh
git clone https://github.com/saicharan4239/jobpilot-ai.git && cd jobpilot-ai
cp .env.production.example .env.production
nano .env.production          # fill in the part "Required" and the email provider
sudo ufw allow OpenSSH && sudo ufw allow 80,443/tcp && sudo ufw allow 443/udp && sudo ufw enable
sh deploy/compose.sh up -d --build
sh deploy/compose.sh ps       # after about 3 minutes, all are running or healthy
```

Keep a copy of `ENCRYPTION_KEYS` in a password manager. **If it is lost, all profiles and files are lost, also in the
backups.** Do not change `POSTGRES_PASSWORD` after the first start; the database keeps the first one.

Open `https://YOUR-DOMAIN`, sign up, and confirm the email. Caddy gets the HTTPS certificate at the first visit. For
bounces, add a webhook in Resend to `https://YOUR-DOMAIN/api/email/webhooks/resend` and set `RESEND_WEBHOOK_SECRET`.

Anyone who knows the address can sign up. Use a firewall or VPN if it should be for a few people only.

## Backups

```sh
sh deploy/backup.sh                                          # writes to backups/
sh deploy/restore.sh backups/jobpilot-20261230-020000        # replaces the current data, asks first
```

Every night at 2:00, with `crontab -e`: `0 2 * * * cd /home/YOU/jobpilot-ai && sh deploy/backup.sh >> backup.log 2>&1`.
Copy `backups/` to another place as well, for example with `rclone`. Try a restore once before you rely on it.

A restore switches automatic applying off for everyone and marks applications under way as "check whether this
arrived". Applications sent after the backup are unknown to the restored data, and could otherwise be sent twice.

## Updates

```sh
sh deploy/backup.sh
git pull
sh deploy/compose.sh up -d --build
```

Database changes are applied at the start. The worker gets up to 5 minutes to finish an application that it is sending.
To go back, check out the earlier version and restore the backup from before the update.

## Looking after it

```sh
sh deploy/compose.sh logs -f worker       # what searches, emails and applications do
sh deploy/compose.sh ps                   # "unhealthy" worker: no scheduled work for some minutes
docker system df                          # disk use
```

- `https://YOUR-DOMAIN/api/health` answers when the app and its database work. Point an uptime monitor at it.
- Run exactly one `beat`. For more users, raise `--concurrency` and the memory of the worker first.
- New encryption key: put it first and keep the old one, `ENCRYPTION_KEYS=new,old`.
- Several servers need `STORAGE_BACKEND=s3`, and PostgreSQL and Redis outside of Compose. With another load balancer in
  front of Caddy, visitors share one address in the limits unless you set Caddy's `trusted_proxies` and
  `TRUSTED_PROXY_HOPS` for it.

## Try the production files without a server

```sh
python3 deploy/try.py
```

Starts them at `https://localhost` with passwords of their own, signs up, uploads a resume, makes a backup, restores
it, and removes everything again. Needs Docker and free ports 80 and 443. GitHub runs it with every change too.
