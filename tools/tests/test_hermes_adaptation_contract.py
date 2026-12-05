"""Hermes adaptation regressions that must not survive generated output."""

import json
from pathlib import Path

import validate


def _skill(pkg, rel, text):
    path = pkg / "skills" / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_phase1_missing_poteto_skill_reports_failure_instead_of_crashing(tmp_path):
    rep = validate.Report()
    validate.check_phase1(tmp_path, rep)
    assert rep.failed
    assert any("poteto-mode" in message for message in rep.failed)


def test_adaptation_contract_catches_inert_personas_and_stale_runtime_claims(tmp_path):
    pkg = tmp_path / "pkg"
    _skill(
        pkg,
        "poteto-mode/SKILL.md",
        "Use `delegate_task` (role: `leaf`, persona: poteto-agent).\n"
        "Defaults: read-only delegates lose MCP access.\n",
    )
    _skill(pkg, "no-comments/SKILL.md", "delegate_task persona: Comment Sicko\n")

    rep = validate.Report()
    validate.check_hermes_adaptation_contract(pkg, rep)

    joined = "\n".join(rep.failed)
    assert "persona:" in joined
    assert "read-only delegates lose MCP access" in joined


def test_adaptation_contract_catches_cursor_tool_names_auto_and_transcript_paths(tmp_path):
    pkg = tmp_path / "pkg"
    _skill(pkg, "interrogate/SKILL.md", "If configured value is `inherit-parent` or `auto`.\n")
    _skill(pkg, "interrogate/references/rubric.md", "Use the tools available to you (Read, Grep, Glob).\n")
    _skill(pkg, "reflect/references/judgment-reviewer.md", "Read the active transcript at <ABSOLUTE_PATH>.\n")
    _skill(pkg, "swarm/SKILL.md", "Fan out N parallel cloud workers. Not the cloud concurrency limit.\n")

    rep = validate.Report()
    validate.check_hermes_adaptation_contract(pkg, rep)

    joined = "\n".join(rep.failed)
    assert "`auto`" in joined
    assert "Read, Grep, Glob" in joined
    assert "<ABSOLUTE_PATH>" in joined
    assert "cloud workers" in joined


def test_model_panel_role_shapes_are_validated(tmp_path):
    payload = {
        "roles": {
            "reflect judgment, divergent, synthesizer": ["z-ai/glm-5.2"],
            "swarm workers": ["meituan/longcat-2.0"],
        }
    }
    asset = tmp_path / "panel.json"
    asset.write_text(json.dumps(payload), encoding="utf-8")
    pkg = tmp_path / "pkg"
    (pkg / "config").mkdir(parents=True)
    (pkg / "config" / "models.json").write_text(json.dumps(payload), encoding="utf-8")

    rep = validate.Report()
    validate.check_model_panel(pkg, rep, asset=asset)

    joined = "\n".join(rep.failed)
    assert "reflect judgment, divergent, synthesizer" in joined
    assert "swarm workers" in joined


def test_hermes_vocabulary_skill_teaches_user_typed_redirect():
    skill = (
        Path(__file__).resolve().parents[2]
        / "skills"
        / "hermes-agent"
        / "SKILL.md"
    ).read_text(encoding="utf-8")
    frontmatter, body = skill.split("---", 2)[1:3]
    redirects = [
        line
        for line in body.splitlines()
        if "subagent" in line.lower() and "agent swarm" in line.lower()
    ]
    assert redirects, "hermes-agent skill must teach the user-typed delegation redirect"
    assert "delegate_task" in redirects[0]
    assert "`subagent`" in frontmatter
    assert "`agent swarm`" in frontmatter
    desc_lines = frontmatter.split("description: >-", 1)[1].strip().splitlines()
    description = " ".join(line.strip() for line in desc_lines)
    assert "`subagent`" in description[:60]
    assert "`agent swarm`" in description[:60]
