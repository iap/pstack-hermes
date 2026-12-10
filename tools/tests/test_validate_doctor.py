"""validate.py [6]: doctor runs against a staged package copy, not the live tree.

Doctor copies whatever tree it is pointed at; staging the allowlist top
level keeps in-tree scratch (`.pytest-tmp`, `.venv`, caches) from failing
the run for reasons unrelated to the package.
"""

import subprocess
from pathlib import Path

import validate as V


def test_cli_doctor_stages_package_without_scratch(tmp_path, monkeypatch):
    pkg = tmp_path / "pkg"
    (pkg / "skills" / "ok").mkdir(parents=True)
    (pkg / "skills" / "ok" / "SKILL.md").write_text("x", encoding="utf-8")
    (pkg / "plugin.json").write_text("{}", encoding="utf-8")
    (pkg / ".pytest-tmp").mkdir()
    fake_hermes = tmp_path / "hermes"
    fake_hermes.write_text("", encoding="utf-8")
    monkeypatch.setattr(V, "VENV_HERMES", fake_hermes)
    captured = {}

    def fake_run(argv, **kwargs):
        captured["argv"] = argv
        staged = Path(argv[argv.index("doctor") + 1])
        captured["entries"] = sorted(p.name for p in staged.iterdir())
        return subprocess.CompletedProcess(argv, 0, "OK", "")

    monkeypatch.setattr(V.subprocess, "run", fake_run)
    doc = V.cli_doctor(pkg)

    assert doc["status"] == "ran"
    assert doc["exit_code"] == 0
    assert doc["staged_from"] == str(pkg)
    staged_arg = captured["argv"][captured["argv"].index("doctor") + 1]
    assert staged_arg != str(pkg)
    assert ".pytest-tmp" not in captured["entries"]
    assert "skills" in captured["entries"]


def test_cli_doctor_records_staged_from_on_staging_failure(tmp_path, monkeypatch):
    pkg = tmp_path / "pkg"
    (pkg / "skills" / "ok").mkdir(parents=True)
    (pkg / "plugin.json").write_text("{}", encoding="utf-8")
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    try:
        (pkg / "skills" / "ok" / "link.txt").symlink_to(outside)
    except OSError:
        import pytest

        pytest.skip("symlink creation not permitted on this host")
    fake_hermes = tmp_path / "hermes"
    fake_hermes.write_text("", encoding="utf-8")
    monkeypatch.setattr(V, "VENV_HERMES", fake_hermes)

    doc = V.cli_doctor(pkg)

    assert doc["status"] == "error"
    assert doc["staged_from"] == str(pkg)
    assert "cmd" not in doc
