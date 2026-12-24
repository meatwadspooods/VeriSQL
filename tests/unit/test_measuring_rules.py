"""Makes sure that nobody changes how VeriSQL measures without thinking of saved times."""

import hashlib
from pathlib import Path

import verisql
from verisql.domain.experiment import KINDS, RULES

DECIDE_A_RESULT = (
    "adapters/laboratory_sql.py",
    "adapters/postgres_laboratory.py",
    "adapters/throwaway_container.py",
    "domain/experiment.py",
    "domain/speed.py",
)
KNOWN_RULES = {1: "0253d115df241fb9a8a3e374e4f234691988feb78d1ed8886cf235576638fbb0"}


def test_changed_rules_have_a_new_number() -> None:
    """If this fails, could the change lead to other times or another verdict?

    Then raise RULES and add its fingerprint, so that saved times become stale. If not, for example
    after a new comment, only replace the fingerprint.
    """
    folder = Path(verisql.__file__).parent
    source = b"".join((folder / name).read_bytes() for name in DECIDE_A_RESULT)

    assert KNOWN_RULES[RULES] == hashlib.sha256(source).hexdigest()


def test_every_kind_of_table_has_its_own_name() -> None:
    assert len({kind.name for kind in KINDS}) == len(KINDS)
