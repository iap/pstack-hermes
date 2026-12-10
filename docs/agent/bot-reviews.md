# Bot reviews (SSOT)

Single source of truth for the Qodo + CodeRabbit review gate on `iap/pstack-hermes`:
flow, gate, policy, and the operational commands that drive them. This file absorbed
the former `review-ops.md` (2026-12 consolidation) so policy and commands cannot drift
apart. `CONTRIBUTING.md` § "Bot review gate (pre-merge mandate)" is the
contributor-facing short form and must stay consistent with this file.

## Non-negotiables

1. **Verify before changing.** A finding is a claim, not a fact. Reproduce it
   against the current head. Bots are sometimes stale, wrong about the symptom,
   or right about the symptom and wrong about the fix.
2. **Fix the defect, not the gate.** Never silence a check to go green: no new
   `# noqa`, no broadened regex, no deleted/skipped test, no loosened assertion.
3. **Never resolve threads yourself.** Reply in-thread with evidence; the
   maintainer (or the bot) resolves.
4. **CodeRabbit clean is SHA-bound.** A CodeRabbit verdict on an older commit is
   not clean; compare its commit with the current `headRefOid` before believing
   it. Qodo's open-PR review is recorded at its own commit and is not treated as
   a current-head verdict.
5. **One writer per file** ([dev-ops.md](dev-ops.md)): delegated workers may
   read, triage, and verify in parallel; only the branch owner edits, rebases,
   and pushes.

## Bot order

1. **Qodo [bot]** reviews the open PR automatically (on open / reopen /
   ready-for-review). Do **not** trigger Qodo manually. Triage its findings
   first. A new head can also draw an automatic re-review - observed on PR #230
   at 18:16 UTC on `ffb8a85` after a push with no `@qodo` reply - so check every
   head for new findings. If such an automatic re-review is still unpublished on
   the new head, wait for it with the same bounded backoff as the initial review
   (cap ~15–20 min). Use the [Qodo polling procedure](#qodo-polling) to match
   its PR conversation comment's recorded SHA to `headRefOid`;
   on expiry without one, ledger `Qodo: no review on <head>`
   and proceed (fork PRs have no ledger: after the same wait, the maintainer
   passes `--allow-no-qodo-review` to `pr_merge_gate.py`), triaging any later
   finding before merge. The initial no-review timeout never waives findings
   that arrive later.
   Only a follow-up explicitly asking for a re-review (e.g. `@qodo fixed:` with a
   re-review request) opens the bounded wait for it as for the initial review
   (ledger it and proceed if it never arrives); dismissal replies
   (`@qodo false positive:` / `intentional:` / `rejected:`) never start a wait.
   At most two re-review cycles per head SHA; a further re-review request on that
   head escalates to the maintainer. Triage whatever Qodo raises the same way
   (same resolve-all gate) **before** requesting CodeRabbit - the CodeRabbit
   request follows the Qodo triage, never precedes it. Never treat a Qodo
   verdict as a current-head ship gate: that role belongs to CodeRabbit below.
2. **CodeRabbit** is manual (`.coderabbit.yaml` sets `auto_review.enabled: false`).
   Post exactly one CodeRabbit request per head SHA, and only after Bot 1 is
   drained on the current head: every Qodo finding on that head fixed or
   answered with evidence, with its re-review published and triaged (or the
   bounded wait expired and ledgered). The gate proves an early request by
   timestamps - a trigger between this head's push (GitHub head-update
   events when they exist, never the committer date) and its Qodo review
   (creation time, the sound bound for in-place edits). A ledgered timeout, or the fork
   `--allow-no-qodo-review` override, waives both missing coverage and a
   premature request; without either, both block. Findings that arrive
   later on the same head drain in the closure round (step 4 of the Round
   loop) - late arrival does not restart the sequence. Command choice,
   capacity check, and the single-retry exceptions are in
   [Trigger discipline](#trigger-discipline-anti-spam). Trigger rights are not
   configurable in `.coderabbit.yaml` (no such V2 key exists; verified
   against the schema): only repo collaborators can trigger usefully, agents
   post as the codeowner account, and the gate counts every trigger. Do not
   add invented keys.

## Bot-authored PRs (dependabot)

CodeRabbit skips PRs authored by a bot without an assigned review seat: its
"Review skipped" note asks an org admin to assign a seat to the bot. Until a
seat is assigned, re-requests and cooldowns cannot change that - do not spend
review cycles retrying. The merge gate still applies: a `skipping` CodeRabbit
check is never clean, and there is no waiver for bot PRs. After an org admin
assigns the bot a seat, a fresh review request is allowed. Otherwise the
remedy is to land the identical change in an ordinary (human-authored) PR from
a normal branch, run the full gate on it, then close the bot PR as superseded
with a pointer to the new PR.

Observed on #210/#211 (Nov 2026), superseded by #235.

## Gate (merge requires ALL)

- CodeRabbit clean on the **current head** (`commit.oid == headRefOid` when a review object exists; a clean `success` check from the `coderabbitai` app with zero unresolved threads counts when it does not).
- Every Qodo finding fixed or answered (with evidence).
- Every review thread resolved.
- CI green + local gates pass.
- CodeRabbit check is **not** `skipping` and not `pending`.

Green CI alone is insufficient. `skipping` = no verdict (not clean). `neutral` = not clean. `pending` = not clean.

Two distinct gates — do not confuse them:

- **Trigger gate (start the CodeRabbit review):** Qodo *resolved* — every Qodo
  finding is fixed or answered with evidence and dismissal triggers posted, and
  its review is on the current head. Apart from a cross-repo-conflict dismissal
  (open by design — see resolution mechanics), Bot-1 threads are closed before
  the CodeRabbit request.
- **Merge gate (ship):** ALL findings from both bots resolved — Bot 1 *and* Bot 2
  threads closed via their own triggers, CodeRabbit clean on the current head, CI
  green, local gates pass. A Qodo cross-repo-conflict dismissal is *answered* but
  stays open by Qodo's design; GitHub resolution (the maintainer's button /
  `resolveReviewThread`) closes that thread, satisfying the gate — until the
  maintainer resolves it, it stays an explicit open ledger item. If GitHub-side
  resolution is unavailable, escalate as an issue; do not merge around it.

