# Ownership and post attribution

`CODEOWNERS` declares who owns the tree; the footer declares which agent posted
on the owner's behalf. One owner, many agent sessions.

## CODEOWNERS

`.github/CODEOWNERS` holds `* @iap` - a single maintainer owns every path. Last
matching pattern wins, so add a narrower line only when a second owner appears.

What it can and cannot express:

- CAN: map path patterns to GitHub users, teams with write access, or
  account-linked emails. Owners are auto-requested for review on PRs that touch
  their paths (not drafts).
- CANNOT: name an agent, bot, or operating system as an owner. "The agent works
  under @iap" is a posting convention, not a CODEOWNERS feature.

Code-owner review stays OFF (`require_code_owner_review=false` in the `Master`
ruleset): with a sole owner it would require the owner to approve their own PRs,
which GitHub does not count.

## Post attribution footer

Every issue, pull request, comment, or review posted on the codeowner's behalf
ends with one footer line:

```html
<sub>Posted by: {platform} ({os}) on behalf of @iap</sub>
```

- `{platform}` - the agent platform, short name, no version or build number:
  `Hermes`.
- `{os}` - the operating system, short name, no version or number: `macOS`,
  `Windows`, `Linux`.

Examples:

```html
<sub>Posted by: Hermes (macOS) on behalf of @iap</sub>
<sub>Posted by: Hermes (Windows) on behalf of @iap</sub>
<sub>Posted by: Hermes (Linux) on behalf of @iap</sub>
```

Rules:

- Append it once, at the end, after the body - never as a heading or subject.
- Use the real OS name; never a version string (`macOS 12.7.6`) and never the
  literal words "OS without version".
- It is post metadata only: it never edits `LICENSE`, `NOTICE.md`, or the
  scanner exclusions (see [dev-ops.md](dev-ops.md)).
