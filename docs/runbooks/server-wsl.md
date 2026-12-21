# Office server (Windows + WSL2): hosting RCI

Status 2026-12-20. Office LAN only, `RCI_ENV=local` (the secrets adapters are local-only today,
see `api/src/app/ingestion/service/credentials.py`). This is not production in the sense of
spec §9.9; it is the in-house server. Every command below is run by a human.

## Topology

```
office LAN / Tailscale  ->  Windows :80/:443 (portproxy)  ->  WSL2 Ubuntu
                                                               edge Caddy (support-desk web container)
                                                                 rama-support.duckdns.org -> support desk
                                                                 <RCI_SITE_HOST>          -> rci-web:80
                                                               rci compose (deploy/docker-compose.server.yml)
                                                                 web (Caddy, static + /api proxy)
                                                                 api (uvicorn x2) . worker . postgres . redis
```

One edge proxy owns 80/443 and the DuckDNS DNS-01 certificates; each app sits behind it on the
shared Docker network `edge`. Postgres and Redis have no host ports.

## 0. Prerequisites (done once, Phase 2)

- WSL 3.x, `systemd=true` in `/etc/wsl.conf`, `vmIdleTimeout=-1` in `.wslconfig`.
- Docker Engine inside WSL (`docker compose version` works for the login user).
- Windows portproxy `0.0.0.0:80/443 -> <WSL eth0 IP>` and firewall rules for 80/443 (exist for the
  support desk). The WSL IP changes on reboot; the existing support-desk setup already handles it.
- Tailscale on the server must not advertise its own LAN IP as a route, and must not run inside
  the WARP tunnel (WARP mode `doh`); otherwise large packets are dropped for remote users.

## 1. DNS

Create a DuckDNS record `<RCI_SITE_HOST>` (for example `rama-rci.duckdns.org`) pointing to the
server's LAN IP (same IP as the support desk). Remote (Tailscale) users add a hosts entry to the
server's Tailscale IP, exactly like the support desk.

## 2. Code on the server (WSL)

```bash
cd ~ && git clone <repo-url> rci && cd rci
cp deploy/server.env.example deploy/server.env
nano deploy/server.env            # POSTGRES_PASSWORD, RCI_SITE_HOST, VITE_FEEDBACK_EMAIL
docker network create edge        # once; shared with the edge Caddy
```

## 3. Database: move the data from the PC (keeps COGS, SKU maps, settings, fees)

On the PC (the local Postgres container is `sellerboard-postgres`; use the user from your `.env`):

```powershell
docker exec sellerboard-postgres pg_dump -U <db-user> -d rci_local -Fc -f /tmp/rci.dump
docker cp sellerboard-postgres:/tmp/rci.dump .\rci.dump
scp .\rci.dump gev:~/rci.dump
```

On the server, start only Postgres, create the runtime role the dump refers to, restore, then
start everything (the `migrate` service then finds the schema already at head):

```bash
cd ~/rci
docker compose --env-file deploy/server.env -f deploy/docker-compose.server.yml up -d postgres
docker compose --env-file deploy/server.env -f deploy/docker-compose.server.yml exec postgres \
  psql -U rci -d rci -c "CREATE ROLE app_rw NOLOGIN NOSUPERUSER NOBYPASSRLS"
docker compose --env-file deploy/server.env -f deploy/docker-compose.server.yml cp ~/rci.dump postgres:/tmp/rci.dump
docker compose --env-file deploy/server.env -f deploy/docker-compose.server.yml exec postgres \
  pg_restore -U rci -d rci --no-owner --role=rci /tmp/rci.dump
```

Skip this section for an empty start; `migrate` creates the schema and `app_rw`.

## 4. Secrets volume (auth key, Shopify credentials)

The app reads `.tmp/auth-secrets.json` and `.tmp/connector-secrets/{key,<connector>.enc}` from
its working directory; in the containers that is the `secrets` volume at `/app/.tmp`. Copy them
from the PC (Fernet-encrypted, machine independent) after the api container exists:

```powershell
scp .\.tmp\auth-secrets.json gev:~/rci-secrets/
scp -r .\.tmp\connector-secrets gev:~/rci-secrets/
```

