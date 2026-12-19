# Copyright 2026 Rattle CI/CD Kit Authors
# SPDX-License-Identifier: Apache-2.0

"""Configuration loader for `.rattle-ci.toml` using Python 3.12 stdlib `tomllib`."""

from __future__ import annotations

import dataclasses
import pathlib
import tomllib
from typing import Any

DEFAULT_CONFIG_PATH = ".rattle-ci.toml"


class ConfigError(Exception):
    """Raised when `.rattle-ci.toml` cannot be parsed or fails schema validation."""


@dataclasses.dataclass(frozen=True)
class ProjectConfig:
    targets: tuple[str, ...] = ("//...",)
    unproved_targets: tuple[str, ...] = ()
    entry: str = ""
    checked_mode: str = "take"
    lint_paths: tuple[str, ...] = ()
    state_dir: str = ".rattle-ci"


@dataclasses.dataclass(frozen=True)
class AuditConfig:
    axioms_baseline: str = "rattle/axioms.baseline"
    allowed_axioms: tuple[str, ...] = ()
    review_paths: tuple[str, ...] = ("**/specs/**", "**/lemmas/**")
    require_review_approval: bool = True
    banned_artifacts: tuple[str, ...] = ("*.unproved", ".rattle-ci/unproved.marker")


@dataclasses.dataclass(frozen=True)
class ReleaseConfig:
    critical_theorems: tuple[str, ...] = ()
    antt_dirs: tuple[str, ...] = ()
    smoke: tuple[str, ...] = ()
    binary_paths: tuple[str, ...] = ()


@dataclasses.dataclass(frozen=True)
class CacheConfig:
    remote: str = ""
    disk: str = ""


@dataclasses.dataclass(frozen=True)
class RattleCIConfig:
    project: ProjectConfig = dataclasses.field(default_factory=ProjectConfig)
    audit: AuditConfig = dataclasses.field(default_factory=AuditConfig)
    release: ReleaseConfig = dataclasses.field(default_factory=ReleaseConfig)
    cache: CacheConfig = dataclasses.field(default_factory=CacheConfig)


def _expect_str(table: dict[str, Any], key: str, default: str) -> str:
    val = table.get(key, default)
    if not isinstance(val, str):
        raise ConfigError(f"Expected string for '{key}', got {type(val).__name__}")
    return val


def _expect_bool(table: dict[str, Any], key: str, default: bool) -> bool:
    val = table.get(key, default)
    if not isinstance(val, bool):
        raise ConfigError(f"Expected bool for '{key}', got {type(val).__name__}")
    return val


def _expect_str_tuple(
    table: dict[str, Any], key: str, default: tuple[str, ...]
) -> tuple[str, ...]:
    if key not in table:
        return default
    val = table[key]
    if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
        raise ConfigError(f"Expected list of strings for '{key}'")
    return tuple(val)


def _expect_section(raw: dict[str, Any], name: str) -> dict[str, Any]:
    val = raw.get(name, {})
    if not isinstance(val, dict):
        raise ConfigError(f"Section '[{name}]' must be a TOML table")
    return val


def load_config(path: pathlib.Path | str | None = None) -> RattleCIConfig:
    """Load `.rattle-ci.toml` from `path` (or defaults if omitted and absent)."""
    cfg_path = pathlib.Path(path or DEFAULT_CONFIG_PATH)
    if not cfg_path.exists():
        if path is not None and path != DEFAULT_CONFIG_PATH:
            raise ConfigError(f"Config file not found: {cfg_path}")
        return RattleCIConfig()

    try:
        raw = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"Failed to parse {cfg_path}: {exc}") from exc

    proj = _expect_section(raw, "project")
    audit = _expect_section(raw, "audit")
    rel = _expect_section(raw, "release")
    cache = _expect_section(raw, "cache")

    checked_mode = _expect_str(proj, "checked_mode", "take")
    if checked_mode not in {"take", "off"}:
        raise ConfigError(
            f"[project].checked_mode must be 'take' or 'off', got {checked_mode!r}"
        )

    return RattleCIConfig(
        project=ProjectConfig(
            targets=_expect_str_tuple(proj, "targets", ("//...",)),
            unproved_targets=_expect_str_tuple(proj, "unproved_targets", ()),
            entry=_expect_str(proj, "entry", ""),
            checked_mode=checked_mode,
            lint_paths=_expect_str_tuple(proj, "lint_paths", ()),
            state_dir=_expect_str(proj, "state_dir", ".rattle-ci"),
        ),
        audit=AuditConfig(
            axioms_baseline=_expect_str(audit, "axioms_baseline", "rattle/axioms.baseline"),
            allowed_axioms=_expect_str_tuple(audit, "allowed_axioms", ()),
            review_paths=_expect_str_tuple(
                audit, "review_paths", ("**/specs/**", "**/lemmas/**")
            ),
            require_review_approval=_expect_bool(audit, "require_review_approval", True),
            banned_artifacts=_expect_str_tuple(
                audit, "banned_artifacts", ("*.unproved", ".rattle-ci/unproved.marker")
            ),
        ),
        release=ReleaseConfig(
            critical_theorems=_expect_str_tuple(rel, "critical_theorems", ()),
            antt_dirs=_expect_str_tuple(rel, "antt_dirs", ()),
            smoke=_expect_str_tuple(rel, "smoke", ()),
            binary_paths=_expect_str_tuple(rel, "binary_paths", ()),
        ),
        cache=CacheConfig(
            remote=_expect_str(cache, "remote", ""),
            disk=_expect_str(cache, "disk", ""),
        ),
    )
