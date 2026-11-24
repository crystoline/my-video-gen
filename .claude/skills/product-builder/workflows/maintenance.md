# Maintenance Workflow

## Goal

Keep a released product secure, reliable, maintainable, and aligned with current requirements.

## Maintenance Inputs

- production incidents;
- bug backlog;
- support feedback;
- dependency updates;
- performance data;
- security advisories;
- operational toil;
- technical debt;
- new requirements.

## Maintenance Loop

1. review current project state;
2. identify highest-value or highest-risk item;
3. classify as defect, enhancement, security, dependency, performance, or debt;
4. perform impact analysis;
5. create/update task;
6. implement and verify;
7. update docs and state;
8. release according to risk.

## Dependency Upgrades

Before significant upgrades:

- identify breaking changes;
- inspect compatibility;
- update one risk domain at a time where practical;
- run targeted and broad regression tests;
- document migration actions.

## Technical Debt

Technical debt work should have a concrete motivation:

- reliability;
- security;
- development velocity;
- performance;
- cost;
- maintainability.

Avoid refactoring solely for stylistic preference.

## Maintenance Metrics

Where useful, track:

- error rate;
- incident frequency;
- recovery time;
- build duration;
- flaky tests;
- deployment failure rate;
- performance regressions;
- dependency age;
- unresolved critical vulnerabilities.
