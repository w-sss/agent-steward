# steward

**English** | [简体中文](README.zh-CN.md)

A cross-agent steward for the files your AI coding agents leave behind.

Your agents leave a trail: session transcripts, plugin caches, log files, throwaway
scripts, and the `AGENTS.md` / `CLAUDE.md` files that every new session silently
inherits. It grows every day. Nobody opens all those folders to see what is there,
and deleting by hand is scary enough that it usually doesn't happen.

`steward` looks for you. It scans a workspace, an agent home directory, or a single
session; gives every artifact a verdict backed by evidence; lets you decide one
cluster at a time; and moves what you drop into a quarantine area instead of
deleting it.

## What it does

- **Scans** a project, an agent home (`~/.dsh`, `~/.codex`, `~/.claude`, ...), or one
  session's touched files.
- **Judges every file** with a three-state verdict — `clearable`, `protected`,
  `unknown` — and never guesses: `unknown` stays put.
- **Groups findings into clusters** (a cache directory, a set of old logs, a pile of
  duplicate downloads) so you make one decision per cluster, not per file.
- **Plans, applies, restores**: a plan is a read-only manifest; `apply` moves files
  into quarantine; `restore` puts them back. The local UI also offers deliberate,
  per-plan permanent deletion for files already in quarantine.
- **Weekly digest**: what changed, what is still waiting, which cleanup is worth
  doing first (`steward weekly`, `--live` to rescan first).
- **Auto-registers session artifacts**: a DSH plugin and a Claude Code `SessionEnd`
  hook record what each session read and wrote, with no prompts.
- **Sediments knowledge**: commit a completed task to an Obsidian vault, with
  source-of-truth vs residue decided before anything is moved.
- **Machine-wide audit**: one scan across every agent home and project you point it
  at, with clearable space ranked across all of them.

## Quick start

```bash
pip install .            # or: pipx install .
steward                 # 30-second tour: what it does, what it does not
steward scan --workspace .          # read-only report
steward ui --workspace .            # open the interactive local UI
steward plan --select 3,7-12        # build a cleanup plan
steward apply <plan-path> --yes     # move to quarantine (not delete)
steward restore <plan-path> --yes   # put everything back
steward report --open               # visual dashboard in your browser
```

Or run it straight from a source checkout:

```bash
python -m steward scan --workspace .
```

### Use it as a skill

`steward init --skill` copies `SKILL.md` into `~/.claude/skills/steward/` and
`~/.dsh/skills/steward/`. A new session then discovers it on its own: the agent knows
when to scan, proposes a plan, and waits for your yes before `apply`.

## Commands

| Command | What it does |
| --- | --- |
| `steward scan --workspace PATH` | Scan a project directory (default: current directory) |
| `steward scan --agent NAME` | Scan an agent home directory |
| `steward scan --session ID` | Scan the files one session touched |
| `steward plan --select 3,7-12` | Read-only cleanup plan for the numbers from a scan |
| `steward apply PLAN --yes` | Move the plan's files into quarantine |
| `steward restore PLAN --yes` | Restore a plan's files from quarantine |
| `steward weekly [--live]` | Digest of scan history over the last 7 days |
| `steward register --session ID` | Record one session's touched files (used by hooks) |
| `steward sediment --select 3,7 --note "why it is worth keeping"` | Commit a completed task to an Obsidian vault |
| `steward audit` | Machine-wide scan across agent homes and projects |
| `steward ui --workspace .` | Interactive local UI: review clusters, preview plans, quarantine, and restore |
| `steward report --open` | Self-contained HTML dashboard: volumes, entry points, quarantine, next steps |
| `steward quarantine` | What is sitting in quarantine and the exact restore command for each plan |
| `steward` / `steward guide` | One-minute tour of what the tool does and where its limits are |
| `steward init --dsh --claude --skill` | Install the DSH plugin, Claude Code hook, and the agent skill |

`report` writes `~/.steward/reports/report-<timestamp>.html`: one file, no network,
no JavaScript. It shows what is taking space, what a new session would inherit, what is
in quarantine (and still occupies disk), and the next three things worth doing. The same
view is available read-only as `steward quarantine --json` and `steward report --json`.

Its scope is something you choose: `--workspace <dir>` looks at one project only,
`--agent <name>` (repeatable) looks at that agent's home plus the current directory,
and `--session <id>` looks only at the files one conversation touched. With no flag it
scans every agent home plus the current directory; when the current directory is your
home directory it is left out.

`steward ui` starts a local page at `127.0.0.1` and opens it in your browser; press
Ctrl+C to stop the service. It supports project, agent, and session scans, artifact
filters, cluster-level plan creation, and explicit confirmation before quarantine or
restore. The quarantine list can be filtered by agent or project, and file lists can
open the source or quarantined copy in the system file manager. It also offers optional
permanent deletion of a quarantined plan after a file-list review, a checkbox, and
typing the plan ID. The service runs only with the CLI process, makes no external connections, and
does not display or send artifact contents to the browser; suspected credentials appear
as paths only. Add
`--no-open` to skip automatic browser launch.

Every command accepts `--state-dir` (default `~/.steward`; it falls back to the
system temp directory when the home directory is not writable).

## Safety model

- **Nothing is deleted automatically.** `apply` moves files into `~/.steward/quarantine`
  and writes a manifest that `restore` uses. The local UI can permanently delete one
  quarantined plan after review and explicit confirmation; its plan and manifest remain
  as receipts, and deleted files cannot be restored.
- **`unknown` is a resting state.** A file needs at least two independent pieces of
  evidence before it can be marked clearable.
- **Protected classes are never clearable**: credentials (contents are never read),
  memory, instruction files, session transcripts, git-tracked files, and anything
  modified in the last 7 days.
- **One decision surface per cluster**, with the evidence printed next to it.

## Supported agents

`codex`, `claude`, `dsh`, `copilot`, `cursor`, `gemini`, `aider`, `continue`,
`qoder`, `lingma`, `cc-switch`, `zcode`, `windsurf`. Unknown directories are
reported, not guessed at.

## Requirements

- Python 3.8+
- No third-party dependencies.
- DSH session decoding needs `zstd`; steward uses `libzstd`, a system `zstd` binary,
  the .NET client copy, or `pip install zstandard`, whichever it finds first.

## License

MIT. See [LICENSE](LICENSE).
