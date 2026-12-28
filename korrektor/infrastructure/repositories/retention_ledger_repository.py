"""File ``loeschfristen.json`` beside the Klausurliste: postponements and the log of past deletions.

GRENZE: Like the Klausurliste it belongs to one computer unless the folder is
shared; a postponement made elsewhere is then asked again here.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from stammbuch.retention_ledger import RetentionLedger

from bw_gui.files import FileMissingError, FileParseError, atomic_write_json, read_json

LEDGER_FILENAME = "loeschfristen.json"


class RetentionLedgerRepository:
    """Reads and writes the ledger in the folder of the Klausurliste."""

    def __init__(self, index_root: Callable[[], Path]) -> None:
        """``index_root`` names the folder at every access; the user can change it."""
        self._index_root = index_root

    def load(self) -> RetentionLedger:
        """The stored ledger, an empty one without a file.

        Raises:
            FileParseError: The file is damaged. It never counts as empty, or
                exams put off on purpose would be offered for deletion.
            FileServiceError: The file cannot be read.
        """
        path = self._index_root() / LEDGER_FILENAME
        try:
            return RetentionLedger.from_dict(read_json(path))
        except FileMissingError:
            return RetentionLedger()
        except ValueError as error:
            raise FileParseError(f"„{path.name}“ ist beschädigt.", path=path) from error

    def save(self, ledger: RetentionLedger) -> None:
        """Write ``ledger`` atomically."""
        atomic_write_json(self._index_root() / LEDGER_FILENAME, ledger.to_dict())
