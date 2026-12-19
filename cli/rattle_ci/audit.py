# Copyright 2026 Rattle CI/CD Kit Authors
# SPDX-License-Identifier: Apache-2.0

"""Trusted-base audit stage (`rattle-ci audit`, S5)."""

from __future__ import annotations

import dataclasses
import fnmatch
import hashlib
import json
import os
import pathlib
import re
import subprocess
import time
from typing import Any

from . import EXIT_ENV_ERROR, EXIT_GATE_FAILED, EXIT_OK
from .build import state_paths, write_stage_result
from .config import RattleCIConfig

FOREIGN_AXIOM_RE = re.compile(
    r"^axiom\s+(?P<name>[^,\s]+)\s*,\s*of the symbol\s+`(?P<symbol>[^`]+)`$"
)

BOILERPLATE_PREFIXES = (
    "this verdict is conditional:",
    "Each also says that what it gives",
    "No theorem covers the executable.",
)


@dataclasses.dataclass(frozen=True)
class AxiomEntry:
    """Normalized representation of a single axiom in `*.verdict.axioms`."""

    target: str
    kind: str  # "foreign" | "logic"
    name: str
    symbol: str
    body_sha256: str
    text: str

    def key(self) -> tuple[str, str, str, str, str]:
        return (self.target, self.kind, self.name, self.symbol, self.body_sha256)

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AxiomEntry:
        return cls(
            target=str(data["target"]),
            kind=str(data["kind"]),
            name=str(data["name"]),
            symbol=str(data.get("symbol", "")),
            body_sha256=str(data["body_sha256"]),
            text=str(data.get("text", "")),
        )


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def parse_verdict_axioms(content: str, *, target: str) -> list[AxiomEntry]:
    """Parse upstream `*.verdict.axioms` text into normalized `AxiomEntry` items."""
    entries: list[AxiomEntry] = []
    lines = content.splitlines()
    idx = 0
    in_logic_section = False

    while idx < len(lines):
        line = lines[idx].rstrip()
        stripped = line.strip()
        if not stripped:
            idx += 1
            continue

        if stripped == "this verdict is conditional: its proofs may use these axioms":
            in_logic_section = True
            idx += 1
            continue

        if any(stripped.startswith(prefix) for prefix in BOILERPLATE_PREFIXES):
            idx += 1
            continue

        foreign_match = FOREIGN_AXIOM_RE.match(stripped)
        if foreign_match:
            in_logic_section = False
            name = foreign_match.group("name")
            symbol = foreign_match.group("symbol")
            body_lines: list[str] = []
            idx += 1
            while idx < len(lines):
                nxt = lines[idx].rstrip()
                if not nxt.strip():
                    break
                if nxt.startswith("    ") or nxt.startswith("\t"):
                    body_lines.append(nxt.strip())
                    idx += 1
                else:
                    break
            body = "\n".join(body_lines)
            entries.append(
                AxiomEntry(
                    target=target,
                    kind="foreign",
                    name=name,
                    symbol=symbol,
                    body_sha256=_sha256_text(f"{name}|{symbol}|{body}"),
                    text=body,
                )
            )
            continue

        # Logic axiom block (blank-line separated under logic heading, or standalone line)
        block_lines = [stripped]
        idx += 1
        while idx < len(lines):
            nxt = lines[idx].rstrip()
            if not nxt.strip():
                break
            nxt_stripped = nxt.strip()
            if FOREIGN_AXIOM_RE.match(nxt_stripped) or any(
                nxt_stripped.startswith(prefix) for prefix in BOILERPLATE_PREFIXES
            ):
                break
            block_lines.append(nxt_stripped)
            idx += 1

        block = "\n".join(block_lines)
        first = block_lines[0]
        if first.startswith("axiom "):
            name = first[len("axiom ") :].split(":", 1)[0].split(",", 1)[0].strip()
        else:
            name = first.split(":", 1)[0].split()[0].strip()

        entries.append(
            AxiomEntry(
                target=target,
                kind="logic" if in_logic_section else "logic",
                name=name,
                symbol="",
                body_sha256=_sha256_text(block),
                text=block,
            )
        )

    return entries


def collect_verdict_axioms(workspace: pathlib.Path) -> list[AxiomEntry]:
    """Find and parse all `*.verdict.axioms` files under `bazel-bin`."""
    bazel_bin = workspace / "bazel-bin"
    if not bazel_bin.exists():
        return []

    found_paths: set[pathlib.Path] = set()
    for root, _, files in os.walk(bazel_bin, followlinks=True):
        root_path = pathlib.Path(root)
        for fname in sorted(files):
            if fname.endswith(".verdict.axioms"):
                found_paths.add(root_path / fname)

    entries: dict[tuple[str, str, str, str, str], AxiomEntry] = {}
    for path in sorted(found_paths):
        rel = path.relative_to(bazel_bin).as_posix()
        content = path.read_text(encoding="utf-8", errors="replace")
        for entry in parse_verdict_axioms(content, target=rel):
            entries[entry.key()] = entry

    return sorted(entries.values(), key=lambda e: e.key())


