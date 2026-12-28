"""Replace the content of a `.kbw`, never overwriting somebody else's change.

The `.kbw` belongs to Blattwerk and may be open there. Saving an edit, its
undo and its redo are the same operation: put this content there, but only if
the file still holds exactly the content the change started from.
"""

from __future__ import annotations

from pathlib import Path

from bw_gui.files import atomic_write_bytes, query, read_bytes


class KbwChangedError(RuntimeError):
    """The `.kbw` no longer holds the expected content; German message, nothing was written."""


def replace_kbw(path: Path, *, expected: bytes, content: bytes) -> None:
    """Write ``content`` to ``path`` if it still holds ``expected`` byte for byte.

    Raises:
        KbwChangedError: The file is missing or holds something else.
        FileServiceError: Reading or writing failed (locked, read-only).
    """
    require_kbw_content(path, expected)
    atomic_write_bytes(path, content)


def require_kbw_content(path: Path, expected: bytes) -> None:
    """Raise `KbwChangedError` unless ``path`` holds exactly ``expected``."""
    if not query.is_file(path):
        raise KbwChangedError(f"Die Blattwerk-Klausur fehlt:\n{path}")
    if read_bytes(path) != expected:
        raise KbwChangedError("Die Blattwerk-Klausur wurde inzwischen geändert. Damit nichts verloren geht, bleibt sie, wie sie ist.")
