"""Asks the Lean checker whether a suggested change is safe.

Only this file creates a `CheckedPair`, and only for the checker's exact answer. Anything unexpected
is inconclusive. The checker and its proof are in lean/VeriSQL/Certificate.lean.
"""

import hashlib
import json
import os
import signal
import subprocess
from collections.abc import Iterator
from contextlib import suppress
from dataclasses import asdict, dataclass
from pathlib import Path

from verisql.domain.binding import BoundQuery
from verisql.domain.rewrite import CheckedPair, NotProven

LEAN_PROJECT = Path(__file__).parents[3] / "lean"  # VeriSQL runs from a copy of its repository
PROGRAM = "verisql-check"
# Not the rest, which can hold passwords or choose another version of Lean.
NEEDED_BY_LAKE = ("PATH", "HOME", "ELAN_HOME")

# The other files that decide what Lake builds.
BUILD_SETTINGS = ("lakefile.toml", "lake-manifest.json", "lean-toolchain")

# What the program prints, with its exit status. Lean exits with 1 when it crashes.
ACCEPTED = (0, b"accepted\n")
REJECTED = (3, b"rejected\n")

NOT_READY = (
    "The Lean checker is not built, or its source changed. "
    "Install elan if you have not, then run `make build`."
)


class CheckerError(Exception):
    """The checker cannot be used. This is a problem with the setup, not the query."""


@dataclass(frozen=True)
class LeanChecker:
    project: Path = LEAN_PROJECT
    time_limit: float = 30
    """Seconds, for each program that this starts."""

    def check(self, original: BoundQuery, candidate: BoundQuery) -> CheckedPair | NotProven:
        self.require_current_program()
        return self.ask(original, candidate)

    def require_current_program(self) -> None:
        """Let Lake, Lean's build tool, confirm that the program was built from today's source."""
        try:
            lake = subprocess.Popen(
                ["lake", "build", "--no-build", PROGRAM],
                cwd=self.project,
                env={name: os.environ[name] for name in NEEDED_BY_LAKE if name in os.environ},
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                process_group=0,
            )
            status, _ = finish(lake, b"", self.time_limit)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise CheckerError(NOT_READY) from error
        if status != 0:
            raise CheckerError(NOT_READY)

    def ask(self, original: BoundQuery, candidate: BoundQuery) -> CheckedPair | NotProven:
        """Ask the program as it is. Only `check` makes sure that it matches its source."""
        certificate = write_certificate(original, candidate)
        try:
            checker = subprocess.Popen(
                [self.project / ".lake" / "build" / "bin" / PROGRAM],
                env={},
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                process_group=0,
            )
            answer = finish(checker, certificate.encode(), self.time_limit)
        except OSError, subprocess.TimeoutExpired:
            return NotProven.INCONCLUSIVE
        if answer == ACCEPTED:
            return CheckedPair(original, candidate, certificate, self.fingerprint())
        return NotProven.REJECTED if answer == REJECTED else NotProven.INCONCLUSIVE

    def fingerprint(self) -> str:
        """Identify the checker by its source, because the built program differs per machine."""
        fingerprint = hashlib.sha256()
        try:
            for path in sorted(self.find_sources()):
                content = path.read_bytes()
                name = path.relative_to(self.project).as_posix()
                fingerprint.update(f"{name}\0{len(content)}\0".encode() + content)
        except OSError as error:
            raise CheckerError(NOT_READY) from error
        return fingerprint.hexdigest()

    def find_sources(self) -> Iterator[Path]:
        yield from (self.project / name for name in BUILD_SETTINGS)
        for path in self.project.rglob("*.lean"):
            is_built = ".lake" in path.relative_to(self.project).parts
            if path.is_file() and not is_built:
                yield path


def write_certificate(original: BoundQuery, candidate: BoundQuery) -> str:
    """Write the exact text that Lean expects. The field names are those of the records."""
    return json.dumps(
        {"original": asdict(original), "candidate": asdict(candidate)},
        default=lambda repeats: repeats.value,
        sort_keys=True,
        separators=(",", ":"),
    )


def finish(process: subprocess.Popen[bytes], sent: bytes, seconds: float) -> tuple[int, bytes]:
    """Return the exit status and output. If it does not end by itself, stop all that it started."""
    with process:
        try:
            output, _ = process.communicate(sent, timeout=seconds)
        except BaseException:  # also when the user stops VeriSQL
            stop_group(process)
            raise
    return process.returncode, output


def stop_group(process: subprocess.Popen[bytes]) -> None:
    # The process leads its own group. macOS answers "not permitted" if all of it just ended.
    with suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, signal.SIGKILL)
