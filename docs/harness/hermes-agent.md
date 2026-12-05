# Hermes Agent Harness

Consolidated harness documentation for the pstack-hermes package. This file merges the
former `hermes-vocabulary` and `hermes-troubleshooting` skills into a single reference.

## Part 1: Hermes Vocabulary

### Canonical mapping

Single mapping home for every Cursor-to-hermes vocabulary pair this package enforces.
All other references point here.

| Use this (hermes) | Banned alias (Cursor) |
|---|---|
| `delegate_task` | `` `Task` `` / `subagent_type` / `generalPurpose` |
| `delegate_task` (background) | `run_in_background` |
| local execution (no cloud worker) | `environment: "cloud"` |
| `clarify` | `AskQuestion` |
| `session_search` | `agent-transcripts/*.jsonl` |
| `hermes cron` wake | terminal `/loop` |
| `goal.md` in agent store | armed Cursor `/goal` |
| `/goals` command (Cursor parity) | armed Cursor `/goals` |
| `hermesbot` | `grokbot` / `make-bot-ui` / Tailscale bot |
| `skill_manage` (local/tap only) | Cursor `create-skill` |
| panel from `tools/assets/model-panel.json` | hand-tuned shipped `config/models.json` |

Tool names: `search_files` for `Glob`/`Grep`, `read_file` for `Read`.

### User-typed aliases

Bare `subagent` and `agent swarm` are user ways of asking for delegation, not banned
constructs. Redirect them to `delegate_task` (or the **swarm** skill for fan-out).

### Enforcement

- `tools/bans.py` `DELEGATION_VOCAB_BANS` — the banned list, shared by `tools/validate.py`
  and `tools/scanner_gate.py` so the two can never drift.
- `tools/validate.py` `HERMES_ADAPTATION_BANS` — the broader contract (persona blocks,
  stale runtime claims, transcript paths, cloud-worker wording, auto selectors).
- Vocabulary gate: `uv run --frozen tools/scanner_gate.py --package . --vocab-only`
- Drift gate: `uv run --frozen python tools/check_docs.py`

### How to use

Load this harness *before* translating a request. Answer in the left-hand column only;
if the user's term matches the right-hand description, correct it once and use the
hermes term for the rest of the turn.

## Part 2: Hermes Troubleshooting

This skill does **not** diagnose Hermes itself. It routes to the `hermes-guide` plugin's
`diagnosing-*` skills when that plugin is installed — and tells the user where to install
it when it is not.

### 0. Preflight

Run `hermes doctor` once (bounded — 60s) and record its output. A passing doctor is one
data point, not a proof of health — if the reported runtime symptom persists (gateway,
TUI, MCP, cron, voice, or other scope), continue to step 1.

### 1. If `hermes-guide` is installed (and enabled)

Check the plugin is enabled (`hermes plugins list` shows `enabled`). Load
`hermes-guide:start` first. It routes to `hermes guide` and the correct `diagnosing-*`
playbook once the tap is present.

### 2. If `hermes-guide` is not installed

Ask the user to install `iap/hermes-guide` (`hermes plugins install iap/hermes-guide --enable`,
`requires_hermes >=0.21`), plus its tap for the `diagnosing-*` playbooks.

### 3. Stay in scope

- Only hand off after the report shows a host-level symptom that survives `hermes doctor`.
- Ownership test: ask whether the defect reproduces with pstack disabled.
- If a diagnosis identifies a pstack-side defect, file it here (`iap/pstack-hermes`).
- Hermes host defects that reproduce with pstack disabled belong to `NousResearch/hermes-agent`.
