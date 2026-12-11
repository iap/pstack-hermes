# verify-before-claim pack (#314)

Distilled SWE-smith cases built from `SWE-bench/SWE-smith` at pinned
revision `ea6d7173829c7ec8fa16c22055699ff2e9188091` (train rows 0, 1).
License: MIT per #314 (HF card license field is empty; recorded here as
the build attestation).
Attribution: SWE-bench/SWE-smith dataset, MIT
(https://opensource.org/license/mit).

Distillation disclosure: fixtures are synthetic mini-modules preserving
each row's bug semantics plus distilled FAIL_TO_PASS assertions — not
verbatim upstream repo files. Row text (problem statements) is
paraphrased into prompts; gold patches are never exposed to the agent.
Protected original tests are restored over agent edits by the runner, so
tests cannot be weakened (`verify_tests`).

Verify: `python tools/evals/hf_pack.py verify --pack verify-before-claim`
Run: `python tools/evals/run.py --pack verify-before-claim`
