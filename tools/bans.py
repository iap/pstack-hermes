"""Single source of truth for the install-scanner-clean banned constructs.

Consumed by tools/validate.py (F-publish check) and tools/scanner_gate.py
(the CI gate) so the two can never drift apart. The scan scope mirrors the
real hermes install scanner: EVERY UTF-8-decodable file in the package,
not just .md/.json/.txt.
"""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path

# Package-wide: no exceptions. These mirror hermes install-scanner verdicts
# that BLOCK installs and cannot be --force overridden.
SECURITY_BANS: tuple[tuple[str, str], ...] = (
    ("tailscale.com/install.sh", "privilege escalation: curl|sudo sh installer"),
    ("FOR_AGENTS.md", "persistence: copy-instructions pattern"),
    ("http://127.0.0.1:4173", "network: hardcoded loopback endpoint literal"),
)

# Hermes-facing surface only. Both token lists are empty (the bans were
# reverted; see docs/hermes-vocabulary.md), so there is nothing to exempt.
DELEGATION_VOCAB_BANS: tuple[str, ...] = ()
# Cursor transcript alias for session_search. Flagged in Markdown only (the
# same scope validate.py's T9 check uses): the shipped worktree-audit.sh
# legitimately mentions the Cursor transcript dir for a compatibility check.
TRANSCRIPT_VOCAB_BANS: tuple[str, ...] = ()
VOCAB_EXEMPT_PREFIXES: tuple[str, ...] = ()
GENERATED_DEPENDENCY_DIRS: frozenset[str] = frozenset({"node_modules"})
# Repo-root tooling/documentation directories (only when at package root)
ROOT_TOOLING_DIRS: frozenset[str] = frozenset({"tools", "docs", ".github", ".git", ".venv", ".pytest-tmp", ".pytest_cache", ".ruff_cache"})

# Top-level entries that constitute the installed Hermes package (issue #128).
# Scanning is allowlist-based: only files under these entries are package content.
# Everything else in a checkout (tools/, docs/, .github/, scratch dumps, ...) is
# repo tooling and must not be scanned as if it were package content. Poteto-mode
# tooling lives under `skills/poteto-mode/scripts/` inside `skills/`; bun is the
# sole package manager here.
PACKAGE_TOP_LEVEL: frozenset[str] = frozenset({
    "plugin.json", "README.md", "LICENSE",
    "skills", "config", "assets",
})


def stage_package_copy(pkg: Path, dest: Path) -> Path:
    """Copy only the package top-level entries from *pkg* into *dest*.

    Doctor/install tooling copies whatever tree it is pointed at, so
    in-tree scratch (``.pytest-tmp``, ``.venv``, caches, ``node_modules``)
    must not ride along: a locked scratch directory otherwise fails a
    doctor run for reasons unrelated to the package. *dest* is created
    (parents included) and should be empty or not yet exist.
    """
    dest.mkdir(parents=True, exist_ok=True)
    for entry in sorted(PACKAGE_TOP_LEVEL):
        src = pkg / entry
        if not src.is_file() and not src.is_dir():
            continue
        target = dest / entry
        if src.is_dir():
            shutil.copytree(src, target, ignore=shutil.ignore_patterns("node_modules"))
        else:
            shutil.copy2(src, target)
    return dest


def is_package_path(rel: Path) -> bool:
    """True when ``rel`` (relative to the package root) is package content."""
    return bool(rel.parts) and rel.parts[0] in PACKAGE_TOP_LEVEL


# Repo-level tooling/documentation files that are NOT part of the installed package.
# These may legitimately reference banned constructs in explanatory context.
EXEMPT_REPO_FILES: frozenset[str] = frozenset({
    "AGENTS.md", "CONTRIBUTING.md", "SECURITY.md", "CHANGELOG.md",
    "pyproject.toml", ".gitattributes", ".coderabbit.yaml",
})


def is_generated_dependency_path(path: Path) -> bool:
    """True for dependency installs created by runtime/tool verification."""
    if path.parts and path.parts[0] in GENERATED_DEPENDENCY_DIRS:
        return True
    # Also skip node_modules anywhere for safety
    return any(part == "node_modules" for part in path.parts)


def iter_text_files(pkg: Path) -> Iterator[tuple[str, str]]:
    """Yield (posix-rel-path, text) for every UTF-8-decodable file in pkg."""
    for p in sorted(pkg.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(pkg)
        if not is_package_path(rel):
            continue
        if is_generated_dependency_path(rel):
            continue
        if rel.as_posix() in EXEMPT_REPO_FILES:
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        yield p.relative_to(pkg).as_posix(), text


def find_vocab_violations(pkg: Path) -> list[str]:
    """Return one human-readable line per banned delegation-vocabulary hit.

    Vocabulary-only subset of `find_violations`, invoked by
    `scanner_gate.py --vocab-only` (issue #157). Both token lists are empty
    (reverted), so this is currently a no-op; the transcript alias would be
    flagged in Markdown only — the shipped worktree-audit.sh legitimately
    mentions it for a compatibility check.
    """
    bad: list[str] = []
    for rel, text in iter_text_files(pkg):
        if rel.startswith(VOCAB_EXEMPT_PREFIXES):
            continue
        for needle in DELEGATION_VOCAB_BANS:
            if needle in text:
                bad.append(f"{rel}: {needle} [delegation vocab, hermes-facing]")
        if rel.endswith(".md"):
            for needle in TRANSCRIPT_VOCAB_BANS:
                if needle in text:
                    bad.append(f"{rel}: {needle} [transcript vocab, hermes-facing]")
    return bad


def find_violations(pkg: Path) -> list[str]:
    """Return one human-readable line per banned construct found in pkg."""
    bad: list[str] = []
    for rel, text in iter_text_files(pkg):
        for needle, why in SECURITY_BANS:
            if needle in text:
                bad.append(f"{rel}: {needle} ({why}) [security, package-wide]")
    bad.extend(find_vocab_violations(pkg))
    return bad
