#!/usr/bin/env python3
"""Pre-merge gate for the bot-review contract (docs/agent/bot-reviews.md).

Green CI is not the merge gate. The repository requires all of:

- CodeRabbit **clean on the current head** — a `skipping` check means *never
  requested*, which is not clean;
- every Qodo finding fixed or answered with evidence;
- every review thread resolved;
- CI green, local gates passing.

This tool checks the machine-readable half: the check runs, the CodeRabbit
verdict on the head (its latest review's commit, or a clean check when no
review object follows), the head named by the latest Qodo comment, the
unchecked boxes in the PR body's ``## Bot review (gate)`` section, unresolved
review threads, whether Qodo reviewed the current head before CodeRabbit
was requested, and that the round-ledger comment names the current head
(same-repo PRs only; the ledger workflow does not publish for forks). Qodo
triage decisions and local gates stay human - the tool never claims they are
done, only that nothing machine-visible blocks the merge.

Provenance matters: a check *named* CodeRabbit proves nothing, because a
PR-controlled workflow can publish a job with that name. The verdict is only
counted when GitHub reports the check run's app as ``coderabbitai``.

Usage::

    python tools/pr_merge_gate.py 203
    python tools/pr_merge_gate.py 203 --repo iap/pstack-hermes
    python tools/pr_merge_gate.py 203 --json check-runs.json --body-file body.md
    python tools/pr_merge_gate.py 203 --json check-runs.json --body-file body.md --allow-incomplete

Exit codes: 0 clean; 1 blocked; 2 the gate could not run.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

# GitHub's app slug for CodeRabbit. A matching check *name* is not proof.
CODERABBIT_APP = "coderabbitai"
# The review check's own name. CodeRabbit also publishes separate pre-merge
# checks from the same app; only this one proves a review ran.
CODERABBIT_REVIEW_CHECK = "coderabbit"

# A finished check with one of these conclusions fails the gate.
FAILING = {
    "FAILURE",
    "ERROR",
    "TIMED_OUT",
    "CANCELLED",
    "STARTUP_FAILURE",
    "ACTION_REQUIRED",
}
# A check still in one of these states has not produced a verdict yet.
UNFINISHED = {"QUEUED", "IN_PROGRESS", "WAITING", "REQUESTED", "PENDING", "EXPECTED"}
# `stale` is a completed-but-worthless check-run conclusion: the verdict is gone.
STALE = {"STALE"}
CODERABBIT_LOGINS = frozenset({"coderabbitai[bot]"})
QODO_LOGINS = frozenset({"qodo-code-review[bot]", "qodo-code-review"})
QODO_COMMIT_RE = re.compile(r"github\.com/[^/\s]+/[^/\s]+/commit/([0-9a-f]{40})")
# A human's CodeRabbit review request: the command alone on a line (outside a
# fence or block quote), with either documented handle and optional --flags.
# `resolve`, `rate limit`, `resume` and `approve` are commands too, but they are
# not review requests.
CODERABBIT_TRIGGER_RE = re.compile(
    r"^@coderabbit(?:ai)?\s+(full\s+)?review(?:\s+--[\w-]+(?:=\S+)?)*\s*$",
    re.IGNORECASE,
)
# Reply classification for full-review counting. Each CodeRabbit comment is
# exactly one kind (answer wins over rate), so a completion that mentions
# rate limits still counts and a rate-limit refusal never becomes an answer.
# Generic acknowledgments ("Action performed", "Review triggered") match
# neither: a thread-resolution ack must not spend a review slot.
CODERABBIT_ANSWER_MARKERS = (
    "review finished",
)
CODERABBIT_RATE_MARKERS = (
    "review rate limited",
    "included review limit is currently reached",
    "next included review will be available",
    "more included reviews will be available",
)
NOOP_CHECK_MARKERS = (
    "no files to review",
    "review limit reached",
    "review rate limited",
)

BOT_SECTION_RE = re.compile(r"^##\s+Bot review \(gate\).*?$", re.MULTILINE)
NEXT_SECTION_RE = re.compile(r"^##\s+", re.MULTILINE)
UNCHECKED_RE = re.compile(r"^\s*[-*]\s*\[ \]\s*(.+?)\s*$", re.MULTILINE)
CHECKED_RE = re.compile(r"^\s*[-*]\s*\[[xX]\]\s*(.+?)\s*$", re.MULTILINE)

# Every attestation the template asks for, keyed by a distinctive fragment.
# Deleting a box must fail the gate, so presence is checked separately from
# whether the box is ticked.
REQUIRED_BOXES = {
    "Qodo findings triaged": "qodo [bot] findings triaged",
    "CodeRabbit requested and clean": "coderabbit requested",
    "all Bot 1 + Bot 2 threads resolved": "review threads resolved",
    "no skipping/pending CodeRabbit check": "no `skipping` / `pending` coderabbit check",
    "round ledger updated": "round ledger comment updated",
}


def _name(entry: dict) -> str:
    return str(entry.get("name") or entry.get("context") or "")


def _status(entry: dict) -> str:
    return str(entry.get("status") or "").upper()


def _conclusion(entry: dict) -> str:
    # Status contexts (the legacy commit-status API) carry `state` instead.
    return str(entry.get("conclusion") or entry.get("state") or "").upper()


def _app(entry: dict) -> str:
    app = entry.get("app")
    return str(app.get("slug") or "") if isinstance(app, dict) else ""


def _noop_check(entry: dict) -> bool:
    """True when a successful CodeRabbit check is a no-op/rate-limit response."""
    output = entry.get("output")
    if not isinstance(output, dict):
        return False
    text = f"{output.get('title') or ''} {output.get('summary') or ''}".casefold()
    return any(marker in text for marker in NOOP_CHECK_MARKERS)


def _flatten_pages(value: object) -> list[dict]:
    """Flatten `gh api --paginate --slurp` output into one list of objects."""
    if isinstance(value, dict):
        return [value]
    if not isinstance(value, list):
        return []
    out: list[dict] = []
    for item in value:
        if isinstance(item, list):
            out.extend(x for x in item if isinstance(x, dict))
        elif isinstance(item, dict):
            out.append(item)
    return out


def _login(entry: dict) -> str:
    user = entry.get("user")
    return str(user.get("login") or "").casefold() if isinstance(user, dict) else ""


def _latest_coderabbit_review(reviews: list[dict]) -> dict | None:
    """Latest CodeRabbit review, ordered by submission then id."""
    candidates = [review for review in reviews if _login(review) in CODERABBIT_LOGINS]
    if not candidates:
        return None
    return max(
        candidates,
        key=lambda review: (
            str(review.get("submitted_at") or ""),
            int(review.get("id") or 0),
        ),
    )


def _reviewed_head_of(body: str) -> str | None:
    """Head SHA a Qodo comment reviewed: its last commit link (the footer).

    Qodo comments can mention an earlier commit before the reviewed-head
    footer, so only the last link names the reviewed head; a single-link
    review is accepted as before.
    """
    matches = QODO_COMMIT_RE.findall(body or "")
    return matches[-1] if matches else None


def _latest_qodo_commit(comments: list[dict]) -> str | None:
    """Head SHA named by the newest Qodo issue comment that records one."""
    found: list[tuple[str, int, str]] = []
    for comment in comments:
        if _login(comment) not in QODO_LOGINS:
            continue
        reviewed = _reviewed_head_of(str(comment.get("body") or ""))
        if reviewed:
            found.append(
                (
                    str(comment.get("created_at") or ""),
                    int(comment.get("id") or 0),
                    reviewed,
                )
            )
    return max(found)[2] if found else None


def _trigger_times(comments: list[dict]) -> list[tuple[str, bool]]:
    """(created_at, is_full) for each CodeRabbit review request by a human.

    Bot authors are excluded: CodeRabbit's own replies, Qodo, and any `*[bot]`
    account. Only a comment that is exactly the command (ignoring surrounding
    whitespace) counts, so quoted, fenced, block-quoted, and in-prose mentions
    are ignored - the command is meant to be posted on its own.
    """
    out: list[tuple[str, bool]] = []
    for comment in comments:
        login = _login(comment)
        if not login or login.endswith("[bot]") or login in QODO_LOGINS:
            continue
        match = CODERABBIT_TRIGGER_RE.match(str(comment.get("body") or "").strip())
        if match:
            out.append((str(comment.get("created_at") or ""), bool(match.group(1))))
    return out


def _classify_bot_reply(body: str) -> str | None:
    """Classify one CodeRabbit reply: "answer", "rate", or None (other).

    Mutually exclusive per comment: a completion marker wins over rate-limit
    wording, so rate-limit discussion inside real review content cannot
    erase a completed request. Acknowledgments (thread resolution, review
    start) match neither and consume nothing.
    """
    text = body.casefold()
    if any(marker in text for marker in CODERABBIT_ANSWER_MARKERS):
        return "answer"
    if any(marker in text for marker in CODERABBIT_RATE_MARKERS):
        return "rate"
    return None


def _count_reviews(
    triggers: list[tuple[str, bool]], comments: list[dict]
) -> tuple[int, int]:
    """(answered full reviews, answered reviews of either kind).

    Events are paired in time order over *all* review requests, full and
    incremental alike: a request opens a slot, a rate-limit reply closes
    the most recent open request without consuming it (a retry then opens a
    fresh slot), and an answered reply closes the most recent open request
    and consumes it. An answer therefore cannot spend a full-review slot
    for an incremental request, and a request that was never answered
    consumes no slot at all. Both counts are returned so the two-trigger
    budget (finding: extra reviews must not pass silently) is enforceable.
    """
    events: list[tuple[str, int, str, bool]] = []
    for when, is_full in triggers:
        if when:
            events.append((when, 0, "trigger", is_full))
    for comment in comments:
        if _login(comment) not in CODERABBIT_LOGINS:
            continue
        when = str(comment.get("created_at") or "")
        if not when:
            continue
        kind = _classify_bot_reply(str(comment.get("body") or ""))
        if kind is not None:
            events.append((when, 1, kind, False))
    events.sort(key=lambda e: (e[0], e[1]))
    full_count = 0
    total_count = 0
    stack: list[bool] = []
    for _when, _order, kind, is_full in events:
        if kind == "trigger":
            stack.append(is_full)
        elif kind == "rate":
            if stack:
                stack.pop()
        else:  # answered
            if stack:
                total_count += 1
                if stack.pop():
                    full_count += 1
    return full_count, total_count


def _count_full_reviews(triggers: list[tuple[str, bool]], comments: list[dict]) -> int:
    """Answered full-review requests (see _count_reviews)."""
    return _count_reviews(triggers, comments)[0]

def _qodo_reviewed_head(comments: list[dict], head_sha: str) -> bool:
    """True when a Qodo code-review comment names the current head.

    A Qodo review of an older head does not cover the current head: Qodo
    re-reviews automatically on every new head, so a trigger that compared
    only against the first-ever Qodo review passed while the current head's
    re-review was still unpublished. The ledger no-review marker remains the
    timed waiver for a head Qodo never reviewed.
    """
    if not head_sha:
        return False
    for comment in comments:
        if _login(comment) not in QODO_LOGINS:
            continue
        body = str(comment.get("body") or "")
        if "code review by qodo" not in body.casefold():
            continue
        if _reviewed_head_of(body) == head_sha:
            return True
    return False


def _head_qodo_time(comments: list[dict], head_sha: str) -> str | None:
    """Earliest creation timestamp of a Qodo code-review comment naming the head.

    Creation time is the sound bound for in-place edits: Qodo edits one
    comment per PR, so `updated_at` moves on every later resolution edit and
    would false-positive legitimate requests. A request in the unprovable
    edit window therefore drains in closure instead of stamping premature.
    """
    if not head_sha:
        return None
    times = []
    for comment in comments:
        if _login(comment) not in QODO_LOGINS:
            continue
        body = str(comment.get("body") or "")
        if "code review by qodo" not in body.casefold():
            continue
        if _reviewed_head_of(body) == head_sha:
            when = str(comment.get("created_at") or "")
            if when:
                times.append(when)
    return min(times) if times else None


def _head_push_time(events: list[dict], head_sha: str) -> str | None:
    """When this exact SHA became the PR head, from GitHub's own records.

    The REST issue-events feed has no `synchronize` records and no
    opening-head record (verified on #347/#356), and the current commit
    list describes the diff against the current base, not head history -
    a retargeted PR can show one commit that was not the opening head.
    The only head-update evidence the feed publishes is
    `head_ref_force_pushed`, which carries the new commit's SHA and
    timestamp: the latest such event naming this SHA is when it became
    the head. Ordinary pushes publish no record, so their push time is
    unknown and stamps no prematurity (the coverage gate still applies);
    the committer date is never proof.
    """
    force_times = []
    for event in events:
        if event.get("event") != "head_ref_force_pushed":
            continue
        if str(event.get("commit_id") or "") == head_sha:
            when = str(event.get("created_at") or "")
            if when:
                force_times.append(when)
    return max(force_times) if force_times else None


def _premature_trigger(
    triggers: list[tuple[str, bool]], push_time: str | None, qodo_time: str | None
) -> bool:
    """True when a review request was made for this head before Qodo reviewed it.

    Only timestamp-proven prematurity counts: a request in [push_time,
    qodo_time). Requests before the head was pushed belong to older heads,
    and missing coverage alone (no qodo_time) is reported through the
    waiver-aware no-review path, never as an ordering failure - so the
    fork override (`--allow-no-qodo-review`) cannot erase a proven
    premature request, and cannot be blocked by a head Qodo never reached.
    """
    if not push_time or not qodo_time:
        return False
    return any(push_time <= when < qodo_time for when, _is_full in triggers if when)


def _first_qodo_time(comments: list[dict]) -> str | None:
    """Earliest timestamp of a Qodo code-review comment, or None.

    Kept for compatibility with older tests and callers; the gate itself
    uses the head-specific _qodo_reviewed_head check.
    """
    times = [
        str(comment.get("created_at") or "")
        for comment in comments
        if _login(comment) in QODO_LOGINS
        and "code review by qodo" in str(comment.get("body") or "").casefold()
    ]
    times = [t for t in times if t]
    return min(times) if times else None


def bot_section(body: str) -> tuple[list[str], list[str]] | None:
    """(checked, unchecked) labels in the bot-review section, or None when absent."""
    match = BOT_SECTION_RE.search(body or "")
    if match is None:
        return None
    rest = body[match.end():]
    end = NEXT_SECTION_RE.search(rest)
    section = rest[: end.start()] if end else rest
    checked = CHECKED_RE.findall(section)
    unchecked = UNCHECKED_RE.findall(section)
    if not checked and not unchecked:
        # A heading with the boxes deleted is not an attestation; treat it as absent.
        return None
    return checked, unchecked


def evaluate(
    check_runs: list[dict],
    body: str,
    *,
    unresolved_threads: int | None = None,
    ledger_head: str | None = None,
    head_sha: str | None = None,
    coderabbit_review: dict | None = None,
    coderabbit_review_ancestor: bool = False,
    qodo_commit: str | None = None,
    qodo_no_review: bool = False,
    ledger_required: bool = True,
    coderabbit_full_reviews: int | None = None,
    coderabbit_reviews_total: int | None = None,
    extra_review_approved: bool = False,
    coderabbit_trigger_out_of_order: bool = False,
    coderabbit_trigger_no_qodo: bool = False,
) -> list[str]:
    """Return the blocking problems; empty means the machine-checkable gate is clean.

    Duplicate runs for one check identity (same name + app) occur when an
    initial auto-run is superseded by a triggered review on the same head.
    Only the latest run per identity decides, mirroring the round-ledger
    workflow; a superseded SKIPPED beside a later SUCCESS must not block
    forever, and a later SKIPPED still supersedes an earlier SUCCESS.
    """
    problems: list[str] = []
    coderabbit_seen = False
    coderabbit_clean = False

    def _latest_key(entry: dict) -> tuple[int, str]:
        # Order by creation, never completion: an older run that finishes late
        # must not supersede a newer run. GitHub ids increase with creation
        # and exist even when started_at is null (queued runs), so id is the
        # primary key; the start stamp breaks ties for id-less entries.
        stamp = entry.get("started_at") or entry.get("created_at") or ""
        return (int(entry.get("id") or 0), str(stamp))

    latest: dict[tuple[str, str], dict] = {}
    synthetic: list[dict] = []
    for entry in check_runs or []:
        if entry.get("_synthetic"):
            # The synthetic combined-status aggregate from status_entries is
            # not a run; keep it out of dedupe so a same-named real context
            # can never hide an unexplained page-level failure.
            synthetic.append(entry)
            continue
        key = (_name(entry), _app(entry))
        if key not in latest or _latest_key(entry) >= _latest_key(latest[key]):
            latest[key] = entry

    for entry in [*latest.values(), *synthetic]:
        name = _name(entry)
        status = _status(entry)
        conclusion = _conclusion(entry)
        app = _app(entry)

        # A name match alone does not make a check a bot verdict: provenance
        # decides, so a forged job name is reported rather than trusted.
        name_says_coderabbit = "coderabbit" in name.lower()
        looks_like_coderabbit = name_says_coderabbit or app == CODERABBIT_APP
        if looks_like_coderabbit:
            coderabbit_seen = True

        # Legacy commit statuses carry their state in `conclusion` here, and
        # `state: pending` is the only unfinished marker they have.
        if status in UNFINISHED or conclusion in UNFINISHED:
            problems.append(f"check not finished: {name} (status={status or conclusion})")
            continue
        if conclusion in FAILING or conclusion in STALE:
            problems.append(f"check failed: {name} ({conclusion})")
            continue
        if looks_like_coderabbit:
            if app != CODERABBIT_APP:
                if app:
                    problems.append(
                        f"{name} check comes from app '{app}', not '{CODERABBIT_APP}'; "
                        "a matching name is not a bot verdict"
                    )
                else:
                    problems.append(
                        f"{name} check has no app provenance; request `@coderabbitai full review` "
                        "and read the resulting check run"
                    )
            elif conclusion != "SUCCESS":
                # Only a successful verdict counts: `neutral`, `stale` and
                # anything else mean no review happened.
                problems.append(
                    f"CodeRabbit is not clean on this head (conclusion={conclusion or 'none'}); "
                    "only `success` counts, and `skipping` means no verdict"
                )
            elif _noop_check(entry):
                problems.append(
                    "CodeRabbit check is a no-op or rate-limit response, not a verdict"
                )
            elif (
                name.casefold() == CODERABBIT_REVIEW_CHECK
                and entry.get("_pr_bound", True)
            ):
                # The review check itself, a real SUCCESS from the bot's app
                # (not a no-op), and bound to this pull request: the head has a
                # clean CodeRabbit verdict even if no review object follows.
                coderabbit_clean = True

    if not coderabbit_seen:
        problems.append("no CodeRabbit check on this head; request `@coderabbitai full review`")

    if head_sha is not None:
        if coderabbit_review is None:
            # CodeRabbit only publishes a review object when it has something
            # to say, so a clean pass can leave none behind. Trust that pass
            # only when the head's CodeRabbit check is a real success from the
            # bot's app (provenance and no-op guards above) and nothing is left
            # unresolved; otherwise a bare check is still not a verdict.
            if not (coderabbit_clean and unresolved_threads == 0):
                problems.append(
                    "no CodeRabbit review found; a check run alone is not a verdict"
                )
        else:
            reviewed = str(coderabbit_review.get("commit_id") or "")
            # A clean incremental pass can complete without publishing a new
            # review object, so an earlier review is accepted when it is an
            # ancestor of the head - the head's own CodeRabbit check above is
            # still required to be a real success from the bot's app.
            if reviewed != head_sha and not coderabbit_review_ancestor:
                problems.append(
                    f"CodeRabbit latest review is on {reviewed[:8] or '?'} "
                    f"!= head {head_sha[:8]}; request a review on the current head"
                )
        if qodo_commit and qodo_commit != head_sha and not qodo_no_review:
            problems.append(
                f"Qodo review is on {qodo_commit[:8]} != head {head_sha[:8]}; "
                "wait for its re-review, record `Qodo: no review on <head>` "
                "(same-repo), or pass --allow-no-qodo-review (fork)"
            )

    if coderabbit_full_reviews is not None and coderabbit_full_reviews > 1:
        problems.append(
            f"CodeRabbit full review requested {coderabbit_full_reviews} times; "
            "the budget is one per PR"
        )
    if (
        coderabbit_reviews_total is not None
        and coderabbit_reviews_total > 2
        and not extra_review_approved
    ):
        problems.append(
            f"CodeRabbit reviews requested {coderabbit_reviews_total} times; "
            "the budget is two per PR (one full review, one incremental) - "
            "record `Extra review approved on <head>` in the ledger for a "
            "maintainer-authorized exception"
        )
    if coderabbit_trigger_out_of_order and not qodo_no_review:
        problems.append(
            "Qodo findings on the current head not drained before the "
            "CodeRabbit request; triage Qodo's review of this head first"
        )
    if coderabbit_trigger_no_qodo and not qodo_no_review:
        problems.append(
            "CodeRabbit was requested but Qodo has not reviewed the current "
            "head; wait for its re-review or record `Qodo: no review on <head>` "
            "(--allow-no-qodo-review on a fork)"
        )
    section = bot_section(body)
    if section is None:
        problems.append(
            "PR body has no '## Bot review (gate)' section; the attestation boxes are required"
        )
    else:
        checked, unchecked = section
        checked_text = [box.casefold() for box in checked]
        unchecked_text = [box.casefold() for box in unchecked]
        for label, needle in REQUIRED_BOXES.items():
            if any(needle in box for box in checked_text):
                continue
            if not any(needle in box for box in unchecked_text):
                problems.append(f"bot-review attestation missing: {label}")
        for box in unchecked:
            problems.append(f"bot-review box unchecked: {box}")
    if unresolved_threads is not None and unresolved_threads > 0:
        problems.append(f"unresolved review threads: {unresolved_threads}")
    if head_sha is not None and ledger_required:
        if not ledger_head:
            problems.append(
                "no round-ledger comment names this head; refresh it "
                "(gh workflow run round-ledger.yml -f pr=<n>)"
            )
        elif ledger_head != head_sha:
            problems.append(
                f"round-ledger head {ledger_head[:8]} != PR head {head_sha[:8]}; "
                "refresh the ledger"
            )
    return problems


def status_entries(pages: list[dict]) -> list[dict]:
    """Flatten paginated commit-status pages into entries ``evaluate`` understands.

    The endpoint caps contexts per page, so every page is merged. A page-level
    ``state`` is surfaced as a synthetic entry only when real contexts exist and
    none of them explains a non-success verdict: GitHub reports
    ``state: "pending"`` for a commit with no statuses at all, which is not an
    unfinished check run.
    """
    statuses: list[dict] = []
    combined: list[str] = []
    for page in pages:
        statuses.extend(page.get("statuses") or [])
        state = str(page.get("state") or "").upper()
        if state and state != "SUCCESS":
            combined.append(state)
    if not combined or not statuses:
        return statuses
    explained = any(
        str(item.get("state") or "").upper() in {"FAILURE", "ERROR", "PENDING"} for item in statuses
    )
    if not explained:
        statuses.append({"context": "combined status", "state": combined[0], "_synthetic": True})
    return statuses


def _threads_page(page: object, seen_cursors: set[str]) -> tuple[int, str | None]:
    """Validate one reviewThreads page; return (unresolved count, next cursor).

    Raises RuntimeError on any malformed shape so main reports the documented
    fetch-failure exit code instead of hanging or crashing with a traceback.
    """
    try:
        conn = page["data"]["repository"]["pullRequest"]["reviewThreads"]  # type: ignore[index]
    except (KeyError, TypeError) as exc:
        raise RuntimeError(f"malformed reviewThreads page: {exc}") from exc
    if not isinstance(conn, dict):
        raise RuntimeError("malformed reviewThreads page: connection is not an object")
    nodes = conn.get("nodes")
    if not isinstance(nodes, list):
        raise RuntimeError("malformed reviewThreads page: nodes is not a list")
    unresolved = 0
    for node in nodes:
        if not isinstance(node, dict) or not isinstance(node.get("isResolved"), bool):
            raise RuntimeError("malformed reviewThreads page: node without boolean isResolved")
        unresolved += 0 if node["isResolved"] else 1
    info = conn.get("pageInfo")
    if not isinstance(info, dict) or not isinstance(info.get("hasNextPage"), bool):
        raise RuntimeError("malformed reviewThreads page: pageInfo.hasNextPage is not boolean")
    if not info["hasNextPage"]:
        return unresolved, None
    cursor = info.get("endCursor")
    if not isinstance(cursor, str) or not cursor or cursor in seen_cursors:
        raise RuntimeError("malformed reviewThreads page: missing or repeated endCursor")
    seen_cursors.add(cursor)
    return unresolved, cursor


def _ledger_head(comments: list[dict]) -> str | None:
    """Head SHA from the workflow-owned ledger comment's generated block.

    Uses the first github-actions[bot] comment carrying the ledger marker that
    yields a valid generated head. Only text between the auto markers counts;
    a malformed duplicate does not hide a later valid ledger, and manual text
    is never used as a fallback.
    """
    for comment in comments:
        author = str((comment.get("user") or {}).get("login") or "")
        body_text = str(comment.get("body") or "")
        if author != "github-actions[bot]" or "<!-- round-ledger -->" not in body_text:
            continue
        start = body_text.find("<!-- round-ledger:auto:start -->")
        end = body_text.find("<!-- round-ledger:auto:end -->")
        if start < 0 or end < 0 or end < start:
            continue
        match = re.search(r"- head: `([0-9a-f]{40})`", body_text[start:end])
        if match:
            return match.group(1)
    return None


def _ledger_manual_matches(pattern: re.Pattern[str], comments: list[dict]) -> bool:
    """True when the ledger comment's manual section matches `pattern`."""
    for comment in comments:
        author = str((comment.get("user") or {}).get("login") or "")
        body_text = str(comment.get("body") or "")
        if author != "github-actions[bot]" or "<!-- round-ledger -->" not in body_text:
            continue
        _, marker, manual = body_text.partition("<!-- round-ledger:manual -->")
        if marker and pattern.search(manual):
            return True
    return False


def _ledger_no_qodo(head: str, comments: list[dict]) -> bool:
    """True when the ledger's manual section records `Qodo: no review on <head>`."""
    if not head:
        return False
    pattern = re.compile(rf"Qodo:\s*no review on\s*`?{re.escape(head)}`?", re.IGNORECASE)
    return _ledger_manual_matches(pattern, comments)


def _ledger_extra_review_approved(head: str, comments: list[dict]) -> bool:
    """True when the ledger records a maintainer-approved extra review trigger.

    `Extra review approved on <head>` in the manual section authorizes one
    review request beyond the two-trigger budget; it never waives the
    merge gate itself.
    """
    if not head:
        return False
    pattern = re.compile(
        rf"Extra review approved on\s*`?{re.escape(head)}`?", re.IGNORECASE
    )
    return _ledger_manual_matches(pattern, comments)


def _ledger_applies(head_repo: str | None, repo: str) -> bool:
    """The ledger workflow only publishes for same-repo PRs (never forks).

    GitHub owner/repo names are case-insensitive, so compare casefolded.
    """
    return head_repo is not None and head_repo.casefold() == repo.casefold()


def _bind_runs_to_pr(runs: list[dict], pr_number: int | None) -> None:
    """Mark each check run with ``_pr_bound`` when it belongs to this PR.

    Check runs are commit-scoped, so a shared head SHA does not prove the same
    diff was reviewed. Association comes from the run's ``pull_requests``
    numbers when present; forks omit that array, so fall back to CodeRabbit's
    PR-scoped ``details_url``. An ambiguous or missing association fails closed.
    """
    link = (
        re.compile(rf"/pull/{int(pr_number)}(?:[/?#]|$)")
        if isinstance(pr_number, int)
        else None
    )
    for entry in runs:
        prs = entry.get("pull_requests")
        numbers = {
            item.get("number")
            for item in (prs if isinstance(prs, list) else [])
            if isinstance(item, dict)
        }
        if numbers:
            bound = numbers == {pr_number}
        else:
            bound = bool(link and link.search(str(entry.get("details_url") or "")))
        entry["_pr_bound"] = bound


def fetch(
    pr: int, repo: str
) -> tuple[
    list[dict], str, int, str | None, str | None, dict | None, bool, str | None, bool,
    bool, int, bool, bool, int, bool,
]:
    """Read the head's check runs and the PR body through `gh`."""
    view = subprocess.run(
        ["gh", "pr", "view", str(pr), "--repo", repo, "--json", "headRefOid,body"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )
    if view.returncode != 0:
        raise RuntimeError((view.stderr or view.stdout).strip()[:400])
    meta = json.loads(view.stdout)

    sha = meta.get("headRefOid") or ""
    if not sha:
        raise RuntimeError("could not resolve the pull request head")

    def gh_json(args: list[str]) -> object:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError((proc.stderr or proc.stdout).strip()[:400])
        return json.loads(proc.stdout)

    # Check runs paginate at 30 by default; `--slurp` keeps one array of pages.
    pages = gh_json(
        ["gh", "api", "--paginate", "--slurp", f"repos/{repo}/commits/{sha}/check-runs?per_page=100"]
    )
    if isinstance(pages, dict):
        pages = [pages]
    runs: list[dict] = []
    for page in pages:
        runs.extend(page.get("check_runs") or [])

    status_obj = gh_json(
        ["gh", "api", "--paginate", "--slurp", f"repos/{repo}/commits/{sha}/status?per_page=100"]
    )
    status_pages: list[dict] = status_obj if isinstance(status_obj, list) else [status_obj]  # type: ignore[assignment]

    owner, _, repo_name = repo.partition("/")
    unresolved = 0
    cursor = ""
    seen_cursors: set[str] = set()
    threads_query = (
        "query($owner:String!,$repo:String!,$pr:Int!,$cursor:String){"
        "repository(owner:$owner,name:$repo){pullRequest(number:$pr){"
        "reviewThreads(first:100,after:$cursor){"
        "pageInfo{hasNextPage endCursor}nodes{isResolved}}}}}"
    )
    for _ in range(100):
        args = [
            "gh", "api", "graphql", "-f", f"query={threads_query}",
            "-F", f"owner={owner}", "-F", f"repo={repo_name}", "-F", f"pr={pr}",
        ]
        if cursor:
            args += ["-F", f"cursor={cursor}"]
        count, next_cursor = _threads_page(gh_json(args), seen_cursors)
        unresolved += count
        if next_cursor is None:
            break
        cursor = next_cursor
    else:
        raise RuntimeError("reviewThreads pagination exceeded 100 pages")

    comments_obj = gh_json(
        ["gh", "api", "--paginate", "--slurp", f"repos/{repo}/issues/{pr}/comments?per_page=100"]
    )
    comment_pages: list[list[dict]] = comments_obj if isinstance(comments_obj, list) else [comments_obj]  # type: ignore[assignment]
    comments = [c for page in comment_pages for c in (page or [])]
    ledger_head = _ledger_head(comments)
    qodo_commit = _latest_qodo_commit(comments)
    qodo_no_review = _ledger_no_qodo(sha, comments)

    pull_obj = gh_json(["gh", "api", f"repos/{repo}/pulls/{pr}"])
    try:
        head_repo_obj = pull_obj["head"]["repo"]  # type: ignore[index]
        head_repo = str(head_repo_obj["full_name"]) if isinstance(head_repo_obj, dict) else None
    except (KeyError, TypeError) as exc:
        raise RuntimeError(f"unexpected pull response: {exc}") from exc
    ledger_required = _ledger_applies(head_repo, repo)
    if not ledger_required:
        ledger_head = None


    # Closure model: CodeRabbit is triggered once Qodo's findings on the
    # current head are drained (or the ledger records that Qodo did not
    # review this head after the bounded wait). Late Qodo findings on the
    # same head are drained in the same closure round. Ordering failures are
    # timestamp-proven only (a request between this head's push and its Qodo
    # review); missing coverage alone is the waiver-aware no-review path.
    triggers = _trigger_times(comments)
    coderabbit_full_reviews, coderabbit_reviews_total = _count_reviews(
        triggers, comments
    )
    extra_review_approved = _ledger_extra_review_approved(sha, comments)
    first_trigger = min((t for t, _ in triggers if t), default=None)
    qodo_reviewed = _qodo_reviewed_head(comments, sha)
    push_time: str | None = None
    try:
        events_obj = gh_json(
            ["gh", "api", "--paginate", "--slurp", f"repos/{repo}/issues/{pr}/events?per_page=100"]
        )
        event_pages: list[list[dict]] = (
            events_obj if isinstance(events_obj, list) else [events_obj]  # type: ignore[assignment]
        )
        events = [e for page in event_pages for e in (page or [])]
        push_time = _head_push_time(events, sha)
    except Exception:
        push_time = None
    coderabbit_trigger_out_of_order = _premature_trigger(
        triggers, push_time, _head_qodo_time(comments, sha)
    )
    coderabbit_trigger_no_qodo = bool(first_trigger) and not qodo_reviewed

    reviews_obj = gh_json(
        ["gh", "api", "--paginate", "--slurp", f"repos/{repo}/pulls/{pr}/reviews?per_page=100"]
    )
    coderabbit_review = _latest_coderabbit_review(_flatten_pages(reviews_obj))
    reviewed_commit = str((coderabbit_review or {}).get("commit_id") or "")
    coderabbit_review_ancestor = False
    if reviewed_commit and reviewed_commit != sha:
        compare_obj = gh_json(["gh", "api", f"repos/{repo}/compare/{reviewed_commit}...{sha}"])
        coderabbit_review_ancestor = str(
            (compare_obj or {}).get("status") or ""
        ) in {"ahead", "identical"}

    # A check run is commit-scoped, so bind a CodeRabbit check to THIS pull
    # request before it can stand in for a review verdict; two PRs sharing a
    # head commit but targeting different bases would otherwise share a verdict.
    _bind_runs_to_pr(runs, pull_obj.get("number") if isinstance(pull_obj, dict) else None)

    return (
        runs + status_entries(status_pages),
        meta.get("body") or "",
        unresolved,
        ledger_head,
        sha,
        coderabbit_review,
        coderabbit_review_ancestor,
        qodo_commit,
        qodo_no_review,
        ledger_required,
        coderabbit_full_reviews,
        coderabbit_trigger_out_of_order,
        coderabbit_trigger_no_qodo,
        coderabbit_reviews_total,
        extra_review_approved,
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("pr", type=int, help="pull request number")
    ap.add_argument("--repo", default="iap/pstack-hermes", help="owner/name (default: this project)")
    ap.add_argument("--json", dest="runs_file", default="", help="read check runs from a file")
    ap.add_argument("--body-file", default="", help="read the PR body from a file")
    ap.add_argument(
        "--allow-incomplete",
        action="store_true",
        help="allow offline --json/--body-file mode to report clean without live bot state",
    )
    ap.add_argument(
        "--allow-no-qodo-review",
        action="store_true",
        help="maintainer override after the bounded Qodo wait (fork PRs have no ledger)",
    )
    args = ap.parse_args(argv)

    if bool(args.runs_file) != bool(args.body_file):
        print("merge-gate: --json and --body-file must be used together", file=sys.stderr)
        return 2
    offline = bool(args.runs_file and args.body_file)

    try:
        if offline:
            runs = json.loads(Path(args.runs_file).read_text(encoding="utf-8"))
            body = Path(args.body_file).read_text(encoding="utf-8")
            unresolved_threads = None
            ledger_head = None
            head_sha = None
            coderabbit_review = None
            coderabbit_review_ancestor = False
            qodo_commit = None
            qodo_no_review = False
            ledger_required = False
            coderabbit_full_reviews = None
            coderabbit_trigger_out_of_order = False
            coderabbit_trigger_no_qodo = False
            coderabbit_reviews_total = None
            extra_review_approved = False
        else:
            (
                runs,
                body,
                unresolved_threads,
                ledger_head,
                head_sha,
                coderabbit_review,
                coderabbit_review_ancestor,
                qodo_commit,
                qodo_no_review,
                ledger_required,
                coderabbit_full_reviews,
                coderabbit_trigger_out_of_order,
                coderabbit_trigger_no_qodo,
                coderabbit_reviews_total,
                extra_review_approved,
            ) = fetch(args.pr, args.repo)
    except (OSError, RuntimeError, json.JSONDecodeError) as exc:
        print(f"merge-gate: cannot read PR #{args.pr}: {exc}", file=sys.stderr)
        return 2

    qodo_no_review = qodo_no_review or args.allow_no_qodo_review
    problems = evaluate(
        runs,
        body,
        unresolved_threads=unresolved_threads,
        ledger_head=ledger_head,
        head_sha=head_sha,
        coderabbit_review=coderabbit_review,
        coderabbit_review_ancestor=coderabbit_review_ancestor,
        qodo_commit=qodo_commit,
        qodo_no_review=qodo_no_review,
        ledger_required=ledger_required,
        coderabbit_full_reviews=coderabbit_full_reviews,
        coderabbit_reviews_total=coderabbit_reviews_total,
        extra_review_approved=extra_review_approved,
        coderabbit_trigger_out_of_order=coderabbit_trigger_out_of_order,
        coderabbit_trigger_no_qodo=coderabbit_trigger_no_qodo,
    )
    if offline and not args.allow_incomplete:
        problems.append(
            "offline mode: CodeRabbit review head, Qodo artifact, threads, and "
            "round ledger were not checked; rerun online or pass --allow-incomplete"
        )
    if not problems:
        if offline:
            print(f"PR #{args.pr}: offline check-run/body subset is clean (incomplete)")
        else:
            print(f"PR #{args.pr}: machine-checkable merge gate is clean")
            print("  still human: Qodo triage, local gates")
        return 0

    print(f"PR #{args.pr}: MERGE BLOCKED", file=sys.stderr)
    for problem in problems:
        print(f"  - {problem}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
