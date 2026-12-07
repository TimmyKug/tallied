# Working on this repo

For humans and coding agents alike. Read `docs/NOTES.md` first (goals, decisions, status).

## Rules

- This repository is **public**. Never commit secrets, personal data, real bank data,
  account numbers, names of the author's banks, or a FinTS product ID. Test data is
  synthetic.
- Tallied only **reads** from banks. No code path may initiate payments or transfers.
- Keep `docs/NOTES.md` current: when a decision, spec or status changes, update it in the
  same commit.
- Deployment-specific wiring (secrets, notification topics, the author's assistant) lives
  in the deployment's own repository, not here.
