# Connect multiple Shopify stores locally

This CON-05 slice supports independent connections for five or more stores. Each
connection has its own domain, country permission scope, credentials, currency,
timezone, sync jobs and append-only raw records. Stores may share a workspace or
use separate workspaces. Synced data is normalised into the ledger and shows in the
reports once the connection is linked to a store (section 5). Full WP-12 acceptance
is still pending (see Operational limits).

## 1. Start the app

The app needs PostgreSQL and Redis on the local machine. `docker compose up -d`
starts both on the default ports (5432, 6379).

If host port 5432 is already used by another project, run this project's Postgres
on a free port instead, for example 55433. Stop the compose Postgres first so only
one container uses the data volume. This reuses the same `sellerboard_postgres_data`
volume, so existing data is kept:

```powershell
docker run -d --name sellerboard-postgres --restart unless-stopped `
  -e POSTGRES_DB=rci_local -e POSTGRES_USER=rci_local -e POSTGRES_PASSWORD=synthetic-local-only `
  -p 127.0.0.1:55433:5432 -v sellerboard_postgres_data:/var/lib/postgresql/data postgres:16-alpine
docker run -d --name sellerboard-redis --restart unless-stopped -p 127.0.0.1:6379:6379 redis:7-alpine
```

Then point `.env` at that port (copy `.env.example` to `.env` first if it is missing):

```
RCI_DATABASE_URL=postgresql+psycopg://rci_local:synthetic-local-only@127.0.0.1:55433/rci_local
```

The database name must stay `rci_local` on `127.0.0.1` or `localhost`; the
credential and workspace helpers refuse anything else. From the project root:

```powershell
uv run alembic -c api/alembic.ini upgrade head
uv run python scripts/initialize_shopify_workspace.py
uv run uvicorn app.main:app --app-dir api/src --host 127.0.0.1 --port 8000 --reload
```

The workspace helper only accepts localhost rci_local and a synthetic @example.test
user. It creates a separate non-demo workspace with connectors.manage and profit.read
permissions for the initialized local account. It preserves the existing read-only
demo workspace. It prints the integration workspace ID. It is idempotent for this
user/workspace and does not create Shopify apps or contact providers.

In another terminal:

```powershell
cd web
npm run dev
```

Open http://127.0.0.1:5173, sign in, select Local Shopify integrations (or the workspace ID
printed above), then open **Channels → Stores & data sources**. If signed in before
the helper ran, refresh the page to refresh your membership list. Current local
password-only login is an explicitly enabled local exception; no authenticator is
needed while enabled.

## 2. Background sync worker

By default (`RCI_SYNC_RUNNER=inline`) a sync runs inside the API process. Restarting
the API (including a `--reload` after a code change) stops a running sync.

To run syncs in a separate worker process, set this in `.env` and restart the API:

```
RCI_SYNC_RUNNER=worker
```

Then start the worker in its own terminal from the project root and keep it open:

```powershell
uv run python scripts/run_sync_worker.py
```

Add `--once` to process at most one job and one schedule check, then exit. Set
`RCI_SYNC_TIMEOUT_SECONDS=3600` in `.env` for worker mode: a store's first 60-day sync can take
longer than the default 10 minutes.

What the worker does:

- **Schedule.** Every `RCI_SYNC_INTERVAL_MINUTES` (default 360 = 6 hours) it syncs
  each connected store. It also syncs a store straight away when a webhook marks it
  "sync due".
- **Whose permissions.** A scheduled sync runs with the permissions of the last
  person who clicked **Sync now** on that store. A store that was never synced by
  hand is not scheduled; click **Sync now** once to enrol it.
- **One at a time.** Only one sync runs per store. A job stuck in running for 15
  minutes is marked interrupted and can be retried from the card.

## 3. Prepare the app for each store

