---
name: create-formal-verification-skill
description: "Generate a project-local skill that formally verifies the code where a bug costs the most and tests reach the least, in any language, with whichever verifier fits. Use for model-checking a race, proving an invariant, or when concurrency, retries, state machines, parsers, or unsafe code need more than tests."
disable-model-invocation: true
---

# Create a formal verification skill

A test checks the cases someone thought to write. Formal verification checks every case in a stated scope. This skill finds the highest-value target in a repo, verifies one property, and leaves a project-local skill so the next agent can rerun and trust it.

The user must be able to trust the result and act on it without learning the verification language.

## 1. Choose the target from the code

Answer from the codebase; ask the user only what cannot be observed. Honor a user-named area or bug.

Target a promise the code makes where a break harms users and tests rarely reach the breaking case. Pick the strongest target, not the easiest one to verify.

## 2. Let the question choose the tool

Pick the lowest-cost tool that can answer the question, and say why:

- **Event ordering, concurrency, retries, protocols, or a state machine:** a model checker over a small design. TLA+ is the default when available; Alloy, SPIN, or a similar checker also fit.
- **Whole-code behavior such as memory safety, overflow, or data-structure invariants:** a verifier that runs on the real code (for example an SMT-backed verifier, bounded model checker, or ownership/type-based checker for the language).
- **Unbounded properties or rich data invariants:** a proof assistant or an SMT-backed proof, if the repo can carry the toolchain.
- **No verifier fits the language or install cost is unacceptable:** test the real code with generated inputs or property-based tests. Never substitute a hand model of the function for the code and call it proof.

Prefer a tool the repo already uses. If a toolchain is absent, say so, offer the install, and degrade honestly to the strongest runnable fallback. Toolchains are optional; a missing prover must not turn into a fake pass.

If the repo has a statechart or diagram skill, use it to read the design. Otherwise a small states-and-transitions table is enough. Do not copy another skill's commands or paths.

## 3. What makes the result good

- **True to the code.** Every model or proof part maps to a file and line an agent can open. Atomic steps match the code. Names come from the repo.
- **Able to fail.** A check you have never seen fail proves nothing. Break the property on purpose (remove a guard, reorder a step) and watch it fail.
- **Findings stay findings.** Report counterexamples in the code's terms. Do not weaken the property or model until it passes, and do not change product code unless the user asks.
- **Honest about scope.** State bounds, assumptions, and exclusions. A pass covers the model or the bound, not the whole system.
- **Readable without the tool.** One plain sentence for the property and one for the harm. A counterexample is a short code-worded sequence, not a raw solver dump.
- **Cheap to rerun.** One command, a reproducible tool version, and a short runtime.
- **Kept in step with the code.** Record the covered files and functions and the commit they were checked against; flag when covered code changes later.

## 4. Generate the verify skill

Write `verify-<project>-<area>-formal/SKILL.md` under the harness skills directory (`$HERMES_HOME/skills/`; on Windows the default is `%LOCALAPPDATA%\hermes\skills\`), using the project's identity in the name so two repos that verify the same area do not overwrite each other. If that skill already exists, read and update it rather than replacing it blindly. Use `skill_manage` only for local or tap skills, never a stock plugin skill.

Give it frontmatter (`name` matching the directory and a description naming the area and when to use it) and these sections, grounded in the real repo with no placeholders:

- **Scope:** the promise, the harm, the covered files/functions, assumptions, bounds, and exclusions.
- **Toolchain / Doctor:** exact tool and version, install check, one read-only readiness check, and the fallback when absent.
- **Model or spec:** where it lives, how each part maps to code, and every assumption or axiom (an unexplained axiom is a finding).
- **Run:** the exact command, timeout, and resource limits.
- **Evidence:** what to capture and where: command, tool version, exit code, solver stats, admits/axioms/assumes, bounds, and the counterexample trace on failure.
- **Interpret:** how to tell a real bug from a modeling error, and what to do for each.
- **Cleanup:** remove only instances and scratch state this run created; never kill by process name. Evidence survives cleanup.
- **Coverage record:** a credential-free repository identity this verifier belongs to (remote URL with userinfo, query, and fragment stripped - never write a token-bearing URL into a skill file; if it cannot be safely sanitized, use the canonical repo root path), covered paths, the checked commit, and how to tell when the record is stale.

Reuse the operational standards in `create-verification-skill` for evidence, cleanup, and helpers, but do not force its app-launch/drive sections onto a proof.

## 5. Prove it before handoff

Follow the generated skill as the next agent would, on a scratch change that breaks the property **in the artifact the verifier actually consumes**. For a standalone model or proof, demonstrate the expected violation in that model/proof and state explicitly that this does not validate conformance of the implementation. For a real-code checker or the generated-input fallback, run against an isolated implementation change. Capture the expected violation, not merely a nonzero exit, then revert and compare with the recorded baseline. Require a pass only when the baseline originally passed; if the baseline already has a real counterexample, record it and keep it as a finding rather than weakening the check to get green.

If the toolchain is unavailable, run the fallback end to end and record exactly what was not verified. A verify skill that was never run is a draft, not a deliverable. If it misses the expected violation, fix the skill or the verification, not the scratch change.

## 6. Hand off

Report what was verified, the tool and why, the bounds, the findings in plain words, how to run it, and what it does not cover. Suggest a second target only if it is close. If the generated skill has a feature map, point the user at `maintain-verification-skill` for upkeep. For formal-verification upkeep after later code changes, point at `maintain-formal-verification-skill` (`pstack:maintain-formal-verification-skill` on plugin installs); otherwise keep the coverage record and sync commit in the generated skill.
