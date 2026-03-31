# AGENTS.md

This repository supports collaboration between Codex and Claude.
Both agents may inspect, refactor, document, and extend the codebase, but they should avoid stepping on the same files without a clear handoff.

## Shared Mission

Build and maintain an operational bid recommendation system that is:

- reproducible
- explainable
- safe to operate
- easy to hand off

## Working Agreement

1. Preserve backward-compatible entrypoints when restructuring.
2. Update docs together with code changes.
3. Do not hardcode secrets.
4. Do not push directly to `main`; use a branch and pull request workflow.
5. Prefer additive changes over destructive rewrites unless explicitly requested.
6. Leave a clean handoff note after substantial work.

## Git Workflow

All substantial work should follow this flow:

1. create a task branch from `main`
2. implement and validate changes on that branch
3. push the branch to the remote
4. open a pull request instead of pushing directly to `main`
5. merge only after review or explicit approval

Direct pushes to `main` should be treated as an exception and avoided for normal agent work.

## Suggested Role Split

Codex is best used for:

- refactors
- code moves
- interface cleanup
- test scaffolding
- repository hygiene

Claude is best used for:

- requirement synthesis
- product framing
- critique and edge-case review
- writing executive summaries
- alternative design proposals

Either agent may implement code, but ownership should be explicit during parallel work.

## Required Doc Updates

Update these files when applicable:

- `README.md`: user-facing commands or project framing change
- `docs/REPO_GUIDE.md`: file layout or ownership changes
- `docs/GLOSSARY.md`: domain terms or modeling vocabulary changes
- `docs/ROADMAP.md`: delivery priorities or milestone dates change
- `docs/STATUS.md`: rolling execution status changes after a meaningful step
- `docs/handoffs/CODEX_HANDOFF.md`: Codex leaves implementation context
- `docs/handoffs/CLAUDE_HANDOFF.md`: Claude leaves product or reasoning context

## Handoff Format

Each substantial handoff should include:

- scope completed
- files touched
- commands run
- branch name and PR status
- assumptions made
- known risks
- next recommended step

## Status Tracking

Use the documents this way:

- `docs/ROADMAP.md` for strategic phases and milestone direction
- `docs/STATUS.md` for the rolling "done / next / blocked" execution state
- handoff docs for agent-specific transfer context

After each meaningful implementation step, update `docs/STATUS.md` so the next session can restart quickly.

## Conflict Resolution

If Codex and Claude disagree:

1. protect correctness first
2. preserve operational simplicity second
3. choose the option that is easiest to explain to a future maintainer
