"""Checks how VeriSQL treats the answers of the Lean checker, with small scripts in its place."""

import ast
import os
import shlex
import time
from pathlib import Path

import pytest
from table_facts import HOLDINGS

from verisql.adapters.lean_checker import (
    BUILD_SETTINGS,
    CheckerError,
    LeanChecker,
    write_certificate,
)
from verisql.domain.binding import BoundQuery, bind_query
from verisql.domain.query import ColumnEquals, Query, Repeats
from verisql.domain.rewrite import CheckedPair, NotProven

SOURCE = Path(__file__).parents[2] / "src"
CHECKER = ".lake/build/bin/verisql-check"
UP_TO_DATE = "exit 0"
STARTS_A_CHILD_AND_HANGS = """
/bin/sleep 60 &
echo $! > {child}
printf 'accepted\\n'
wait
"""


def bound(repeats: Repeats, condition: ColumnEquals | None = None) -> BoundQuery:
    columns = ("account_id", "asset_id", "units")
    query = bind_query(Query(repeats, columns, HOLDINGS.name, condition), HOLDINGS)
    assert isinstance(query, BoundQuery)
    return query


ORIGINAL, CANDIDATE = bound(Repeats.REMOVE), bound(Repeats.KEEP)


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty Lean project, with a Lake that finds everything up to date."""
    monkeypatch.setenv("PATH", str(tmp_path))
    write_script(tmp_path / "lake", UP_TO_DATE)
    for name in BUILD_SETTINGS:
        (tmp_path / name).touch()
    return tmp_path


def quoted(path: Path) -> str:
    return shlex.quote(str(path))


def write_script(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o700)


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("echo rejected; exit 3", NotProven.REJECTED),
        ("echo unreadable; exit 4", NotProven.INCONCLUSIVE),
        pytest.param("echo accepted; exit 1", NotProven.INCONCLUSIVE, id="crash after the answer"),
        pytest.param("echo accepted; kill -9 $$", NotProven.INCONCLUSIVE, id="killed"),
        pytest.param("echo accepted; exit 3", NotProven.INCONCLUSIVE, id="word and status differ"),
        pytest.param("echo rejected", NotProven.INCONCLUSIVE, id="status and word differ"),
        pytest.param("printf accep", NotProven.INCONCLUSIVE, id="Q07 cut-off word"),
        pytest.param("printf accepted", NotProven.INCONCLUSIVE, id="Q07 cut-off line"),
        pytest.param("echo accepted; echo more", NotProven.INCONCLUSIVE, id="more output"),
        pytest.param("echo ' accepted'", NotProven.INCONCLUSIVE, id="other spelling"),
        pytest.param("exit 0", NotProven.INCONCLUSIVE, id="no output"),
        pytest.param("echo accepted >&2", NotProven.INCONCLUSIVE, id="wrong stream"),
        pytest.param("printf '\\377'", NotProven.INCONCLUSIVE, id="not text"),
    ],
)
def test_anything_but_the_exact_answer_proves_nothing(
    project: Path, body: str, expected: NotProven
) -> None:
    write_script(project / CHECKER, body)

    assert LeanChecker(project).check(ORIGINAL, CANDIDATE) == expected


def test_pair_holds_what_the_checker_accepted(project: Path) -> None:
    write_script(project / CHECKER, "echo accepted")
    checker = LeanChecker(project)

    assert checker.check(ORIGINAL, CANDIDATE) == CheckedPair(
        ORIGINAL, CANDIDATE, write_certificate(ORIGINAL, CANDIDATE), checker.fingerprint()
    )


def test_certificate_says_what_the_query_says() -> None:
    """Written by hand: lean/VeriSQL/CertificateExamples.lean says what each part means."""
    query = Query(Repeats.REMOVE, ("asset_id", "account_id"), HOLDINGS.name, units_are_5())
    original = bind_query(query, HOLDINGS)
    assert isinstance(original, BoundQuery)
    written = (
        '{"columns":[1,0],"filter":{"column":2,"value":5},"repeats":"remove",'
        '"table":{"columns":["account_id","asset_id","units"],'
        '"name":{"name":"holdings","schema":"demo"},"primary_key":[0,1]}}'
    )

    assert write_certificate(original, CANDIDATE).endswith(f'"original":{written}}}')


def units_are_5() -> ColumnEquals:
    return ColumnEquals("units", 5)


def test_checker_that_cannot_start_is_inconclusive(project: Path) -> None:
    assert LeanChecker(project).check(ORIGINAL, CANDIDATE) is NotProven.INCONCLUSIVE


def test_q07_time_limit_stops_the_checker_and_what_it_started(project: Path) -> None:
    write_script(
        project / CHECKER, STARTS_A_CHILD_AND_HANGS.format(child=quoted(project / "child"))
    )

    result = LeanChecker(project, time_limit=1).check(ORIGINAL, CANDIDATE)

    assert result is NotProven.INCONCLUSIVE
    assert has_ended(int((project / "child").read_text()))


def has_ended(process: int) -> bool:
    for _ in range(100):
        try:
            os.kill(process, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


def test_no_program_sees_the_password_or_another_toolchain(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PGPASSWORD", "secret")
    monkeypatch.setenv("ELAN_TOOLCHAIN", "another")
    write_script(project / "lake", f"/usr/bin/env > {quoted(project / 'lake-environment')}")
    write_script(
        project / CHECKER,
        f"/usr/bin/env > {quoted(project / 'environment')}\n"
        f"/bin/cat > {quoted(project / 'input')}\necho accepted",
    )

    LeanChecker(project).check(ORIGINAL, CANDIDATE)

    for name in ("environment", "lake-environment"):
        environment = (project / name).read_text()
        assert "PGPASSWORD" not in environment
        assert "ELAN_TOOLCHAIN" not in environment
    assert (project / "input").read_text() == write_certificate(ORIGINAL, CANDIDATE)


@pytest.mark.parametrize(
    "lake",
    [
        pytest.param("exit 3", id="source changed or not built"),
        pytest.param("/bin/sleep 60", id="does not finish"),
        pytest.param(None, id="not installed"),
    ],
)
def test_program_that_may_not_match_its_source_is_never_asked(
    project: Path, lake: str | None
) -> None:
    write_script(project / CHECKER, f"echo > {quoted(project / 'asked')}; echo accepted")
    (project / "lake").unlink()
    if lake is not None:
        write_script(project / "lake", lake)

    with pytest.raises(CheckerError, match="make build"):
        LeanChecker(project, time_limit=1).check(ORIGINAL, CANDIDATE)

    assert not (project / "asked").exists()


def test_asks_lake_about_the_checker_in_its_own_project(project: Path) -> None:
    write_script(project / CHECKER, "echo accepted")
    write_script(project / "lake", 'echo "$PWD $*" > lake-was-asked')

    LeanChecker(project).check(ORIGINAL, CANDIDATE)

    asked = (project / "lake-was-asked").read_text()
    assert asked == f"{project.resolve()} build --no-build verisql-check\n"


def test_certificate_is_the_text_from_the_lean_examples() -> None:
    condition = ColumnEquals("account_id", 7)

    assert write_certificate(bound(Repeats.REMOVE, condition), bound(Repeats.KEEP, condition)) == (
        '{"candidate":{"columns":[0,1,2],"filter":{"column":0,"value":7},"repeats":"keep",'
        '"table":{"columns":["account_id","asset_id","units"],'
        '"name":{"name":"holdings","schema":"demo"},"primary_key":[0,1]}},'
        '"original":{"columns":[0,1,2],"filter":{"column":0,"value":7},"repeats":"remove",'
        '"table":{"columns":["account_id","asset_id","units"],'
        '"name":{"name":"holdings","schema":"demo"},"primary_key":[0,1]}}}'
    )


def test_only_the_checker_adapter_creates_a_checked_pair() -> None:
    creators = {
        str(path.relative_to(SOURCE))
        for path in SOURCE.rglob("*.py")
        for node in ast.walk(ast.parse(path.read_text()))
        if creates_or_renames_a_checked_pair(node)
    }

    assert creators == {"verisql/adapters/lean_checker.py"}


def creates_or_renames_a_checked_pair(node: ast.AST) -> bool:
    if isinstance(node, ast.alias):
        return node.name == "CheckedPair" and node.asname is not None
    return isinstance(node, ast.Call) and "CheckedPair" in ast.unparse(node.func)


SOURCES = (
    "Main.lean",
    "VeriSQL/Query.lean",
    "lakefile.toml",
    "lake-manifest.json",
    "lean-toolchain",
)


@pytest.fixture
def sources(tmp_path: Path) -> Path:
    for name in SOURCES:
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(f"content of {name}")
    return tmp_path


@pytest.mark.parametrize("name", SOURCES)
def test_fingerprint_changes_with_every_source(sources: Path, name: str) -> None:
    before = LeanChecker(sources).fingerprint()

    (sources / name).write_text("changed")

    assert LeanChecker(sources).fingerprint() != before


def test_fingerprint_notices_a_moved_or_new_source(sources: Path) -> None:
    fingerprints = {LeanChecker(sources).fingerprint()}
    (sources / "Main.lean").rename(sources / "Other.lean")
    fingerprints.add(LeanChecker(sources).fingerprint())
    (sources / "Main.lean").write_text("")
    fingerprints.add(LeanChecker(sources).fingerprint())

    assert len(fingerprints) == 3


def test_fingerprint_is_the_same_on_another_machine(sources: Path) -> None:
    """What Lean builds there and what the folder is called make no difference."""
    before = LeanChecker(sources).fingerprint()
    (sources / ".lake" / "build").mkdir(parents=True)
    (sources / ".lake" / "build" / "Built.lean").write_text("built")
    (sources / "README.md").write_text("explanation")

    assert LeanChecker(sources).fingerprint() == before
    assert LeanChecker(sources.rename(sources.with_name("elsewhere"))).fingerprint() == before


def test_fingerprint_skips_a_folder_that_is_named_like_a_source(sources: Path) -> None:
    before = LeanChecker(sources).fingerprint()
    (sources / "Folder.lean").mkdir()

    assert LeanChecker(sources).fingerprint() == before


def test_source_that_cannot_be_read_is_an_error_without_its_name(sources: Path) -> None:
    (sources / "lakefile.toml").unlink()

    with pytest.raises(CheckerError, match=r"^The Lean checker is not built"):
        LeanChecker(sources).fingerprint()