Create and install a dedicated read-only app using Shopify's
[Dev Dashboard guide](https://shopify.dev/docs/apps/build/dev-dashboard/create-apps-using-dev-dashboard).
New apps are not created through the legacy admin custom-app flow.

Minimum permissions for this slice:

- read_orders
- read_products
- read_inventory
- read_locations

Do not give it write permissions. Verification rejects an installed app that has
any write_ scope. Customer identity fields are not queried. Order/customer-data
access approvals still need to be completed through the applicable Shopify setup;
this integration does not bypass approval. See
[access scopes](https://shopify.dev/docs/api/usage/access-scopes).

Choose authentication separately for each connection:

| Situation | Connection option | Local credentials |
|---|---|---|
| App was created in the same Dev Dashboard organization as the store, and is installed on the store | Client credentials | App client ID and secret |
| App is installed from elsewhere, or an existing authorized installation supplies an offline Admin API token | Offline token | Installed app's token |

[Client credentials](https://shopify.dev/docs/apps/build/authentication-authorization/client-credentials-grant)
only work for stores in your own organization, and only once the app is installed
on that store. The helper obtains expiring access tokens per store when needed and
keeps them in memory. Collaborator access alone is not enough.

For a different merchant, obtain an offline token using Shopify's approved
[authorization code flow](https://shopify.dev/docs/apps/build/authentication-authorization)
before choosing the offline-token option. An OAuth installation/redirect UI and
refreshable offline-token adapter are **not implemented**. This option also accepts
an existing legacy app's valid offline token. Re-enter the token when it expires or
is revoked. Do not use a Storefront API token.

## 4. Add and verify each store

For each store:

1. Click **Add store** on Stores & data sources.
2. Enter its domain, for example `example-store.myshopify.com`, without a scheme or
   path. Enter the store's two-letter country code and choose its authentication method.
3. Click **Save store**. This stores metadata only, with status pending auth.
4. Copy that store card's setup command into a terminal at the project root:

   ```powershell
   uv run python scripts/setup_shopify_credentials.py CONNECTION_UUID
   ```

5. Answer the prompts (see below) and enter credentials at the hidden prompts.
6. Click **Verify connection**. It checks store identity, configured country,
   granted read scopes, currency, timezone and API version.
7. Click **Sync now**. The card polls the job state and shows raw record counts.

**Never paste credentials anywhere except the hidden terminal prompts** — not into
chat, code, `.env`, screenshots, tickets or logs.

### Setup helper prompts

- If credentials already exist, type `REPLACE` to overwrite them; anything else
  keeps them.
- **Client ID + secret connection:** the helper asks whether the app and the store
  belong to the same Shopify organization. Type `YES` to continue. Otherwise type
  `SWITCH` to change this connection to an offline token, or anything else to stop.
- **Offline token connection:** the helper asks whether to use the app's client ID
  and secret instead. Type `CLIENT` to switch, or press Enter to keep the token.
- A switch is only allowed while the connection is pending auth, disconnected or
  revoked. It is written to the audit log. Verify the connection again afterwards.

### Connection errors

Errors show a stable code and a short message; Shopify's own response text is never
shown.

| Code | Meaning | Fix |
|---|---|---|
| `SHOPIFY_CREDENTIALS_REJECTED (shop_not_permitted)` | The app is not in the store's Dev Dashboard organization, so client credentials are refused. | Re-run the helper and type `SWITCH` to use an offline token, or create the app in the store's organization. |
| `SHOPIFY_CREDENTIALS_REJECTED (app_not_installed)` | The app exists but is not installed on this store. | Install the app on the store from the Dev Dashboard, then Verify again. |
| `SHOPIFY_CREDENTIALS_REJECTED (application_cannot_be_found)` | Shopify does not know this client ID (typo, or app deleted). | Re-run the helper, type `REPLACE`, and enter the correct client ID and secret. |
| `SHOPIFY_CREDENTIALS_REJECTED` (other or no code) | The client ID or secret is wrong. | Re-run the helper with `REPLACE`. |
| `SHOPIFY_WRITE_SCOPE_REJECTED` | The installed app has write access; the message names the write scopes. | Use a dedicated app with read-only scopes only. Do not remove the check. |
| `SHOPIFY_SCOPE_MISSING` | A required read scope is missing, or Shopify denied a field. | Grant read_orders, read_products, read_inventory and read_locations, reinstall, then Verify. |
| `SHOPIFY_STORE_MISMATCH` | The credentials belong to a different store. | Check the domain on the card and the credentials. |
| `CONNECTOR_REVOKED` | Shopify rejected access after it worked before. | Reinstall or re-authorize the app, re-enter credentials, then Verify (RB-01). |

### Isolation

A duplicate domain within the same workspace is rejected. Each connection uses its
own credential reference; there is no global Shopify token or assumed
currency/timezone. IDs, jobs and records are scoped by workspace and connector. A
user needs connectors.manage with wildcard product access and the matching country
or wildcard market scope. Demo workspaces reject mutations.

The local devfile adapter saves encrypted credential envelopes under
.tmp/connector-secrets, keyed by connection UUID and bound to that workspace/domain.
The key and encrypted files are git-ignored. Keep this directory private; chmod
permissions on Windows do not replace proper account/ACL protection. This local
adapter is not a production secret manager. AWS/Vault adapters remain fail-closed.

## 5. After connecting: bring the store into reports

1. Open **Account settings → Entity & market**. Add the legal entity if it does not
   exist yet.
2. Add the store: channel `shopify`, market = the connection's country code, and the
   currency and timezone shown on the Shopify card. Choose the legal entity.
3. Back on the Shopify card, under **Reporting**, choose that store in
   **Reports into store** and click **Link**.
4. Click **Bring into reports**. Later syncs do this automatically for a linked store.
   **Check raw against reports** compares raw and ledger orders per day.
5. There is no FX rate entry screen yet. Set the workspace **Reporting currency**
   (Account settings → Entity & market → Workspace defaults) to the store currency,
   otherwise converted totals show as missing.
6. Product costs (COGS) need the `costing.write` permission. Grant it under
   **Users & access**. Without COGS, profit shows as missing, never zero.

## 6. What sync imports

Every sync:

- Products and variants, including their inventory-item references.
- Inventory items and paginated quantities per location.

Orders:

- The first successful sync reads orders **created in the last 60 days**.
- Later syncs read only orders **updated since the last successful sync**.
- Order lines, taxes, discounts, shipping, refunds, transactions and tags, with
  currency and exact decimal strings.

Then, for a linked store, the raw records are normalised into the ledger (orders,
lines, refunds, catalogue and SKU map, inventory snapshots via the location map).
Re-running is idempotent. Unmapped SKUs keep COGS missing; unmapped locations are
listed for mapping under Inventory.

Provider queries and the raw-write allow-list exclude buyer names, e-mail, phone,
shipping addresses, notes and customer records; only a hashed customer id is kept.
Raw records have hashes and source versions; inventory observations use the sync ID
so quantity reversions are retained. Each amount keeps its own currency; no client
FX arithmetic is done.

## Operational limits

- A sync has a deadline (`RCI_SYNC_TIMEOUT_SECONDS`, default 600 = 10 minutes) and a
  pagination guard. A first 60-day sync of a large store can exceed 10 minutes: raise it
  (e.g. 3600) for the worker. On timeout the job fails explicitly, pages already committed are
  kept, and the next sync starts again from the same window because the cursor only moves after
  a successful sync.
- Orders older than the first 60-day window are not imported. Bulk history /
  read_all_orders depends on DISC-10.
- Shopify Payments payouts and actual gateway fees are not imported (DISC-11);
  payment fees are estimates.
- Webhooks need a public HTTPS URL, so they do not reach a local machine. Locally,
  rely on **Sync now** and the worker schedule.
- Sales channel and ship-to region are not read yet (DISC-29); draft orders and
  regions show as unknown. Do not infer source attribution from this slice.
- Pause stops subsequent page commits. **Disconnect locally** disables sync and
  removes the local encrypted credential file. To revoke access at Shopify, uninstall
  the dedicated app yourself. Re-enable requires credential setup and verification.
- A 401/403 response marks access revoked. Throttling retries use bounded exponential
  backoff and the GraphQL cost budget; redirects are never followed with credentials.

## Checks recorded

Migration upgrade applied locally; Alembic head was 0003_shopify_connections when
this slice was first recorded. Frontend strict TypeScript/Vite build passed. Seven
GraphQL queries were validated against Shopify Admin 2026-07; Shop.billingAddress
carries a deprecation warning in that schema. No live store, credential or provider
data was accessed by the agent. Automated security/sync tests, migration round trip
and browser/axe checks have not been run for this slice and are required before
acceptance.
