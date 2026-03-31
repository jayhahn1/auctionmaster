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
4. Prefer additive changes over destructive rewrites unless explicitly requested.
5. Leave a clean handoff note after substantial work.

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
- `docs/handoffs/CODEX_HANDOFF.md`: Codex leaves implementation context
- `docs/handoffs/CLAUDE_HANDOFF.md`: Claude leaves product or reasoning context

## Handoff Format

Each substantial handoff should include:

- scope completed
- files touched
- commands run
- assumptions made
- known risks
- next recommended step

## Conflict Resolution

If Codex and Claude disagree:

1. protect correctness first
2. preserve operational simplicity second
3. choose the option that is easiest to explain to a future maintainer

