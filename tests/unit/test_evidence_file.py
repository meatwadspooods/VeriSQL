"""Checks how evidence is written to a file and read again."""

import json
import os
import stat
from pathlib import Path

import pytest
from table_facts import HOLDINGS

from verisql.adapters.evidence_file import EvidenceFileError, load_evidence, save_evidence
from verisql.application.replay_evidence import Evidence

EVIDENCE = Evidence("SELECT DISTINCT a", "SELECT a", HOLDINGS, '{"certificate":1}', "fingerprint")
NOT_OURS = "The evidence file is damaged, was edited or comes from another version of VeriSQL."


@pytest.fixture
def saved(tmp_path: Path) -> Path:
    path = tmp_path / "evidence.json"
    save_evidence(path, EVIDENCE)
    return path


def test_reads_what_it_wrote(saved: Path) -> None:
    assert load_evidence(saved) == EVIDENCE


def test_file_is_private_and_leaves_nothing_else_behind(saved: Path) -> None:
    assert stat.S_IMODE(saved.stat().st_mode) == 0o600
    assert list(saved.parent.iterdir()) == [saved]


def test_people_can_see_what_the_file_is_about(saved: Path) -> None:
    lines = saved.read_text().splitlines()

    assert lines[1:3] == ['  "format": 1,', '  "postgresql": "19.0",']
    assert '    "original": "SELECT DISTINCT a",' in lines


def test_q09_never_replaces_a_file(saved: Path) -> None:
    saved.write_text("precious")

    with pytest.raises(EvidenceFileError, match="exists already"):
        save_evidence(saved, EVIDENCE)

    assert saved.read_text() == "precious"
    assert list(saved.parent.iterdir()) == [saved]


def test_never_follows_a_link_that_leads_nowhere(tmp_path: Path) -> None:
    link = tmp_path / "evidence.json"
    link.symlink_to(tmp_path / "elsewhere.json")

    with pytest.raises(EvidenceFileError, match="exists already"):
        save_evidence(link, EVIDENCE)

    assert list(tmp_path.iterdir()) == [link]


def test_missing_folder_is_an_error_without_its_name(tmp_path: Path) -> None:
    with pytest.raises(EvidenceFileError) as raised:
        save_evidence(tmp_path / "missing" / "evidence.json", EVIDENCE)

    assert str(raised.value) == "VeriSQL could not finish saving the evidence there."


def test_file_is_complete_when_it_appears(
    saved: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    appeared = []
    monkeypatch.setattr(os, "link", lambda file, _path: appeared.append(Path(file).read_text()))

    save_evidence(tmp_path / "second.json", EVIDENCE)

    assert appeared == [saved.read_text()]


def test_interrupted_save_leaves_nothing_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def interrupt(*_arguments: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(os, "link", interrupt)

    with pytest.raises(KeyboardInterrupt):
        save_evidence(tmp_path / "evidence.json", EVIDENCE)

    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    ("piece", "replacement"),
    [
        pytest.param('"is_enforced": true', '"is_enforced": "false"', id="text instead of false"),
        pytest.param('"is_enforced": true', '"is_enforced": 1', id="number instead of true"),
        pytest.param('"is_enforced": true', '"is_enforced": null', id="nothing"),
        pytest.param('"is_valid": true,\n', "", id="missing field"),
        pytest.param('"format": 1,', '"format": 1, "note": 1,', id="unknown field"),
        pytest.param(
            '"is_valid": true,', '"is_valid": false, "is_valid": true,', id="repeated field"
        ),
        pytest.param('"format": 1', '"format": 2', id="other format"),
        pytest.param('"format": 1', '"format": true', id="true instead of 1"),
        pytest.param('"format": 1', '"format": 1.0', id="1.0 instead of 1"),
        pytest.param('"postgresql": "19.0"', '"postgresql": "19.1"', id="other PostgreSQL"),
        pytest.param('"name": "units"', '"name": "asset_id"', id="repeated column"),
        pytest.param('"name": "holdings"', '"name": "user"', id="special word"),
        pytest.param('"name": "holdings"', '"name": "a; DROP TABLE b"', id="not a name"),
        pytest.param("\n}\n", "\n}", id="Q07 cut-off line"),
        pytest.param("\n}\n", "", id="Q07 cut-off text"),
        pytest.param("\n}\n", "\n}\n{}", id="more text"),
        pytest.param("\n}\n", "\r\n}\r\n", id="other line endings"),
        pytest.param('  "format"', '\t"format"', id="other layout"),
        pytest.param('"format"', '"form\\u0061t"', id="other spelling"),
    ],
)
def test_refuses_text_that_it_would_not_write(saved: Path, piece: str, replacement: str) -> None:
    text = saved.read_text()
    assert text.count(piece) == 1
    saved.write_text(text.replace(piece, replacement))

    with pytest.raises(EvidenceFileError) as raised:
        load_evidence(saved)

    assert str(raised.value) == NOT_OURS


@pytest.mark.parametrize(
    "content", [b"", b"{}", b"null", b"\xff", b"[" * 100_000, b" " * 5_000_000]
)
def test_refuses_other_files(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "other.json"
    path.write_bytes(content)

    with pytest.raises(EvidenceFileError) as raised:
        load_evidence(path)

    assert str(raised.value) == NOT_OURS


@pytest.mark.parametrize("too_long", [0, 1])
def test_refuses_text_after_the_longest_file(
    saved: Path, monkeypatch: pytest.MonkeyPatch, too_long: int
) -> None:
    text = saved.read_text()
    monkeypatch.setattr("verisql.adapters.evidence_file.LONGEST_FILE", len(text) - too_long)
    saved.write_text(f"{text}{{}}")

    with pytest.raises(EvidenceFileError, match="damaged"):
        load_evidence(saved)


def test_reads_the_longest_file(saved: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    length = len(saved.read_text())
    monkeypatch.setattr("verisql.adapters.evidence_file.LONGEST_FILE", length)

    assert load_evidence(saved) == EVIDENCE


def test_missing_file_is_an_error_without_its_name(tmp_path: Path) -> None:
    with pytest.raises(EvidenceFileError) as raised:
        load_evidence(tmp_path / "missing.json")

    assert str(raised.value) == "The evidence file could not be read."


def test_file_is_plain_json(saved: Path) -> None:
    content = json.loads(saved.read_text())

    assert content["evidence"]["table"]["primary_key"]["columns"] == ["account_id", "asset_id"]
