# Copyright 2026 Rattle CI/CD Kit Authors
# SPDX-License-Identifier: Apache-2.0

"""Reporting stage (`rattle-ci report`, S6): Markdown summary, JSON, and SARIF 2.1.0."""

from __future__ import annotations

import json
import os
import pathlib
from typing import Any

from . import EXIT_OK, __version__
from .build import state_paths
from .config import RattleCIConfig

STICKY_MARKER = "<!-- rattle-ci-report -->"
SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"

STAGE_ORDER = (
    ("doctor", "S0 Preflight (doctor)", True),
    ("lint", "S1 Lint & Format", True),
    ("build_unproved", "S2 Fast Build (--unproved)", False),
    ("verify", "S3 Proof Verification", True),
    ("test", "S4 Sandboxed Tests", True),
    ("audit", "S5 Trusted-Base Audit", True),
    ("release_check", "S7 Release Gate", True),
)


def load_stage_results(stages_dir: pathlib.Path) -> dict[str, dict[str, Any]]:
    """Load all persisted `<stage>.json` files from `.rattle-ci/stages`."""
    results: dict[str, dict[str, Any]] = {}
    if not stages_dir.is_dir():
        return results
    for path in sorted(stages_dir.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict):
            results[path.stem] = data
    return results


def build_sarif(stages: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Build a SARIF 2.1.0 document from diagnostics and lint findings."""
    sarif_results: list[dict[str, Any]] = []

    for stage_key in ("verify", "test", "build_unproved"):
        stage = stages.get(stage_key, {})
        for diag in stage.get("diagnostics", []):
            file_uri = str(diag.get("file", "")).replace("\\", "/").lstrip("./")
            if not file_uri:
                continue
            line = max(1, int(diag.get("line", 1)))
            col = max(1, int(diag.get("column", 1)))
            sarif_results.append(
                {
                    "ruleId": f"rattle/{stage_key}",
                    "level": "warning" if stage_key == "build_unproved" else "error",
                    "message": {"text": str(diag.get("message", "Rattle error"))},
                    "locations": [
                        {
                            "physicalLocation": {
                                "artifactLocation": {"uri": file_uri},
                                "region": {"startLine": line, "startColumn": col},
                            }
                        }
                    ],
                }
            )

    lint_stage = stages.get("lint", {})
    for dirty in lint_stage.get("dirty_files", []):
        sarif_results.append(
            {
                "ruleId": "rattle/format",
                "level": "error",
                "message": {"text": f"File is not formatted per rattle_format/antt fmt: {dirty}"},
                "locations": [
                    {
                        "physicalLocation": {
                            "artifactLocation": {"uri": str(dirty).replace("\\", "/")},
                            "region": {"startLine": 1, "startColumn": 1},
                        }
                    }
                ],
            }
        )

    return {
        "$schema": SARIF_SCHEMA,
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "rattle-ci",
                        "version": __version__,
                        "informationUri": "https://github.com/Ace4rr/rattle-CI-CD-Kit",
                    }
                },
                "results": sarif_results,
            }
        ],
    }


def _status_badge(stage_key: str, data: dict[str, Any] | None, is_gate: bool) -> str:
    if data is None:
        return "⏭️ Skip"
    if data.get("passed"):
        if stage_key == "build_unproved" or data.get("unproved"):
            return "⚠️ UNPROVED (ok)"
        return "✅ Pass"
    return "❌ Fail" if is_gate else "⚠️ Fail (non-gate)"


def _details_cell(stage_key: str, data: dict[str, Any] | None) -> str:
    if data is None:
        return "—"
    if stage_key == "lint":
        dirty = data.get("dirty_files", [])
        return (
            f"{data.get('rt_files', 0)} .rt, {data.get('antt_files', 0)} .antt"
            + (f"; {len(dirty)} unformatted" if dirty else "")
        )
    if stage_key in {"verify", "test", "build_unproved"}:
        bep = data.get("bep", {})
        parts = []
        if bep.get("bep_present"):
            parts.append(
                f"targets: {bep.get('targets_succeeded', 0)} ok / {bep.get('targets_failed', 0)} fail"
            )
            if stage_key == "test":
                parts.append(
                    f"tests: {bep.get('tests_passed', 0)} pass / {bep.get('tests_failed', 0)} fail"
                )
        diags = data.get("diagnostics", [])
        if diags:
            parts.append(f"{len(diags)} diagnostic(s)")
        return ", ".join(parts) or f"exit {data.get('exit_code')}"
    if stage_key == "audit":
        return (
            f"axioms={data.get('axioms_total', 0)}, "
            f"new={len(data.get('new_axioms', []))}, "
            f"review_files={len(data.get('review_required_files', []))}"
        )
    if stage_key == "release_check":
        return (
            f"critical_theorems={len(data.get('theorems_checked', []))}, "
            f"smoke={len(data.get('smoke_results', []))}"
        )
    return f"exit {data.get('exit_code')}"


def render_markdown(stages: dict[str, dict[str, Any]]) -> str:
    """Render GitHub job summary / sticky PR comment Markdown."""
    gate_failed = any(
        is_gate and stages.get(key) is not None and not stages[key].get("passed")
        for key, _, is_gate in STAGE_ORDER
    )
    overall = "❌ **Quality Gate FAILED**" if gate_failed else "✅ **Quality Gate PASSED**"

    lines = [
        STICKY_MARKER,
        f"## Rattle CI Report — {overall}",
        "",
        "| Stage | Status | Duration | Details |",
        "|---|---|---:|---|",
    ]

    for key, label, is_gate in STAGE_ORDER:
        data = stages.get(key)
        if data is None and key == "release_check":
            continue
        status = _status_badge(key, data, is_gate)
        dur = f"{data.get('duration_s', 0)}s" if data and "duration_s" in data else "—"
        details = _details_cell(key, data)
        lines.append(f"| {label} | {status} | {dur} | {details} |")

    audit = stages.get("audit")
    if audit:
        new_ax = audit.get("new_axioms", [])
        if new_ax:
            lines.extend(["", "### ⚠️ New or Modified Axioms (not in baseline)", ""])
            for ax in new_ax[:20]:
                lines.append(f"- `{ax.get('target')}` ({ax.get('kind')}): `{ax.get('name')}`")

        rev = audit.get("review_required_files", [])
        if rev:
            lines.extend(["", "### 👀 Contract/Spec Paths Modified (CODEOWNERS review required)", ""])
            for path in rev[:20]:
                lines.append(f"- `{path}`")

    diags_all: list[tuple[str, dict[str, Any]]] = []
    for key in ("verify", "test", "build_unproved"):
        for d in stages.get(key, {}).get("diagnostics", []):
            diags_all.append((key, d))
    if diags_all:
        lines.extend(["", "### Diagnostics", ""])
        for stage_key, d in diags_all[:20]:
            lines.append(
                f"- `[{stage_key}]` `{d.get('file')}:{d.get('line')}:{d.get('column')}` — {d.get('message')}"
            )

    return "\n".join(lines) + "\n"


def run_report(
    workspace: pathlib.Path,
    cfg: RattleCIConfig,
    *,
    write_github_summary: bool = True,
) -> tuple[int, dict[str, pathlib.Path]]:
    """Generate Markdown summary, JSON report, and SARIF 2.1.0 output."""
    paths = state_paths(workspace, cfg)
    out_dir = paths["root"] / "report"
    out_dir.mkdir(parents=True, exist_ok=True)

    stages = load_stage_results(paths["stages"])
    md = render_markdown(stages)
    sarif = build_sarif(stages)
    report_json = {"version": __version__, "stages": stages}

    md_path = out_dir / "summary.md"
    json_path = out_dir / "report.json"
    sarif_path = out_dir / "results.sarif"

    md_path.write_text(md, encoding="utf-8")
    json_path.write_text(json.dumps(report_json, indent=2) + "\n", encoding="utf-8")
    sarif_path.write_text(json.dumps(sarif, indent=2) + "\n", encoding="utf-8")

    if write_github_summary:
        step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if step_summary:
            with pathlib.Path(step_summary).open("a", encoding="utf-8") as fh:
                fh.write(md + "\n")

    print(md)
    return EXIT_OK, {"markdown": md_path, "json": json_path, "sarif": sarif_path}


def handle_report(args: Any, cfg: RattleCIConfig) -> int:
    code, _ = run_report(
        pathlib.Path.cwd(),
        cfg,
        write_github_summary=not args.no_github_summary,
    )
    return code
