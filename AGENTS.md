# Working on this repo

For humans and coding agents alike. Read `docs/NOTES.md` first (goals, decisions, status).

## Rules

- This repository is **public**. Never commit secrets, personal data, real bank data,
  account numbers, names of the author's banks, or a FinTS product ID. Test data is
  synthetic.
- Tallied only **reads** from banks. No code path may initiate payments or transfers.
- Keep `docs/NOTES.md` current: when a decision, spec or status changes, update it in the
  same commit.
- Note user-visible changes in `CHANGELOG.md` (Unreleased) in the same commit.
- Deployment-specific wiring (secrets, notification topics, the author's assistant) lives
  in the deployment's own repository, not here.

## Layout

- `backend/tallied/`: `api/` (FastAPI routes), `domain/` (ledger, search, insights,
  planning), `importers/` (CSV, camt, MT940, `fints/` with the read-only `guard.py`),
  `automation/` (rules, categorisation, subscriptions), `notify/`, `worker/` (job queue),
  `mcp/`, `migrations/` (Alembic), `cli.py`
- `frontend/src/`: `pages/`, `components/` (`ui.tsx` is the design system), `lib/`, `demo/`
  (stands in for the server in the home page's demo; a page that reads a new API route needs
  it in `frontend/demo/record.mjs`, a change to the search language in `demo/search.ts`)
- `mobile/`: Android/iOS app (Expo): `src/app/` screens, `src/components/ui.tsx`, `src/lib/`;
  see `docs/mobile.md`
- `nix/`: package, NixOS module and its VM test; `deploy/`: Docker Compose
- `docs/`: operator and user docs, plan, notes

## Checking changes

- `cd backend && uv run ruff format --check tallied tests && uv run ruff check tallied tests && uv run pyright && uv run pytest`
  (tests need PostgreSQL; set `TALLIED_TEST_DATABASE_URL`)
- `cd frontend && pnpm test && pnpm build` (unit tests with `node --test`, no extra deps; build type-checks)
- `cd mobile && pnpm typecheck && pnpm lint && pnpm test` for the app
- `node e2e/smoke.cjs` against a running demo instance (`TALLIED_URL`, default
  `http://localhost:8000`): clicks through every page in Chromium and fails on any page
  error. Needs `playwright`; CI's `e2e` job shows the full setup.
- `nix build .#tallied` after dependency changes; `nix build .#checks.x86_64-linux.module`
  for the NixOS module. Frontend dependency changes need a new `pnpmDeps` hash in
  `nix/package.nix`.
- Schema changes need an Alembic migration: `uv run tallied revision -m "…" --autogenerate`
  against a migrated database, then review it. Never edit a released migration.
