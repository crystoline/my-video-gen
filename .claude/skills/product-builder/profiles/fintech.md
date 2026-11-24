# Fintech Concern Profile

Activate when the product records, moves, reconciles, prices, or reports money or value-bearing transactions.

## Financial Integrity

Require where applicable:

- decimal-safe monetary representation;
- explicit currency;
- immutable transaction history;
- audit trail;
- idempotency;
- reconciliation;
- transaction/reference uniqueness;
- atomic state transitions;
- duplicate-event handling.

Never use binary floating-point for authoritative monetary calculations.

## Ledgered Systems

When accounting or balance integrity matters:

- define debit/credit or equivalent posting semantics;
- avoid direct balance mutation without durable transaction evidence;
- make reversals explicit;
- preserve historical entries.

## Provider Integrations

Define:

- provider reference;
- internal reference;
- request idempotency;
- timeout behavior;
- retry policy;
- webhook verification;
- duplicate webhook handling;
- ambiguous transaction state;
- reconciliation path.

## Security

Review:

- credential storage;
- sensitive financial data;
- privileged actions;
- maker/checker requirements where relevant;
- audit logs;
- fraud/abuse rate limits.

## Testing

Include:

- duplicate requests;
- duplicate callbacks;
- timeout after provider success;
- partial failure;
- reversal/refund;
- rounding;
- currency mismatch;
- concurrent balance updates;
- reconciliation mismatch.
