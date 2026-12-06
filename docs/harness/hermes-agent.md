# Hermes Agent Harness

Consolidated harness documentation for the pstack-hermes package. This file is the
long-form repo reference merged from the former `hermes-vocabulary` and
`hermes-troubleshooting` skills. The packaged runtime entry point is
`skills/hermes-agent/SKILL.md` (loadable after install); this doc carries the
full text for contributors.

## Part 1: Hermes Vocabulary

The canonical Cursor-to-hermes mapping table lives in
[`docs/hermes-vocabulary.md`](../hermes-vocabulary.md) — the single mapping home.
This harness does not copy that table; follow the link so the copies cannot drift.

Summary of the redirect (canonical wording wins):

- Delegation: `delegate_task` (background delegation stays `delegate_task`).
- Questions to the user: `clarify`.
- History: `session_search`.
- Recurring wake: `hermes cron`.
- Goals: `goal.md` in the agent store, or the `/goal` command (with
  `/subgoal` for extra criteria).
- Bot control surface: `hermesbot`.
- Skill creation: `skill_manage` on local/tap skills only.
- Model panel: `setup-pstack` writes it; resolve its location from the `Path`
  reported by `hermes profile show` for the chosen profile (never by appending
  to `HERMES_HOME`). The package ships `config/models.json` as a reference
  panel; without a user panel, workflow skills leave `model` unset and use
  the effective delegation model.

Tool names: `search_files` for glob/grep-style searches, `read_file` for reads.

### User-typed aliases

Bare `subagent` and `agent swarm` are user ways of asking for delegation, not banned
constructs. Redirect them to `delegate_task` (or the **swarm** skill for fan-out:
`/swarm` when the skills dir is in `skills.external_dirs`, else `skill_view` id
`agent-plugin-pstack-<digest>:swarm`, where `<digest>` is the first 8 hex digits of
the sha256 of the plugin key; both the `pstack` slug and `<digest>` follow the
plugin key (normally the install directory name), so use the registered namespace
if the directory is renamed); the
packaged `hermes-agent` skill teaches this redirect.

### Enforcement state

Vocabulary bans are reverted: `DELEGATION_VOCAB_BANS` and `TRANSCRIPT_VOCAB_BANS`
in `tools/bans.py` are empty. The `--vocab-only` scanner flag therefore checks an
empty list (permanent no-op for vocabulary); the full scanner gate still enforces
the security bans. `tools/validate.py` `HERMES_ADAPTATION_BANS` (adaptation
contract) and the Phase-1 T9 token checks (short Cursor-token list in shipped
skill Markdown) remain in force.

### How to use

Load the packaged `hermes-agent` skill *before* translating a request. Answer in
hermes terms; if the user's term matches a Cursor alias, correct it once and use
the hermes term for the rest of the turn.

## Part 2: Hermes Troubleshooting

This section does **not** diagnose Hermes itself. It routes to the `hermes-guide`
plugin's `diagnosing-*` skills when that plugin is installed — and tells the user
where to install it when it is not.

### 0. Preflight

Run `hermes doctor` once (bounded — 60s) and record its output. A passing doctor is one
data point, not a proof of health — if the reported runtime symptom persists (gateway,
TUI, MCP, cron, voice, or other scope), continue to step 1. If `hermes doctor` fails or
times out, ask the user to confirm / re-run it, and route from the reported symptom
alone — do not keep re-running the same command through the local terminal without stdin.

### 1. If `hermes-guide` is installed (and enabled)

Check the plugin is enabled (`hermes plugins list` shows `enabled`). A catalog install
leaves it disabled until `hermes plugins enable hermes-guide`; in that disabled state
`hermes-guide:start` and `hermes guide` are unavailable, so ask the user to enable the
plugin before routing. The plugin registers exactly one router skill —
`hermes-guide:start` (in `.hermes/plugins/hermes-guide/plugin-skills/start/SKILL.md`).
Its `diagnosing-*` playbooks live in the separate tap, not in that plugin file. Load
`hermes-guide:start` first (via `skill_view` id `agent-plugin-hermes-guide-<digest>:start`,
or `/hermes-guide:start` in a live session). It routes to `hermes guide` and the correct
`diagnosing-*` playbook once the tap is present. To make a playbook loadable: after
`hermes skills tap add iap/hermes-guide`, also run `hermes skills install
iap/hermes-guide/skills/diagnosing-triage` (and the selected symptom-specific
`diagnosing-*` skill). Adding the tap alone does not install the playbooks.

Headless (`hermes -z` / one-shot): name the target skill explicitly, e.g.
`hermes -z "Use the diagnosing-path skill: …"` — skill auto-discovery does not fire there.

### 2. If `hermes-guide` is not installed

Ask the user to install `iap/hermes-guide` (`hermes plugins install iap/hermes-guide --enable`,
`requires_hermes >=0.21`), plus its tap for the `diagnosing-*` playbooks
(`hermes skills tap add iap/hermes-guide`, then `hermes skills install
iap/hermes-guide/skills/diagnosing-triage` and the selected symptom-specific skill —
adding the tap alone does not install playbooks; see §1). `hermes guide` is a Guide
plugin command too, so do not suggest it until the plugin is installed and enabled.
Do not copy the 22 diagnosing skills into this package — the plugin is the source of truth.

### 3. Stay in scope

- Only hand off after the report shows a host-level symptom that survives `hermes doctor`,
  or `hermes guide` reports `broken`/`unknown`. Returning to poteto-mode routing while
  the symptom still reproduces is a mis-triage.
- Ownership test: ask whether the defect reproduces with pstack disabled. If it still does
  (scanner, loader, manifest, scheduler, gateway, CLI handling of valid plugin input),
  it belongs upstream (`NousResearch/hermes-agent`) even though it surfaced only while
  this plugin was installed. If it does not, file it here (`iap/pstack-hermes`).
- If a diagnosis identifies a pstack-side defect (banned construct, missing skill, panel
  mismatch), file it here (`iap/pstack-hermes`) — not upstream. Hermes host defects that
  reproduce with pstack disabled belong to `NousResearch/hermes-agent`.
