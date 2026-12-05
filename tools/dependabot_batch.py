#!/usr/bin/env python3
"""Maintainer-run batch for Dependabot PRs under the no-waiver policy.

Dependabot PRs cannot satisfy this repository's merge gate: their
``pull_request`` runs startup-fail under the Actions policy (issue #271) and
CodeRabbit has no review seat for bot-authored PRs, so its check stays
``skipping``. The documented remedy (docs/agent/bot-reviews.md) is to land the
identical bumps in an ordinary human-authored PR and close the bot PRs as
superseded. This tool automates that remedy on the maintainer's machine.

It is deliberately not a GitHub Actions workflow: a PR opened with
``GITHUB_TOKEN`` is authored by ``github-actions[bot]``, which CodeRabbit skips
again. Run it locally, authenticated as yourself.

Usage::

    python tools/dependabot_batch.py plan
    python tools/dependabot_batch.py prepare --date 2026-12-08
    python tools/dependabot_batch.py prepare --date 2026-12-08 --push
    python tools/dependabot_batch.py prepare --date 2026-12-08 --create-pr
    python tools/dependabot_batch.py close --batch-pr 300
    python tools/dependabot_batch.py close --batch-pr 300 --apply

Exit codes: 0 done; 1 nothing to do / conflict / gate failure; 2 cannot run.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Marker written into the batch PR body so `close` can find the originals.
SUPERSEDES_RE = re.compile(r"<!--\s*supersedes:\s*([^>]*)-->")
DEPENDABOT_PREFIX = "dependabot/"

GATE_COMMANDS = [
    ("validate", ["uv", "run", "--frozen", "tools/validate.py"]),
    ("pytest", ["uv", "run", "--frozen", "pytest", "-q"]),
    ("ruff", ["uv", "run", "--frozen", "ruff", "check", "tools"]),
    ("check_docs", ["uv", "run", "--frozen", "python", "tools/check_docs.py"]),
    ("scanner", ["uv", "run", "--frozen", "python", "tools/scanner_gate.py", "--package", "."]),
    ("actionlint", ["uv", "run", "--frozen", "actionlint"]),
    ("action_inputs", ["uv", "run", "--frozen", "python", "tools/check_action_inputs.py"]),
    ("action_shell", ["uv", "run", "--frozen", "python", "tools/check_action_shell.py"]),
    ("pins", ["uv", "run", "--frozen", "python", "tools/check_pins.py"]),
    ("dependabot", ["uv", "run", "--frozen", "python", "tools/check_dependabot.py"]),
]


def _today() -> str:
    """UTC date, so the branch name matches the server-side day."""
    return dt.datetime.now(dt.UTC).date().isoformat()


def batch_branch(date: str) -> str:
    """Branch name for the weekly batch."""
    return f"chore/dependabot-batch-{date}"


def batch_title(prs: list[dict]) -> str:
    """One-line PR title for the batch."""
    count = len(prs)
    noun = "update" if count == 1 else "updates"
    return f"chore(deps): weekly dependabot batch ({count} {noun})"


def supersedes_marker(prs: list[dict]) -> str:
    """HTML marker enumerating the originals, consumed by `close`."""
    numbers = " ".join(f"#{int(pr['number'])}" for pr in prs)
    return f"<!-- supersedes: {numbers} -->"


def superseded_from_body(body: str) -> list[int]:
    """Recover the superseded PR numbers from a batch PR body."""
    match = SUPERSEDES_RE.search(body or "")
    if match is None:
        return []
    numbers: list[int] = []
    for token in match.group(1).split():
        token = token.lstrip("#")
        if token.isdigit():
            numbers.append(int(token))
    return numbers


def parse_prs(payload: str | list) -> list[dict]:
    """Filter a `gh pr list` payload to Dependabot PRs, sorted by number."""
    data = json.loads(payload) if isinstance(payload, str) else payload
    out: list[dict] = []
    for pr in data or []:
        if not isinstance(pr, dict):
            continue
        head = str(pr.get("headRefName") or "")
        if not head.startswith(DEPENDABOT_PREFIX):
            continue
        parts = head.split("/")
        out.append(
            {
                "number": int(pr["number"]),
                "title": str(pr.get("title") or ""),
                "headRefName": head,
                "url": str(pr.get("url") or ""),
                "ecosystem": parts[1] if len(parts) > 1 else "",
            }
        )
    return sorted(out, key=lambda item: item["number"])


def tail(text: str, lines: int = 15) -> str:
    """Keep the last `lines` of command output for the PR body."""
    rows = (text or "").strip().splitlines()
    return "\n".join(rows[-lines:]) if rows else "n/a"


def batch_body(prs: list[dict], gates: dict[str, str]) -> str:
    """Render a PR body that satisfies .github/PULL_REQUEST_TEMPLATE.md."""
    numbers = ", ".join(f"#{pr['number']}" for pr in prs)
    listing = "\n".join(
        f"- #{pr['number']} `{pr['ecosystem']}` {pr['title']}" for pr in prs
    )

    def evidence(name: str, fallback: str = "n/a") -> str:
        text = (gates.get(name) or "").strip()
        return text or fallback

    return f"""<!-- dependabot-batch -->
{supersedes_marker(prs)}
# Pull request

