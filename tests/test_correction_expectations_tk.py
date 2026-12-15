"""Real-Tk check of the expectation horizon below the points field (synthetic exam and catalog, shared `korrektor_window`)."""

from __future__ import annotations

import pytest
from blattwerk_fixtures import manifest
from test_correction_segments_tk import _exam
from tk_test_support import build_pdf, settle

from app.adapters.gui import dialog_services
from app.core.domain.blattwerk_catalog import BlattwerkLink


@pytest.fixture
def linked_correction(korrektor_window, tmp_path, monkeypatch):
    """Tasks 1A, 1B, 2A; the catalog knows 1A and 1B (2A is not in the `.kbw`)."""
    window = korrektor_window
    monkeypatch.setattr(dialog_services.messagebox, "showinfo", lambda *a, **k: None)
    folder = tmp_path / "exam"
    folder.mkdir()
    build_pdf(folder / "Anna.pdf", 2, "Anna")
    build_pdf(folder / "Ben.pdf", 1, "Ben")
    exam = _exam(folder)
    exam.blattwerk = BlattwerkLink("probe.kbw", "t", manifest())
    exam_file = window.deps.exam_repository.save_exam(exam)
    window.open_exam_detail(window.deps.exam_repository.load_exam(exam_file), exam_file)
    window._start_correction_mode()
    settle(window, 150)
    yield window
    window._stop_correction_mode(silent=True)
    window._return_to_overview()
    window.update()


def _shown(window) -> list[str]:
    return window._expectation_view.text.get("1.0", "end-1c").splitlines()


def test_horizon_follows_the_task_and_hides_for_codes_outside_the_kbw(linked_correction):
    window = linked_correction
    frame = window._expectation_frame
    assert window._selected_correction_task()[0] == "1A"
    assert frame.winfo_manager() == "grid" and int(frame.grid_info()["row"]) == 1
    assert window._expectation_title_var.get() == "Erwartungshorizont 1A (aus Blattwerk)"
    assert _shown(window) == ["1  Schleife: wiederhole fortlaufend  (1 P)", "2  Bedingung genannt  (1 P)"]
    text = window._expectation_view.text
    assert "italic" in text.tag_names("1.13")  # *wiederhole fortlaufend* stays italic
    assert int(text.cget("height")) >= 2

    window._cycle_correction_task(1)
    settle(window)
    assert _shown(window) == [
        "1  Klares Urteil  (1 P)",
        "Weg a",
        "2  Weg eins begründet  (2 P)",
        "Weg b",
        "3  Weg zwei, Teil 1  (1 P)",
        "4  Weg zwei, Teil 2  (1 P)",
        "Abzüge",
        "5  Falsche Schreibweise  (−0,5 P)",
    ]

    window._cycle_correction_main_task(1)
    settle(window)
    assert window._selected_correction_task()[0] == "2A"
    assert frame.winfo_manager() == ""
