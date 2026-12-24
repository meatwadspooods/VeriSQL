"""Keeps evidence in one JSON file. It holds the query and table details, so it is private."""

import hashlib
import json
from dataclasses import asdict, dataclass

from pydantic import TypeAdapter

from verisql.adapters.postgres_catalog import SUPPORTED_VERSION
from verisql.adapters.private_file import PrivateFormat
from verisql.application.replay_evidence import Evidence

FORMAT = 1


@dataclass(frozen=True)
class EvidenceFile:
    format: int
    postgresql: str
    evidence: Evidence


FILE_READER = TypeAdapter(EvidenceFile)


def parse(text: str) -> Evidence:
    return FILE_READER.validate_json(text, strict=True).evidence


def to_text(evidence: Evidence) -> str:
    content = EvidenceFile(FORMAT, SUPPORTED_VERSION, evidence)
    return json.dumps(asdict(content), indent=2) + "\n"


EVIDENCE_FORMAT = PrivateFormat("evidence", parse, to_text)
save_evidence = EVIDENCE_FORMAT.save
load_evidence = EVIDENCE_FORMAT.load


def fingerprint(evidence: Evidence) -> str:
    """Belongs to exactly one evidence file, because its text has only one spelling."""
    return hashlib.sha256(to_text(evidence).encode()).hexdigest()
