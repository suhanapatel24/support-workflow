# Runbook (local stack)

## Is it healthy?
```bash
curl http://127.0.0.1:8080/health
scripts/local.sh logs
```

## Requests that are stuck
```bash
docker exec wf-db psql -U support -c "SELECT id, state, attempts, last_error, updated_at FROM requests WHERE state NOT IN ('completed','failed','awaiting_approval')"
```

| `last_error` | Meaning | Action |
| --- | --- | --- |
| `classify: ...` | Model server down or bad output | Start Ollama, then recover |
| `order lookup: ...` | Refund service unreachable | Check `docker logs wf-payments`, then recover |
| `uncertain: ...` | The refund may or may not have happened | Recover. It looks the operation up before paying |

Recover (safe to repeat):

```bash
. ./.env.local && curl -X POST -H "X-API-Token: $STAFF_TOKEN" http://127.0.0.1:8080/recover
```

Recovery also runs when the API starts. There is no background retry.

## Suspected double or wrong payment
1. Stop approvals: `docker stop wf-api`.
2. Compare `refunds` with `requests` on `operation_id`, and read `events` for who approved.
3. Do not edit or delete rows. Correct money through the payment provider.

## Leaked token
Delete `.env.local` and run `scripts/local.sh up`. **This also erases the demo database.**

## Rollback
Check out the previous commit and run `scripts/local.sh up`. The local database is recreated each
time. There are no schema migrations, so a schema change on a kept database needs one first.
For Cloud Run see [deploy.md](deploy.md).
