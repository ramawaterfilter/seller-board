# CI, pre-commit hooks and branch rules

## Local hooks (pre-commit)

One-time setup per clone:

```bash
uv sync
uv run pre-commit install        # installs pre-commit and pre-push hooks
```

| Stage | Hooks |
|---|---|
| commit | no direct commits to `main`, merge markers, YAML, files > 1 MB, private keys, ruff (api/scripts), register IDs (`check_register.py`), golden vectors (`reference_calcs.py`, when `engineering/` changes), web strict typecheck |
| push | api pytest (DB tests skip without `RCI_TEST_DATABASE_URL`), web vitest |

Run everything by hand: `uv run pre-commit run --all-files` (add `--hook-stage pre-push` for the tests).
Never bypass with `--no-verify` to make a gate pass.

## CI (`.github/workflows/ci.yml`)

Runs on every pull request and on pushes to `main`. Synthetic data only: no secrets, no cloud
credentials, no deploy step.

- **api**: PostgreSQL 16 and Redis 7 services, `uv sync --locked`, the pre-commit gates,
  migrations `upgrade head` → `downgrade -1` → `upgrade head` with exactly one head, then
  `pytest` including DB tests with coverage `--cov-fail-under=80` (the general gate; the 90 %
  gates for ledger/costing/profit/automation/b2b/tax apply once those packages exist).
- **web**: Node from `web/.nvmrc`, `npm ci`, `npm test` (vitest, axe, IP scan), `npm run build`.

## Branch rules (`.github/rulesets/main.json`)

The default branch requires a pull request (review threads resolved) and passing `api` and
`web` checks on an up-to-date branch; force pushes and deletion are blocked. Required approvals
are 0 because there is a single developer today; raise `required_approving_review_count` to 1
when a second reviewer joins.

Apply or update (needs a repository admin logged in to `gh`; agents never hold credentials):

```bash
gh auth login
gh api repos/ramawaterfilter/seller-board/rulesets --method POST --input .github/rulesets/main.json
gh api repos/ramawaterfilter/seller-board/rulesets   # verify
```

Rulesets on private repositories need a GitHub plan that supports them (Pro, Team or
Enterprise); on the Free plan the API returns 403 and the rules are not enforced.
