"""main() exit-code wiring and package-tree layout (no repo-root fallbacks)."""

import subprocess
import sys
from pathlib import Path

import validate

ROOT = Path(__file__).resolve().parents[2]


def test_main_missing_package_dir_exits_nonzero_via_subprocess(tmp_path):
    proc = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "validate.py"),
         "--package", str(tmp_path / "nonexistent")],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    # Missing package dir is a hard static failure (exit 1), never 0.
    assert proc.returncode == 1, (
        f"expected exit 1, got {proc.returncode}\n"
        f"stdout: {proc.stdout}\nstderr: {proc.stderr}"
    )
    assert "package dir not found" in proc.stdout


def test_main_missing_package_dir_exits_nonzero_direct(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv",
                        ["validate.py", "--package", str(tmp_path / "nonexistent")])
    assert validate.main() == 1
    assert "package dir not found" in capsys.readouterr().out


def test_check_layout_tmp_package_without_license_fails(tmp_path):
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "README.md").write_text("# demo\n", encoding="utf-8")
    (pkg / "plugin.json").write_text("{}\n", encoding="utf-8")

    rep = validate.Report()
    validate.check_layout(pkg, rep)

    assert rep.failed
    assert any("missing: LICENSE" in m for m in rep.failed)


def test_check_layout_tmp_package_with_license_passes(tmp_path):
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "README.md").write_text("# demo\n", encoding="utf-8")
    (pkg / "plugin.json").write_text("{}\n", encoding="utf-8")
    (pkg / "LICENSE").write_text("MIT\n", encoding="utf-8")

    rep = validate.Report()
    validate.check_layout(pkg, rep)

    assert not rep.failed
    assert any("present: LICENSE (package)" in m for m in rep.passed)