## SHA-bound verdicts

A CodeRabbit verdict on an older commit is not clean. Compare `commit.oid` with
`headRefOid` before believing it. Qodo's open-PR review is recorded at its own
commit and is never treated as a current-head verdict.

## "No verdict" states (CodeRabbit)

- `skipping` - **no verdict, never clean.** Causes include: never requested, no
  reviewable files, a paused review, a missing bot seat, too many files, or an
  incremental review skipped. A request followed by `skipping` does not by
  itself prove rate limiting; read the request response and the check-run
  lifecycle. Recover once according to the cause: rate limiting -> check
  capacity, wait for the reported ETA, retry the appropriate command once;
  seat/installation -> retry once after the cause is fixed; no reviewable
  files -> do not retry (see the tree guard below). Exactly one retry per head
  SHA; a second skip escalates to the maintainer.
- `neutral` - rate-limited or reviewed nothing. Run `@coderabbitai rate limit`
  (free, does not consume a review) and use the ETA it reports; there is no
  fixed cooldown to assume. Record the ETA, wait, then trigger once. Do not
  re-trigger on the same head SHA without new commits, except the single retry
  after the reported ETA. A second `NEUTRAL` on the
  same head SHA escalates to the maintainer. The `gh` check bucket may still
  read `skipping`/`pending` while CodeRabbit is rate-limited; trust the request
  response over the bucket.
