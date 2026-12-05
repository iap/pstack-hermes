"""Structural guard for the release build-action tool boundary.

The release zip excludes ``tools/`` and ``.github/``, so the build action must
not consume the tagged tree's copies of ``tools/validate.py``,
``tools/scanner_gate.py`` or ``tools/check_dual_lock.py``. The release workflow
must restore the trusted action and its gate tools from ``origin/master`` before
the build step, while leaving the tagged package payload untouched.
"""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
RELEASE = ROOT / ".github" / "workflows" / "release.yml"
BUILD_ACTION = ROOT / ".github" / "actions" / "build-package" / "action.yml"
BUILD_STEP = "Build package"
PAYLOAD_PATHS = ("plugin.json", "README.md", "LICENSE", "skills", "config", "assets")


def _steps():
    data = yaml.safe_load(RELEASE.read_text(encoding="utf-8"))
    job = next(iter(data["jobs"].values()))
    return job["steps"]


def _restore_script(steps, build_idx):
    restores = [
        step["run"]
        for step in steps[:build_idx]
        if "git checkout origin/master" in step.get("run", "")
        and "tools" in step["run"]
    ]
    assert restores, (
        "release.yml must restore the build action's tools/ from origin/master "
        "before the build step"
    )
    return restores[-1]


def test_release_build_action_and_tools_come_from_master():
    action = BUILD_ACTION.read_text(encoding="utf-8")
    tool_paths = sorted(set(re.findall(r"\btools/[\w./-]+", action)))
    assert {
        "tools/validate.py",
        "tools/scanner_gate.py",
        "tools/check_dual_lock.py",
    } <= set(tool_paths), f"unexpected build-action tool references: {tool_paths}"

    steps = _steps()
    build_idx = next(
        i
        for i, step in enumerate(steps)
        if step.get("uses") == "./.github/actions/build-package"
    )
    assert steps[build_idx].get("name") == BUILD_STEP

    restore = _restore_script(steps, build_idx)
    assert ".github/actions/build-package" in restore
    assert re.search(r"\btools\b", restore)
    restore_paths = restore.split("--", 1)[1]
    assert not any(path in restore_paths for path in PAYLOAD_PATHS), (
        "the master-side restore must not overwrite the tagged package payload"
    )