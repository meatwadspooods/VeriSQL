"""Keeps measured times in one JSON file. It holds no name and no SQL.

It is private all the same, because its fingerprint can confirm a guess about the evidence.
"""

import json
from dataclasses import asdict, dataclass

from pydantic import TypeAdapter

from verisql.adapters.private_file import PrivateFormat
from verisql.application.replay_speed import SpeedEvidence

FORMAT = 1


@dataclass(frozen=True)
class SpeedFile:
    format: int
    speed: SpeedEvidence


FILE_READER = TypeAdapter(SpeedFile)


def parse(text: str) -> SpeedEvidence:
    return FILE_READER.validate_json(text, strict=True).speed


def to_text(speed: SpeedEvidence) -> str:
    return json.dumps(asdict(SpeedFile(FORMAT, speed)), indent=1) + "\n"


SPEED_FORMAT = PrivateFormat("speed", parse, to_text)
save_speed = SPEED_FORMAT.save
load_speed = SPEED_FORMAT.load
