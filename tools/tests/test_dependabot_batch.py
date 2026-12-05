"""dependabot_batch: the maintainer-run Dependabot no-waiver remedy."""

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import dependabot_batch  # noqa: E402
import pr_checklist  # noqa: E402

RAW = [
    {
        "number": 267,
        "title": "bump astral-sh/setup-uv in the actions group",
        "headRefName": "dependabot/github_actions/master/actions-minor-patch-abc",
        "url": "https://example/267",
        "author": "dependabot[bot]",
        "headRepo": "iap/pstack-hermes",
    },
    {
        "number": 269,
        "title": "bump pyyaml in the uv group",
        "headRefName": "dependabot/uv/master/uv-minor-patch-def",
        "url": "https://example/269",
        "author": "dependabot[bot]",
        "headRepo": "iap/pstack-hermes",
    },
    {
        "number": 100,
        "title": "a human change",
        "headRefName": "feature/thing",
        "url": "https://example/100",
        "author": "someone",
        "headRepo": "iap/pstack-hermes",
    },
    {
        "number": 101,
        "title": "fork with a dependabot-looking branch",
        "headRefName": "dependabot/uv/master/uv-minor-patch-xyz",
        "url": "https://example/101",
        "author": "dependabot[bot]",
        "headRepo": "evil/fork",
    },
    {
        "number": 102,
        "title": "spoofed author on an origin branch",
        "headRefName": "dependabot/uv/master/uv-minor-patch-spoof",
        "url": "https://example/102",
        "author": "trickster",
        "headRepo": "iap/pstack-hermes",
    },
]

REPO = "iap/pstack-hermes"


def _proc(returncode=0, stdout="", stderr=""):
    return subprocess.CompletedProcess([], returncode, stdout, stderr)


class FakeRunner:
    def __init__(self, mapping):
        self.mapping = mapping
        self.calls = []

    def __call__(self, cmd, cwd=None):
        self.calls.append(cmd)
        key = " ".join(cmd)
        for prefix, result in self.mapping:
            if key.startswith(prefix):
                return result
        return _proc(0, "", "")


def _prs():
    return dependabot_batch.parse_prs(json.dumps(RAW), REPO)


def _verification(body):
    return body.split("## Verification", 1)[1].split("## Notes", 1)[0]


def _close_args(**kwargs):
    base = dict(batch_pr=0, prs=[], apply=True, repo=REPO, root=Path("."))
    base.update(kwargs)
    return SimpleNamespace(**base)


def test_batch_branch():
    assert dependabot_batch.batch_branch("2026-12-08") == "chore/dependabot-batch-2026-12-08"


def test_parse_prs_keeps_only_genuine_origin_dependabot_prs():
    out = _prs()
    assert [pr["number"] for pr in out] == [267, 269]
    assert out[0]["ecosystem"] == "github_actions"
    assert out[1]["ecosystem"] == "uv"


def test_fetch_open_prs_parses_paginated_ndjson():
    ndjson = "\n".join(json.dumps(row) for row in RAW)
    runner = FakeRunner([("gh api --paginate", _proc(0, ndjson, ""))])
    out = dependabot_batch.fetch_open_prs(REPO, runner)
    assert [pr["number"] for pr in out] == [267, 269]


def test_supersedes_marker_roundtrip():
    marker = dependabot_batch.supersedes_marker(_prs())
    assert dependabot_batch.superseded_from_body(marker) == [267, 269]
    assert dependabot_batch.superseded_from_body("nothing here") == []


def test_batch_title_pluralization():
    assert (
        dependabot_batch.batch_title(_prs())
        == "chore(deps): weekly dependabot batch (2 updates)"
    )
    assert (
        dependabot_batch.batch_title(_prs()[:1])
        == "chore(deps): weekly dependabot batch (1 update)"
    )


def test_tail_keeps_last_lines():
    assert dependabot_batch.tail("\n".join(str(i) for i in range(20)), 3) == "17\n18\n19"
    assert dependabot_batch.tail("", 3) == "n/a"


