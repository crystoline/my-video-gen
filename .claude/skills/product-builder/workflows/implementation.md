# Implementation Workflow

## Goal

Implement backlog items safely, incrementally, and verifiably.

## Before Coding

### 1. Confirm task

Read:

- task definition;
- linked requirements;
- acceptance criteria;
- relevant ADRs;
- project state.

### 2. Inspect the repository

Identify:

- impacted modules;
- similar implementations;
- framework conventions;
- persistence patterns;
- test patterns;
- build/test commands;
- CI expectations.

### 3. Perform impact analysis

Evaluate applicable:

- product impact;
- application impact;
- data/migration impact;
- API compatibility;
- authorization/security;
- operational concerns;
- testing/regression surface.

### 4. Implementation note

For non-trivial tasks, capture:

```markdown
# Implementation Note: TASK-###

## Goal

## Requirement Links

## Existing Pattern

## Expected Files/Modules

## Approach

## Data/API Impact

## Security Impact

## Risks

## Test Plan
```

## Coding Rules

- follow repository conventions;
- avoid broad rewrites;
- keep changes coherent and reviewable;
- validate untrusted input;
- enforce authorization server-side;
- avoid hardcoded secrets;
- preserve public API compatibility unless explicitly changed;
- prefer explicit error handling;
- use transactions where atomicity is required;
- add idempotency where duplicate execution is plausible and harmful;
- add auditability where business risk requires it.

## Testing Order

Prefer:

1. targeted unit tests;
2. targeted integration/API tests;
3. static analysis;
4. lint/format checks;
5. broader suite;
6. build;
7. E2E/performance checks where relevant.

## Completion Note

```markdown
# Completion Note: TASK-###

## Summary

## Requirements Satisfied

## Files/Modules Changed

## Data/API Changes

## Tests Added or Updated

## Checks Run

## Verification
VERIFIED | PARTIALLY VERIFIED | NOT VERIFIED | BLOCKED

## Known Limitations

## Follow-up Items
```

## After Completion

- update task status;
- update affected documentation;
- update traceability;
- update `PROJECT_STATE.md`;
- select the next ready task if autonomous continuation was requested.

## Do Not

- claim tests passed without running them;
- hide failing checks;
- silently broaden scope;
- refactor unrelated code without a concrete reason;
- introduce a new dependency when existing capabilities are sufficient.
