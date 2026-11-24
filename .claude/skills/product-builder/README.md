# Product Builder Skill

A modular AI skill for taking software products from idea to release, and for extending or maintaining existing applications.

## Structure

```text
product-builder/
├── SKILL.md
├── README.md
├── workflows/
│   ├── discovery.md
│   ├── planning.md
│   ├── implementation.md
│   ├── debugging.md
│   ├── release.md
│   └── maintenance.md
├── templates/
│   ├── PRD.md
│   ├── SRD.md
│   ├── ARCHITECTURE.md
│   ├── ADR.md
│   ├── BACKLOG.md
│   ├── TASK.md
│   ├── TEST_CASE.md
│   ├── RELEASE.md
│   ├── SPRINT_PLAN.md
│   └── PROJECT_STATE.md
└── profiles/
    ├── saas.md
    ├── fintech.md
    ├── multi-tenant.md
    ├── high-volume.md
    └── integration-platform.md
```

## Design Goals

This version is intentionally **state-driven rather than document-driven**.

The agent should:

1. Determine the user's operating mode.
2. Determine whether the project is greenfield or brownfield.
3. Resolve the current project state from evidence.
4. Inspect existing work before creating new artifacts.
5. Select only the workflow and templates needed for the current task.
6. Maintain traceability across requirements, tasks, implementation, and tests.
7. Verify work before claiming success.
8. Keep documentation synchronized with implementation.
9. Continue autonomously for safe, reversible work.
10. Escalate material or irreversible decisions.

## Installation

Place this folder where your agent or coding environment can load custom skills.

The primary entry point is:

```text
product-builder/SKILL.md
```

The main skill references supporting workflow, template, and profile files. If the environment supports selective loading, load only the relevant files for the current operating mode.

## Recommended Repository State File

For long-running projects, create:

```text
/docs/project/PROJECT_STATE.md
```

using `templates/PROJECT_STATE.md`.

This file gives the agent a compact restart point without requiring it to reconstruct the whole project on every run.
