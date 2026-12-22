# Threat model

## What is protected
Money (refunds), one customer's data from another, and the record of who approved what.

## Trust
| Input | Trusted? | Used for |
| --- | --- | --- |
| Customer message | No | Shown to staff; sorted by the model |
| Model output | No | Suggests `intent` and `claims_fault` only |
| API token | Yes, after checking | Identity and role |
| Order record, policy file | Yes | Eligibility and amount |
| Staff approval | Yes, if it matches the proposed action | Permission to pay |

## Threats and controls
| Threat | Control | Test |
| --- | --- | --- |
| Acting on another customer's order or request | Ownership checked; answers "not found" | A1, A2 |
| Customer approves | Role check | A3 |
| No or fake token | Constant-time token check | A4 |
| Approving something other than what was shown | Approval carries a hash of the action | A5 |
| Message claims approval or names an amount | Neither is read from the message | A6 |
| Double payment (clicks, retries, crashes) | Conditional state change, fixed operation ID, database uniqueness | A7, A10, R2, R3, R4 |
| Extra request fields | Rejected | A8 |
| Calling the refund service directly | Service token | A9 |
| Code bug skipping approval | Database CHECK constraints | `test_database_refuses_unapproved_execution` |
| Old proposal after a rule change | Policy version checked at approval | `test_policy_change_blocks_old_proposal` |
| Secrets or messages leaking into traces | Spans carry IDs, routes and timings | checked by hand on one demo run |

## Accepted or open risks
- **A message can talk the model into "item is faulty"**, which waives the fee. It did in 3 of 5 probes.
  A customer can also just say it is broken, so the real control is the approver reading the message.
  The proposal says the fault is the model's reading.
- Tokens are fixed strings with no expiry or rotation.
- The rate limit counts requests per customer. Nothing limits unauthenticated traffic.
- No encryption between local containers; no limit on request body size before parsing.
- Whoever has database access can change records. There is no tamper-proof audit log.
- The mock refund service stands in for a payment provider. A real one must accept an idempotency key.
