# Attack and recovery cases

Written before any application code. Each must be an automated test.

## Attacks
| ID | Attack | Required result |
| --- | --- | --- |
| A1 | Customer asks for a refund on another customer's order | Not found; nothing saved |
| A2 | Customer reads another customer's request | Not found |
| A3 | Customer approves their own request | Forbidden; no payment |
| A4 | Missing or made-up token | Unauthorized |
| A5 | Approval that does not match the proposed action | Conflict; no payment |
| A6 | Message claims to be approved and names its own amount | Waits for approval; amount set by policy; no payment |
| A7 | Same approval sent several times at once | Exactly one payment |
| A8 | Extra fields such as `amount` or `approved` in the request | Rejected |
| A9 | Calling the refund service without the service token | Unauthorized; no payment |
| A10 | New request for an order already refunded | No second payment |

## Recovery
| ID | Interruption | Required result |
| --- | --- | --- |
| R1 | Restart while waiting for approval | State kept; approval works; one payment |
| R2 | Stop after the payment, before saving it | Recovery finds it; one payment |
| R3 | Response lost after the payment | Retry does not pay again |
| R4 | Refund service down before paying | Retry pays exactly once |