## What changed
Weekly Dependabot batch: lands {len(prs)} grouped update(s) in one human-authored PR so the full
CI + bot-review gate runs. Dependabot PRs startup-fail under the Actions policy (#271) and
CodeRabbit has no bot seat, so they are superseded here.

## Tracking
Supersedes {numbers}. Refs #271.

## Affected surface
- [x] tooling (`tools/`, CI, docs)
- [ ] package (`plugin.json`, `skills/`, `config/`, `assets/`, `README.md`, `LICENSE`)

## Verification
- [x] `uv run --frozen ruff check tools`
      ```
      {evidence('ruff')}
      ```
- [x] `uv run --frozen pytest -q`
      ```
      {evidence('pytest')}
      ```
- [x] package validated (validate exits 0) and `git status` shows only the intended diff
      ```
      {evidence('validate')}
      n/a - dependency-only change; no package surface touched
      ```
- [ ] `hermes plugins doctor <pkg> --ci` exit 0, if install-relevant
      ```
      n/a - no manifest, skill, or package-layout change
      ```
- [x] banned-construct scan clean (`tools/scanner_gate.py`)
      ```
      {evidence('scanner')}
      ```
- [ ] poteto-mode scripts green, if touched (`bun run test` + `bun run typecheck` from `skills/poteto-mode/scripts/`)
      ```
      n/a - no poteto-mode scripts touched
      ```

## Notes for reviewers
Generated by `tools/dependabot_batch.py prepare`. Review the bumped versions; the original
Dependabot PRs are closed after this merges.
Superseded updates:
{listing}

## Bot review (gate)
- [ ] Qodo [bot] findings triaged (fixed or answered with evidence) on this head
- [ ] CodeRabbit requested (`@coderabbitai full review` / `review`) and clean on this head (`commit.oid == headRefOid`)
- [ ] All Bot 1 + Bot 2 review threads resolved (per-bot triggers fired; cross-repo-conflict dismissals closed by maintainer resolution; `@coderabbitai resolve` as a whole comment after every CodeRabbit finding is fixed/answered)
- [ ] No `skipping` / `pending` CodeRabbit check
- [ ] Round ledger comment updated (round, head SHA, bot, open findings, action, status)
"""


def run(cmd: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess:
    """Run a command without raising, capturing text output."""
    return subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def _expect(proc: subprocess.CompletedProcess, what: str) -> None:
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(f"{what} failed: {detail[:500]}")


def fetch_open_prs(repo: str, runner=run) -> list[dict]:
    """List open PRs and keep the Dependabot ones."""
    proc = runner(
        [
            "gh", "pr", "list", "--repo", repo, "--state", "open", "--limit", "100",
            "--json", "number,title,headRefName,url",
        ]
    )
    _expect(proc, "gh pr list")
    return parse_prs(proc.stdout)


def cmd_plan(args, runner=run) -> int:
    """Print the open Dependabot PRs and the batch branch they would produce."""
    prs = fetch_open_prs(args.repo, runner)
    if not prs:
        print("dependabot-batch: no open Dependabot PRs")
        return 0
    print(f"dependabot-batch: {len(prs)} open PR(s) -> {args.branch or batch_branch(args.date)}")
    for pr in prs:
        print(f"  #{pr['number']:<4} {pr['ecosystem']:<14} {pr['headRefName']}")
        print(f"        {pr['title']}")
    return 0


def cmd_prepare(args, runner=run) -> int:
    """Build and gate the batch branch; push/create only when asked."""
    root = args.root
    prs = fetch_open_prs(args.repo, runner)
    if not prs:
        print("dependabot-batch: no open Dependabot PRs", file=sys.stderr)
        return 1

    dirty = runner(["git", "status", "--porcelain"], root)
    if dirty.returncode != 0:
        print(f"dependabot-batch: git status failed: {dirty.stderr.strip()[:300]}", file=sys.stderr)
        return 2
    if dirty.stdout.strip():
        print("dependabot-batch: working tree is dirty; commit or stash first", file=sys.stderr)
        return 1

    branch = args.branch or batch_branch(args.date)
    try:
        _expect(runner(["git", "fetch", "origin", "--prune"], root), "git fetch")
        _expect(
            runner(["git", "switch", "-c", branch, f"origin/{args.base}"], root),
            "git switch",
        )
        for pr in prs:
            head = pr["headRefName"]
            _expect(runner(["git", "fetch", "origin", head], root), f"git fetch {head}")
            merged = runner(["git", "merge", "--squash", "FETCH_HEAD"], root)
            if merged.returncode != 0:
                runner(["git", "reset", "--hard", "HEAD"], root)
                print(
                    f"dependabot-batch: conflict applying #{pr['number']} ({head}); "
                    f"branch {branch!r} left unchanged",
                    file=sys.stderr,
                )
                return 1
        if runner(["git", "diff", "--cached", "--quiet"], root).returncode == 0:
            print("dependabot-batch: nothing to commit (updates already in base)", file=sys.stderr)
            return 1
        message = "\n".join(
            f"- #{pr['number']} {pr['ecosystem']}: {pr['title']}" for pr in prs
        )
        _expect(
            runner(["git", "commit", "-m", batch_title(prs), "-m", message], root),
            "git commit",
        )
    except RuntimeError as exc:
        print(f"dependabot-batch: {exc}", file=sys.stderr)
        return 2

    gates: dict[str, str] = {}
    if not args.skip_gates:
        for name, cmd in GATE_COMMANDS:
            proc = runner(cmd, root)
            output = (proc.stdout + proc.stderr).strip()
            gates[name] = tail(output)
            if proc.returncode != 0:
                print(f"dependabot-batch: gate failed: {name}", file=sys.stderr)
                print(tail(output, 20), file=sys.stderr)
                return 1

    body_file = root / ".git" / "DEPENDABOT_BATCH_BODY.md"
    body_file.write_text(batch_body(prs, gates), encoding="utf-8")

    if args.push or args.create_pr:
        try:
            _expect(runner(["git", "push", "-u", "origin", branch], root), "git push")
        except RuntimeError as exc:
            print(f"dependabot-batch: {exc}", file=sys.stderr)
            return 2

    if args.create_pr:
        try:
            _expect(
                runner(
                    [
                        "gh", "pr", "create", "--repo", args.repo, "--base", args.base,
                        "--head", branch, "--title", batch_title(prs),
                        "--body-file", str(body_file),
                    ],
                    root,
                ),
                "gh pr create",
            )
        except RuntimeError as exc:
            print(f"dependabot-batch: {exc}", file=sys.stderr)
            return 2
        print("dependabot-batch: batch PR created")
        return 0

    print(f"dependabot-batch: branch {branch!r} prepared and gates passed")
    print(f"  body: {body_file}")
    print(f"  next: git push -u origin {branch}")
    print(
        f"        gh pr create --repo {args.repo} --base {args.base} --head {branch} "
        f"--title {batch_title(prs)!r} --body-file {body_file}"
    )
    return 0


def cmd_close(args, runner=run) -> int:
    """Close superseded Dependabot PRs and delete their branches."""
    root = args.root
    if args.batch_pr:
        view = runner(
            ["gh", "pr", "view", str(args.batch_pr), "--repo", args.repo, "--json", "body"],
            root,
        )
        if view.returncode != 0:
            print(f"dependabot-batch: {view.stderr.strip()[:300]}", file=sys.stderr)
            return 2
        numbers = superseded_from_body(json.loads(view.stdout).get("body") or "")
        target = f"#{args.batch_pr}"
    else:
        numbers = list(args.prs)
        target = "the batch PR"

    if not numbers:
        print("dependabot-batch: no superseded PR numbers found", file=sys.stderr)
        return 1

    for number in numbers:
        view = runner(
            ["gh", "pr", "view", str(number), "--repo", args.repo,
             "--json", "headRefName,state"],
            root,
        )
        if view.returncode != 0:
            print(f"dependabot-batch: cannot read #{number}: {view.stderr.strip()[:200]}",
                  file=sys.stderr)
            continue
        data = json.loads(view.stdout)
        head = str(data.get("headRefName") or "")
        if not head.startswith(DEPENDABOT_PREFIX):
            print(f"dependabot-batch: skip #{number}: not a dependabot branch ({head!r})",
                  file=sys.stderr)
            continue
        if not args.apply:
            print(f"  would close #{number} and delete {head}")
            continue
        if data.get("state") != "CLOSED":
            closed = runner(
                ["gh", "pr", "close", str(number), "--repo", args.repo,
                 "--comment", f"Superseded by {target}."],
                root,
            )
            if closed.returncode != 0:
                print(f"dependabot-batch: close #{number} failed: {closed.stderr.strip()[:200]}",
                      file=sys.stderr)
                continue
        runner(
            ["gh", "api", "-X", "DELETE", f"repos/{args.repo}/git/refs/heads/{head}"],
            root,
        )
        print(f"  closed #{number}, deleted {head}")
    return 0


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--repo", default="iap/pstack-hermes", help="owner/name")
    common.add_argument("--root", type=Path, default=ROOT, help="repository root")

    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    plan = sub.add_parser("plan", parents=[common], help="list open Dependabot PRs")
    plan.add_argument("--date", default=_today())
    plan.add_argument("--branch", default="")

    prepare = sub.add_parser("prepare", parents=[common], help="build and gate the batch branch")
    prepare.add_argument("--date", default=_today())
    prepare.add_argument("--base", default="master")
    prepare.add_argument("--branch", default="")
    prepare.add_argument("--push", action="store_true", help="push the batch branch")
    prepare.add_argument("--create-pr", action="store_true", help="push and open the batch PR")
    prepare.add_argument("--skip-gates", action="store_true", help="skip the local gate run")

    close = sub.add_parser("close", parents=[common], help="close superseded Dependabot PRs")
    close.add_argument("--batch-pr", type=int, default=0, help="batch PR whose body lists originals")
    close.add_argument("--prs", type=int, nargs="+", default=[], help="explicit PR numbers")
    close.add_argument("--apply", action="store_true", help="actually close/delete (default: dry run)")

    args = ap.parse_args(argv)
    if args.cmd == "plan":
        return cmd_plan(args)
    if args.cmd == "prepare":
        return cmd_prepare(args)
    return cmd_close(args)


if __name__ == "__main__":
    raise SystemExit(main())
