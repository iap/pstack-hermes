"""dependabot_batch: the maintainer-run Dependabot no-waiver remedy."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import dependabot_batch  # noqa: E402
import pr_checklist  # noqa: E402

RAW = [
    {
        "number": 267,
        "title": "bump astral-sh/setup-uv in the actions group",
        "headRefName": "dependabot/github_actions/master/actions-minor-patch-abc",
        "url": "https://example/267",
    },
    {
        "number": 269,
        "title": "bump pyyaml in the uv group",
        "headRefName": "dependabot/uv/master/uv-minor-patch-def",
        "url": "https://example/269",
    },
    {
        "number": 100,
        "title": "a human change",
        "headRefName": "feature/thing",
        "url": "https://example/100",
    },
]


def _prs():
    return dependabot_batch.parse_prs(json.dumps(RAW))


def _verification(body: str) -> str:
    return body.split("## Verification", 1)[1].split("## Notes", 1)[0]


def test_batch_branch():
    assert (
        dependabot_batch.batch_branch("2026-12-08")
        == "chore/dependabot-batch-2026-12-08"
    )


def test_parse_prs_filters_to_dependabot_and_sorts():
    out = _prs()
    assert [pr["number"] for pr in out] == [267, 269]
    assert out[0]["ecosystem"] == "github_actions"
    assert out[1]["ecosystem"] == "uv"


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


def test_batch_body_satisfies_pr_checklist():
    body = dependabot_batch.batch_body(
        _prs(),
        {
            "ruff": "All checks passed!",
            "pytest": "489 passed",
            "validate": "static: PASS; gold manifest: PASS; gold load: PASS",
            "scanner": "scanner-clean invariants: OK",
        },
    )
    assert "## Bot review (gate)" in body
    assert "#267" in body and "#269" in body
    assert dependabot_batch.superseded_from_body(body) == [267, 269]
    assert pr_checklist.check_box_evidence(_verification(body)) == []