- `in_progress` that never moves — **paused**, not slow. After a run of new commits
  CodeRabbit posts a "Reviews paused" note and stops. Send `@coderabbitai resume`,
  then `@coderabbitai review`. A paused review never times out. Prefer fewer, larger
  fix pushes over one commit per finding. One `resume` + `review` pair per head SHA;
  a second consecutive pause on that same head SHA escalates to the maintainer,
  not another trigger.
  The threshold is CodeRabbit's `auto_pause_after_reviewed_commits`; this repo
  does not set it, so the vendor default applies. Its own pause notice and its
  published schema disagree on the key's nesting
  (`reviews.auto_pause_after_reviewed_commits` vs
  `reviews.auto_review.auto_pause_after_reviewed_commits`) - check the current
  schema before setting it. Hitting the threshold is a signal that the round is
  churning: prefer fewer, larger fix pushes over one commit per finding.
- **The "applicable only when automatic reviews are paused" note is boilerplate.**
  Every manual-command reply carries it, rate-limited replies included. A pause is
  real only when the check stays `in_progress` and the pause note is posted.
- **Automatic reviews are disabled in this repo** (`.coderabbit.yaml`
  `auto_review.enabled: false`), so a push never starts a review. A stuck
  `in_progress` check can still be a pause; follow the pause recovery above.
  Do not send `resume` unless the stuck `in_progress` state is actually observed.

