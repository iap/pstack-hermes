---
name: sharpen
description: "Make a task deeper, not bigger, then rewrite the prompt: name what a top professional would do, the rawest material to start from, the methods and tools, and what independent signal proves the result. Use for sharpening a task or prompt before starting work."
disable-model-invocation: true
---

# Sharpen

The user wants a deeper version of the task, not a bigger one. Do four things
before rewriting it:

1. Say what a top professional in this field would do here that the user is
   not asking for.
2. Name the rawest material that professional would start from, instead of
   what has already been digested for the user.
3. Name the specific methods and tools they would use.
4. Say what, other than the agent or the user, would show the result is right.

Then rewrite the prompt to ask for exactly that.

The rewritten prompt asks the agent to prototype any choice an experiment can
settle and to recommend an option from what it observed. Leave product or
preference choices that no experiment can settle for the user to make.
