# AGENTS.md

## Agent skills

### Issue tracker

Issues live in GitHub Issues on W-Kanzashi/tesserae-widget-karakeep, managed with the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Default vocabulary: needs-triage, needs-info, ready-for-agent, ready-for-human, wontfix. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: root `GLOSSARY.md` + `docs/adr/`. See `docs/agents/domain.md`.

## Subagents

When `delegate_task` is available and you hold the user's conversation, you are the orchestrator: load the `orchestrate` skill before planning any task beyond a question, and again before reporting a change done. In every other session, and always as a delegated child, do the work yourself and start subagents only when I ask.

Orchestration settings:
- Temp root: /mnt/ramdisk/tesserae-karakeep-widget
- Sensitive: authorization