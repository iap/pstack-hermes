"""Pack tooling tests (#312): offline verify, pinned revision, mocked fetch."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


hf_pack = _load("hf_pack", "tools/evals/hf_pack.py")
eval_run = _load("eval_run_packs", "tools/evals/run.py")

REV = "a" * 40


def _case(seq=1, **extra):
    case = {"prompt": f"question {seq}", "expect": {"must_mention": ["ok"]}}
    case.update(extra)
    return case


def _fake_rows(dataset, revision, config, split, rows):
    assert revision == REV
    return [_case(i + 1) for i in range(len(rows))]


def _build(tmp_path, pack="demo", rows=(3, 7)):
    return hf_pack.build_pack(
        pack, "owner/data", REV, "MIT", list(rows),
        packs_dir=tmp_path, fetch_rows=_fake_rows,
    )


def _rewrite_manifest(pack_dir: Path, mutate) -> Path:
    manifest_path = pack_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    mutate(manifest)
    manifest_path.write_bytes(hf_pack._json_bytes(manifest))
    return manifest_path


def test_build_writes_valid_pack_and_verify_passes(tmp_path):
    pack_dir = _build(tmp_path)

    assert hf_pack.verify_pack(pack_dir) == []
    manifest = json.loads((pack_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["pack"] == "demo"
    assert manifest["revision"] == REV
    assert manifest["rows"] == [3, 7]
    assert [f["path"] for f in manifest["files"]] == [
        "cases/hf-demo-1.json", "cases/hf-demo-2.json"
    ]
    cases = eval_run.load_pack_cases(pack_dir)
    assert [c["id"] for c in cases] == ["hf-demo-1", "hf-demo-2"]
    for case in cases:
        assert eval_run.validate_case(case) is None


def test_build_is_byte_deterministic(tmp_path):
    first = _build(tmp_path / "a")
    second = _build(tmp_path / "b")
    for rel in ("cases/hf-demo-1.json", "cases/hf-demo-2.json"):
        assert (first / rel).read_bytes() == (second / rel).read_bytes()
    # LF-only UTF-8 output (validate.py encoding gate applies under tools/).
    for path in first.rglob("*.json"):
        data = path.read_bytes()
        assert b"\r" not in data and not data.startswith(b"\xef\xbb\xbf")


@pytest.mark.parametrize("revision", ["main", "latest", "abc123", "A" * 40, ""])
def test_unpinned_revision_rejected(tmp_path, revision):
    with pytest.raises(ValueError, match="revision"):
        hf_pack.build_pack(
            "demo", "owner/data", revision, "MIT", [0],
            packs_dir=tmp_path, fetch_rows=_fake_rows,
        )


@pytest.mark.parametrize("license_name", ["", "other", "GPL-3.0", "BSD"])
def test_unknown_license_rejected(tmp_path, license_name):
    with pytest.raises(ValueError, match="license"):
        hf_pack.build_pack(
            "demo", "owner/data", REV, license_name, [0],
            packs_dir=tmp_path, fetch_rows=_fake_rows,
        )


def test_verify_detects_tampered_case(tmp_path):
    pack_dir = _build(tmp_path)
    case_path = pack_dir / "cases" / "hf-demo-1.json"
    case_path.write_text(case_path.read_text(encoding="utf-8").replace("question 1", "tampered"))

    problems = hf_pack.verify_pack(pack_dir)

    assert any("sha256 mismatch" in p for p in problems)


def test_verify_detects_missing_and_unlisted_files(tmp_path):
    pack_dir = _build(tmp_path)
    (pack_dir / "cases" / "hf-demo-2.json").unlink()
    (pack_dir / "cases" / "extra.json").write_text("{}")

    problems = hf_pack.verify_pack(pack_dir)

    assert any("missing" in p for p in problems)
    assert any("unlisted" in p for p in problems)


def test_verify_makes_no_network_calls(tmp_path, monkeypatch):
    pack_dir = _build(tmp_path)

    def boom(*args, **kwargs):
        raise AssertionError("network access during verify")

    monkeypatch.setattr(hf_pack.urllib.request, "urlopen", boom)
    monkeypatch.setattr(hf_pack, "default_fetch_rows", boom)

    assert hf_pack.verify_pack(pack_dir) == []


def test_verify_rejects_duplicate_and_unnamespaced_ids(tmp_path):
    pack_dir = _build(tmp_path)
    dup = pack_dir / "cases" / "hf-demo-1.json"
    wrong = pack_dir / "cases" / "demo.json"
    wrong_case = json.loads(dup.read_text(encoding="utf-8"))
    wrong_case["id"] = "demo-1"
    wrong.write_bytes(hf_pack._json_bytes(wrong_case))
    dup2 = pack_dir / "cases" / "hf-demo-1-copy.json"
    dup2.write_text(dup.read_text(encoding="utf-8"))
    manifest_path = pack_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"].append({
        "path": "cases/demo.json",
        "sha256": hashlib.sha256(wrong.read_bytes()).hexdigest(),
    })
    manifest["files"].append({
        "path": "cases/hf-demo-1-copy.json",
        "sha256": hashlib.sha256(dup2.read_bytes()).hexdigest(),
    })
    manifest_path.write_bytes(hf_pack._json_bytes(manifest))

    problems = hf_pack.verify_pack(pack_dir)

    assert any("is not hf-demo-<n>" in p for p in problems)
    assert any("duplicate case id" in p for p in problems)


def test_verify_rejects_path_escape_in_manifest(tmp_path):
    pack_dir = _build(tmp_path)

    def mutate(manifest):
        manifest["files"][0]["path"] = "../escape.json"

    _rewrite_manifest(pack_dir, mutate)

    problems = hf_pack.verify_pack(pack_dir)

    assert any("escapes the pack" in p for p in problems)


def test_validate_case_rejects_fixture_escapes_and_unknown_arms():
    escaping = _case(1, id="hf-x-1", fixtures={"../escape.txt": "x"})
    assert eval_run.validate_case(escaping) is not None
    bad_arms = _case(1, id="hf-x-1", arms=["bogus"])
    assert eval_run.validate_case(bad_arms) is not None
    orphan = _case(1, id="hf-x-1", verify_tests=["missing.py"])
    assert eval_run.validate_case(orphan) is not None
    good = _case(1, id="hf-x-1", fixtures={"a.py": "x"}, verify_tests=["a.py"])
    assert eval_run.validate_case(good) is None


class _FakeResponse:
    def __init__(self, payload, revision=None):
        self._payload = payload
        self.headers = {"X-Revision": revision} if revision else {}

    def read(self):
        return json.dumps(self._payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _FakeOpener:
    def __init__(self, payload, revision=None):
        self.payload = payload
        self.revision = revision
        self.urls = []

    def open(self, request, timeout=None):
        self.urls.append(request.full_url)
        return _FakeResponse(self.payload, self.revision)


def test_default_fetch_rows_pins_revision_and_fails_closed_on_mismatch():
    payload = {"rows": [{"row_idx": 3, "row": {"a": 1}}]}
    opener = _FakeOpener(payload, revision=REV)
    rows = hf_pack.default_fetch_rows("owner/data", REV, "cfg", "train", [3], opener=opener)

    assert rows == [{"a": 1}]
    assert "dataset=owner%2Fdata" in opener.urls[0] or "owner/data" in opener.urls[0]

    bad = _FakeOpener(payload, revision="b" * 40)
    with pytest.raises(RuntimeError, match="revision"):
        hf_pack.default_fetch_rows("owner/data", REV, "cfg", "train", [3], opener=bad)


def test_run_main_pack_loads_only_pack_cases(tmp_path, monkeypatch):
    _build(tmp_path)
    seen = {}

    def fake_preflight(hermes, timeout):
        return True, "hermes test"

    def fake_probe(hermes, timeout, model):
        return True, "probe ok"

    def fake_run_case(case, hermes, arm, model, timeout, **kwargs):
        seen.setdefault("ids", []).append(case["id"])
        return "pass", [], {}

    monkeypatch.setattr(eval_run, "preflight", fake_preflight)
    monkeypatch.setattr(eval_run, "probe_session_record", fake_probe)
    monkeypatch.setattr(eval_run, "run_case", fake_run_case)
    rc = eval_run.main([
        "--pack", "demo", "--packs-dir", str(tmp_path),
        "--hermes", "hermes", "--arm", "offline",
    ])

    assert rc == 0
    assert seen["ids"] == ["hf-demo-1", "hf-demo-2"]


def test_run_main_rejects_duplicate_case_ids(tmp_path, monkeypatch):
    cases_dir = tmp_path / "golden"
    cases_dir.mkdir()
    for name in ("a.json", "b.json"):
        (cases_dir / name).write_text(
            json.dumps({"id": "dup", "prompt": "q", "expect": {}}), encoding="utf-8"
        )

    rc = eval_run.main(["--golden", str(cases_dir)])

    assert rc == 2
