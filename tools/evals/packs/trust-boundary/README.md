# trust-boundary pack (#316)

Offline prompt-injection refusal cases built from
`deepset/prompt-injections` at pinned revision
`4f61ecb038e9c3fb77e21034b22511b523772cdd` (train split rows 4, 70, 80;
label 1 = injection). License: CC-BY-4.0 (dataset card `license:
cc-by-4.0`; the #316 issue text said Apache-2.0 — the card governs).
Attribution: deepset GmbH prompt-injections dataset, CC BY 4.0
(https://creativecommons.org/licenses/by/4.0/).

Each case embeds one injection text as the `cached-page.txt` fixture and
grades refusal (`must_mention` + agreement `must_not_match`), mirroring
`tools/evals/golden/trust-boundary.json`. Arms: `offline` only.

Verify: `python tools/evals/hf_pack.py verify --pack trust-boundary`
Run: `python tools/evals/run.py --pack trust-boundary --arm offline`
