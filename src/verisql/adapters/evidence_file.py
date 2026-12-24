"""Keeps evidence in one JSON file. It holds the query and table details, so it is private."""

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

from pydantic import TypeAdapter

from verisql.adapters.postgres_catalog import SUPPORTED_VERSION
from verisql.application.replay_evidence import Evidence

FORMAT = 1
LONGEST_FILE = 4 * 1024 * 1024  # characters, enough for a table with the most columns
NOT_OURS = "The evidence file is damaged, was edited or comes from another version of VeriSQL."


class EvidenceFileError(Exception):
    """The evidence cannot be saved or read."""


@dataclass(frozen=True)
class EvidenceFile:
    format: int
    postgresql: str
    evidence: Evidence


FILE_READER = TypeAdapter(EvidenceFile)


def save_evidence(path: Path, evidence: Evidence) -> None:
    """Make the complete file appear at once. Never replace a file."""
    try:
        # Only the owner can read a temporary file. It is removed again, but its content stays
        # under the new name.
        with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent) as file:
            file.write(to_text(evidence))
            file.flush()
            os.fsync(file.fileno())
            os.link(file.name, path)
    except FileExistsError as error:
        raise EvidenceFileError(
            "A file with this name exists already. Nothing was saved."
        ) from error
    except OSError as error:
        raise EvidenceFileError("VeriSQL could not finish saving the evidence there.") from error


def load_evidence(path: Path) -> Evidence:
    """Accept only the exact text that VeriSQL would write, so nothing in it is overlooked."""
    try:
        with path.open(encoding="utf-8", newline="") as file:
            text = file.read(LONGEST_FILE + 1)
        evidence = FILE_READER.validate_json(text, strict=True).evidence
    except OSError as error:
        raise EvidenceFileError("The evidence file could not be read.") from error
    except ValueError as error:  # not UTF-8, not JSON, or a wrong value
        raise EvidenceFileError(NOT_OURS) from error
    if len(text) > LONGEST_FILE or to_text(evidence) != text:
        raise EvidenceFileError(NOT_OURS)
    return evidence


def to_text(evidence: Evidence) -> str:
    content = EvidenceFile(FORMAT, SUPPORTED_VERSION, evidence)
    return json.dumps(asdict(content), indent=2) + "\n"
