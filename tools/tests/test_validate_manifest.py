"""check_manifest must reject malformed author values without raising."""

import json

import validate


def _report(tmp_path, author):
    (tmp_path / "plugin.json").write_text(
        json.dumps(
            {
                "$schema": validate.SCHEMA_URL,
                "name": "pstack",
                "version": "0.0.0",
                "description": "demo",
                "author": author,
            }
        ),
        encoding="utf-8",
    )
    rep = validate.Report()
    validate.check_manifest(tmp_path, rep)
    return rep


def test_null_author_name_fails_without_raising(tmp_path):
    # A non-string name must be recorded as a failure, not crash the check.
    rep = _report(tmp_path, {"name": None})
    assert any("manifest author must be" in m for m in rep.failed)


def test_numeric_author_name_fails_without_raising(tmp_path):
    rep = _report(tmp_path, {"name": 7})
    assert any("manifest author must be" in m for m in rep.failed)


def test_combined_author_name_keeps_upstream_credit(tmp_path):
    rep = _report(tmp_path, {"name": "Lauren Tan (@poteto) + Iko (@iap)"})
    assert any("manifest author preserved" in m for m in rep.passed)