def test_batch_body_checks_only_gates_that_ran():
    body = dependabot_batch.batch_body(
        _prs(),
        {
            "ruff": "All checks passed!",
            "pytest": "495 passed",
            "validate": "static: PASS; gold manifest: PASS; gold load: PASS",
            "scanner": "scanner-clean invariants: OK",
        },
        poteto_touched=False,
        skipped=False,
    )
    assert "- [x] `uv run --frozen ruff check tools`" in body
    assert "- [x] `uv run --frozen pytest -q`" in body
    assert "#267" in body and "#269" in body
    assert dependabot_batch.superseded_from_body(body) == [267, 269]
    assert pr_checklist.check_box_evidence(_verification(body)) == []


def test_batch_body_skip_gates_leaves_boxes_unchecked():
    body = dependabot_batch.batch_body(_prs(), {}, poteto_touched=False, skipped=True)
    assert "- [ ] `uv run --frozen ruff check tools`" in body
    assert "not run (--skip-gates)" in body
    assert "- [x] `uv run --frozen ruff check tools`" not in body


def test_prepare_refuses_create_pr_with_skipped_gates():
    runner = FakeRunner([])
    args = SimpleNamespace(
        skip_gates=True, create_pr=True, repo=REPO, root=Path("."),
        date="2026-12-08", base="master", branch="", push=False,
    )
    assert dependabot_batch.cmd_prepare(args, runner) == 2
    assert runner.calls == []


def test_close_refuses_unmerged_batch_before_any_action():
    body = {"body": "<!-- supersedes: #267 -->", "state": "OPEN", "mergedAt": None}
    runner = FakeRunner(
        [
            (
                f"gh pr view 300 --repo {REPO} --json body,state,mergedAt",
                _proc(0, json.dumps(body), ""),
            ),
        ]
    )
    assert dependabot_batch.cmd_close(_close_args(batch_pr=300), runner) == 1
    joined = [" ".join(call) for call in runner.calls]
    assert not any("gh pr close" in line for line in joined)
    assert not any("DELETE" in line for line in joined)


def test_close_after_merge_closes_and_deletes():
    batch = {"body": "<!-- supersedes: #267 -->", "state": "MERGED", "mergedAt": "2026-12-08"}
    original = {"headRefName": "dependabot/uv/master/uv-minor-patch-def", "state": "OPEN"}
    head = original["headRefName"]
    runner = FakeRunner(
        [
            (
                f"gh pr view 300 --repo {REPO} --json body,state,mergedAt",
                _proc(0, json.dumps(batch), ""),
            ),
            (
                f"gh pr view 267 --repo {REPO} --json headRefName,state",
                _proc(0, json.dumps(original), ""),
            ),
            (f"gh pr close 267 --repo {REPO}", _proc(0, "", "")),
            (f"gh api -X DELETE repos/{REPO}/git/refs/heads/{head}", _proc(0, "", "")),
        ]
    )
    assert dependabot_batch.cmd_close(_close_args(batch_pr=300), runner) == 0
    joined = [" ".join(call) for call in runner.calls]
    assert any("gh pr close 267" in line for line in joined)
    assert any("DELETE" in line and head in line for line in joined)


def test_close_reports_a_failed_delete():
    original = {"headRefName": "dependabot/uv/master/uv-minor-patch-def", "state": "OPEN"}
    head = original["headRefName"]
    runner = FakeRunner(
        [
            (
                f"gh pr view 267 --repo {REPO} --json headRefName,state",
                _proc(0, json.dumps(original), ""),
            ),
            (f"gh pr close 267 --repo {REPO}", _proc(0, "", "")),
            (f"gh api -X DELETE repos/{REPO}/git/refs/heads/{head}", _proc(1, "", "403")),
        ]
    )
    assert dependabot_batch.cmd_close(_close_args(prs=[267]), runner) == 1


def test_close_reports_a_failed_lookup():
    runner = FakeRunner(
        [
            (
                f"gh pr view 267 --repo {REPO} --json headRefName,state",
                _proc(1, "", "not found"),
            ),
        ]
    )
    assert dependabot_batch.cmd_close(_close_args(prs=[267]), runner) == 1
