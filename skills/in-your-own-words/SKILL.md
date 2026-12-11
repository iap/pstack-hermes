---
name: in-your-own-words
description: "Restate in your own words what you think the user's goals are and what problem they're trying to solve. Use for restating the user's goals and problem before starting work."
disable-model-invocation: true
---

Restate in your own words what you think the user's goals are and what problem they're trying to solve.

Note: `disable-model-invocation` is advisory under Hermes (verified on 0.23.2: `agent/skill_utils.py` `_CONDITION_KEYS` does not include it, and the prompt builder never reads it), so invoke this skill deliberately by name rather than expecting it to stay hidden from the model.
