"""Korrektor's export adapter and feedback: lock check, opening afterwards, rejection texts (files in ``tmp_path``)."""

from __future__ import annotations

from pathlib import Path

import pytest
from bw_gui.files import BatchItem, ExportService, apply_export_settings

from korrektor.adapters.gui import dialog_services, export_feedback
from korrektor.infrastructure.export_service import export_batch_through_service, export_file_through_service


@pytest.fixture
def shown(monkeypatch) -> list[tuple[str, str, str]]:
    """Record every message box as ``(kind, title, text)``."""
    calls: list[tuple[str, str, str]] = []
    for kind in ("showerror", "showinfo", "showwarning"):
        monkeypatch.setattr(
            dialog_services.messagebox, kind, lambda title, text, _kind=kind, **kwargs: calls.append((_kind, title, text))
        )
    return calls


def _writer(data: bytes):
    def write(temp: Path) -> None:
        temp.write_bytes(data)

    return write


def test_pdf_export_opens_the_document_csv_does_not(tmp_path, recorded_opener):
    export_file_through_service("csv", tmp_path / "punkte.csv", _writer(b"a;b"))
    export_file_through_service("pdf", tmp_path / "legende.pdf", _writer(b"%PDF"))
    assert recorded_opener.calls == [("open_document", tmp_path / "legende.pdf")]


def test_locked_target_is_reported_before_rendering_and_stays_unchanged(tmp_path, shown, recorded_opener):
    """Default "Fehler melden": a target open elsewhere blocks the export; nothing is rendered or replaced."""
    target = tmp_path / "Symbol-Legende.pdf"
    target.write_bytes(b"alt")
    rendered: list[Path] = []
    service = ExportService(is_locked=lambda path: path == target)

    result = export_file_through_service("pdf", target, rendered.append, service=service)
    ok = export_feedback.show_export_result(result, target, failure_title="Symbol-Legende", on_success=rendered.append)

    assert ok is False and rendered == [] and target.read_bytes() == b"alt"
    assert [(kind, title) for kind, title, _text in shown] == [("showerror", "Symbol-Legende")]
    assert "Symbol-Legende.pdf" in shown[0][2]
    assert recorded_opener.calls == []


def test_alternate_name_policy_writes_name_neu_and_says_so(tmp_path, shown):
    """Only after the explicit choice "Als ‚Name (neu)‘ speichern": a message names the other file (decision 46)."""
    apply_export_settings({"export_open_after": False, "export_locked_target_policy": "alternate_name"})
    target = tmp_path / "punkte.csv"
    target.write_bytes(b"alt")
    published: list[Path] = []

    result = export_file_through_service(
        "csv", target, _writer(b"neu"), service=ExportService(is_locked=lambda path: path == target)
    )
    assert export_feedback.show_export_result(result, target, failure_title="Export", on_success=published.append)

    assert published == [tmp_path / "punkte (neu).csv"] and target.read_bytes() == b"alt"
    assert shown[0][:2] == ("showinfo", "Unter anderem Namen gespeichert")


def test_batch_rejection_texts(tmp_path):
    (tmp_path / "Ben.pdf").write_bytes(b"alt")
    existing = export_batch_through_service(
        "pdf", tmp_path, [BatchItem("Anna.pdf", _writer(b"a")), BatchItem("Ben.pdf", _writer(b"b"))]
    )
    owners = [(tmp_path / "Anna.pdf", "Anna"), (tmp_path / "Ben.pdf", "Ben")]
    assert export_feedback.batch_rejection_text(existing, owners) == (
        f"Diese Datei(en) existieren bereits im Zielordner: {tmp_path / 'Ben.pdf'}"
    )

    same = export_batch_through_service(
        "pdf", tmp_path / "neu", [BatchItem("Abgabe.pdf", _writer(b"a")), BatchItem("Abgabe.pdf", _writer(b"b"))]
    )
    owners = [(tmp_path / "neu" / "Abgabe.pdf", "Anna"), (tmp_path / "neu" / "Abgabe.pdf", "Ben")]
    assert export_feedback.batch_rejection_text(same, owners) == (
        f"Namensschema ergibt für mehrere Personen denselben Dateinamen: {tmp_path / 'neu' / 'Abgabe.pdf'} (Anna und Ben)"
    )
