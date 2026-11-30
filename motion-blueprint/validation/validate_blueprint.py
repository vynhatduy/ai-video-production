#!/usr/bin/env python3
"""Validate Motion Blueprint JSON files against the v1.1 Draft 2020-12 schemas.

Usage:
    python3 validate_blueprint.py <blueprint.json> [<blueprint2.json> ...]
    python3 validate_blueprint.py --schema-dir <dir> <blueprint.json>

Exit codes: 0 = all files valid, 1 = at least one file invalid,
2 = usage error / unreadable file / missing schema.
Requires: jsonschema >= 4.18 (project venv: .venv/bin/python).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

try:
    from jsonschema import Draft202012Validator
    from referencing import Registry, Resource
    from referencing.jsonschema import DRAFT202012
except ImportError as exc:  # pragma: no cover - environment error
    print(f"ERROR: missing dependency: {exc}", file=sys.stderr)
    print("Run: .venv/bin/pip install jsonschema", file=sys.stderr)
    raise SystemExit(2)

DEFAULT_SCHEMA_DIR = Path(__file__).resolve().parent.parent / "schemas"
ROOT_SCHEMA_NAME = "motion-blueprint.schema.json"
SCHEMA_FILES = (
    "motion-blueprint.schema.json",
    "pose.schema.json",
    "motion-event.schema.json",
    "physics-constraints.schema.json",
)


def _load_json(path: Path) -> dict:
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"{path}: top-level JSON value must be an object")
    return data


def build_registry(schema_dir: Path) -> Registry:
    """Register all four schemas by $id and by file:// URI.

    The root schema references its siblings with relative $refs
    (``pose.schema.json`` etc.), which resolve against the root $id
    ``https://ai-video-production.local/schemas/v1.1/...``.
    """
    resources = []
    for name in SCHEMA_FILES:
        schema_path = schema_dir / name
        if not schema_path.is_file():
            raise FileNotFoundError(f"schema not found: {schema_path}")
        schema = _load_json(schema_path)
        resource = Resource.from_contents(
            schema, default_specification=DRAFT202012
        )
        resources.append((schema["$id"], resource))
        resources.append((str(schema_path.resolve().as_uri()), resource))
    return Registry().with_resources(resources)


def validate_instance(instance: dict, schema_dir: Path | None = None) -> list[str]:
    """Return the list of validation error messages (empty = valid)."""
    schema_dir = Path(schema_dir) if schema_dir else DEFAULT_SCHEMA_DIR
    registry = build_registry(schema_dir)
    root_schema = _load_json(schema_dir / ROOT_SCHEMA_NAME)
    validator = Draft202012Validator(root_schema, registry=registry)
    errors = sorted(
        validator.iter_errors(instance),
        key=lambda e: (list(e.absolute_path), e.message),
    )
    return [format_error(e) for e in errors]


def format_error(error) -> str:
    path = "$"
    for part in error.absolute_path:
        path += f"[{part!r}]" if isinstance(part, int) else f".{part}"
    return f"{path}: {error.message}"


def validate_file(
    blueprint_path: str | Path, schema_dir: Path | None = None
) -> list[str]:
    """Validate one blueprint file; raises FileNotFoundError / ValueError."""
    path = Path(blueprint_path)
    if not path.is_file():
        raise FileNotFoundError(f"blueprint not found: {path}")
    try:
        instance = _load_json(path)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path}: invalid JSON: {exc}") from exc
    return validate_instance(instance, schema_dir)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate Motion Blueprint JSON against v1.1 schemas."
    )
    parser.add_argument("blueprints", nargs="+", help="blueprint JSON file(s)")
    parser.add_argument(
        "--schema-dir",
        default=None,
        help="schema directory (default: motion-blueprint/schemas)",
    )
    args = parser.parse_args(argv)
    schema_dir = Path(args.schema_dir) if args.schema_dir else None

    any_invalid = False
    for blueprint in args.blueprints:
        try:
            errors = validate_file(blueprint, schema_dir)
        except FileNotFoundError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
        except (ValueError, OSError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
        if errors:
            any_invalid = True
            print(f"INVALID: {blueprint} ({len(errors)} error(s))")
            for err in errors:
                print(f"  - {err}")
        else:
            print(f"VALID: {blueprint} (0 errors)")
    return 1 if any_invalid else 0


if __name__ == "__main__":
    raise SystemExit(main())
