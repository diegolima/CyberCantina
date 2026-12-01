# Epic Specifications & Cross-Feature Alignment

This directory contains living architectural north-star documents for multi-increment or cross-cutting initiatives that span multiple versioned feature packages under `docs/features/`.

## Purpose & When to Create an Epic
- Use an **Epic** (`docs/epics/<epic-slug>.md`) when a capability spans two or more independently shippable semver increments whose schemas, invariants, or UI contracts must stay aligned across feature worktrees.
- Keep standalone single-release features directly in `docs/features/TBD-<feature-slug>/` without creating an epic.
- Land the epic document on `main` first (via a `docs/` worktree) before creating child feature worktrees so every child increment inherits the same contracts cleanly. Mark any absorbed or replaced standalone drafts in `docs/features/` as `status: superseded`.

## Git Spec vs. GitHub Tracking
- **Authoritative Spec (`docs/epics/<epic-slug>.md`)**: Holds the canonical engineering contracts, settled decisions, and roadmap state read by agents and contributors.
- **Thin GitHub Mirror (`diegolima/CyberCantina`)**:
  - Add child issues to the single reusable repo-wide Project (**CyberCantina**, `#2`) and tag them with its `Epic` single-select field (create a new option for the epic if needed; do not create per-epic Projects).
  - Create **one Repo Milestone** for the epic (`Epic: <Title>`) rather than per-increment milestones.
  - Create **one GitHub Issue per child feature**, assigned to that milestone and closed automatically via `Closes #<N>` when the child feature merges to `main`.

## Standard Document Header & Sections
Each epic document (`docs/epics/<epic-slug>.md`) should use this YAML frontmatter:
```markdown
---
epic: <epic-slug>
status: draft | active | completed | superseded
last_updated: YYYY-MM-DD
github_project: https://github.com/users/diegolima/projects/2
github_milestone: https://github.com/diegolima/CyberCantina/milestone/<M>
---
```

Recommended structure:
1. **Vision & Non-Goals** — End-to-end experience and explicit boundaries/deferrals.
2. **Shared Architectural Invariants & Contracts** — Cross-feature rules that earlier increments must preserve for later ones.
3. **Settled Decision Log** — Decisions already resolved with the user (so child sessions do not re-litigate them) plus any explicitly open items.
4. **Feature Roadmap & Status** — Table linking `#`, `Feature`, `Depends On`, `Status` (`planned | in_progress | completed | backlog`), `GitHub Issue`, `Feature Package`, and `Summary`.
5. **Worktree & Merge Hygiene** — Reminders for child feature frontmatter (`epic: <epic-slug>`, `github_issue: <N>`) and merge-time close-out.

## Child Feature Execution & Merge-Time Updates
- Before designing, interviewing, or authoring a child feature package, read `docs/epics/<epic-slug>.md` first and honor its invariants and settled decisions.
- **Do not edit `docs/epics/<epic-slug>.md` inside in-flight feature branches**—parallel feature worktrees would collide on the shared file.
- Update the epic doc only **at merge time** (on the rebased branch right before `git merge --ff-only`): flip the child feature's roadmap row to `completed`, link its `<semver>-<slug>` package directory, record any newly settled cross-feature decisions, and set the epic's `status: completed` (and close its GitHub Milestone) once all non-backlog child features have shipped.