Request budget: at most two review triggers per PR - one `full review` (the
first request, after Qodo's findings are drained) and one incremental `review`
after batched fixes (or for a pause recovery pair). After the second trigger,
never trigger again: reply in-thread with evidence, resolve every outstanding
thread, and merge when the gate is clean or on maintainer judgement. Sole
exception: a verified fix pushed after the cap leaves the head without a
verdict - stop and escalate; the maintainer may approve one additional
incremental review (after batching fixes and draining Bot 1 on that head) by
recording `Extra review approved on <head>` in the ledger. That approval
authorizes the request, never a merge around the gate. Bot 1
still auto-reviews every head, so fix pushes are never unreviewed. A
rate-limited request consumes no slot, so retry the **same** command once
after the reported ETA; a second rate-limit on the same head SHA escalates. A
second pause on the same head SHA also escalates to the maintainer instead of
another trigger. Do not re-send because a verdict is slow - that is noise, not
pressure. `tools/pr_merge_gate.py` blocks a PR whose answered `full review`
requests exceed one, or whose first request preceded Qodo's review of the
current head. Automatic approvals are enabled (`.coderabbit.yaml`): a clean
review approves itself once threads are resolved and pre-merge checks pass, so
after the final trigger the closure is replies + resolve, not re-triggers.

## Trigger discipline (anti-spam)

Requesting a review is not free: every `@coderabbitai review` / `full review`
counts as one review event against CodeRabbit's included-review limit. Follow
this order:

1. **Batch before trigger.** Fix all findings (or as many as possible) in one
   push. Do not trigger after each commit.
2. **Content guard, not just SHA.** Fetch the last CodeRabbit review's
   `commit.oid` from `latestReviews`. If it equals `headRefOid`, do not trigger,
   except the single rate-limit/cause-fixed retry.
   If the SHA differs but `git diff --quiet <reviewed-oid> HEAD` is clean (the
   tree is unchanged), do not trigger either: a signature-only amend or a
   merge-only head can return "No files to review" and leave the check
   `skipping`. Record that and escalate if a SHA-bound verdict is required.
3. **Capacity check.** Post `@coderabbitai rate limit` (free, no review consumed)
   before requesting. If no included review is available, record the ETA in the
   round ledger and wait. There is no fixed cooldown; use the reported ETA.
4. **Choose one command.** `full review` overrides configuration skips (draft,
   disabled auto-review) but not a rate limit, a missing seat, or no reviewable
   files.

   | Situation | Command |
   |---|---|
   | First pass on a new PR | `@coderabbitai full review` |
   | After rebase, force-push, or large accumulated diff | `@coderabbitai review` if a `full review` was already used, else `full review` |
   | Small fix push in the same round | `@coderabbitai review` |
   | No new content since the last reviewed commit/tree | none |
   | Rate-limited, reported ETA elapsed | retry the same command once (no slot consumed) |
   | `in_progress` paused | `@coderabbitai resume` then `@coderabbitai review` once |

5. **Wait for the verdict.** Never trigger while the check is `pending` or
   `in_progress`, or merely because it is slow - except the confirmed pause
   recovery pair in the table or the single rate-limit/cause-fixed retry.
   Confirm the verdict is current for the head
   (see [SHA check](#sha-check) below).
6. **Budget and escalation.** See the request budget above: at most two triggers
   per PR (one `full review`, one incremental `review`), then closure only.
   A second rate-limit or pause on the same head SHA escalates to the
   maintainer.

Known limits of the machine check (the rest stays human) - CodeRabbit rewrites
one check run per head, so triggers are inferred from comments:

- Only answered `full review` requests count against the budget: a
  rate-limited trigger or one that was never answered consumes no slot.
- A Qodo review that arrives after the documented timeout can look
  out-of-order retroactively; the ledger's `Qodo: no review` marker is the
  waiver.
- "Qodo resolved" beyond "Qodo reviewed the head" is a human judgement: Qodo
  edits one comment in place, so its resolution state is not machine-readable.
- Edited or deleted comments change the audit trail; the gate reads current
  bodies only.

## Round loop

1. Open PR; wait for Qodo's initial automatic review. Bounded wait only (poll with
   backoff, a few minutes to ~15–20 min): if it never arrives, ledger `Qodo: no review
   yet` and proceed — no findings means the gate is unaffected. Never wait
   indefinitely, and never trigger Qodo to force a review.
2. Triage every Qodo finding (matrix below). Fix valid ones; reply on the rest.
   Any re-review on the new head - automatic or explicitly requested - opens
   the same bounded wait; dismissal replies never do. Triage whatever it raises
   before step 3. At most two re-review
   cycles per head SHA; a further re-review request on that head escalates.
3. Request CodeRabbit on the current head after the capacity check
   (`full review` first pass / rebase / force-push / large diff; `review` for
   small fix push). Confirm the verdict is current for the head
   ([SHA check](#sha-check)).
4. Closure: drain both bots' remaining findings on the current head. Qodo
   re-reviews automatically on every new head, so a late Qodo review usually
   lands after CodeRabbit is already resolved - triage it here, in the same
   closure round, instead of restarting the sequence. Every round that fixes
   findings requires one CodeRabbit request after all fixes are pushed -
   within the two-trigger budget above; after the cap, escalate (or use the
   ledger-approved exception) instead of triggering. A
   new head starts the bounded Qodo wait again before step 3 (step 2); a
   late finding on the same head never re-opens it.
5. Merge only when all gate conditions hold.

Use the same [Qodo polling procedure](#qodo-polling) for initial reviews and
re-reviews. A missing PR review object does not mean Qodo has not posted;
its findings normally appear in PR conversation comments. Finish the bounded
wait when a current-head comment appears or the wait expires, recording the
outcome in the ledger. Any finding that arrives later still gates merge.

Wait for Qodo's initial review and CodeRabbit's current-head verdict - poll with
backoff. Do not assume clean because no comment arrived within an arbitrary
minute, and do not treat a pre-push "clean" comment as current. The Qodo wait is
bounded: after several backoff polls (~15–20 min) with no verdict, ledger `Qodo:
no review yet` and proceed; the verdict to actually wait for is CodeRabbit's, at
the current head.

## Triage matrix (adjudication)

| Situation | Action | Evidence in the reply |
|---|---|---|
| Valid, in scope | Minimal fix + test that fails before / passes after | commit SHA, `file:line`, test name, gate output |
| Valid, out of scope | Do not widen the PR; open an issue and link it | issue link + why out of scope |
| False positive | No code change; correct the bot | counter-evidence: code path, test, or contract quote |
| Already fixed | No code change | commit SHA + current diff hunk |
| Outdated hunk | Re-check against head; reply on current code | head SHA + current `file:line` |
| Duplicate | Point at the canonical thread | thread / comment link |
| Blocked / product decision | Stop and ask the maintainer | the conflict, the options, the contract clause |

A finding names a symptom; the "Recommended Fix" is advisory. Reproduce the symptom
first, then choose the smallest correct fix. Reject a recommendation that conflicts
with the contract (hand-editing generated output, reintroducing Cursor vocabulary,
adding a lint ignore) even when the symptom is real. If the symptom is real but the
recommendation is wrong, fix it differently and say so in the reply.

## Reply format

Reply in the bot's thread, not as a standalone post. Start with the head SHA you
verified against, then:

- **What** - `file:line` + a short quote of the finding.
- **Why** - the reason tied to the contract, diff, or outdated hunk.
- **Evidence** - commit SHA, test name, gate output, or counterexample.
- **Verification** - commands run; state honest `not run` + cause if blocked.

Open with `<sha>: <verdict>` - `accepted` / `rejected` / `already fixed` /
`out of scope` - then the mechanism and the evidence. SHA first is not a
courtesy to the reviewer; it keeps a verdict SHA-bound per the round loop. No
preamble before either. Avoid generic phrases such as "already discussed" with
nothing behind them. If a reply cannot be posted, report that limitation
instead of claiming it landed.

Tone is part of the format, not decoration:

- **No thanks.** Never "thank you", "thanks", "great catch", "good find", or a
  thank-you mention of the bot. A finding is a claim to adjudicate, not a gift.
- **No emoji, no encouragement, no hedging.** Terse, technical, declarative.
  The reader is deciding whether to merge.
- **Address the claim, not the author.** "The classifier counted
  `import-failed` as available" beats "you are right that this is subtle".

```
Wrong   <sha> - thank you, this was a real contract mismatch.
Right   <sha>: accepted. main counted import-failed as available, so a loader
        that never ran was reported as exit 2. Fixed by a three-way
        loader_state; 14 tests cover the matrix.
```

## Thread resolution mechanics (why a reply alone is not enough)

Bots do **not** auto-resolve on a plain evidence reply. Each bot has its own
trigger; missing it leaves the thread open, which blocks the merge gate.

| Bot | To dismiss a finding | Trigger | Auto-resolves thread? |
|---|---|---|---|
| Qodo | Address it explicitly in plain language: `@qodo <reason>` (e.g. `@qodo false positive: ...`, `@qodo this is intentional: ...`) | Plain language at the start of the reply | Yes — Qodo classifies the dismissal (chat labels observed 2026-11-05 from Qodo's chat doc: False positive / Rejected / Deferred / Intentional; portal may show Fix later / Not specified), strikethroughs the finding, and, for ordinary findings, resolves + collapses the thread. Exception: when a cross-repo conflict is dismissed because its relationship is wrong or outdated, Qodo keeps the thread open so the relationship link remains visible. If no label is accepted, rephrase in plain language; escalate as open issue if still unresolved |
| CodeRabbit | Reply with evidence, then post `@coderabbitai resolve` as a **whole comment** (no other text) — as a reply in the thread it resolves only that thread; as a top-level PR comment it resolves **all** CodeRabbit threads on the PR | `@coderabbitai resolve` (whole comment) | Yes — per-thread when posted as a reply; all threads at once when posted top-level. `@coderabbitai approve` resolves all + submits approval (automatic approvals are enabled; a clean review also approves itself). Both must be whole comments. Caution: with automatic approvals enabled, top-level `resolve`/`approve` can also submit an approval once its conditions hold - verify the current-head verdict and pre-merge checks first, prefer in-thread `resolve` for routine cleanup, and never treat an approval as a substitute for the merge gate |
| GitHub (outdated) | When a push moves the lines, GitHub marks the thread `outdated` | "Resolve conversation" button / `resolvePullRequestReviewThread` GraphQL | Manual (maintainer or bot) |

Rules:
- An untagged reply (no `@qodo` / no `@coderabbitai resolve`) is treated as
  reviewer discussion: the bot does **not** act and the thread stays open. This is
  the #1 reason "replying in the bot chat didn't work".
- For CodeRabbit, `@coderabbitai resolve` must be the **entire comment** (no other
  text). Posted as a reply in a CodeRabbit review thread it resolves **only that
  thread**; posted as a top-level PR comment it resolves **all** CodeRabbit
  threads on the PR at once. The "whole comment" rule is the trigger — mixing it
  with evidence text makes CodeRabbit treat the whole thing as chat and skip the
  resolve. Use it only after every CodeRabbit finding is fixed or answered.
- For Qodo, address it in **every** follow-up message in the thread, including
  re-reviews (`@qodo I pushed fixes, can you review again?`). A re-review can
  raise new findings — triage them the same way, in the same resolve-all gate.
- Outdated threads (lines changed by a later commit) no longer describe current
  code. A commit mismatch identifies staleness but is not a prerequisite for
  confirming whether the finding applies — compare the finding against the code
  at `headRefOid`. Resolve them only after confirming on the thread that the
  finding does **not** apply to the current head; then ask the maintainer to use
  the "Resolve conversation" button / `resolveReviewThread`. Do not resolve a
  substantive finding this way, and do not resolve merely because the lines moved.

## Cross-check before merge (anti-double-reply)

Before merging, verify each finding has **exactly one** in-thread reply with
evidence. Common failure modes:

1. **Double reply** - evidence posted both in-thread and as a standalone PR
   comment. Keep evidence in the thread only; delete/retract the standalone one.
2. **Untagged reply** - reply posted without `@qodo`/`@coderabbitai resolve`;
   bot never acted; thread still open. Fix by re-posting the trigger correctly.
3. **Stale verdict** - bot's reviewed commit != `headRefOid`; re-request on
   the current head.
4. **Outdated but unresolved** - thread marked outdated; resolve via the button
   (above) so it stops blocking the gate.

If a bot still does not mark a thread resolved after the correct trigger is used
(verified against the docs above), treat it as an open research item: capture the
PR/thread URL, the exact trigger used, and the bot's response (or silence), and
file an issue for deep research rather than merging around it.

## Loop budget and escalation

- Three rounds per bot with no new information → stop and ask the maintainer.
- Contradictory demands (bot A wants X, bot B wants not-X) → the contract
  decides; escalate rather than oscillate.
- A bot re-raising a resolved root cause on a new SHA → reply with the prior SHA
  and fix; do not re-fix.
- Never merge to escape the loop.

## Common false pressures

| Bot nudge | Contract response |
|---|---|
| Hand-edit `skills/` / `config/` / package README outside the task scope | Land the edit as its own scoped change (surfaces are hand-written source since #156) |
| Reintroduce Cursor tool names | Banned — use Hermes vocabulary |
| Clean up / modernize attribution or re-add excluded `benny` / `make-bot-ui` | Leave as-is (scanner / publisher contract) |
| Implement GitLab stack provider because docs mention `glab` | Halted |
| Treat missing Graphite as a hard CI/product failure | GitHub fallback is intentional |
| Mutate installed stock skills via learning / `skill_manage` | Forbidden as durable source of truth |
| Broaden a check or add `# noqa` | Fix the input, not the gate |
| Bump an action/dependency or reformat "while here" | Separate PR — keep the diff scoped |

## Tooling

Prefer **GraphQL**: it is the only source for thread IDs, resolution state,
outdated hunks, and the reviewed SHA. Use **REST** only as a fallback.

Examples are POSIX shell. On PowerShell, `--paginate` cannot be combined with
`--input`; run these in Git Bash, or drop `--paginate` and pass the cursor
explicitly. Non-paginated calls can use `--input <file>` (UTF-8, no BOM).

Set the PR under review once; every command below uses these:

```sh
OWNER=$(gh repo view --json owner -q .owner.login)
REPO=$(gh repo view --json name -q .name)
PR=$(gh pr view --json number -q .number)   # run on the PR branch
```

List every review thread, paginated (`gh api` follows `$endCursor`):

```sh
gh api graphql --paginate --slurp -f query='
query($owner:String!,$repo:String!,$pr:Int!,$endCursor:String){
  repository(owner:$owner,name:$repo){
    pullRequest(number:$pr){
      headRefOid
      reviewThreads(first:100,after:$endCursor){
        pageInfo{hasNextPage endCursor}
        nodes{
          id isResolved isOutdated path line subjectType
          comments(first:1){nodes{
            databaseId author{login} commit{oid} originalCommit{oid} body
          }}
        }
      }
    }
  }
}' -F owner="$OWNER" -F repo="$REPO" -F pr="$PR"
```

`--slurp` returns one object per page; inspect all of them. Without
`--paginate`, pass the previous page's `endCursor` as `-F endCursor=...` and
stop when `hasNextPage` is false.

Bot verdicts carry their reviewed commit too:

```sh
gh api graphql -f query='
query($owner:String!,$repo:String!,$pr:Int!){
  repository(owner:$owner,name:$repo){
    pullRequest(number:$pr){
      headRefOid
      latestReviews(first:100){nodes{author{login} state commit{oid} submittedAt}}
    }
  }
}' -F owner="$OWNER" -F repo="$REPO" -F pr="$PR"
```

`latestReviews` returns the latest review per author, so a current bot verdict
cannot be pushed out of the window by later reviews from someone else.

**SHA check.** A CodeRabbit review thread is current only when its
`commit.oid` equals `headRefOid`. A review verdict is current in three cases:
its review object sits on the head; its review object sits on an ancestor and
the head's own CodeRabbit check is a real `success`; or no review object exists
but a real `success` check from the `coderabbitai` app on the head has zero
unresolved threads. Any other `commit.oid` (or an `originalCommit.oid` behind
the head) is stale and is not clean. Qodo's open-PR review is recorded at its
own commit and is not a current-head verdict.
Re-request CodeRabbit on the new head; never post a Qodo trigger in the
automatic setup.

Reply in the same thread:

```sh
gh api graphql -f query='
mutation($tid:ID!,$body:String!){
  addPullRequestReviewThreadReply(
    input:{pullRequestReviewThreadId:$tid,body:$body}
  ){comment{id url}}
}' -f tid=PRRT_... -f body='...'
```

REST fallback (list and reply; **no resolution state**):

```sh
gh api "repos/$OWNER/$REPO/pulls/$PR/comments" --paginate \
  --jq '.[] | {id,path,line,in_reply_to_id,commit_id,user:.user.login}'

gh api --method POST "repos/$OWNER/$REPO/pulls/$PR/comments" \
  -f body='...' -F in_reply_to=<numeric comment id>
```

The numeric id is `comments.nodes[].databaseId` from GraphQL (or `id` in REST).
Resolution is GraphQL-only. If GraphQL is unavailable, report "cannot certify
clean" instead of merging.

Checks and merge state:

```sh
gh pr view "$PR" --json headRefOid,mergeStateStatus,statusCheckRollup
gh pr checks "$PR"
```

CodeRabbit check state for the head (paginated, so a run on a later page is not
missed):

```sh
gh api --paginate "repos/$OWNER/$REPO/commits/$(gh pr view "$PR" --json headRefOid -q .headRefOid)/check-runs?per_page=100" \
  --jq '.check_runs[] | select((.name|test("CodeRabbit";"i")) or .app.slug == "coderabbitai") | {id, started_at, app: .app.slug, status, conclusion, title: .output.title, summary: .output.summary}'
```

A retry can leave several runs on one head: the newest run per app is the one
that counts (the merge gate orders by run id, then start time). A check merely
*named* CodeRabbit is not the bot's verdict - only the `coderabbitai` app slug is.

## Round ledger

Keep **one** PR comment updated per round: head SHA, bot verdict(s), open
findings, action (fix / reply / dismiss), status. It prevents re-triaging the
same root cause across rounds and gives the maintainer a merge checklist.
Write the triage rows (one per finding, `<bot> <file:line> — <verdict>:
<evidence>`) in the same round you triage the threads; the seeded template
row is a starting point, not a state to leave in place.

`.github/workflows/round-ledger.yml` maintains the **machine block** of this
comment automatically: head SHA, CI check rollup, CodeRabbit check bucket,
latest Qodo review timestamp + parsed commit, unresolved thread count. It runs
on `workflow_run` when the `ci` workflow completes on a pull request, plus
`workflow_dispatch` - `pull_request_target` is not used because every run of
that event in this repo failed at startup with zero jobs (issue #271). The
`workflow_run` job executes the base branch's copy of the file with the
write-capable base-repo token (no PR code is checked out or executed, same
contract as `labeler.yml`) and rewrites only the section between
`<!-- round-ledger:auto:start -->` and `<!-- round-ledger:auto:end -->`; the
triage rows below `<!-- round-ledger:manual -->` are preserved verbatim.
Pushes and fork PRs are skipped by the job guard. Bots post issue comments
rather than reviews, so after bot verdicts land a manual refresh is
`gh workflow run round-ledger.yml -f pr=<N>`. The triage verdicts
(fix / reply / dismiss) stay agent/maintainer-written - the workflow never
adjudicates findings. Its output is informational for humans, but
`tools/pr_merge_gate.py` checks that the ledger names the current head - refresh
it before merging.

## Qodo polling

For initial reviews and re-reviews, read all PR conversation comments, not only
`latestReviews`. With `OWNER`, `REPO`, and `PR` set as in [Tooling](#tooling):

```sh
gh pr view "$PR" --json headRefOid -q .headRefOid
gh api --paginate "repos/$OWNER/$REPO/issues/$PR/comments?per_page=100" \
  --jq '.[] | select(.user.login == "qodo-code-review[bot]" or .user.login == "qodo-code-review") | {id,created_at,updated_at,body}'
```

Read the full bodies, including any edited-in-place findings. Match the commit
links using `tools/pr_merge_gate.py`'s `QODO_COMMIT_RE`: a
`github.com/<owner>/<repo>/commit/<40-character-lowercase-hex-SHA>` link.
The gate takes the last matching SHA in each eligible comment, then selects
the newest such comment by `created_at` and numeric comment ID. Compare that
SHA to the PR's current `headRefOid`; `updated_at` alone is not proof that a
review covers the current head. Comments without a SHA do not certify coverage,
but any substantive findings in them still need triage. Re-read head identity
before requesting CodeRabbit if it changed during the wait.

Explicit re-reviews: before posting `@qodo fixed:` or another explicit request,
record each existing Qodo comment's `id`, `updated_at`, and `body` text.
End the wait only when Qodo publishes a new comment or changes an existing
comment's body — `updated_at` alone is not a substantive change. Treat an
unchanged existing comment plus any Qodo billing/trial notice as still pending.

Keep `latestReviews` for CodeRabbit's review records. A Qodo billing notice or
an empty review list is neither a clean verdict nor evidence that no findings
exist. Apply the bounded wait and escalation rules in [Bot order](#bot-order).

## Qodo configuration

Qodo is app-configured (automatic on open/reopen/ready-for-review). Optional
repo-level Qodo config may live at `.pr_agent.toml` or `.qodo/pr-agent.toml`; this
repo does not ship one. If added, keep it to a one-line pointer in `CONTRIBUTING.md`
/ `AGENTS.md` and do not duplicate the flow here.

## Verification before merge (local)

`uv run --frozen ruff check tools` · `uv run --frozen pytest -q` ·
`uv run --frozen tools/validate.py` · `python tools/check_docs.py` ·
`python tools/bans.py` (via validate). See `CONTRIBUTING.md` and `AGENTS.md`.

## Related

- [dev-ops.md](dev-ops.md) - scope, parallel work, and one-writer discipline.
- `CONTRIBUTING.md` - contributor-facing short form.
- `AGENTS.md` - agent contract (attribution, commit hygiene).
