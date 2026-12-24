"""`PdfDocumentCache` (S2): reuse, re-read on change, byte budget, no file handle (synthetic PDFs in ``tmp_path``)."""

from __future__ import annotations

import os
from pathlib import Path

import fitz
import pytest
from bw_gui.files import FileMissingError

from korrektor.infrastructure.pdf.pdf_document_cache import PdfDocumentCache


def _build_pdf(path: Path, text: str, pages: int = 1) -> Path:
    """PDF with ``pages`` pages, each showing ``text``."""
    document = fitz.open()
    for _ in range(pages):
        document.new_page(width=200, height=300).insert_text((20, 20), text)
    document.save(path)
    document.close()
    return path


def _text(document: fitz.Document) -> str:
    return document.load_page(0).get_text().strip()


def test_unchanged_file_is_reused(tmp_path: Path) -> None:
    pdf = _build_pdf(tmp_path / "Anna.pdf", "Anna")
    cache = PdfDocumentCache()
    assert cache.document(pdf) is cache.document(pdf)


def test_file_changed_on_disk_is_read_again(tmp_path: Path) -> None:
    """Different size or time -> new document; no manual invalidate needed."""
    pdf = _build_pdf(tmp_path / "Anna.pdf", "alt")
    cache = PdfDocumentCache()
    first = cache.document(pdf)
    _build_pdf(pdf, "neu", pages=2)
    stat = pdf.stat()
    os.utime(pdf, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))

    second = cache.document(pdf)
    assert second is not first
    assert _text(second) == "neu" and second.page_count == 2


def test_cached_document_holds_no_handle(tmp_path: Path) -> None:
    """Renaming a PDF that is on screen works (naming, Scan-Werkstatt); the old path is then missing."""
    pdf = _build_pdf(tmp_path / "Scan 01.pdf", "Anna")
    cache = PdfDocumentCache()
    document = cache.document(pdf)
    pdf.rename(tmp_path / "Anna.pdf")
    assert _text(document) == "Anna"
    with pytest.raises(FileMissingError, match="Scan 01.pdf"):
        cache.document(pdf)
    assert cache.cached_filenames() == []


def test_invalidate_and_clear_forget_documents(tmp_path: Path) -> None:
    anna = _build_pdf(tmp_path / "Anna.pdf", "Anna")
    ben = _build_pdf(tmp_path / "Ben.pdf", "Ben")
    cache = PdfDocumentCache()
    first_anna = cache.document(anna)
    cache.document(ben)

    cache.invalidate(["Anna.pdf"])
    assert cache.cached_filenames() == ["Ben.pdf"]
    assert cache.document(anna) is not first_anna
    cache.clear()
    assert cache.cached_filenames() == []


def test_byte_budget_drops_least_recently_used_but_never_closes(tmp_path: Path) -> None:
    """Over budget the oldest goes; an evicted document stays usable for a view that still holds it."""
    paths = [_build_pdf(tmp_path / f"{name}.pdf", name) for name in ("Anna", "Ben", "Cem")]
    size = max(path.stat().st_size for path in paths)
    cache = PdfDocumentCache(max_bytes=2 * size)
    anna = cache.document(paths[0])
    cache.document(paths[1])
    cache.document(paths[0])  # Anna used again -> Ben is now the oldest
    cache.document(paths[2])

    assert cache.cached_filenames() == ["Anna.pdf", "Cem.pdf"]
    assert not anna.is_closed


def test_newest_document_stays_even_above_budget(tmp_path: Path) -> None:
    pdf = _build_pdf(tmp_path / "Anna.pdf", "Anna", pages=3)
    cache = PdfDocumentCache(max_bytes=1)
    cache.document(pdf)
    assert cache.cached_filenames() == ["Anna.pdf"]


# --- S2b: preloading the next person's PDF -------------------------------------------------


class _RecordingRunner:
    """Collects preload jobs so a test decides when (and whether) they run."""

    def __init__(self) -> None:
        self.jobs: list = []

    def __call__(self, job) -> None:
        self.jobs.append(job)


def _no_disk_open(monkeypatch) -> None:
    """Fail if `document` reads the file itself: the preloaded bytes must be used."""
    from korrektor.infrastructure.pdf import pdf_document_cache

    monkeypatch.setattr(pdf_document_cache, "open_pdf", lambda path: pytest.fail(f"read from disk: {path.name}"))


