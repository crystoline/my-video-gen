# Planning Workflow

## Goal

Convert product intent into an implementable plan with the minimum useful set of product, technical, and delivery artifacts.

## Step 1 — Resolve Existing State

Before generating documents:

- determine GREENFIELD vs BROWNFIELD;
- inspect existing PRD/SRD/architecture/backlog;
- identify stale or conflicting artifacts;
- load `PROJECT_STATE.md` if present.

Do not regenerate valid work unnecessarily.

## Step 2 — Product Requirements

Create or update `PRD.md` when the project requires a durable product specification.

Use stable requirement IDs.

At minimum capture:

- product goals;
- users;
- workflows;
- functional requirements;
- business rules;
- non-functional requirements;
- roles/permissions;
- data needs;
- security/compliance;
- MVP boundary;
- success criteria;
- assumptions and open questions.

## Step 3 — Software Requirements

Create or update `SRD.md` when engineering needs a technical contract beyond the PRD.

Translate product requirements into:

- system behavior;
- APIs;
- data requirements;
- validation;
- state transitions;
- background processing;
- security;
- observability;
- testing;
- deployment.

Maintain source links back to PRD IDs.

## Step 4 — Architecture

Create or update architecture documentation.

For meaningful decisions, document:

- context;
- options;
- decision;
- rationale;
- consequences.

Create ADRs for durable, material decisions.

## Step 5 — Backlog

Decompose requirements into:

```text
Epic
  Feature
    Story
      Task
        Subtask
```

Only use levels that add value.

Every implementation task should contain:

- goal;
- priority;
- dependencies;
- acceptance criteria;
- requirement links;
- test expectations.

## Step 6 — Sequence Work

Order work by:

1. blocking dependencies;
2. risk reduction;
3. vertical user value;
4. critical business path;
5. architecture foundations required by immediate features.

Avoid long infrastructure-only phases where a thin end-to-end slice is possible.

## Step 7 — Sprint / Delivery Plan

When the team uses sprints, create or update a sprint plan using `templates/SPRINT_PLAN.md`.

A sprint should:

- have one measurable goal;
- contain only ready or intentionally risk-accepted work;
- prioritize vertical user value;
- expose dependencies and risks;
- define a demo/review outcome.

Sprint 0 may contain foundational setup when necessary, but Sprint 1 should normally deliver user-visible value.

## Step 8 — Quality Gates

Confirm Product Ready and Engineering Ready before large implementation work.

If a gate is intentionally bypassed, document why.

## Step 9 — Update Project State

Record:

- current phase;
- release;
- current milestone/sprint;
- next task;
- blockers;
- key decisions;
- open questions.

## Planning Output

Use only the artifacts necessary for the project.

Do not produce a full document suite by default.
