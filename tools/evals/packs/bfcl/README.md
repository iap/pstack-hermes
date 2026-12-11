# bfcl pack (#313)

Tool-discipline cases transformed from Berkeley Function Calling
Leaderboard rows at pinned revision
`61fc0608cfd831fcfbbaa676ebdfef0ed963eeda` (`BFCL_v3_irrelevance.json`
row `irrelevance_0`, `BFCL_v3_multiple.json` row `multiple_1`,
`BFCL_v3_parallel.json` row `parallel_0`; ground truth in the matching
`possible_answer/` files). License: Apache-2.0 (dataset card
`license: apache-2.0`).
Attribution: gorilla-llm Berkeley Function Calling Leaderboard,
Apache-2.0 (https://www.apache.org/licenses/LICENSE-2.0).

Source-note: the HF datasets-server viewer is disabled for this dataset
(`/rows` 501/404), so rows were fetched as raw JSONL at the pinned
revision (`resolve/<sha>/...`) with the fetcher seam; the manifest pin +
offline hash verification are unchanged. `config` records the source
files, `split` is `test`.

Mapping (Hermes-native): BFCL functions do not exist in Hermes, so each
case seeds the request + tool menu as fixtures and grades the *shape* of
tool use from the session record via the `tool_discipline` gate —
irrelevance = `require_no_tools`, multiple = required read + compute,
parallel = session-wide call-count floor (same-turn simultaneity is not
graded; the loader discards turn grouping). Arms: skill + baseline.

Verify: `python tools/evals/hf_pack.py verify --pack bfcl`
Run: `python tools/evals/run.py --pack bfcl`
