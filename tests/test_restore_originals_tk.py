"""„Originale wiederherstellen…“ in the Scan-Werkstatt window (synthetic data only)."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest
from test_scan_workshop_tk import scan_window  # noqa: F401  (fixture)
from tk_test_support import pdf_texts, settle

from korrektor.adapters.gui import dialog_services
from korrektor.adapters.gui.main_window_scan_workshop_restore import restore_options
from korrektor.core.domain.models import PdfAnnotation
from korrektor.infrastructure.pdf.restore_points import RestorePoint


def _point(day: int) -> RestorePoint:
    return RestorePoint(Path(f"p{day}"), datetime(2026, 12, day, 12, tzinfo=timezone.utc), f"Schritt {day}", {}, {}, {}, ())


def test_the_untouched_originals_are_always_offered_and_the_rest_is_the_newest():
    assert [option.label for option in restore_options([_point(1)])] == ["Unbearbeitete Originale"]
    assert [option.key for option in restore_options([_point(day) for day in range(1, 13)])] == ["p12", "p11", "p10", "p9", "p8", "p7", "p6", "p1"]


@pytest.fixture
def dialogs(monkeypatch):
    """Answers for the dialogs: the last state offered is chosen; everything shown is recorded."""
    seen = {"options": [], "asked": [], "errors": [], "infos": []}
    monkeypatch.setattr(dialog_services.choicedialog, "askchoice", lambda _t, _m, options, **_k: seen["options"].append(options) or options[-1].key)
    monkeypatch.setattr(dialog_services.messagebox, "askyesno", lambda _t, text, **_k: seen["asked"].append(text) or True)
    monkeypatch.setattr(dialog_services.messagebox, "showerror", lambda _t, text, **_k: seen["errors"].append(text))
    monkeypatch.setattr(dialog_services.messagebox, "showinfo", lambda _t, text, **_k: seen["infos"].append(text))
    return seen


def _move_first_page_down(window) -> None:
    window._scan_move_page(1)
    assert window._apply_scan_workshop()


def test_button_brings_pdfs_and_exam_back_and_shows_them(scan_window, dialogs):  # noqa: F811
    window, folder = scan_window
    window._restore_scan_originals()
    assert "keinen gesicherten Stand" in dialogs["infos"][0]

    _move_first_page_down(window)
    assert pdf_texts(folder / "a.pdf") == ["A 2", "A 1", "A 3"]
    window._scan_go_page(1)
    window._scan_toggle_delete()  # still pending
    assert window._restore_scan_originals()
    settle(window)
    assert [option.label for option in dialogs["options"][0]] == ["Unbearbeitete Originale"]
    assert "Offene Änderungen in der Werkstatt bei 1 Person(en)" in dialogs["asked"][-1] and "• Anna" in dialogs["asked"][-1]
    assert pdf_texts(folder / "a.pdf") == ["A 1", "A 2", "A 3"]
    assert not window._scan_session.changed_pdfs() and window._status_var.get().startswith("Stand vor ")

    window._controller.undo()
    settle(window)
    assert pdf_texts(folder / "a.pdf") == ["A 2", "A 1", "A 3"] and not dialogs["errors"]


def test_a_mark_set_since_refuses_and_changes_nothing(scan_window, dialogs):  # noqa: F811
    window, folder = scan_window
    _move_first_page_down(window)
    repo = window.deps.exam_repository
    window._current_exam.pdf_annotations.append(PdfAnnotation("m1", "b.pdf", 1, "symbol", "✓", "#ff0000", 5.0, 6.0))
    repo.save_exam(window._current_exam)
    assert not window._restore_scan_originals()
    assert "• Ben: Markierungen" in dialogs["errors"][0] and "nichts verändert" in dialogs["errors"][0]
    assert pdf_texts(folder / "a.pdf") == ["A 2", "A 1", "A 3"]


def test_the_button_row_fits_into_the_smallest_window(scan_window):  # noqa: F811
    window, _folder = scan_window
    window.root.geometry("980x640")  # the app's minimum size
    settle(window, 250)

    def buttons(widget):
        for child in widget.winfo_children():
            if child.winfo_class() == "TButton":
                yield child
            yield from buttons(child)

    right = window.root.winfo_rootx() + window.root.winfo_width()
    row = {button.cget("text"): button for button in buttons(window._scan_workshop_view)}
    for text in ("Zurück zur Klausur", "Auto-Justierung…", "Originale wiederherstellen…", "Verwerfen", "Änderungen übernehmen"):
        button = row[text]
        assert button.winfo_ismapped() and button.winfo_width() >= button.winfo_reqwidth(), text
        assert button.winfo_rootx() + button.winfo_width() <= right, text
