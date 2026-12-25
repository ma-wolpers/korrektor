"""Which PDF files are the same content, only written again by Korrektor (for this session's undo/redo).

Undo/redo of a PDF swap (`pdf_replacement`) must refuse if someone else
changed a file, and compares hashes for that. Korrektor itself writes working
PDFs again without a history step, though: the marks go into the PDFs in the
background, and undoing an Auswertungsseite takes the page off again. The
pages are the same afterwards, the bytes are not.

Every such write is noted here as "this file is that one". Nothing is guessed
from the content, so a foreign change is still a foreign change. The notes
live as long as the undo history itself: one session, in memory.
"""

from __future__ import annotations

from pathlib import Path

from korrektor.infrastructure.pdf.pdf_replacement import file_hash


class OwnRewrites:
    """Groups file hashes that stand for the same PDF; one hash of each group is its *identity*."""

    def __init__(self) -> None:
        self._parent: dict[str, str] = {}

    def identity_of(self, content_hash: str) -> str:
        """Identity of the group ``content_hash`` belongs to (itself if it was never noted)."""
        while content_hash in self._parent:
            content_hash = self._parent[content_hash]
        return content_hash

    def identity(self, path: Path) -> str:
        """Identity of the file as it is on disk now; take it *before* writing the file again."""
        return self.identity_of(file_hash(path))

    def note(self, path: Path, identity: str) -> None:
        """Remember that ``path``, as it is on disk now, stands for ``identity`` (call right after the write).

        Joining two groups goes through their identities, so the links never form a circle.
        """
        own, wanted = self.identity(path), self.identity_of(identity)
        if own != wanted:
            self._parent[own] = wanted

    def is_same(self, path: Path, content_hash: str) -> bool:
        """True if ``path`` holds the content ``content_hash`` stands for, no matter how often Korrektor wrote it again."""
        return self.identity(path) == self.identity_of(content_hash)
