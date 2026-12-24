"""Cache of the open student PDFs for display (S2 of the bw-gui plan, step 4.2).

Every view that shows a page (Lesemodus, Korrektur, Seitenübersicht,
Einzelseiten, Namen, Scan-Werkstatt) asks `PdfDocumentCache.document`
instead of opening the file itself - one place for "open or reuse".

Documents are opened from their bytes (`pdf_io.open_pdf`), so a cached
document holds **no file handle**: renaming or replacing the PDF on disk
never fails because it is on screen. Each access compares the file's
``(mtime_ns, size)`` with the cached one; a file changed on disk (written
back, swapped by the Scan-Werkstatt, edited elsewhere) is read again on its
own. `invalidate`/`clear` stay as the immediate release after Korrektor
itself changed or renamed files.

Memory is bounded: the cache keeps the most recently used documents up to
`MAX_CACHED_BYTES` of PDF data (file size; at least the newest document
always stays). Evicting only drops the cache's reference and never closes
the document - a view that still holds it keeps a valid object, and without
a file handle there is nothing to release early.

Preloading (S2b, decision 47): `preload` reads the PDF of the person the
user will most likely turn to next in a background thread - **bytes only**
(`bw_gui.files.read_bytes`); PyMuPDF never runs outside the Tk main thread.
The thread hands nothing to Tk: it leaves the bytes in one slot, and
`document` takes them from there when that file is actually wanted (pull, no
``after`` from a foreign thread, nothing to cancel when the window closes;
the daemon thread just ends). Only bytes whose file state
``(mtime_ns, size)`` still matches are used; at most one preload counts - a
newer one replaces the older, whose result is dropped on arrival. A failed
preload stays silent: the normal display reports the problem when the file
is really opened. The slot counts against `MAX_CACHED_BYTES`.

GRENZE: A single exam whose PDFs together exceed `MAX_CACHED_BYTES` is read
again from disk while the Seitenübersicht walks through all of them.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

import fitz
from bw_gui.files import FileMissingError, FileServiceError, file_entry, read_bytes

from korrektor.infrastructure.pdf.pdf_io import open_pdf, open_pdf_bytes

MAX_CACHED_BYTES = 512 * 1024 * 1024
"""Byte budget of cached PDF data: a typical class (30 scans of 3-10 MB) fits completely."""


@dataclass(frozen=True)
class _Cached:
    """One cached document with the file state it was read from."""

    signature: tuple[int, int]
    document: fitz.Document


@dataclass(frozen=True)
class _Preloaded:
    """Bytes read in the background, with the file state they were read at."""

    path: Path
    signature: tuple[int, int]
    data: bytes


def _start_daemon_thread(job: Callable[[], None]) -> None:
    """Run ``job`` in a daemon thread: never waited for, ends with the program."""
    threading.Thread(target=job, name="korrektor-pdf-preload", daemon=True).start()


class PdfDocumentCache:
    """LRU cache ``path -> fitz.Document`` with automatic re-read of changed files and one background preload."""

    def __init__(
        self,
        max_bytes: int = MAX_CACHED_BYTES,
        *,
        run_in_background: Callable[[Callable[[], None]], None] = _start_daemon_thread,
    ) -> None:
        """Create an empty cache holding at most ``max_bytes`` of PDF data (newest document always kept).

        Args:
            max_bytes: Byte budget of cached documents plus the preloaded bytes.
            run_in_background: Starts a preload job; tests pass a synchronous or
                recording runner instead of the daemon thread.
        """
        self._max_bytes = max_bytes
        self._entries: OrderedDict[Path, _Cached] = OrderedDict()
        self._run_in_background = run_in_background
        self._lock = threading.Lock()  # guards the two fields below (shared with the preload thread)
        self._preload_generation = 0
        self._preloaded: _Preloaded | None = None

    def document(self, path: Path) -> fitz.Document:
        """The document of ``path``: cached if the file is unchanged, otherwise read (again).

        Raises:
            FileServiceError: the file is missing (``FileMissingError``) or unreadable.
            fitz.FileDataError: the file is no document PyMuPDF can open.
        """
        path = Path(path)
        entry = file_entry(path)
        if entry is None:
            self._entries.pop(path, None)
            raise FileMissingError(f"Datei fehlt: {path.name}", path=path)
        signature = (entry.mtime_ns, entry.size)
        cached = self._entries.get(path)
        if cached is not None and cached.signature == signature:
            self._entries.move_to_end(path)
            return cached.document
        preloaded = self._take_preloaded(path, signature)
        document = open_pdf_bytes(preloaded) if preloaded is not None else open_pdf(path)
        self._entries[path] = _Cached(signature, document)
        self._entries.move_to_end(path)
        self._evict_over_budget()
        return document

    def preload(self, path: Path) -> None:
        """Read ``path`` in the background so a later `document(path)` needs no disk access (S2b).

        Does nothing if the unchanged file is already cached, already preloaded,
        missing or larger than the whole budget. Otherwise this preload replaces
        any earlier one (its result is dropped). Never raises for file problems.
        """
        path = Path(path)
        entry = file_entry(path)
        if entry is None or entry.size > self._max_bytes:
            return
        signature = (entry.mtime_ns, entry.size)
        cached = self._entries.get(path)
        if cached is not None and cached.signature == signature:
            return
        with self._lock:
            slot = self._preloaded
            if slot is not None and slot.path == path and slot.signature == signature:
                return
            self._preload_generation += 1
            generation = self._preload_generation
            self._preloaded = None
        self._run_in_background(lambda: self._read_in_background(path, signature, generation))

    def invalidate(self, pdf_filenames: Iterable[str]) -> None:
        """Forget the documents whose file name is in ``pdf_filenames`` (after Korrektor changed or renamed them)."""
        names = set(pdf_filenames)
        for path in [path for path in self._entries if path.name in names]:
            del self._entries[path]
        with self._lock:
            if self._preloaded is not None and self._preloaded.path.name in names:
                self._preloaded = None

    def clear(self) -> None:
        """Forget every document and any preload, also one still running (another exam, overview, rename)."""
        self._entries.clear()
        with self._lock:
            self._preload_generation += 1
            self._preloaded = None

    def _read_in_background(self, path: Path, signature: tuple[int, int], generation: int) -> None:
        """Preload job: read the bytes and keep them, unless a newer preload or `clear` came first.

        Runs outside the Tk main thread: touches only `read_bytes` and the slot.
        Failures stay silent (the display reports them on the real open).
        """
        try:
            data = read_bytes(path)
        except FileServiceError:
            return
        with self._lock:
            if generation == self._preload_generation:
                self._preloaded = _Preloaded(path, signature, data)

    def _take_preloaded(self, path: Path, signature: tuple[int, int]) -> bytes | None:
        """The preloaded bytes of ``path`` if they match the current file state; the slot is emptied either way for this path."""
        with self._lock:
            slot = self._preloaded
            if slot is None or slot.path != path:
                return None
            self._preloaded = None
        return slot.data if slot.signature == signature else None

    def cached_filenames(self) -> list[str]:
        """File names currently cached, least recently used first (for tests and diagnostics)."""
        return [path.name for path in self._entries]

    def _evict_over_budget(self) -> None:
        """Drop least recently used documents until the byte budget (incl. preloaded bytes) holds; the newest always stays."""
        with self._lock:
            preloaded = len(self._preloaded.data) if self._preloaded is not None else 0
        total = preloaded + sum(cached.signature[1] for cached in self._entries.values())
        while total > self._max_bytes and len(self._entries) > 1:
            _path, oldest = self._entries.popitem(last=False)
            total -= oldest.signature[1]
