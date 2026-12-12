---
name: steward
description: Scan the artifacts coding agents leave behind (session logs, caches, temp files, instruction files, dropped scripts) in a workspace, an agent home directory, or a single session; judge each one with evidence into clearable / protected / unknown; clean up only through a quarantine that can be restored. Use when the user asks what agents have left on disk, wants to clean up or audit agent artifacts, wonders what a new session will inherit from AGENTS.md or CLAUDE.md, asks for a weekly cleanup digest, or wants to sediment a finished task into notes. Chinese triggers: agent 产物、清理磁盘、资料整理、周报、新会话会继承什么、沉淀。
---

# steward

A cross-agent steward for files that AI coding agents leave behind. It scans, judges
with evidence, and cleans up through quarantine — it never deletes.

## When to use

- The user asks what agent sessions, caches, logs, or dropped files are taking up space.
- The user wants to clean up, audit, or "tidy" an agent workspace or home directory.
- The user wonders what a new session inherits (AGENTS.md / CLAUDE.md / memory files).
- The user wants a periodic digest of what changed and what still waits.
- The user wants to keep a finished task's code or conclusions before deleting the rest.

## Workflow

1. **Scan read-only first.** Run one of:
   - `steward scan --workspace <path>` — a project directory
   - `steward scan --agent <name>` — an agent home (`codex`, `claude`, `dsh`, ...)
   - `steward scan --session <id>` — files one session touched
   - `steward audit` — machine-wide summary across agent homes and this project
2. **Read the report.** It gives every artifact a number, a verdict (`可清` / `保留` /
   `未知`), the evidence, and cluster suggestions. Exit code `2` means there are
   hazards (empty or oversized injection files, credentials) worth telling the user about.
3. **Propose a plan, do not act.** Pick numbers whose evidence you can explain and run
   `steward plan --select 3,7-12`. Show the user the plan: item count, total size, and
   the top evidence lines.
4. **Only after the user explicitly agrees**, run `steward apply <plan> --yes`. It moves
   files into `~/.steward/quarantine` and writes a manifest. Nothing is deleted.
5. **Rollback is always available**: `steward restore <plan> --yes`.
6. For recurring use, `steward weekly` (add `--live` to rescan first) and
   `steward sediment --select ... --note "why it is worth keeping"` for knowledge.

## Rules

- Never mark something clearable on your own; `未知` means leave it.
- Never skip the plan step, and never run `apply` without an explicit yes from the user.
- Credentials are reported by path and size only — the tool never reads their contents;
  do not `cat` them either.
- Protected classes (memory, instruction files, session transcripts, git-tracked files,
  anything changed in the last 7 days) are not cleanup candidates.
- Prefer one decision per cluster; report the evidence next to each cluster.
- State lives in `~/.steward` (falls back to the system temp directory when the home
  directory is not writable). Do not put state inside the user's project.

## Commands

| Command | Purpose |
| --- | --- |
| `steward scan --workspace PATH [--json]` | Read-only scan of a project |
| `steward scan --agent NAME` | Scan an agent home directory |
| `steward scan --session ID` | Scan one session's touched files |
| `steward plan --select 3,7-12` | Build a read-only cleanup plan |
| `steward apply PLAN --yes` | Move planned files into quarantine |
| `steward restore PLAN --yes` | Restore a plan's files |
| `steward weekly [--live]` | Digest of the last 7 days of scans |
| `steward sediment --select N --note TEXT` | Commit a finished task to an Obsidian vault |
| `steward audit` | Machine-wide summary |
| `steward init --skill` | Install this skill for Claude Code / DSH |
