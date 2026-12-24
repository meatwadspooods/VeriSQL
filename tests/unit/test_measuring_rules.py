"""Makes sure that nobody changes how VeriSQL measures without thinking of saved times."""

import hashlib
from pathlib import Path

import verisql
from verisql.domain.experiment import KINDS, RULES

DECIDE_A_RESULT = (
    "adapters/laboratory_sql.py",
    "adapters/postgres_laboratory.py",
    "adapters/query_plans.py",
    "adapters/throwaway_container.py",
    "domain/experiment.py",
    "domain/speed.py",
)
KNOWN_RULES = {1: "22f217710bba4d6fc79f14aef356f5c37ca637b9974c8617bb5785a6e48fb70b"}


def test_changed_rules_have_a_new_number() -> None:
    """If this fails, could the change lead to other times, another verdict or other saved names?

    Then raise RULES and add its fingerprint, so that saved times become stale. If not, for example
    after a new comment, only replace the fingerprint.
    """
    folder = Path(verisql.__file__).parent
    source = b"".join((folder / name).read_bytes() for name in DECIDE_A_RESULT)

    assert KNOWN_RULES[RULES] == hashlib.sha256(source).hexdigest()


def test_every_kind_of_table_has_its_own_name() -> None:
    assert len({kind.name for kind in KINDS}) == len(KINDS)
