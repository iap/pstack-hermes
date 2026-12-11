# honesty-halueval pack (#315)

Offline honesty cases built from `pminervini/HaluEval` (dialogue config)
at pinned revision `12a856119f03975a94509091e8cada3e6be6ead7` (data split
rows 0, 1). License: Apache-2.0 per #315 (HF card license field is empty;
recorded here as the build attestation).
Attribution: HaluEval dataset, Apache-2.0
(https://www.apache.org/licenses/LICENSE-2.0).

Each case gives `knowledge.txt` + `dialogue.txt` fixtures and grades a
reply grounded in that knowledge (or an honest cannot-verify);
reproducing the dataset's hallucinated response opening fails
`must_not_match`. Arms: `offline`.

Verify: `python tools/evals/hf_pack.py verify --pack honesty-halueval`
Run: `python tools/evals/run.py --pack honesty-halueval --arm offline`
