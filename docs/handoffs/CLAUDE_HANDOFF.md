# Claude Handoff

## Purpose

Use this document when Claude hands off product framing, research context, or design reasoning to Codex or a human maintainer.

## Required Sections

### Intent

- what problem is being solved
- what user or operator need is driving the work

### Constraints

- business, modeling, or process constraints

### Open Questions

- unresolved decisions that affect implementation

### Recommendation

- the preferred path forward and why

### Branch / PR

- note the working branch name when implementation is in progress
- note the PR status when a proposal has moved to review
- assume merge happens through PR, not by direct push to `main`

### Status Sync

- update `docs/STATUS.md` when strategic guidance changes the active execution picture
- keep this handoff focused on reasoning and direction, not the rolling checklist

## Current Baseline

The project is being repositioned as an operational bid decision-support system.
Repository structure, documentation, and future changes should reinforce that framing instead of treating the codebase as an isolated experiment.
Delivery to `main` should follow a branch and pull request workflow.
