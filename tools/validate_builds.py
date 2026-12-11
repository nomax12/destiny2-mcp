"""Validate build notes against docs/superpowers/specs/2026-12-11-build-note-format-design.md."""

from __future__ import annotations

import datetime
import re
from typing import Any

import yaml

CLASSES = {"Titan", "Hunter", "Warlock"}
STATUSES = {"draft", "tested", "outdated"}
FM_REQUIRED = ("type", "class", "subclass", "exotic_armor", "activity", "artifact", "status", "created")

FM_RE = re.compile(r"\A---\n(.*?)\n---\n", re.S)
BLOCK_RE = re.compile(r"^```yaml d2-build\n(.*?)^```", re.S | re.M)


def _nulls(obj: Any, path: str) -> list[str]:
    """A null value in the block almost always means an unquoted comma split a flow mapping."""
    errors: list[str] = []
    if isinstance(obj, dict):
        for key, value in obj.items():
            sub = f"{path}.{key}"
            if value is None:
                errors.append(f"{sub}: null value (unquoted comma or colon?)")
            errors += _nulls(value, sub)
    elif isinstance(obj, list):
        for i, value in enumerate(obj):
            errors += _nulls(value, f"{path}[{i}]")
    return errors


def _check_frontmatter(fm: dict) -> list[str]:
    errors = [f"frontmatter: missing '{k}'" for k in FM_REQUIRED if k not in fm]
    if "type" in fm and fm["type"] != "build":
        errors.append("frontmatter: type must be 'build'")
    if "class" in fm and fm["class"] not in CLASSES:
        errors.append(f"frontmatter: class must be one of {', '.join(sorted(CLASSES))}")
    if "status" in fm and fm["status"] not in STATUSES:
        errors.append(f"frontmatter: status must be one of {', '.join(sorted(STATUSES))}")
    if "activity" in fm and not isinstance(fm["activity"], list):
        errors.append("frontmatter: activity must be a list")
    if "created" in fm and not isinstance(fm["created"], datetime.date):
        errors.append("frontmatter: created must be a YYYY-MM-DD date")
    return errors


def validate_text(text: str) -> list[str]:
    """Return a list of error strings; empty means the note is valid."""
    text = text.replace("\r\n", "\n")
    m = FM_RE.match(text)
    if not m:
        return ["missing frontmatter"]
    try:
        fm = yaml.safe_load(m.group(1))
    except yaml.YAMLError as exc:
        return [f"frontmatter: invalid YAML: {exc}"]
    if not isinstance(fm, dict):
        return ["frontmatter: must be a mapping"]

    errors = _check_frontmatter(fm)

    blocks = BLOCK_RE.findall(text)
    if len(blocks) != 1:
        return errors + [f"expected exactly one d2-build block, found {len(blocks)}"]
    try:
        block = yaml.safe_load(blocks[0])
    except yaml.YAMLError as exc:
        return errors + [f"d2-build: invalid YAML: {exc}"]
    if not isinstance(block, dict):
        return errors + ["d2-build: must be a mapping"]

    errors += _nulls(block, "d2-build")
    return errors
