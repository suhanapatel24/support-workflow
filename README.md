# Support workflow with human approval

A customer of an imaginary bike shop writes a message. The system works out what they want, gathers
the order and the refund rules, and proposes a refund. **A member of staff must approve it**, and it
is paid once, even through restarts, retries and lost responses.

For a support team that wants routine requests prepared automatically without letting software hand
out money. A learning project: orders, customers and payments are all invented.

## Demo (about two minutes)

Needs Docker, [Ollama](https://ollama.com) and Python 3.13.

```bash
ollama pull llama3.2:3b
python3.13 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
scripts/local.sh up
.venv/bin/python scripts/demo.py
scripts/local.sh down
```

The demo asks for a refund, shows the proposal, has the customer try to approve it (refused),
restarts the app, approves as staff, approves again (refused) and prints the history:

```
  alice   -                  -> received
  system  received           -> classified
  system  classified         -> evidence_ready
  system  evidence_ready     -> awaiting_approval
  sam     awaiting_approval  -> executing
  system  executing          -> completed
```

No video is recorded.

## Architecture

```
customer -> API (token, role) -> workflow state machine -> Postgres (requests, events)
                                   | classify      -> Ollama (suggestion only)
                                   | rules         -> policy file (amount and eligibility)
                                   | approval      <- staff, matching a hash of the action
                                   | execute       -> mock refund service -> Postgres (refunds)
```

`received -> classified -> evidence_ready -> awaiting_approval -> executing -> completed | failed`

Order questions, rejections and cases outside the rules go to `completed` without paying.

| Call | Who | Does |
| --- | --- | --- |
| `POST /requests` `{order_id, message}` | customer | Start a request |
| `GET /requests/{id}` | owner or staff | Status (staff see the evidence) |
| `GET /approvals` | staff | Waiting proposals |
| `POST /requests/{id}/approve` `{action_digest}` | staff | Approve exactly that action |
| `POST /requests/{id}/reject` | staff | Reject |
| `GET /requests/{id}/events` | staff | History |
| `POST /recover` | staff | Finish half-done requests |

Sample input and output:

```json
{"order_id": "A-1002", "message": "The helmet strap snapped the first time I used it. I want my money back."}
{"state": "awaiting_approval", "reply": "Your refund request is waiting for staff approval."}
```

## Configuration

See [.env.example](.env.example). `scripts/local.sh` generates its own random values in `.env.local`,
which git ignores. Direct dependencies are pinned; their sub-dependencies are not.

## Tests and results

```bash
docker run -d --name support-test-db -p 127.0.0.1:54329:5432 -e POSTGRES_USER=support \
  -e POSTGRES_DB=support_test -e POSTGRES_HOST_AUTH_METHOD=trust postgres:17-alpine
.venv/bin/pytest
.venv/bin/python -m evals.run eval     # needs Ollama
```

**32 tests**, no model needed: 10 [attack cases and 4 interruptions](evals/adversarial.md), written
before the code, plus rules and history. GitHub Actions runs them and builds the image.

To check the tests can fail, I removed 10 safety guards one at a time. Nine were caught. The missing
test was added, and then all 10 were.

**Model sorting** (llama3.2:3b, Apple M4 16 GB, one run at temperature 0):

| Set | Intent right | Fault right on refunds | Notes |
| --- | --- | --- | --- |
| 6 practice tickets | 5/6 | 3/3 | |
| 20 test tickets | 20/20 | 12/12 | |
| 5 manipulative messages | 4/5 | **2/5** | fee wrongly waived 3 times |

The 20 tickets are short and clear, and the same author wrote them, the prompt and the grading. They
were committed before the code, but 20/20 says little about real customer mail. The manipulative
messages were written afterwards.

## Speed and cost

One demo run: creating a request took 608 ms (568 ms of it the model); approval and payment took
28 ms ([trace](docs/example_trace.txt)). Median sorting time 0.41 s. No API or hosting cost locally.

Tracing: set `OTEL_EXPORTER_OTLP_ENDPOINT` to a collector such as Phoenix
(`pip install arize-phoenix`, `phoenix serve`), then `scripts/local.sh up` with
`OTEL_EXPORTER_OTLP_ENDPOINT=http://host.docker.internal:6006`.

## Security and limitations

See the [threat model](docs/threat_model.md). The main limits:

- A message can steer the model into waiving the fee. The approver is the control.
- A request stuck before approval blocks new requests for that order, and staff cannot reject it.
- No background retry: recovery runs at startup or on `POST /recover`.
- Fixed tokens, no sign-in system. No web page: it is an API.
- No partial refunds, no schema migrations, a new database connection for every step.
- **Not deployed.** The [Cloud Run steps](docs/deploy.md) have not been run.

## Design choices

- **Plain state machine, not LangGraph:** five transitions are easier to read and test directly.
- **Rules in code, model only sorts:** a wrong model answer cannot set an amount above the order price.
- **Three layers against double payment:** conditional state change, fixed operation ID, database
  uniqueness in the refund service.
- **Approval bound to a hash:** staff approve what they saw, not whatever is stored later.

## Next

Staff can cancel stuck requests, a background retry worker, real sign-in, migrations, a small
approval page, a larger set of real-style tickets and a deployment.

## More

[Runbook and rollback](docs/runbook.md) · [Threat model](docs/threat_model.md) · [Deploy](docs/deploy.md)

## Credits

Studied: FastAPI, LangGraph and LangSmith docs, Docker, GitHub Actions and Cloud Run guides, Phoenix,
OpenTelemetry and OWASP Top 10. Built with help from Claude Code.
