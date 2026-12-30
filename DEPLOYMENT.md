# Putting JobPilot AI online

**You do not need this to use the app on your own computer.** For that, follow the [README](README.md).

Everything runs on one small Linux server with Docker, which is enough for a few people. They open a link, and install
nothing. The move below was tried from start to end on a machine of GitHub with an ARM processor and 4 GB of memory, but not yet at Oracle
or with a real Gmail account.

## What you need

| | Notes |
|---|---|
| A server | Ubuntu 24.04, 4 GB of memory, 40 GB of disk. The app uses about 0.8 GB, and 1.5 GB with four company pages open. |
| An address | For example a free name from [DuckDNS](https://www.duckdns.org). |
| Something that sends emails | A Gmail account with an [app password](https://myaccount.google.com/apppasswords). |
| Claude API key | Optional, paid by use. |

Free plans of web hosts (Render and others) put the app to sleep and have no place for the worker, which does the
searches and applications. A free server has no such limits.

## A free server at Oracle

Oracle's "Always Free" offer includes one ARM server. It asks for a credit card, or a debit card that works without a
PIN, to check who you are. It sometimes declines people, and sometimes has no free server at the moment.

1. Sign up at [oracle.com/cloud/free](https://www.oracle.com/cloud/free/). The home region cannot be changed later, so
   choose one near you.
2. Menu, Compute, Instances, **Create instance**.
   - Image: **Change image**, Canonical Ubuntu 24.04 (not Minimal).
   - Shape: **Change shape**, Ampere, VM.Standard.A1.Flex, **2 OCPUs and 4 GB**. More is free too, but Oracle may take
     back a server that uses less than a fifth of its processor, network and memory for a week. This app would, with 12 GB.
   - Networking: a new network with a public subnet, and a public IPv4 address.
   - SSH keys: **Generate a key pair**, then **Download private key**. You cannot get it later.
   - "Out of capacity" means that there is none right now. Try another availability domain, or later.
3. When it runs, note its **public IP address**.
4. On the page of the instance, open its subnet, then the default security list, **Add ingress rules**: source `0.0.0.0/0`, protocol
   TCP, destination ports `80,443`.

Any other Ubuntu server works in the same way, without step 4 if it has no such firewall.

## Setting it up

On [DuckDNS](https://www.duckdns.org), add a name and set its IP to the one of the server. Then, in the JobPilot folder on
your own computer:

```sh
sh deploy/to-server.sh ubuntu@SERVER-IP ~/Downloads/ssh-key.key    # without the file, if the server uses a password
```

It asks whether to move your data from this computer, then for the address, the Gmail account and who may sign up. It
installs Docker, starts the app, and makes a backup every night. If it stops, run it again.

- **After moving, do not start the app on your own computer again.** Both would apply for the same jobs. For that reason
  automatic applying is off after a move, on both sides. Switch it on again on the website.
- **Keep a copy of `ENCRYPTION_KEYS`** in a password manager. It is in `.env` on your computer, and in
  `.env.production` on the server. **If it is lost, all profiles and files are lost, also in the backups.**
- Only invited people can sign up. To invite one more, on the server: `cd jobpilot-ai && sudo sh deploy/invite.sh name@example.com`
- Company websites see the address of the server. Some trust such addresses less than one at home, and ask for a CAPTCHA
  more often.

By hand, or with another email provider: copy `.env.production.example` to `.env.production`, fill it in, and run
`sudo sh deploy/install.sh`. It uses that file as it is. For bounces with Resend, add a webhook to
`https://YOUR-DOMAIN/api/email/webhooks/resend` and set `RESEND_WEBHOOK_SECRET`.

**On the server, the commands below need `sudo` in front**, and are run in the folder `jobpilot-ai`.

## Backups

```sh
sh deploy/backup.sh                                          # writes to backups/
sh deploy/restore.sh backups/jobpilot-20261230-020000        # replaces the current data, asks first
```

The installer makes one every night at 2:00, and keeps them for 14 days.
Copy `backups/` to another place as well, for example with `rclone`. Try a restore once before you rely on it.

A restore switches automatic applying off for everyone and marks applications under way as "check whether this
arrived". Applications sent after the backup are unknown to the restored data, and could otherwise be sent twice.

## Updates

Get the new version on your own computer, and run the same command as for the setup. It makes a backup, keeps all data and
settings, and asks nothing.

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
it, and removes everything again. Needs Docker and free ports 80 and 443. GitHub runs it with every change, on Intel and ARM.
`deploy/try-move.sh` tries the whole move, and runs there when started by hand (Actions, Tests, Run workflow).
