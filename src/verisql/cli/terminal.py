"""Writes reports, progress and problems for the person who runs the command."""

import os
import sys
from contextlib import suppress
from typing import TextIO

NOT_WRITTEN = "The report could not be written."


class ReportError(Exception):
    """Nobody can read the report, for example because the disk is full."""


def print_report(report: str) -> None:
    """Write characters that the terminal cannot show as codes, such as \\xe9."""
    if sys.stdout is None:
        raise ReportError(NOT_WRITTEN)
    encoding = sys.stdout.encoding
    try:
        print(report.encode(encoding, "backslashreplace").decode(encoding), end="", flush=True)
    except OSError as error:
        discard_unwritten(sys.stdout)
        raise ReportError(NOT_WRITTEN) from error


def show_progress(number: int, total: int) -> None:
    if is_watched():
        tell(f"\rMeasuring in test table {number} of {total}")


def clear_progress() -> None:
    if is_watched():
        tell("\r\x1b[K")


def is_watched() -> bool:
    return sys.stderr is not None and sys.stderr.isatty()


def tell(text: str) -> None:
    """Write to the error output if possible. A failure there must not replace the real result.

    It would also make Python print the hidden cause of an error.
    """
    if sys.stderr is None:
        return
    try:
        print(text, end="", file=sys.stderr, flush=True)
    except OSError:
        discard_unwritten(sys.stderr)


def discard_unwritten(stream: TextIO) -> None:
    """Python would try to write the rest once more when it ends, and fail in its own way."""
    with suppress(OSError), open(os.devnull, "w") as nowhere:
        os.dup2(nowhere.fileno(), stream.fileno())