def test_preloaded_bytes_are_opened_without_reading_the_file_again(tmp_path: Path, monkeypatch) -> None:
    pdf = _build_pdf(tmp_path / "Bert.pdf", "Bert")
    cache = PdfDocumentCache(run_in_background=lambda job: job())
    cache.preload(pdf)
    _no_disk_open(monkeypatch)
    assert _text(cache.document(pdf)) == "Bert"
    assert cache.cached_filenames() == ["Bert.pdf"]


def test_preload_of_a_file_changed_afterwards_is_dropped(tmp_path: Path) -> None:
    pdf = _build_pdf(tmp_path / "Bert.pdf", "alt")
    cache = PdfDocumentCache(run_in_background=lambda job: job())
    cache.preload(pdf)
    _build_pdf(pdf, "neu", pages=2)
    stat = pdf.stat()
    os.utime(pdf, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    document = cache.document(pdf)
    assert _text(document) == "neu" and document.page_count == 2


def test_newer_preload_replaces_the_older_one_even_if_it_finishes_late(tmp_path: Path, monkeypatch) -> None:
    anna = _build_pdf(tmp_path / "Anna.pdf", "Anna")
    bert = _build_pdf(tmp_path / "Bert.pdf", "Bert")
    runner = _RecordingRunner()
    cache = PdfDocumentCache(run_in_background=runner)
    cache.preload(anna)
    cache.preload(bert)
    runner.jobs[1]()  # Bert arrives first ...
    runner.jobs[0]()  # ... Anna's outdated result arrives later and is dropped
    _no_disk_open(monkeypatch)
    assert _text(cache.document(bert)) == "Bert"


def test_clear_drops_a_preload_that_is_still_running(tmp_path: Path) -> None:
    pdf = _build_pdf(tmp_path / "Bert.pdf", "Bert")
    runner = _RecordingRunner()
    cache = PdfDocumentCache(run_in_background=runner)
    cache.preload(pdf)
    cache.clear()  # another exam opened while the thread reads
    runner.jobs[0]()
    assert cache._take_preloaded(pdf, (pdf.stat().st_mtime_ns, pdf.stat().st_size)) is None


def test_preload_does_nothing_for_cached_missing_or_already_preloaded_files(tmp_path: Path) -> None:
    pdf = _build_pdf(tmp_path / "Anna.pdf", "Anna")
    runner = _RecordingRunner()
    cache = PdfDocumentCache(run_in_background=runner)
    cache.preload(tmp_path / "fehlt.pdf")  # silent: the display reports a missing file itself
    cache.document(pdf)
    cache.preload(pdf)
    assert runner.jobs == []
    other = _build_pdf(tmp_path / "Bert.pdf", "Bert")
    cache.preload(other)
    runner.jobs[0]()
    cache.preload(other)
    assert len(runner.jobs) == 1


def test_failed_preload_stays_silent_and_the_display_reports_it(tmp_path: Path) -> None:
    pdf = _build_pdf(tmp_path / "Bert.pdf", "Bert")
    runner = _RecordingRunner()
    cache = PdfDocumentCache(run_in_background=runner)
    cache.preload(pdf)
    pdf.unlink()  # gone before the thread reads
    runner.jobs[0]()
    with pytest.raises(FileMissingError):
        cache.document(pdf)


def test_preloaded_bytes_count_against_the_budget(tmp_path: Path) -> None:
    anna = _build_pdf(tmp_path / "Anna.pdf", "Anna")
    bert = _build_pdf(tmp_path / "Bert.pdf", "Bert")
    carl = _build_pdf(tmp_path / "Carl.pdf", "Carl")
    budget = anna.stat().st_size + bert.stat().st_size + carl.stat().st_size // 2
    cache = PdfDocumentCache(max_bytes=budget, run_in_background=lambda job: job())
    cache.document(anna)
    cache.preload(carl)
    cache.document(bert)  # Anna + Bert + preloaded Carl exceed the budget: Anna goes
    assert cache.cached_filenames() == ["Bert.pdf"]


def test_default_preload_runs_in_a_daemon_thread(tmp_path: Path, monkeypatch) -> None:
    import threading
    import time

    pdf = _build_pdf(tmp_path / "Bert.pdf", "Bert")
    cache = PdfDocumentCache()
    cache.preload(pdf)
    deadline = time.monotonic() + 10
    while cache._preloaded is None and time.monotonic() < deadline:
        time.sleep(0.01)
    assert cache._preloaded is not None
    assert all(thread.daemon for thread in threading.enumerate() if thread.name == "korrektor-pdf-preload")
    _no_disk_open(monkeypatch)
    assert _text(cache.document(pdf)) == "Bert"
