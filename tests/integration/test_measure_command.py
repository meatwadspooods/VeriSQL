"""Runs `verisql measure` with the real Lean checker and the real throwaway container."""

import re
import signal
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path

import pytest
from sample_reports import sample_report
from table_facts import HOLDINGS, KEY

from verisql.adapters.evidence_file import save_evidence
from verisql.adapters.lean_checker import LeanChecker
from verisql.adapters.sql_reader import read_query
from verisql.application.analyze_query import AnalyzeQuery, Proven
from verisql.application.replay_evidence import evidence_of
from verisql.cli import main as command
from verisql.cli.main import main
from verisql.domain import experiment
from verisql.domain.speed import NotMeasured
from verisql.domain.table import TableFacts

VERISQL = Path(sys.executable).with_name("verisql")
TEXT = "SELECT DISTINCT account_id, asset_id, units FROM demo.holdings WHERE account_id = 7"


@pytest.fixture(autouse=True)
def no_real_server(monkeypatch: pytest.MonkeyPatch) -> None:
    """Measuring never needs the server that the query is for."""
    monkeypatch.setenv("PGHOST", "127.0.0.1")
    monkeypatch.setenv("PGPORT", "1")


@pytest.fixture
def evidence_file(tmp_path: Path) -> Path:
    return save_evidence_for(HOLDINGS, tmp_path)


def save_evidence_for(table: TableFacts, folder: Path) -> Path:
    analysis = AnalyzeQuery(read_query, lambda _name: table, LeanChecker().check).analyze(TEXT)
    assert isinstance(analysis, Proven)
    path = folder / "evidence.json"
    save_evidence(path, evidence_of(analysis))
    return path


def test_measures_a_proven_change(
    evidence_file: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(experiment, "SIZES", (1_000,))  # all sizes take over a minute
    seen = []
    monkeypatch.setattr(command, "show_progress", lambda *table: seen.append(table))
    before = lab_containers()

    status = main(["measure", str(evidence_file)])

    output = capsys.readouterr()
    is_unclear = output.out.startswith("Speed unclear\n")  # possible on a very busy computer
    assert (status, output.err) == (int(is_unclear), "")
    assert seen == [(number, 7) for number in range(1, 8)]
    assert "  - SELECT DISTINCT account_id, asset_id, units\n" in output.out
    assert re.search(r"^        1,000   -?\d+\.\d to -?\d+\.\d ms", output.out, re.MULTILINE)
    assert lab_containers() == before


def test_different_answers_are_all_that_is_reported(
    evidence_file: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(command, "run_in_container", lambda _: NotMeasured.ANSWERS_DIFFER)

    assert main(["measure", str(evidence_file)]) == 1
    assert capsys.readouterr().out == sample_report(19)


def test_needs_no_container_for_at_most_one_row(tmp_path: Path) -> None:
    table = replace(HOLDINGS, primary_key=replace(KEY, columns=("account_id",)))

    finished = run_measure(save_evidence_for(table, tmp_path))

    assert (finished.returncode, finished.stdout, finished.stderr) == (0, sample_report(16), "")


def test_edited_evidence_is_never_measured(evidence_file: Path) -> None:
    evidence_file.write_text(evidence_file.read_text().replace("= 7", "= 8", 1))

    finished = run_measure(evidence_file)

    assert (finished.returncode, finished.stdout, finished.stderr) == (1, sample_report(11), "")


def test_docker_that_does_not_run_is_an_error(
    evidence_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DOCKER_CONTEXT", "missing")

    finished = run_measure(evidence_file)

    assert (finished.returncode, finished.stdout) == (1, "")
    assert finished.stderr == (
        "verisql: VeriSQL needs Docker on this computer. It uses no other computer.\n"
    )


@pytest.mark.parametrize("stop", [signal.SIGINT, signal.SIGTERM])
def test_stopping_the_command_removes_the_container(
    evidence_file: Path, stop: signal.Signals
) -> None:
    before = lab_containers()
    with subprocess.Popen(
        [VERISQL, "measure", evidence_file], stdout=subprocess.PIPE, stderr=subprocess.PIPE
    ) as running:
        deadline = time.monotonic() + 60
        while lab_containers() == before:
            assert time.monotonic() < deadline, "The container did not start."
            time.sleep(0.1)
        running.send_signal(stop)
        output = running.communicate(timeout=60)

    assert (running.returncode, *output) == (128 + stop, b"", b"")
    assert lab_containers() == before


def lab_containers() -> set[str]:
    command = ["docker", "ps", "--all", "--filter", "name=verisql_lab_", "--format", "{{.Names}}"]
    return set(subprocess.run(command, capture_output=True, text=True, check=True).stdout.split())


def run_measure(evidence: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [VERISQL, "measure", evidence], capture_output=True, text=True, timeout=60
    )