def axiom_matches_allowlist(name: str, allowed_patterns: tuple[str, ...]) -> bool:
    """Check whether `name` is allowed by exact match, suffix `.NAME`, or `mod::*`."""
    for pat in allowed_patterns:
        if pat == name:
            return True
        if pat.endswith("::*"):
            prefix = pat[:-1]  # keep '::'
            if name.startswith(prefix):
                return True
        elif "." not in pat and name.endswith(f".{pat}"):
            return True
    return False


def load_baseline(baseline_path: pathlib.Path) -> list[AxiomEntry]:
    """Load normalized axioms baseline JSON file."""
    if not baseline_path.is_file():
        return []
    raw = json.loads(baseline_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not isinstance(raw.get("axioms"), list):
        raise ValueError(f"Invalid baseline format in {baseline_path}")
    return [AxiomEntry.from_dict(item) for item in raw["axioms"]]


def save_baseline(baseline_path: pathlib.Path, entries: list[AxiomEntry]) -> None:
    """Write normalized axioms baseline JSON file deterministically."""
    baseline_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "axioms": [entry.to_dict() for entry in sorted(entries, key=lambda e: e.key())],
    }
    baseline_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _matches_any_glob(rel_posix: str, patterns: tuple[str, ...]) -> bool:
    for pat in patterns:
        norm = pat.lstrip("./")
        if fnmatch.fnmatch(rel_posix, norm):
            return True
        # Handle `**/dir/**` matching top-level `dir/file`
        if norm.startswith("**/") and fnmatch.fnmatch(rel_posix, norm[3:]):
            return True
    return False


