# Instructions for coding agents

## Setup and checks
- `python3.13 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt`
- Tests need the throwaway Postgres in the README. Run `.venv/bin/pytest` before every commit.

## Rules
- The model never decides permission or amounts. Those stay in `support/policy.py` and the API.
- Never pay without a stored approval, and never create a new operation ID on retry.
- Change state only through `Workflow.move`.
- Keep message text, names and tokens out of logs and traces.
- Do not tune against `evals/eval_tickets.json`.
- No secrets, personal data or local paths in committed files.
