"""Keeps each VeriSQL layer from importing the layers outside it."""

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest

PACKAGE_ROOT = Path(__file__).parents[2] / "src" / "verisql"

PURE_STANDARD_LIBRARY = (
    "abc",
    "collections",
    "dataclasses",
    "enum",
    "functools",
    "itertools",
    "typing",
)

# The inner layers list what they may import, so anything unlisted is rejected.
ALLOWED_IMPORTS = frozendict(
    domain=(*PURE_STANDARD_LIBRARY, "verisql.domain"),
    application=(*PURE_STANDARD_LIBRARY, "verisql.domain", "verisql.application"),
)
FORBIDDEN_IMPORTS = frozendict(adapters=("verisql.cli",))


def find_forbidden_imports(layer: str, source: str) -> list[str]:
    return [module for module in imported_modules(source) if is_forbidden(layer, module)]


def imported_modules(source: str) -> Iterator[str]:
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            yield from (f"{node.module}.{alias.name}" for alias in node.names)


def is_forbidden(layer: str, module: str) -> bool:
    if layer in ALLOWED_IMPORTS:
        return not is_within(module, ALLOWED_IMPORTS[layer])
    return is_within(module, FORBIDDEN_IMPORTS[layer])


def is_within(module: str, packages: tuple[str, ...]) -> bool:
    return any(f"{module}.".startswith(f"{package}.") for package in packages)


@pytest.mark.parametrize(
    ("layer", "source", "forbidden_import"),
    [
        ("domain", "import psycopg", "psycopg"),
        ("domain", "from sqlglot import exp", "sqlglot.exp"),
        ("domain", "from verisql import adapters", "verisql.adapters"),
        ("domain", "from datetime import datetime", "datetime.datetime"),
        ("domain", "import pathlib", "pathlib"),
        ("domain", "import typing_extensions", "typing_extensions"),
        ("application", "import verisql.adapters.catalog", "verisql.adapters.catalog"),
        ("application", "import psycopg", "psycopg"),
        ("adapters", "from verisql.cli import main", "verisql.cli.main"),
    ],
)
def test_detects_forbidden_import(layer: str, source: str, forbidden_import: str) -> None:
    assert find_forbidden_imports(layer, source) == [forbidden_import]


@pytest.mark.parametrize(
    ("layer", "source"),
    [
        ("domain", "from dataclasses import dataclass"),
        ("domain", "from verisql.domain.schema import Table"),
        ("application", "from verisql.domain import query"),
        ("adapters", "import psycopg"),
    ],
)
def test_accepts_allowed_import(layer: str, source: str) -> None:
    assert find_forbidden_imports(layer, source) == []


@pytest.mark.parametrize("layer", [*ALLOWED_IMPORTS, *FORBIDDEN_IMPORTS])
def test_layer_has_no_forbidden_imports(layer: str) -> None:
    violations = {
        str(path.relative_to(PACKAGE_ROOT)): forbidden_imports
        for path in (PACKAGE_ROOT / layer).rglob("*.py")
        if (forbidden_imports := find_forbidden_imports(layer, path.read_text()))
    }

    assert violations == {}