def detect_changed_files(
    workspace: pathlib.Path, base_ref: str | None
) -> tuple[list[str], str | None]:
    """Return `(changed_files, error_or_warning)` using `git diff --name-only`."""
    if not base_ref:
        return [], None
    proc = subprocess.run(
        ["git", "diff", "--name-only", f"{base_ref}...HEAD"],
        cwd=str(workspace),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode != 0:
        return [], proc.stderr.strip() or "git diff failed"
    files = sorted({line.strip() for line in proc.stdout.splitlines() if line.strip()})
    return files, None


def find_unproved_artifacts(
    workspace: pathlib.Path, cfg: RattleCIConfig
) -> list[str]:
    """Locate forbidden unproved artifacts or markers in `workspace`."""
    found: list[str] = []
    patterns = cfg.audit.banned_artifacts

    for pat in patterns:
        direct = workspace / pat
        if direct.exists():
            found.append(pat)

    for root, dirs, files in os.walk(workspace):
        dirs[:] = [d for d in dirs if d != ".git"]
        root_path = pathlib.Path(root)
        for fname in files:
            rel = (root_path / fname).relative_to(workspace).as_posix()
            if any(fnmatch.fnmatch(rel, p) or fnmatch.fnmatch(fname, p) for p in patterns):
                if rel not in found:
                    found.append(rel)

    return sorted(found)


def run_audit(
    workspace: pathlib.Path,
    cfg: RattleCIConfig,
    *,
    update_baseline: bool = False,
    base_ref: str | None = None,
    enforce_review: bool = False,
    review_approved: bool | None = None,
    allow_unproved_artifacts: bool = False,
) -> int:
    """Run S5 trusted-base audit: axioms baseline diff, allowlist, review paths, unproved ban."""
    paths = state_paths(workspace, cfg)
    start = time.monotonic()

    current_axioms = collect_verdict_axioms(workspace)
    baseline_path = workspace / cfg.audit.axioms_baseline

    if update_baseline:
        save_baseline(baseline_path, current_axioms)
        elapsed = round(time.monotonic() - start, 3)
        write_stage_result(
            paths,
            "audit",
            {
                "stage": "audit",
                "passed": True,
                "exit_code": EXIT_OK,
                "duration_s": elapsed,
                "baseline_updated": str(cfg.audit.axioms_baseline),
                "axioms_count": len(current_axioms),
            },
        )
        print(
            f"Updated axioms baseline at {cfg.audit.axioms_baseline} "
            f"({len(current_axioms)} entries)."
        )
        return EXIT_OK

    try:
        baseline_axioms = load_baseline(baseline_path)
    except ValueError as exc:
        print(f"rattle-ci audit: {exc}")
        return EXIT_ENV_ERROR

    baseline_keys = {entry.key() for entry in baseline_axioms}
    current_keys = {entry.key() for entry in current_axioms}

    new_axioms = [entry for entry in current_axioms if entry.key() not in baseline_keys]
    removed_axioms = [entry for entry in baseline_axioms if entry.key() not in current_keys]

    disallowed_axioms: list[AxiomEntry] = []
    if cfg.audit.allowed_axioms:
        disallowed_axioms = [
            entry
            for entry in current_axioms
            if not axiom_matches_allowlist(entry.name, cfg.audit.allowed_axioms)
        ]

    resolved_base = base_ref or os.environ.get("RATTLE_BASE_SHA") or os.environ.get("GITHUB_BASE_REF")
    if resolved_base and not resolved_base.startswith("origin/") and "/" not in resolved_base and len(resolved_base) < 40:
        # In GitHub Actions PRs, GITHUB_BASE_REF is a branch name like `main`; prefer `origin/<branch>` if present
        probe = subprocess.run(
            ["git", "rev-parse", "--verify", f"origin/{resolved_base}"],
            cwd=str(workspace),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        if probe.returncode == 0:
            resolved_base = f"origin/{resolved_base}"

    changed_files, git_err = detect_changed_files(workspace, resolved_base)
    watched_patterns = tuple(cfg.audit.review_paths) + (
        cfg.audit.axioms_baseline,
        ".rattle-ci.toml",
    )
    review_required_files = [
        f for f in changed_files if _matches_any_glob(f, watched_patterns)
    ]

    if review_approved is None:
        env_approved = os.environ.get("RATTLE_CODEOWNERS_APPROVED")
        if env_approved is not None:
            review_approved = env_approved.lower() in {"1", "true", "yes"}

    review_blocked = bool(
        review_required_files
        and (enforce_review or cfg.audit.require_review_approval)
        and review_approved is False
    )

    unproved_found = (
        [] if allow_unproved_artifacts else find_unproved_artifacts(workspace, cfg)
    )

    reasons: list[str] = []
    if new_axioms:
        reasons.append(f"{len(new_axioms)} new/changed axiom(s) not in {cfg.audit.axioms_baseline}")
    if disallowed_axioms:
        reasons.append(f"{len(disallowed_axioms)} axiom(s) outside allowed_axioms")
    if unproved_found:
        reasons.append(f"unproved artifacts present: {', '.join(unproved_found)}")
    if review_blocked:
        reasons.append(
            "contract/spec files changed without CODEOWNERS approval: "
            + ", ".join(review_required_files)
        )

    passed = len(reasons) == 0
    exit_code = EXIT_OK if passed else EXIT_GATE_FAILED
    elapsed = round(time.monotonic() - start, 3)

    payload = {
        "stage": "audit",
        "passed": passed,
        "exit_code": exit_code,
        "duration_s": elapsed,
        "axioms_total": len(current_axioms),
        "new_axioms": [e.to_dict() for e in new_axioms],
        "removed_axioms": [e.to_dict() for e in removed_axioms],
        "disallowed_axioms": [e.to_dict() for e in disallowed_axioms],
        "review_required_files": review_required_files,
        "review_blocked": review_blocked,
        "unproved_artifacts": unproved_found,
        "git_diff_warning": git_err,
        "reasons": reasons,
    }
    write_stage_result(paths, "audit", payload)

    if new_axioms:
        print("New or modified axioms not in baseline:")
        for e in new_axioms:
            print(f"  + [{e.target}] ({e.kind}) {e.name}")
    if disallowed_axioms:
        print("Axioms outside allowed_axioms:")
        for e in disallowed_axioms:
            print(f"  ! [{e.target}] {e.name}")
    if review_required_files:
        print("Protected contract/spec files changed (requires CODEOWNERS review):")
        for path in review_required_files:
            print(f"  * {path}")
    if unproved_found:
        print(f"Forbidden unproved artifacts found: {', '.join(unproved_found)}")
    if passed:
        print(
            f"rattle-ci audit: PASS ({len(current_axioms)} axioms matched baseline, "
            "no unproved artifacts)"
        )
    else:
        print(f"rattle-ci audit: FAIL ({'; '.join(reasons)})")

    return exit_code


def handle_audit(args: Any, cfg: RattleCIConfig) -> int:
    return run_audit(
        pathlib.Path.cwd(),
        cfg,
        update_baseline=args.update_baseline,
        base_ref=args.base_ref,
        enforce_review=args.enforce_review,
        allow_unproved_artifacts=args.allow_unproved_artifacts,
    )
