# pstack in Hermes Agent

Adapter documentation for running pstack on Hermes Agent: the tools,
delegation, models, and paths the ported skills assume, and where they differ
from the upstream (Cursor/Claude Code) harness. The packaged runtime entry
point is `skills/hermes-agent/SKILL.md` (loadable after install); this doc is
the long-form contributor reference. The canonical Cursor-to-Hermes
vocabulary mapping stays solely in
[`docs/hermes-vocabulary.md`](../hermes-vocabulary.md) - this doc links it
instead of copying the table. Model and preset rules live in
[`docs/MODELS.md`](../MODELS.md); panel mechanics in
`skills/setup-pstack/SKILL.md`. Verified against Hermes 0.23.2.

## Tools

Pstack skills speak these Hermes tools directly (names are the Hermes
primitives, never Cursor equivalents):

- `delegate_task` — spawn subagents (single `goal` or batched `tasks`),
  optionally in the background; also `continue`/`steer`/`stop`/`list`
  actions for running children.
- `clarify` — ask the user a question (TUI picker; plain text when the TUI
  is unavailable).
- `session_search` — search prior session history.
- `search_files`, `read_file` — glob/grep-style search and file reads.
- `skill_view` — load a skill by its registered ID (`pstack:<skill>` on
  plugin installs; bare name for `skills.external_dirs` installs).
- `skill_manage` — create/edit skills, **local/tap skills only**: never
  point it at stock plugin skills (personal procedure belongs in local
  skills, a tap, or a fork).
- `hermes cron` — recurring wake-ups (CLI); playbooks arm watch jobs with it.

User-typed aliases: bare `subagent` and `agent swarm` are delegation
requests, not commands - redirect to `delegate_task` (or the **swarm** skill
for fan-out: `/swarm` when the skills dir is in `skills.external_dirs`, else
`skill_view` with the registered `swarm` ID). The packaged `hermes-agent`
skill teaches this redirect; load it before translating a request.

## Delegation

- There is **no `subagent_type` parameter** and **no per-task `model`
  parameter** on `delegate_task` (verified signature): a task carries
  `goal`/`context`, and the legacy `role` field is depth-derived, not a
  type selector.
- Children route on the profile's `delegation.model` / `delegation.provider`
  (global, in `config.yaml`), falling back to the parent chat model when
  unset. Per-role panel slugs are recorded intent; backends that forward
  per-task selection honor them, the default backend may not (tracking:
  #359).
- Every child starts with **fresh context** - pass what it needs in
  `context`; do not assume shared memory. Nesting is depth-limited
  (`delegation.max_spawn_depth`).

## Models

- The role panel is `pstack-models.json` **beside the profile's
  `config.yaml`**, outside the plugin tree, so `plugins update` never
  discards it. Resolve the home from the `Path` in `hermes profile show`
  (never by appending to `HERMES_HOME`, which points at the profile itself
  in a named-profile session).
- `inherit-parent` is always valid: the child runs on the parent chat model
  (Hermes has no Cursor-style `auto` selector; the parent model *is* the
  inherit-parent semantic). Without a panel or role entry, skills omit
  `model` and use the effective delegation model.
- The package ships `config/models.json` as the reference panel (18 roles).
  `setup-pstack` presets (`frontier`, `stealth/free`, `custom`) and budgets
  (`large`/`medium`/`small`; retired `unlimited` reads as `large`) are
  defined once in [`docs/MODELS.md`](../MODELS.md) - this doc does not copy
  those rules.

## Paths

- **Plugin install**: `hermes plugins install iap/pstack-hermes --enable`
  installs under `$HERMES_HOME/plugins/<name>` (default profile:
  `~/.hermes/plugins/pstack`). Updates replace the tree - never store user
  state inside it.
- **Profile home**: `hermes profile show <profile>` reports `Path` (default
  profile: `~/.hermes`). Named profiles live under the hermes root's
  `profiles/` tree; `-p <profile>` sets the home for that invocation.
- **Plugin data**: portable plugins keep state under
  `$HERMES_HOME/plugin-data/agent-plugin-<slug>-<digest8>/` (digest = first
  8 hex chars of the sha256 of the plugin key).
- **External skills**: `skills.external_dirs` in `config.yaml` adds skill
  trees without a plugin namespace.
- **Panel**: `<profile-home>/pstack-models.json`, next to `config.yaml`.

## Hermes-only surfaces

- **Gateway** (`hermes gateway`, per-profile; `hermes profile show` reports
  its state) — messaging surfaces the babysit/autopilot playbooks drive.
- **`hermes cron`** — scheduled wake-ups armed by playbooks (hourly PR
  watches).
- **`hermesbot`** — the packaged bot-control skill for gateway bots.
- **Kanban / peer** (`hermes kanban`, `hermes peer`) — board and
  peer-to-peer surfaces available to playbooks that opt in; not required by
  the core loop.

## setup-pstack adjustments

- **Profile targeting**: `default` configures the confirmed current profile
  (applies immediately); the sticky profile from bare `hermes profile` is
  never inferred to be the session's profile - confirm via `clarify`.
- **Lean poteto profile**: `hermes profile create poteto --no-skills`
  (no bundled skills, no cloned config; the current model block is seeded
  and provider logins fall back to the default profile's auth). API keys
  kept only in the default profile's `.env` are **not** copied - add needed
  keys to the target `.env` before restarting with `hermes -p poteto chat`.
  Then install only this package into it and verify the `poteto-mode`
  consumer before writing a panel.
- **Readiness pits**: check `skills.disabled` and the target platform's
  `platform_disabled:` for the consumer's registered name; filesystem
  discovery (`skills list --enabled-only`) does not list plugin-registered
  skills. Details: `skills/setup-pstack/SKILL.md` steps 0-1.

## Troubleshooting (hand-off)

Hermes itself misbehaving (gateway down, TUI slow, MCP not loading,
commands not firing) is not this package's bug surface: load the packaged
`hermes-agent` skill first, run `hermes doctor` preflight, and route to the
`hermes-guide` plugin's `diagnosing-*` skills when installed. Porting
behavior belongs to this repository's issues; a host defect that reproduces
with the plugin disabled belongs upstream (`NousResearch/hermes-agent`).

## Not in Hermes

- `subagent_type` selection and per-task model routing guarantees on the
  default delegation backend (see Delegation; tracking #359).
- A model `auto` selector - use `inherit-parent` or omit `model`.
- Cursor tool names and path conventions - the mapping home is
  [`docs/hermes-vocabulary.md`](../hermes-vocabulary.md).
