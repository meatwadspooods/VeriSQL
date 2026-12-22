"""Keeps each VeriSQL layer from importing the layers outside it."""

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest

PACKAGE_ROOT = Path(__file__).parents[2] / "src" / "verisql"

FORBIDDEN_IMPORTS = {
    "domain": (
        "verisql.application",
        "verisql.adapters",
        "verisql.cli",
        "psycopg",
        "pydantic",
        "rich",
        "sqlglot",
        "typer",
        "os",
        "subprocess",
        "time",
    ),
    "application": ("verisql.adapters", "verisql.cli"),
    "adapters": ("verisql.cli",),
}


def find_forbidden_imports(layer: str, source: str) -> list[str]:
    return [module for module in imported_modules(source) if is_forbidden(layer, module)]


def imported_modules(source: str) -> Iterator[str]:
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            yield from (f"{node.module}.{alias.name}" for alias in node.names)


def is_forbidden(layer: str, module: str) -> bool:
    return any(f"{module}.".startswith(f"{package}.") for package in FORBIDDEN_IMPORTS[layer])


@pytest.mark.parametrize(
    ("layer", "source", "forbidden_import"),
    [
        ("domain", "import psycopg", "psycopg"),
        ("domain", "from sqlglot import exp", "sqlglot.exp"),
        ("domain", "from verisql import adapters", "verisql.adapters"),
        ("application", "import verisql.adapters.catalog", "verisql.adapters.catalog"),
        ("adapters", "from verisql.cli import main", "verisql.cli.main"),
    ],
)
def test_detects_forbidden_import(layer: str, source: str, forbidden_import: str) -> None:
    assert find_forbidden_imports(layer, source) == [forbidden_import]


@pytest.mark.parametrize(
    ("layer", "source"),
    [
        ("domain", "from dataclasses import dataclass"),
        ("domain", "import ostrich"),
        ("application", "from verisql.domain import query"),
        ("adapters", "import psycopg"),
    ],
)
def test_accepts_allowed_import(layer: str, source: str) -> None:
    assert find_forbidden_imports(layer, source) == []


@pytest.mark.parametrize("layer", FORBIDDEN_IMPORTS)
def test_layer_has_no_forbidden_imports(layer: str) -> None:
    violations = {
        str(path.relative_to(PACKAGE_ROOT)): forbidden_imports
        for path in (PACKAGE_ROOT / layer).rglob("*.py")
        if (forbidden_imports := find_forbidden_imports(layer, path.read_text()))
    }

    assert violations == {}
