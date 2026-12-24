"""Keeps each VeriSQL layer from using the layers outside it.

This reads the code without running it, so a determined author could still hide a
dependency. Reviews remain the check for that.
"""

import ast
import symtable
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
    "random.Random",  # needs a seed to repeat itself. The shared generator stays forbidden.
    "statistics",
    "typing",
)

# The inner layers list what they may import, so anything unlisted is rejected.
ALLOWED_IMPORTS = frozendict(
    domain=(*PURE_STANDARD_LIBRARY, "verisql.domain"),
    application=(*PURE_STANDARD_LIBRARY, "verisql.domain", "verisql.application"),
)
FORBIDDEN_IMPORTS = frozendict(adapters=("verisql.cli", "importlib"))

HIDDEN_IMPORT_BUILTINS = frozenset({"__import__", "__builtins__", "eval", "exec"})
INPUT_OUTPUT_BUILTINS = frozenset({"open", "print", "input"})
FORBIDDEN_BUILTINS = frozendict(
    domain=HIDDEN_IMPORT_BUILTINS | INPUT_OUTPUT_BUILTINS,
    application=HIDDEN_IMPORT_BUILTINS | INPUT_OUTPUT_BUILTINS,
    adapters=HIDDEN_IMPORT_BUILTINS,
)


def find_forbidden_dependencies(layer: str, source: str) -> list[str]:
    tree = ast.parse(source)
    forbidden_imports = [name for name in imported_modules(tree) if is_forbidden(layer, name)]
    names = undefined_names(symtable.symtable(source, layer, "exec"))
    forbidden_builtins = [name for name in names if name in FORBIDDEN_BUILTINS[layer]]
    return forbidden_imports + forbidden_builtins


def imported_modules(tree: ast.Module) -> Iterator[str]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            yield from (f"{node.module}.{alias.name}" for alias in node.names)


def undefined_names(scope: symtable.SymbolTable) -> Iterator[str]:
    """Yield names a scope uses without defining them, which is how builtins appear."""
    for symbol in scope.get_symbols():
        if symbol.is_referenced() and not symbol.is_local() and not symbol.is_free():
            yield symbol.get_name()
    for inner_scope in scope.get_children():
        yield from undefined_names(inner_scope)


def is_forbidden(layer: str, module: str) -> bool:
    if layer in ALLOWED_IMPORTS:
        return not is_within(module, ALLOWED_IMPORTS[layer])
    return is_within(module, FORBIDDEN_IMPORTS[layer])


def is_within(module: str, packages: tuple[str, ...]) -> bool:
    return any(f"{module}.".startswith(f"{package}.") for package in packages)


@pytest.mark.parametrize(
    ("layer", "source", "forbidden_dependency"),
    [
        ("domain", "import psycopg", "psycopg"),
        ("domain", "from sqlglot import exp", "sqlglot.exp"),
        ("domain", "from verisql import adapters", "verisql.adapters"),
        ("domain", "from datetime import datetime", "datetime.datetime"),
        ("domain", "import pathlib", "pathlib"),
        ("domain", "from random import choice", "random.choice"),
        ("domain", "import typing_extensions", "typing_extensions"),
        ("application", "import verisql.adapters.catalog", "verisql.adapters.catalog"),
        ("application", "import psycopg", "psycopg"),
        ("adapters", "from verisql.cli import main", "verisql.cli.main"),
        ("adapters", "import importlib", "importlib"),
        ("domain", 'driver = __import__("psycopg")', "__import__"),
        ("application", "exec('import psycopg')", "exec"),
        ("adapters", 'cli = __import__("verisql.cli")', "__import__"),
        ("domain", 'open("rows.txt")', "open"),
        ("domain", "def load(path): return open(path)", "open"),
    ],
)
def test_detects_forbidden_dependency(layer: str, source: str, forbidden_dependency: str) -> None:
    assert find_forbidden_dependencies(layer, source) == [forbidden_dependency]


@pytest.mark.parametrize(
    ("layer", "source"),
    [
        ("domain", "from dataclasses import dataclass"),
        ("domain", "from verisql.domain.schema import Table"),
        ("application", "from verisql.domain import query"),
        ("adapters", "import psycopg"),
        ("domain", "def measure(input: str) -> int: return len(input)"),
    ],
)
def test_accepts_allowed_dependency(layer: str, source: str) -> None:
    assert find_forbidden_dependencies(layer, source) == []


@pytest.mark.parametrize("layer", [*ALLOWED_IMPORTS, *FORBIDDEN_IMPORTS])
def test_layer_has_no_forbidden_dependencies(layer: str) -> None:
    violations = {
        str(path.relative_to(PACKAGE_ROOT)): forbidden_dependencies
        for path in (PACKAGE_ROOT / layer).rglob("*.py")
        if (forbidden_dependencies := find_forbidden_dependencies(layer, path.read_text()))
    }

    assert violations == {}
