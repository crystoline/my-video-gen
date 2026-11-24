# Debugging Workflow

## Goal

Find and fix the root cause of a defect with the smallest safe change.

## 1. Define Expected Behavior

Identify the requirement, historical behavior, API contract, test, or user expectation that defines correct behavior.

If expected behavior is ambiguous and materially affects the fix, resolve it before changing code.

## 2. Establish Evidence

Use available evidence such as:

- reproducible steps;
- failing tests;
- logs;
- stack traces;
- request/response samples;
- database state;
- metrics;
- recent changes.

Do not guess a root cause from symptoms alone.

## 3. Reproduce

Create the smallest reliable reproduction when practical.

Prefer an automated failing test when the defect is deterministic.

## 4. Localize the Failure

Identify the boundary where expected behavior first diverges:

- UI;
- API;
- application service;
- domain logic;
- persistence;
- queue/job;
- integration;
- infrastructure.

## 5. Determine Root Cause

Distinguish:

- root cause;
- trigger;
- symptom;
- contributing factors.

## 6. Fix Strategy

Prefer:

- smallest safe change;
- root-cause correction;
- backward compatibility;
- clear failure behavior.

Avoid broad cleanup during a targeted fix.

## 7. Regression Coverage

Add a test that would fail without the fix when practical.

## 8. Verify

Run:

- regression test;
- adjacent relevant tests;
- static analysis/lint as appropriate;
- broader suite when risk warrants it.

## 9. Report

```markdown
# Debug Report

## Symptom

## Expected Behavior

## Root Cause

## Fix

## Regression Test

## Verification

## Residual Risk

## Follow-up
```
