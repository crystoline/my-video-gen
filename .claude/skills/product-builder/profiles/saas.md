# SaaS Concern Profile

Activate for hosted software serving multiple organizations or customers.

## Product Concerns

Define:

- account/workspace lifecycle;
- onboarding;
- plans/entitlements;
- invitations;
- account ownership;
- suspension/deletion;
- usage limits;
- support/admin access.

## Engineering Requirements

Review:

- tenant/workspace context;
- authorization boundaries;
- billing/entitlement checks;
- email verification;
- password/session security;
- audit trail;
- background jobs;
- observability;
- rate limiting;
- data export/deletion.

## Operational Requirements

Consider:

- customer-specific incidents;
- feature flags;
- plan migration;
- support impersonation controls;
- backups;
- status communication.

## Testing

Include:

- entitlement tests;
- unauthorized cross-account access;
- suspended account behavior;
- invitation lifecycle;
- billing state transitions where applicable.
