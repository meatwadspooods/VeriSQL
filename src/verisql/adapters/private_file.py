"""Keeps a record in one text file that only its owner can read, and trusts none that it reads."""

import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

LONGEST_FILE = 4 * 1024 * 1024  # characters, enough for a table with the most columns
EXISTS_ALREADY = "A file with this name exists already. Nothing was saved."
NOT_SAVED = "VeriSQL could not finish saving the file there."


class PrivateFileError(Exception):
    """The file cannot be saved or read."""


@dataclass(frozen=True)
class PrivateFormat[Record]:
    """One kind of file, and how its records become text and back."""

    name: str
    parse: Callable[[str], Record]
    """Raises ValueError for a text that is no such record."""
    to_text: Callable[[Record], str]

    def save(self, path: Path, record: Record) -> None:
        """Make the complete file appear at once. Never replace a file."""
        try:
            # Only the owner can read a temporary file. It is removed again, but its content stays
            # under the new name.
            with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent) as file:
                file.write(self.to_text(record))
                file.flush()
                os.fsync(file.fileno())
                os.link(file.name, path)
        except FileExistsError as error:
            raise PrivateFileError(EXISTS_ALREADY) from error
        except OSError as error:
            raise PrivateFileError(NOT_SAVED) from error

    def load(self, path: Path) -> Record:
        """Accept only the exact text that VeriSQL would write, so nothing in it is overlooked."""
        try:
            with path.open(encoding="utf-8", newline="") as file:
                text = file.read(LONGEST_FILE + 1)
            record = self.parse(text)
            is_ours = len(text) <= LONGEST_FILE and self.to_text(record) == text
        except OSError as error:
            raise PrivateFileError(f"The {self.name} file could not be read.") from error
        except ValueError as error:  # not UTF-8, not JSON, or a wrong value
            raise self.not_ours() from error
        if not is_ours:
            raise self.not_ours()
        return record

    def not_ours(self) -> PrivateFileError:
        return PrivateFileError(
            f"The {self.name} file is damaged, was edited or comes from another version of VeriSQL."
        )


def require_free_place(path: Path) -> None:
    """Find the usual problems before long work, not after it."""
    if os.path.lexists(path):
        raise PrivateFileError(EXISTS_ALREADY)
    if not os.access(path.parent, os.W_OK | os.X_OK):
        raise PrivateFileError(NOT_SAVED)