```bash
C="docker compose --env-file deploy/server.env -f deploy/docker-compose.server.yml"
$C up -d --build
$C cp ~/rci-secrets/auth-secrets.json api:/app/.tmp/auth-secrets.json
$C cp ~/rci-secrets/connector-secrets api:/app/.tmp/connector-secrets
$C exec -u root api chown -R rci:rci /app/.tmp
$C restart api worker
rm -rf ~/rci-secrets ~/rci.dump
```

Alternative without copying: enrol the Shopify app again on the server with
`scripts/setup_shopify_credentials.py` (human types the values; nothing in chat or files).

## 5. Smoke test (server)

```bash
$C ps
curl -s http://127.0.0.1:8080/api/v1/healthz
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8080/
$C logs --tail 50 worker
```

## 6. Edge Caddy: add the RCI site (support-desk repository)

`support-desk/frontend/Caddyfile`, add after the existing site block:

```
rama-rci.duckdns.org {
	reverse_proxy rci-web:80
}
```

`support-desk/docker-compose.yml`, service `web`: add `networks: [default, edge]`, and at the top
level `networks: { edge: { external: true } }`. Then `docker compose up -d --build web`. The global
`acme_dns duckdns` already covers every DuckDNS name of that account, so the certificate is
issued automatically.

## 7. Verify from a LAN PC

`https://<RCI_SITE_HOST>/` opens the login page; `https://<RCI_SITE_HOST>/api/v1/healthz` returns
`{"status":"ok"}`. Log in with TOTP; Settings -> Connectors shows the Shopify store and a manual
sync completes (worker log).

## 8. Pipeline: pull-based deploy from `main`

```
PR -> CI (api, web) -> merge to main -> server polls origin/main every 2 min (rci-deploy.timer)
  -> git reset --hard origin/main -> compose build -> migrate -> api/worker/web
  -> health gate /api/v1/healthz (90 s) -> ok: prune | fail: reset to previous commit, redeploy
```

GitHub runs nothing on the server (no runner, no inbound port); the server pulls. The same
pattern as the support desk (`support-desk-deploy.timer`). `main` is the release branch: protect
it on GitHub (CI required, one review, no force-push). Install once:

```bash
cd ~/rci && git checkout main && git reset --hard origin/main
sudo cp deploy/rci-deploy.service deploy/rci-deploy.timer deploy/rci-backup.service deploy/rci-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now rci-deploy.timer rci-backup.timer
```

If the Linux user or path differs from `palnice` / `/home/palnice/rci`, edit the `User=` and
`Environment=` lines of both `.service` files first.

Operate:

```bash
systemctl list-timers | grep rci            # next runs
journalctl -u rci-deploy -n 50 --no-pager   # deploy log (sha, health, rollback)
sudo systemctl start rci-deploy             # deploy now instead of waiting
FORCE=1 ~/rci/scripts/deploy.sh             # redeploy the same commit (after editing server.env)
```

`deploy/server.env` is git-ignored, so `git reset --hard` never touches it. Migrations are
additive-only, so a rollback to the previous commit is safe on the new schema. A commit that
failed the health gate is remembered in `.tmp/deploy-failed-sha` and not retried until `main`
moves again (or `FORCE=1`); fix forward with a new commit.

## 9. Backups

`rci-backup.timer` runs `scripts/backup.sh` nightly at 02:00: `pg_dump -Fc` of the database and a
tarball of the `secrets` volume to `/mnt/c/Backups/rci` (the Windows drive, outside the WSL VM),
14 days retention. Run `sudo systemctl start rci-backup` for an ad-hoc backup. Restore test
monthly: restore the newest dump into a scratch database (section 3 commands with a different
`-d`) and check `select version_num from alembic_version`.

## Known limits

- `RCI_ENV=local`: session cookie without the `Secure` flag (set only for dev/stage). Owner
  decision 2026-12-21: `RCI_LOCAL_PASSWORD_LOGIN=true` on the office server for the pilot, because
  invited users cannot enrol TOTP yet (no enrolment API or UI; only
  `scripts/initialize_local_auth.py` enrols the synthetic user). Switch back to `false` once a
  TOTP enrolment flow exists. A server environment with a real secrets backend is a later code
  change.
- E-mail OTP is not sent (`NullEmailSender`); use TOTP.
- `RCI_WEB_ORIGIN` must equal the exact URL users open (origin check in
  `app/platform/http/deps.py`), hence `https://<RCI_SITE_HOST>`.
