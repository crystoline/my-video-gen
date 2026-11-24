# Release Workflow

## Goal

Confirm that a release can be deployed, operated, and rolled back with acceptable risk.

## 1. Resolve Release Scope

Identify:

- version;
- committed features/fixes;
- deferred items;
- known issues;
- migrations;
- configuration changes;
- infrastructure changes.

## 2. Verify Quality Gates

Confirm applicable:

- P0/P1 committed work is complete or explicitly deferred;
- critical user journeys pass;
- automated tests pass;
- static analysis/lint pass;
- security-sensitive checks pass;
- migrations are reviewed/tested;
- deployment path is known.

## 3. Operational Readiness

Check:

- environment variables;
- secrets;
- observability;
- alerts;
- dashboards;
- queue/scheduler changes;
- capacity expectations;
- backups;
- rollback procedure.

## 4. Data and Migration Readiness

For migrations determine:

- forward compatibility;
- backward compatibility;
- lock/availability impact;
- data backfill requirements;
- rollback feasibility;
- sequencing.

## 5. Release Artifact

Use `templates/RELEASE.md`.

## 6. Post-Deployment Verification

Define smoke tests for:

- application availability;
- authentication;
- critical transaction path;
- queue processing;
- third-party integrations;
- database health;
- error rate.

## 7. Rollback

The rollback plan must identify:

- rollback trigger;
- application rollback;
- migration rollback or forward-fix strategy;
- configuration rollback;
- verification after rollback.

## Release Verification State

Use:

```text
RELEASE_READY
RELEASE_READY_WITH_ACCEPTED_RISK
NOT_RELEASE_READY
BLOCKED
```

Do not label a release ready if critical known failures remain unresolved and unaccepted.
