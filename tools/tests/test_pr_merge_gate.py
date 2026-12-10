"""Tests for the pre-merge bot-review gate (tools/pr_merge_gate.py).

Pure-function tests: no `gh`, no network. The CLI half is exercised by hand
before a merge; these tests pin the verdict logic the gate depends on, including
the four ways a naive name-only check could be fooled.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("pr_merge_gate", ROOT / "tools" / "pr_merge_gate.py")
assert SPEC and SPEC.loader
gate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gate)


def run(name, conclusion, *, status="completed", app="coderabbitai"):
    return {
        "name": name,
        "status": status,
        "conclusion": conclusion,
        "app": {"slug": app} if app else None,
    }


BODY_CLEAN = """# Pull request

## Verification
- [x] things

## Bot review (gate)
- [x] Qodo [bot] findings triaged (fixed or answered with evidence) on this head
- [x] CodeRabbit requested (`@coderabbitai full review` / `review`) and clean on this head
- [x] All Bot 1 + Bot 2 review threads resolved
- [x] No `skipping` / `pending` CodeRabbit check
- [x] Round ledger comment updated
"""

CR_CLEAN = run("CodeRabbit", "success")
BUILD_OK = run("build (ubuntu-latest)", "success", app="github-actions")
QODO_OK = run("Qodo Merge", "success", app="qodo-ai")


def test_clean_rollup_and_body_pass():
    assert gate.evaluate([BUILD_OK, QODO_OK, CR_CLEAN], BODY_CLEAN) == []


def test_coderabbit_skipping_blocks():
    problems = gate.evaluate([CR_CLEAN | {"conclusion": "skipped"}], BODY_CLEAN)
    assert any("not clean" in p for p in problems)


def test_failed_coderabbit_blocks():
    problems = gate.evaluate([CR_CLEAN | {"conclusion": "failure"}], BODY_CLEAN)
    assert any("check failed: CodeRabbit" in p for p in problems)


def test_missing_coderabbit_check_blocks():
    problems = gate.evaluate([BUILD_OK], BODY_CLEAN)
    assert any("no CodeRabbit check" in p for p in problems)


def test_forged_coderabbit_name_blocks():
    forged = run("CodeRabbit", "success", app="evil-workflow")
    problems = gate.evaluate([forged], BODY_CLEAN)
    assert any("not 'coderabbitai'" in p for p in problems)


def test_unfinished_check_blocks():
    problems = gate.evaluate([CR_CLEAN, run("ci", "", status="in_progress", app="github-actions")], BODY_CLEAN)
    assert any("not finished: ci" in p for p in problems)


def test_failed_check_blocks():
    problems = gate.evaluate([CR_CLEAN, run("ci", "failure", app="github-actions")], BODY_CLEAN)
    assert any("check failed: ci" in p for p in problems)


def test_unchecked_bot_box_blocks():
    body = BODY_CLEAN.replace("- [x] CodeRabbit requested", "- [ ] CodeRabbit requested")
    problems = gate.evaluate([CR_CLEAN], body)
    assert any("bot-review box unchecked" in p for p in problems)


def test_missing_bot_section_blocks():
    body = "# Pull request\n\n## Verification\n- [x] things\n"
    problems = gate.evaluate([CR_CLEAN], body)
    assert any("no '## Bot review (gate)' section" in p for p in problems)


def test_boxes_outside_the_bot_section_are_ignored():
    body = BODY_CLEAN.replace("## Verification\n- [x] things", "## Verification\n- [ ] unrelated")
    assert gate.evaluate([CR_CLEAN], body) == []


def test_legacy_status_context_shape_is_accepted():
    rollup = [{"context": "CodeRabbit", "state": "success"}]
    problems = gate.evaluate(rollup, BODY_CLEAN)
    # No app provenance on a status context: treated as unverifiable, not clean.
    assert any("no app provenance" in p for p in problems)

def test_empty_bot_section_blocks():
    body = "# Pull request\n\n## Bot review (gate)\n\n"
    problems = gate.evaluate([CR_CLEAN], body)
    assert any("no '## Bot review (gate)' section" in p for p in problems)


def test_legacy_status_pending_blocks():
    problems = gate.evaluate([CR_CLEAN, {"context": "external-ci", "state": "pending"}], BODY_CLEAN)
    assert any("not finished: external-ci" in p for p in problems)


def test_legacy_status_failure_blocks():
    problems = gate.evaluate([CR_CLEAN, {"context": "external-ci", "state": "failure"}], BODY_CLEAN)
    assert any("check failed: external-ci" in p for p in problems)


def test_stale_coderabbit_conclusion_blocks():
    problems = gate.evaluate([CR_CLEAN | {"conclusion": "stale"}], BODY_CLEAN)
    assert any("check failed: CodeRabbit (STALE)" in p for p in problems)


def test_coderabbit_neutral_blocks():
    problems = gate.evaluate([CR_CLEAN | {"conclusion": "neutral"}], BODY_CLEAN)
    assert any("only `success` counts" in p for p in problems)

def test_missing_attestation_box_blocks():
    body = BODY_CLEAN.replace(
        "- [x] Qodo [bot] findings triaged (fixed or answered with evidence) on this head\n", ""
    )
    problems = gate.evaluate([CR_CLEAN], body)
    assert any("attestation missing: Qodo findings triaged" in p for p in problems)


def test_combined_status_context_blocks():
    problems = gate.evaluate(
        [CR_CLEAN, {"context": "combined status", "state": "failure"}], BODY_CLEAN
    )
    assert any("check failed: combined status" in p for p in problems)

def test_empty_commit_status_is_not_pending():
    # GitHub returns state=pending with no contexts when nothing ever reported.
    pages = [{"state": "pending", "total_count": 0, "statuses": []}]
    assert gate.status_entries(pages) == []


def test_paginated_statuses_are_merged():
    pages = [
        {"state": "failure", "statuses": [{"context": "ci", "state": "failure"}]},
        {"state": "success", "statuses": [{"context": "lint", "state": "success"}]},
    ]
    entries = gate.status_entries(pages)
    assert [e["context"] for e in entries] == ["ci", "lint"]


def test_unexplained_combined_state_is_surfaced():
    pages = [{"state": "failure", "statuses": [{"context": "ci", "state": "success"}]}]
    entries = gate.status_entries(pages)
    assert any(e["context"] == "combined status" and e["state"] == "FAILURE" for e in entries)


def test_superseded_skipped_run_does_not_block_latest_success():
    old = CR_CLEAN | {"conclusion": "skipped", "started_at": "2026-01-01T00:00:00Z", "id": 1}
    new = CR_CLEAN | {"started_at": "2026-01-01T01:00:00Z", "id": 2}
    assert gate.evaluate([old, new], BODY_CLEAN) == []


def test_later_skipped_run_supersedes_earlier_success_and_blocks():
    old = CR_CLEAN | {"started_at": "2026-01-01T00:00:00Z", "id": 1}
    new = CR_CLEAN | {"conclusion": "skipped", "started_at": "2026-01-01T01:00:00Z", "id": 2}
    problems = gate.evaluate([old, new], BODY_CLEAN)
    assert any("not clean" in p for p in problems)


def test_forged_success_does_not_supersede_real_skipped():
    forged = run("CodeRabbit", "success", app="evil-workflow") | {
        "started_at": "2026-01-01T02:00:00Z",
        "id": 3,
    }
    real_skipped = CR_CLEAN | {
        "conclusion": "skipped",
        "started_at": "2026-01-01T00:00:00Z",
        "id": 1,
    }
    problems = gate.evaluate([forged, real_skipped], BODY_CLEAN)
    assert any("not 'coderabbitai'" in p for p in problems)
    assert any("not clean" in p for p in problems)


def test_asterisk_unchecked_box_blocks():
    body = BODY_CLEAN.replace("- [x] Qodo [bot] findings triaged", "* [ ] Qodo [bot] findings triaged")
    problems = gate.evaluate([CR_CLEAN], body)
    assert any("bot-review box unchecked" in p for p in problems)


def test_unresolved_threads_block_when_reported():
    problems = gate.evaluate([CR_CLEAN], BODY_CLEAN, unresolved_threads=2)
    assert any("unresolved review threads: 2" in p for p in problems)
    assert gate.evaluate([CR_CLEAN], BODY_CLEAN, unresolved_threads=0) == []


def test_ledger_head_mismatch_blocks_and_match_passes():
    head = "a" * 40
    review = {"commit_id": head, "body": "review summary"}
    assert gate.evaluate(
        [CR_CLEAN], BODY_CLEAN, ledger_head=head, head_sha=head, coderabbit_review=review
    ) == []
    problems = gate.evaluate(
        [CR_CLEAN], BODY_CLEAN, ledger_head="b" * 40, head_sha=head, coderabbit_review=review
    )
    assert any("round-ledger head" in p for p in problems)
    problems = gate.evaluate(
        [CR_CLEAN], BODY_CLEAN, ledger_head=None, head_sha=head, coderabbit_review=review
    )
    assert any("no round-ledger comment" in p for p in problems)


def test_coderabbit_review_must_be_on_the_head():
    head = "a" * 40
    problems = gate.evaluate(
        [CR_CLEAN], BODY_CLEAN, head_sha=head,
        coderabbit_review={"commit_id": "b" * 40, "body": "summary"},
    )
    assert any("CodeRabbit latest review is on" in p for p in problems)


def test_coderabbit_review_on_an_ancestor_passes_with_a_clean_head_check():
    head = "a" * 40
    assert gate.evaluate(
        [CR_CLEAN], BODY_CLEAN, head_sha=head, ledger_head=head,
        coderabbit_review={"commit_id": "b" * 40, "body": "summary"},
        coderabbit_review_ancestor=True,
    ) == []


def test_coderabbit_clean_check_without_review_object_passes():
    # CodeRabbit can finish clean without publishing a review object; a real
    # SUCCESS check from its app plus zero unresolved threads is a verdict.
    head = "a" * 40
    assert gate.evaluate(
        [CR_CLEAN], BODY_CLEAN, head_sha=head, ledger_head=head, unresolved_threads=0
    ) == []


def test_coderabbit_clean_check_without_review_object_blocks_on_unresolved():
    head = "a" * 40
    problems = gate.evaluate(
        [CR_CLEAN], BODY_CLEAN, head_sha=head, ledger_head=head, unresolved_threads=1
    )
    assert any("no CodeRabbit review found" in p for p in problems)


def test_coderabbit_clean_check_without_review_object_blocks_unknown_threads():
    # unresolved_threads None (e.g. offline) cannot prove clean: fail closed.
    head = "a" * 40
    problems = gate.evaluate([CR_CLEAN], BODY_CLEAN, head_sha=head, ledger_head=head)
    assert any("no CodeRabbit review found" in p for p in problems)


def test_coderabbit_noop_check_without_review_object_blocks():
    head = "a" * 40
    problems = gate.evaluate(
        [CR_CLEAN | {"output": {"title": "Review limit reached"}}],
        BODY_CLEAN, head_sha=head, ledger_head=head, unresolved_threads=0,
    )
    assert any("no-op or rate-limit" in p for p in problems)
    assert any("no CodeRabbit review found" in p for p in problems)


def test_coderabbit_clean_and_skipped_runs_still_block():
    # A clean run must not mask a separate non-clean CodeRabbit identity.
    head = "a" * 40
    problems = gate.evaluate(
        [CR_CLEAN, run("CodeRabbit Review", "skipped")],
        BODY_CLEAN, head_sha=head, ledger_head=head, unresolved_threads=0,
    )
    assert any("not clean" in p for p in problems)


def test_coderabbit_non_review_check_does_not_clear():
    # Only the review check named `CodeRabbit` proves a review ran; a passing
    # pre-merge check from the same app must not satisfy the fallback.
    head = "a" * 40
    problems = gate.evaluate(
        [run("CodeRabbit Pre-Merge Checks", "success")],
        BODY_CLEAN, head_sha=head, ledger_head=head, unresolved_threads=0,
    )
    assert any("no CodeRabbit review found" in p for p in problems)


def test_coderabbit_check_from_another_pr_does_not_clear():
    # A commit-scoped check not bound to this PR (number + base) fails closed.
    head = "a" * 40
    problems = gate.evaluate(
        [CR_CLEAN | {"_pr_bound": False}],
        BODY_CLEAN, head_sha=head, ledger_head=head, unresolved_threads=0,
    )
    assert any("no CodeRabbit review found" in p for p in problems)


def test_bind_runs_to_pr_prefers_numbers_then_details_url():
    link = "https://app.coderabbit.ai/change-stack/iap/pstack-hermes/pull/348"
    runs = [
        {"name": "CodeRabbit", "pull_requests": [{"number": 348}], "details_url": ""},
        {"name": "CodeRabbit", "pull_requests": [{"number": 349}], "details_url": ""},
        {"name": "CodeRabbit", "pull_requests": [], "details_url": link},
        # ambiguous association (this PR plus another) fails even with a link
        {"name": "CodeRabbit", "pull_requests": [{"number": 348}, {"number": 350}],
         "details_url": link},
    ]
    gate._bind_runs_to_pr(runs, 348)
    assert [r["_pr_bound"] for r in runs] == [True, False, True, False]


def test_bind_runs_to_pr_empty_without_link_fails_closed():
    runs = [{"name": "CodeRabbit", "pull_requests": []}]
    gate._bind_runs_to_pr(runs, 348)
    assert runs[0]["_pr_bound"] is False


def test_coderabbit_noop_check_blocks_but_quoted_phrase_does_not():
    head = "a" * 40
    review = {"commit_id": head, "body": "summary"}
    problems = gate.evaluate(
        [CR_CLEAN | {"output": {"title": "No files to review"}}],
        BODY_CLEAN, head_sha=head, ledger_head=head, coderabbit_review=review,
    )
    assert any("no-op or rate-limit" in p for p in problems)
    quoted = gate.evaluate(
        [CR_CLEAN], BODY_CLEAN, head_sha=head, ledger_head=head,
        coderabbit_review={
            "commit_id": head,
            "body": "I checked the 'no files to review' wording",
        },
    )
    assert quoted == []


def test_qodo_review_must_be_on_the_head():
    head = "a" * 40
    review = {"commit_id": head, "body": "summary"}
    problems = gate.evaluate(
        [CR_CLEAN], BODY_CLEAN, head_sha=head, coderabbit_review=review,
        qodo_commit="b" * 40,
    )
    assert any("Qodo review is on" in p for p in problems)
    assert gate.evaluate(
        [CR_CLEAN], BODY_CLEAN, head_sha=head, ledger_head=head,
        coderabbit_review=review, qodo_commit="b" * 40, qodo_no_review=True,
    ) == []


def test_ledger_no_qodo_is_head_specific_and_manual_only():
    head = "a" * 40
    body = (
        "<!-- round-ledger -->\n<!-- round-ledger:auto:start -->\n"
        "- Qodo: no review on " + head + "\n<!-- round-ledger:auto:end -->\n"
        "<!-- round-ledger:manual -->\n- Qodo: no review on " + head + "\n"
    )
    assert gate._ledger_no_qodo(head, [_ledger_comment(body)])
    assert not gate._ledger_no_qodo("b" * 40, [_ledger_comment(body)])
    auto_only = body.replace("<!-- round-ledger:manual -->\n", "")
    assert not gate._ledger_no_qodo(head, [_ledger_comment(auto_only)])


def test_fork_pr_checks_review_head_but_not_ledger():
    head = "a" * 40
    problems = gate.evaluate(
        [CR_CLEAN], BODY_CLEAN, head_sha=head, ledger_required=False,
        coderabbit_review={"commit_id": "b" * 40, "body": "summary"},
    )
    assert any("CodeRabbit latest review" in p for p in problems)
    assert not any("round-ledger" in p for p in problems)
    assert gate.evaluate(
        [CR_CLEAN], BODY_CLEAN, head_sha=head, ledger_required=False,
        coderabbit_review={"commit_id": head, "body": "summary"},
    ) == []


def test_contradictory_duplicate_box_is_reported():
    body = BODY_CLEAN.replace(
        "- [x] Qodo [bot] findings triaged (fixed or answered with evidence) on this head",
        "- [x] Qodo [bot] findings triaged (fixed or answered with evidence) on this head\n"
        "- [ ] Qodo [bot] findings triaged (duplicate)",
    )
    problems = gate.evaluate([CR_CLEAN], body)
    assert any("bot-review box unchecked" in p for p in problems)


def test_required_box_needle_must_match_its_own_checked_box():
    body = BODY_CLEAN.replace(
        "- [x] Qodo [bot] findings triaged (fixed or answered with evidence) on this head",
        "- [x] qodo",
    )
    problems = gate.evaluate([CR_CLEAN], body)
    assert any("attestation missing: Qodo findings triaged" in p for p in problems)


def test_latest_coderabbit_review_and_qodo_commit_helpers():
    reviews = [
        {"id": 1, "user": {"login": "coderabbitai[bot]"}, "commit_id": "a" * 40,
         "submitted_at": "2026-01-01T00:00:00Z", "body": "old"},
        {"id": 2, "user": {"login": "coderabbitai[bot]"}, "commit_id": "b" * 40,
         "submitted_at": "2026-01-02T00:00:00Z", "body": "new"},
        {"id": 3, "user": {"login": "someone"}, "commit_id": "c" * 40,
         "submitted_at": "2026-01-03T00:00:00Z", "body": "other"},
        {"id": 4, "user": {"login": "coderabbitai-fake"}, "commit_id": "d" * 40,
         "submitted_at": "2026-01-04T00:00:00Z", "body": "spoof"},
    ]
    assert gate._latest_coderabbit_review(reviews)["commit_id"] == "b" * 40
    comments = [
        {"id": 1, "user": {"login": "qodo-code-review[bot]"}, "created_at": "2026-01-01",
         "body": "https://github.com/o/r/commit/" + "a" * 40},
        {"id": 2, "user": {"login": "qodo-code-review[bot]"}, "created_at": "2026-01-02",
         "body": "old https://github.com/o/r/commit/" + "a" * 40
                 + " new https://github.com/o/r/commit/" + "b" * 40},
        {"id": 3, "user": {"login": "someone"}, "created_at": "2026-01-03",
         "body": "https://github.com/o/r/commit/" + "c" * 40},
        {"id": 4, "user": {"login": "qodo-user"}, "created_at": "2026-01-04",
         "body": "https://github.com/o/r/commit/" + "d" * 40},
    ]
    assert gate._latest_qodo_commit(comments) == "b" * 40
    assert gate._flatten_pages([[{"a": 1}], [{"b": 2}]]) == [{"a": 1}, {"b": 2}]


def test_late_completion_does_not_supersede_newer_started_run():
    old = CR_CLEAN | {
        "started_at": "2026-01-01T00:00:00Z",
        "completed_at": "2026-01-01T03:00:00Z",
        "id": 1,
    }
    new = CR_CLEAN | {
        "conclusion": "skipped",
        "started_at": "2026-01-01T01:00:00Z",
        "completed_at": "2026-01-01T01:30:00Z",
        "id": 2,
    }
    problems = gate.evaluate([old, new], BODY_CLEAN)
    assert any("not clean" in p for p in problems)


def _threads_page(nodes, *, has_next=False, cursor=None):
    return {
        "data": {
            "repository": {
                "pullRequest": {
                    "reviewThreads": {
                        "nodes": nodes,
                        "pageInfo": {"hasNextPage": has_next, "endCursor": cursor},
                    }
                }
            }
        }
    }


def test_threads_page_counts_and_validates():
    import pytest

    count, nxt = gate._threads_page(
        _threads_page([{"isResolved": True}, {"isResolved": False}]), set()
    )
    assert (count, nxt) == (1, None)
    seen: set[str] = set()
    count, nxt = gate._threads_page(
        _threads_page([], has_next=True, cursor="c1"), seen
    )
    assert (count, nxt) == (0, "c1")
    with pytest.raises(RuntimeError):
        gate._threads_page(_threads_page([], has_next=True, cursor="c1"), seen)
    with pytest.raises(RuntimeError):
        gate._threads_page(_threads_page([], has_next=True, cursor=None), set())
    with pytest.raises(RuntimeError):
        gate._threads_page(_threads_page([{"isResolved": "yes"}]), set())
    with pytest.raises(RuntimeError):
        gate._threads_page({"data": {}}, set())


def _ledger_comment(body, login="github-actions[bot]"):
    return {"user": {"login": login}, "body": body}


def test_ledger_head_reads_only_the_generated_block_of_first_marked_comment():
    head = "a" * 40
    good = (
        "<!-- round-ledger -->\n<!-- round-ledger:auto:start -->\n"
        f"- head: `{head}`\n<!-- round-ledger:auto:end -->\n"
        "<!-- round-ledger:manual -->\n- triage\n"
    )
    assert gate._ledger_head([_ledger_comment(good)]) == head
    stray_manual = (
        "<!-- round-ledger -->\n<!-- round-ledger:auto:start -->\n"
        "- CI checks: x\n<!-- round-ledger:auto:end -->\n"
        f"<!-- round-ledger:manual -->\n- head: `{head}`\n"
    )
    assert gate._ledger_head([_ledger_comment(stray_manual)]) is None
    later_duplicate = _ledger_comment(good)
    assert gate._ledger_head([_ledger_comment(stray_manual), later_duplicate]) == head
    assert gate._ledger_head([_ledger_comment(good, login="someone-else")]) is None
    assert gate._ledger_head([]) is None


def test_ledger_applies_only_to_same_repo_prs():
    assert gate._ledger_applies("iap/pstack-hermes", "iap/pstack-hermes")
    assert gate._ledger_applies("IAP/Pstack-Hermes", "iap/pstack-hermes")
    assert not gate._ledger_applies("fork/pstack-hermes", "iap/pstack-hermes")
    assert not gate._ledger_applies(None, "iap/pstack-hermes")


def test_offline_mode_fails_closed_unless_allowed(tmp_path, capsys):
    runs = tmp_path / "runs.json"
    body = tmp_path / "body.md"
    runs.write_text(gate.json.dumps([CR_CLEAN]), encoding="utf-8")
    body.write_text(BODY_CLEAN, encoding="utf-8")
    assert gate.main(["1", "--json", str(runs), "--body-file", str(body)]) == 1
    assert "offline mode" in capsys.readouterr().err
    assert gate.main(
        ["1", "--json", str(runs), "--body-file", str(body), "--allow-incomplete"]
    ) == 0
    assert gate.main(["1", "--json", str(runs)]) == 2


def test_queued_newer_run_without_start_time_supersedes_older_success():
    old = CR_CLEAN | {"started_at": "2026-01-01T00:00:00Z", "id": 1}
    queued = CR_CLEAN | {
        "conclusion": "",
        "status": "queued",
        "started_at": None,
        "id": 2,
    }
    problems = gate.evaluate([old, queued], BODY_CLEAN)
    assert any("not finished: CodeRabbit" in p for p in problems)


def test_synthetic_combined_failure_survives_same_named_real_context():
    real = {
        "context": "combined status",
        "state": "success",
        "id": 5,
        "created_at": "2026-01-01T00:00:00Z",
    }
    synthetic = {"context": "combined status", "state": "failure", "_synthetic": True}
    problems = gate.evaluate([CR_CLEAN, real, synthetic], BODY_CLEAN)
    assert any("check failed: combined status (FAILURE)" in p for p in problems)


def _comment(login, body, created="2026-01-01T00:00:00Z"):
    return {"user": {"login": login}, "body": body, "created_at": created}


def test_trigger_times_counts_human_requests_only():
    comments = [
        _comment("iap", "@coderabbitai full review", "2026-01-01T01:00:00Z"),
        _comment("iap", "@coderabbitai review", "2026-01-01T02:00:00Z"),
        _comment("coderabbitai[bot]", "@coderabbitai review"),  # bot reply
        _comment("qodo-code-review[bot]", "@coderabbitai review"),
        _comment("iap", "```\n@coderabbitai review\n```"),  # quoted in a fence
        _comment("iap", "@coderabbitai resolve"),  # a command, not a request
        _comment("iap", "@coderabbitai rate limit"),
    ]
    assert gate._trigger_times(comments) == [
        ("2026-01-01T01:00:00Z", True),
        ("2026-01-01T02:00:00Z", False),
    ]


def test_trigger_times_ignores_quotes_and_accepts_both_handles():
    comments = [
        _comment("iap", "> @coderabbitai review"),  # block quote
        _comment("iap", "please run @coderabbitai review"),  # prose
        _comment("iap", "@coderabbit review"),  # short handle
        _comment("iap", "@coderabbitai full review --use-credits"),  # documented flag
    ]
    assert gate._trigger_times(comments) == [
        ("2026-01-01T00:00:00Z", False),
        ("2026-01-01T00:00:00Z", True),
    ]


def test_trigger_regex_is_not_catastrophic():
    # A long flag run with trailing junk must not backtrack exponentially. Run
    # it in a subprocess with a deadline so a regression fails instead of
    # hanging the suite.
    import subprocess
    import sys

    gate_path = ROOT / "tools" / "pr_merge_gate.py"
    code = (
        "import importlib.util;"
        f"spec=importlib.util.spec_from_file_location('g', {str(gate_path)!r});"
        "g=importlib.util.module_from_spec(spec);spec.loader.exec_module(g);"
        "g._trigger_times([{'user':{'login':'iap'},"
        "'body':'@coderabbitai review'+' --a'*60+' !'}]);"
        "print('ok')"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=20
    )
    assert result.returncode == 0 and "ok" in result.stdout


def test_rate_limited_full_review_retry_is_not_counted():
    comments = [
        _comment("iap", "@coderabbitai full review", "2026-01-01T01:00:00Z"),
        _comment("coderabbitai[bot]", "Review rate limited. More available in 10 minutes",
                 "2026-01-01T01:01:00Z"),
        _comment("iap", "@coderabbitai full review", "2026-01-01T01:30:00Z"),
        _comment("coderabbitai[bot]", "Full review finished.",
                 "2026-01-01T01:40:00Z"),
    ]
    triggers = gate._trigger_times(comments)
    assert gate._count_full_reviews(triggers, comments) == 1
    # Without the rate-limit reply, the first trigger stays open (no slot
    # consumed) and only the answered retry counts.
    assert gate._count_full_reviews(triggers, comments[:1] + comments[2:]) == 1


def test_unanswered_full_review_does_not_consume_a_slot():
    comments = [
        _comment("iap", "@coderabbitai full review", "2026-01-01T01:00:00Z"),
        _comment("iap", "@coderabbitai full review", "2026-01-01T02:00:00Z"),
        _comment("coderabbitai[bot]", "Full review finished.",
                 "2026-01-01T02:10:00Z"),
    ]
    triggers = gate._trigger_times(comments)
    # The first trigger was never answered; only the second consumed a slot.
    assert gate._count_full_reviews(triggers, comments) == 1


def test_first_qodo_time_ignores_non_review_comments():
    comments = [
        _comment("qodo-code-review[bot]", "Your Qodo trial ends soon", "2026-01-01T00:00:00Z"),
        _comment("qodo-code-review[bot]", "<h3>Code Review by Qodo</h3>", "2026-01-01T01:00:00Z"),
        _comment("qodo-code-review[bot]", "<h3>Code Review by Qodo</h3>", "2026-01-01T02:00:00Z"),
    ]
    assert gate._first_qodo_time(comments) == "2026-01-01T01:00:00Z"


def test_second_full_review_blocks():
    problems = gate.evaluate([CR_CLEAN], BODY_CLEAN, coderabbit_full_reviews=2)
    assert any("full review requested 2 times" in p for p in problems)
    assert gate.evaluate([CR_CLEAN], BODY_CLEAN, coderabbit_full_reviews=1) == []


def test_trigger_out_of_order_blocks():
    problems = gate.evaluate([CR_CLEAN], BODY_CLEAN, coderabbit_trigger_out_of_order=True)
    assert any("current head not drained" in p for p in problems)


def test_qodo_reviewed_head_is_head_specific():
    head = "a" * 40
    comments = [
        _comment("qodo-code-review[bot]",
                 "<h3>Code Review by Qodo</h3> github.com/x/y/commit/" + "b" * 40,
                 "2026-01-01T01:00:00Z"),
    ]
    # A review of an older head does not cover the current head.
    assert not gate._qodo_reviewed_head(comments, head)
    comments.append(
        _comment("qodo-code-review[bot]",
                 "<h3>Code Review by Qodo</h3> github.com/x/y/commit/" + head,
                 "2026-01-01T02:00:00Z")
    )
    assert gate._qodo_reviewed_head(comments, head)
    # A non-review Qodo comment naming the head does not count either.
    non_review = [
        _comment("qodo-code-review[bot]", "see commit/" + head, "2026-01-01T01:00:00Z")
    ]
    assert not gate._qodo_reviewed_head(non_review, head)


def test_no_qodo_trigger_is_waived_by_override():
    no_qodo = gate.evaluate([CR_CLEAN], BODY_CLEAN, coderabbit_trigger_no_qodo=True)
    assert any("Qodo has not reviewed" in p for p in no_qodo)
    assert gate.evaluate(
        [CR_CLEAN], BODY_CLEAN, coderabbit_trigger_no_qodo=True, qodo_no_review=True
    ) == []


def test_incremental_answer_does_not_spend_full_slot():
    comments = [
        _comment("iap", "@coderabbitai full review", "2026-01-01T01:00:00Z"),
        _comment("iap", "@coderabbitai review", "2026-01-01T02:00:00Z"),
        _comment("coderabbitai[bot]", "Review finished.", "2026-01-01T02:10:00Z"),
    ]
    assert gate._count_full_reviews(gate._trigger_times(comments), comments) == 0
    # A later answered full review still consumes exactly one slot.
    comments += [
        _comment("iap", "@coderabbitai full review", "2026-01-01T03:00:00Z"),
        _comment("coderabbitai[bot]", "Full review finished.", "2026-01-01T03:10:00Z"),
    ]
    assert gate._count_full_reviews(gate._trigger_times(comments), comments) == 1


def test_resolve_ack_does_not_spend_full_slot():
    comments = [
        _comment("iap", "@coderabbitai full review", "2026-01-01T01:00:00Z"),
        _comment(
            "coderabbitai[bot]",
            "Action performed\n\nComments resolved. Approval is disabled; enable "
            "`reviews.auto_approvals.enabled` to allow explicit top-level "
            "`@coderabbitai resolve` or `@coderabbitai approve` commands.",
            "2026-01-01T01:30:00Z",
        ),
        _comment("coderabbitai[bot]", "Review triggered.", "2026-01-01T01:31:00Z"),
    ]
    assert gate._count_full_reviews(gate._trigger_times(comments), comments) == 0
    # The later real completion still counts the open full request once.
    comments.append(
        _comment("coderabbitai[bot]", "Full review finished.", "2026-01-01T02:00:00Z")
    )
    assert gate._count_full_reviews(gate._trigger_times(comments), comments) == 1


def test_completion_mentioning_rate_limit_still_counts():
    comments = [
        _comment("iap", "@coderabbitai full review", "2026-01-01T01:00:00Z"),
        _comment(
            "coderabbitai[bot]",
            "Full review finished. Note: PR reviews are subject to rate limits; "
            "see the rate-limit policy for details.",
            "2026-01-01T01:10:00Z",
        ),
    ]
    assert gate._count_full_reviews(gate._trigger_times(comments), comments) == 1


def test_premature_trigger_window():
    push = "2026-01-01T01:00:00Z"
    qodo = "2026-01-01T02:00:00Z"
    # Before the head existed: an older head's request, never premature.
    assert not gate._premature_trigger([("2026-01-01T00:30:00Z", True)], push, qodo)
    # Between push and Qodo's review of this head: premature.
    assert gate._premature_trigger([("2026-01-01T01:30:00Z", True)], push, qodo)
    assert gate._premature_trigger([("2026-01-01T01:59:59Z", False)], push, qodo)
    # After Qodo published: fine. No Qodo review: not provable here.
    assert not gate._premature_trigger([("2026-01-01T02:30:00Z", True)], push, qodo)
    assert not gate._premature_trigger([("2026-01-01T01:30:00Z", True)], push, None)
    assert not gate._premature_trigger([("2026-01-01T01:30:00Z", True)], None, qodo)
    assert not gate._premature_trigger([], push, qodo)


def test_head_qodo_time_picks_earliest_naming_review():
    head = "a" * 40
    comments = [
        _comment("qodo-code-review[bot]",
                 "<h3>Code Review by Qodo</h3> github.com/x/y/commit/" + head,
                 "2026-01-01T02:00:00Z"),
        _comment("qodo-code-review[bot]",
                 "<h3>Code Review by Qodo</h3> github.com/x/y/commit/" + "b" * 40,
                 "2026-01-01T01:00:00Z"),
        _comment("qodo-code-review[bot]",
                 "<h3>Code Review by Qodo</h3> github.com/x/y/commit/" + head,
                 "2026-01-01T03:00:00Z"),
    ]
    assert gate._head_qodo_time(comments, head) == "2026-01-01T02:00:00Z"
    assert gate._head_qodo_time(comments, "c" * 40) is None


def test_waiver_covers_premature_and_missing():
    # The maintainer-authorized timeout (ledger marker, or the fork
    # --allow-no-qodo-review override merged into qodo_no_review) waives
    # both missing coverage and a premature request; without it, both block.
    assert gate.evaluate(
        [CR_CLEAN], BODY_CLEAN, coderabbit_trigger_no_qodo=True, qodo_no_review=True
    ) == []
    assert gate.evaluate(
        [CR_CLEAN], BODY_CLEAN, coderabbit_trigger_out_of_order=True, qodo_no_review=True
    ) == []
    problems = gate.evaluate([CR_CLEAN], BODY_CLEAN, coderabbit_trigger_out_of_order=True)
    assert any("current head not drained" in p for p in problems)


def test_walkthrough_does_not_double_count():
    comments = [
        _comment("iap", "@coderabbitai full review", "2026-01-01T01:00:00Z"),
        _comment("iap", "@coderabbitai full review", "2026-01-01T02:00:00Z"),
        _comment(
            "coderabbitai[bot]",
            "<!-- coderabbit-ai-generated:v1 -->\n\n## Actionable comments\n",
            "2026-01-01T02:05:00Z",
        ),
        _comment("coderabbitai[bot]", "Full review finished.", "2026-01-01T02:10:00Z"),
    ]
    # The walkthrough summary does not close the stale first request; only
    # the second full review consumed a slot.
    assert gate._count_full_reviews(gate._trigger_times(comments), comments) == 1


def test_head_push_time_from_events():
    force = [
        {"event": "head_ref_force_pushed", "commit_id": "b" * 40,
         "created_at": "2026-01-01T02:00:00Z"},
        {"event": "head_ref_force_pushed", "commit_id": "a" * 40,
         "created_at": "2026-01-01T03:00:00Z"},
        {"event": "head_ref_force_pushed", "commit_id": "a" * 40,
         "created_at": "2026-01-01T04:00:00Z"},
        {"event": "commented", "created_at": "2026-01-01T01:30:00Z"},
    ]
    # Latest force-push naming this SHA is when it became the head.
    assert gate._head_push_time(force, "a" * 40) == "2026-01-01T04:00:00Z"
    # Ordinary pushes publish no record: unknown, stamps nothing. A
    # synchronize-shaped record must not be trusted either (the REST feed
    # has none), and a retargeted single-commit list proves no opening head.
    assert gate._head_push_time([], "a" * 40) is None
    sync_only = [
        {"event": "synchronize", "commit_id": "a" * 40, "created_at": "2026-01-01T03:00:00Z"}
    ]
    assert gate._head_push_time(sync_only, "a" * 40) is None
    assert gate._head_push_time(force, "c" * 40) is None


def test_reviewed_head_uses_footer_not_first_link():
    a, b = "a" * 40, "b" * 40
    comments = [
        _comment(
            "qodo-code-review[bot]",
            "<h3>Code Review by Qodo</h3> mentions github.com/x/y/commit/" + a
            + " then footer github.com/x/y/commit/" + b,
            "2026-01-01T01:00:00Z",
        )
    ]
    # Only the footer names the reviewed head; the earlier mention does not.
    assert gate._reviewed_head_of(comments[0]["body"]) == b
    assert not gate._qodo_reviewed_head(comments, a)
    assert gate._qodo_reviewed_head(comments, b)
    assert gate._head_qodo_time(comments, a) is None
    assert gate._head_qodo_time(comments, b) == "2026-01-01T01:00:00Z"
    assert gate._latest_qodo_commit(comments) == b


def test_total_review_budget_counts_incrementals():
    comments = [
        _comment("iap", "@coderabbitai full review", "2026-01-01T01:00:00Z"),
        _comment("coderabbitai[bot]", "Full review finished.", "2026-01-01T01:10:00Z"),
        _comment("iap", "@coderabbitai review", "2026-01-01T02:00:00Z"),
        _comment("coderabbitai[bot]", "Review finished.", "2026-01-01T02:10:00Z"),
    ]
    assert gate._count_reviews(gate._trigger_times(comments), comments) == (1, 2)
    comments += [
        _comment("iap", "@coderabbitai review", "2026-01-01T03:00:00Z"),
        _comment("coderabbitai[bot]", "Review finished.", "2026-01-01T03:10:00Z"),
    ]
    full, total = gate._count_reviews(gate._trigger_times(comments), comments)
    assert (full, total) == (1, 3)
    problems = gate.evaluate(
        [CR_CLEAN], BODY_CLEAN, coderabbit_full_reviews=full,
        coderabbit_reviews_total=total,
    )
    assert any("reviews requested 3 times" in p for p in problems)
    # The ledger-approved exception adds exactly one slot (total 3 passes).
    assert gate.evaluate(
        [CR_CLEAN], BODY_CLEAN, coderabbit_full_reviews=full,
        coderabbit_reviews_total=total, extra_review_approved=True,
    ) == []
    # A fourth answered review exceeds even the approved budget.
    comments += [
        _comment("iap", "@coderabbitai review", "2026-01-01T04:00:00Z"),
        _comment("coderabbitai[bot]", "Review finished.", "2026-01-01T04:10:00Z"),
    ]
    full4, total4 = gate._count_reviews(gate._trigger_times(comments), comments)
    assert (full4, total4) == (1, 4)
    problems = gate.evaluate(
        [CR_CLEAN], BODY_CLEAN, coderabbit_full_reviews=full4,
        coderabbit_reviews_total=total4, extra_review_approved=True,
    )
    assert any("reviews requested 4 times" in p for p in problems)


def test_ledger_extra_review_marker_is_head_specific_and_manual_only():
    head = "a" * 40
    body = (
        "<!-- round-ledger -->\n<!-- round-ledger:auto:start -->\n"
        "- Extra review approved on " + head + "\n<!-- round-ledger:auto:end -->\n"
        "<!-- round-ledger:manual -->\n- Extra review approved on " + head + "\n"
    )
    assert gate._ledger_extra_review_approved(head, [_ledger_comment(body)])
    assert not gate._ledger_extra_review_approved("b" * 40, [_ledger_comment(body)])
    auto_only = body.replace("<!-- round-ledger:manual -->\n", "")
    assert not gate._ledger_extra_review_approved(head, [_ledger_comment(auto_only)])
