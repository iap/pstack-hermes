---
name: principle-explain-the-number
description: "Apply before you measure, and before you trust, report, or act on a measured number (speedup, regression, throughput, latency, eval result). Find the limiter and rule out that it measured something other than the work you think."
disable-model-invocation: true
---

# Explain the Number

Write the decision before you run. Name the result that would change it, and the noise floor. Stop when the run-to-run spread is larger than the effect.

**Why:** A number without its limiter and spread is a story, not a measurement. Acting on it costs more than the run that would have explained it.

Ask "why not double?" For a performance number, name the resource or code path that bounds the result, from a profile or counters taken during a run. For an eval result, name the capability or failure mode that bounds the score, and rule out saturation, trial/model variance, and a scenario that does not matter. A guess from reading the code is not a limiter.

List what else the number could be measuring - errors, skipped or cached work, code that never ran, an untuned side, noise, a piece too small to matter - and rule out each one with evidence.

Keep the run count, the spread, and the limiter with the number.
