#!/usr/bin/env python3
"""Pre-merge gate for the bot-review contract (docs/agent/bot-reviews.md).

Green CI is not the merge gate. The repository requires all of:

- CodeRabbit **clean on the current head** Ã¢â‚¬â€ a `skipping` check means *never
  requested*, which is not clean;
- every Qodo finding fixed or answered with evidence;
- every review thread resolved;
- CI green, local gates passing.

This tool checks the machine-readable half: the check runs, the unchecked
boxes in the PR body's ``## Bot review (gate)`` section, unresolved review
threads, and that the round-ledger comment names the current head (same-repo
PRs only; the ledger workflow does not publish for forks). Qodo
triage and local gates stay human Ã¢â‚¬â€ the tool never claims they are done,
only that nothing machine-visible blocks the merge.

Provenance matters: a check *named* CodeRabbit proves nothing, because a
PR-controlled workflow can publish a job with that name. The verdict is only
counted when GitHub reports the check run's app as ``coderabbitai``.

Usage::

    python tools/pr_merge_gate.py 203
    python tools/pr_merge_gate.py 203 --repo iap/pstack-hermes
    python tools/pr_merge_gate.py 203 --json check-runs.json --body-file body.md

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
# A CodeRabbit verdict in one of these states is not clean: `skipping` means
# never requested, `neutral` means it reviewed nothing.
NOT_CLEAN = {"", "SKIPPED", "NEUTRAL"}

BOT_SECTION_RE = re.compile(r"^##\s+Bot review \(gate\).*?$", re.MULTILINE)
NEXT_SECTION_RE = re.compile(r"^##\s+", re.MULTILINE)
UNCHECKED_RE = re.compile(r"^\s*[-*]\s*\[ \]\s*(.+?)\s*$", re.MULTILINE)
CHECKED_RE = re.compile(r"^\s*[-*]\s*\[[xX]\]\s*(.+?)\s*$", re.MULTILINE)

# Every attestation the template asks for, keyed by a distinctive fragment.
# Deleting a box must fail the gate, so presence is checked separately from
# whether the box is ticked.
REQUIRED_BOXES = {
    "Qodo findings triaged": "qodo",
    "CodeRabbit requested and clean": "coderabbit requested",
    "all Bot 1 + Bot 2 threads resolved": "threads resolved",
    "no skipping/pending CodeRabbit check": "coderabbit check",
    "round ledger updated": "ledger",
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
                    "only `success` counts, and `skipping` means never requested"
                )

    if not coderabbit_seen:
        problems.append("no CodeRabbit check on this head; request `@coderabbitai full review`")

    section = bot_section(body)
    if section is None:
        problems.append(
            "PR body has no '## Bot review (gate)' section; the attestation boxes are required"
        )
    else:
        checked, unchecked = section
        labels = " | ".join(checked + unchecked).lower()
        for label, needle in REQUIRED_BOXES.items():
            if needle not in labels:
                problems.append(f"bot-review attestation missing: {label}")
        for box in unchecked:
            problems.append(f"bot-review box unchecked: {box}")
    if unresolved_threads is not None and unresolved_threads > 0:
        problems.append(f"unresolved review threads: {unresolved_threads}")
    if head_sha is not None:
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

    Mirrors round-ledger.yml target selection: the first github-actions[bot]
    comment carrying the ledger marker. Only text between the auto markers
    counts; a missing/malformed generated head yields None (gate blocks),
    never a fallback to manual text or later duplicate comments.
    """
    for comment in comments:
        author = str((comment.get("user") or {}).get("login") or "")
        body_text = str(comment.get("body") or "")
        if author != "github-actions[bot]" or "<!-- round-ledger -->" not in body_text:
            continue
        start = body_text.find("<!-- round-ledger:auto:start -->")
        end = body_text.find("<!-- round-ledger:auto:end -->")
        if start < 0 or end < 0 or end < start:
            return None
        match = re.search(r"- head: `([0-9a-f]{40})`", body_text[start:end])
        return match.group(1) if match else None
    return None


def _ledger_applies(head_repo: str | None, repo: str) -> bool:
    """The ledger workflow only publishes for same-repo PRs (never forks).

    GitHub owner/repo names are case-insensitive, so compare casefolded.
    """
    return head_repo is not None and head_repo.casefold() == repo.casefold()


def fetch(pr: int, repo: str) -> tuple[list[dict], str, int, str | None, str | None]:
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

    pull_obj = gh_json(["gh", "api", f"repos/{repo}/pulls/{pr}"])
    try:
        head_repo_obj = pull_obj["head"]["repo"]  # type: ignore[index]
        head_repo = str(head_repo_obj["full_name"]) if isinstance(head_repo_obj, dict) else None
    except (KeyError, TypeError) as exc:
        raise RuntimeError(f"unexpected pull response: {exc}") from exc
    ledger_sha = sha if _ledger_applies(head_repo, repo) else None

    return runs + status_entries(status_pages), meta.get("body") or "", unresolved, ledger_head, ledger_sha


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("pr", type=int, help="pull request number")
    ap.add_argument("--repo", default="iap/pstack-hermes", help="owner/name (default: this project)")
    ap.add_argument("--json", dest="runs_file", default="", help="read check runs from a file")
    ap.add_argument("--body-file", default="", help="read the PR body from a file")
    args = ap.parse_args(argv)

    try:
        if args.runs_file and args.body_file:
            runs = json.loads(Path(args.runs_file).read_text(encoding="utf-8"))
            body = Path(args.body_file).read_text(encoding="utf-8")
            unresolved_threads = None
            ledger_head = None
            head_sha = None
        else:
            runs, body, unresolved_threads, ledger_head, head_sha = fetch(args.pr, args.repo)
    except (OSError, RuntimeError, json.JSONDecodeError) as exc:
        print(f"merge-gate: cannot read PR #{args.pr}: {exc}", file=sys.stderr)
        return 2

    problems = evaluate(
        runs,
        body,
        unresolved_threads=unresolved_threads,
        ledger_head=ledger_head,
        head_sha=head_sha,
    )
    if not problems:
        print(f"PR #{args.pr}: machine-checkable merge gate is clean")
        print("  still human: Qodo triage, local gates")
        return 0

    print(f"PR #{args.pr}: MERGE BLOCKED", file=sys.stderr)
    for problem in problems:
        print(f"  - {problem}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
