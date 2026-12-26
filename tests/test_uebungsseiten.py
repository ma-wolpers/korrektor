"""Übungsseiten (`tools/uebungsseiten`): page sequence, export without names, window (synthetic PDFs only)."""

from __future__ import annotations

import json
from pathlib import Path

import fitz
import pytest
from bw_gui.testing import filesystem_guard, tk_usage_guard
from bw_gui.testing.keys import press_key
from PIL import Image
from tk_test_support import build_pdf, settle

from korrektor.infrastructure.pdf.pdf_merger import open_merged_pdf
from tools.uebungsseiten.export import EXPORT_DPI, MANIFEST_NAME, cut_row, export_pages, image_name
from tools.uebungsseiten.session import MAX_CUT, PracticeSession

TOOL = Path(__file__).resolve().parents[1] / "tools" / "uebungsseiten"


def _name_page_pdf(path: Path) -> Path:
    """One A4 page: a red block (the "name") in the upper tenth, a blue one below, a Korrektor-like annotation."""
    document = fitz.open()
    page = document.new_page(width=595, height=842)
    page.draw_rect(fitz.Rect(50, 20, 300, 80), color=(1, 0, 0), fill=(1, 0, 0))
    page.draw_rect(fitz.Rect(50, 300, 300, 400), color=(0, 0, 1), fill=(0, 0, 1))
    page.add_rect_annot(fitz.Rect(400, 300, 500, 400)).update(fill_color=(0, 1, 0))
    document.set_metadata({"author": "Erika Musterfrau"})
    document.save(path)
    document.close()
    return path


def _session(*paths: Path) -> PracticeSession:
    session = PracticeSession()
    merged, spans = open_merged_pdf(paths)
    session.add(merged, [(span.path.name, span.page_count) for span in spans])
    return session


def _has_colour(image: Image.Image, channel: int) -> bool:
    """True if a clearly red/green/blue pixel exists (JPEG tolerance)."""
    others = [index for index in range(3) if index != channel]
    return any(pixel[channel] > 180 and all(pixel[o] < 90 for o in others) for _n, pixel in image.getcolors(1 << 24))


def test_opening_more_pdfs_continues_the_sequence(tmp_path):
    session = _session(build_pdf(tmp_path / "a.pdf", 2, "A"), build_pdf(tmp_path / "b.pdf", 1, "B"))
    merged, spans = open_merged_pdf([build_pdf(tmp_path / "c.pdf", 2, "C")])
    session.add(merged, [(span.path.name, span.page_count) for span in spans])

    assert [image_name(page) for page in session.pages] == [
        "d001_s001.jpg", "d001_s002.jpg", "d002_s001.jpg", "d003_s001.jpg", "d003_s002.jpg",
    ]
    assert session.index == 3  # the first new page
    texts = [page.pdf.load_page(page.pdf_page - 1).get_text().strip() for page in session.pages]
    assert texts == ["A 1", "A 2", "B 1", "C 1", "C 2"]


def test_decisions_per_page(tmp_path):
    session = _session(build_pdf(tmp_path / "a.pdf", 3, "A"))
    session.step(-1)
    assert session.index == 0
    session.toggle_dropped()
    session.step(1)
    session.set_cut(2.0)
    assert session.current.cut == MAX_CUT
    assert session.uncut_indices() == [2]
    assert [page.document_page for page in session.exported_pages()] == [2, 3]
    session.step(-1)
    session.set_cut(0.2)  # cutting a dropped page brings it back
    assert not session.current.dropped and session.unsaved


def test_export_contains_nothing_above_the_cut_and_no_names(tmp_path):
    source = _name_page_pdf(tmp_path / "Erika Musterfrau.pdf")
    before = source.read_bytes()
    session = _session(source)
    session.set_cut(0.15)
    folder = tmp_path / "ziel" / "Übungsseiten"

    result = export_pages(session.exported_pages(), folder)

    assert result.status == "success"
    assert sorted(path.name for path in folder.iterdir()) == ["d001_s001.jpg", MANIFEST_NAME]
    with Image.open(folder / "d001_s001.jpg") as image:
        full_height = round(842 * EXPORT_DPI / 72)
        assert abs(image.height - full_height * 0.85) <= 2
        assert not image.getexif()
        pixels = image.convert("RGB")
    assert not _has_colour(pixels, 0), "the name area must not be in the image"
    assert _has_colour(pixels, 2)
    assert not _has_colour(pixels, 1), "annotations are left out"
    entry = json.loads((folder / MANIFEST_NAME).read_text(encoding="utf-8"))["seiten"][0]
    assert entry["schnitt_pt"] == pytest.approx(842 * 0.15, abs=0.4)
    for path in folder.iterdir():
        assert b"Erika" not in path.read_bytes() and b"Musterfrau" not in path.read_bytes()
    assert source.read_bytes() == before


def test_a_whole_page_keeps_every_row(tmp_path):
    session = _session(build_pdf(tmp_path / "a.pdf", 1, "A"))
    assert cut_row(session.current, 1000) == 0
    session.set_cut(0.1001)
    assert cut_row(session.current, 1000) == 101  # rounded away from the name area


def test_export_never_overwrites(tmp_path):
    session = _session(build_pdf(tmp_path / "a.pdf", 1, "A"))
    export_pages(session.pages, tmp_path / "ziel")
    assert export_pages(session.pages, tmp_path / "ziel").status == "nothing_written"


def test_an_unreadable_page_does_not_stop_the_others(tmp_path, monkeypatch):
    from tools.uebungsseiten import export

    session = _session(build_pdf(tmp_path / "a.pdf", 2, "A"))
    real = export.render_page

    def broken_first(page, scale):
        if page.document_page == 1:
            raise fitz.mupdf.FzErrorBase(1, "kaputt")
        return real(page, scale)

    monkeypatch.setattr(export, "render_page", broken_first)
    result = export_pages(session.pages, tmp_path / "ziel")
    assert (len(result.artifacts), len(result.failures)) == (1, 1)
    entries = json.loads((tmp_path / "ziel" / MANIFEST_NAME).read_text(encoding="utf-8"))["seiten"]
    assert [entry["datei"] for entry in entries] == ["d001_s002.jpg"]


def test_tool_follows_the_bw_gui_contracts():
    assert tk_usage_guard.find_offenders(TOOL) == {}
    assert filesystem_guard.find_offenders(TOOL, filesystem_guard.BINDING) == {}


@pytest.fixture
def window(korrektor_window):
    """The real window. It gets its own interpreter next to the session's `korrektor_window`."""
    from tools.uebungsseiten.window import PracticePagesWindow

    practice = PracticePagesWindow(start_maximized=False)
    settle(practice)
    yield practice
    practice.tk_root.destroy()


def test_click_keys_and_export_in_the_window(window, tmp_path, monkeypatch):
    from tools.uebungsseiten import window as module

    pdfs = [str(build_pdf(tmp_path / f"scan_{n}.pdf", 2, f"S{n}")) for n in (10, 2)]
    asked: list[str] = []
    monkeypatch.setattr(module.filedialog, "askopenfilenames", lambda **_kw: tuple(pdfs))
    monkeypatch.setattr(module.filedialog, "askdirectory", lambda **_kw: str(tmp_path))
    monkeypatch.setattr(module.messagebox, "showinfo", lambda title, *_a, **_kw: asked.append(title))
    window.open_pdfs()
    settle(window)
    session, canvas = window.session, window._canvas
    assert [page.source_name for page in session.pages] == ["scan_2.pdf"] * 2 + ["scan_10.pdf"] * 2

    left, top, width, height = window._image_box
    canvas.event_generate("<Motion>", x=left + 5, y=top + 20)
    assert canvas.find_withtag("hover")
    canvas.event_generate("<ButtonPress-1>", x=left + 5, y=top + height // 4)
    settle(window)
    assert session.current.cut == pytest.approx(0.25, abs=0.01)
    canvas.event_generate("<ButtonPress-1>", x=1, y=top + height // 2)  # beside the page
    assert session.current.cut == pytest.approx(0.25, abs=0.01)

    for key in ("Right", "Down"):
        assert press_key(canvas, key)
    assert session.index == 2
    press_key(canvas, "Delete")
    settle(window)
    assert session.current.dropped
    press_key(canvas, "Left")
    canvas.event_generate("<ButtonPress-1>", x=left + 5, y=top + 40)
    canvas.event_generate("<ButtonPress-3>", x=left + 5, y=top + 40)
    assert session.current.cut is None

    monkeypatch.setattr(module.messagebox, "askyesno", lambda title, *_a, **_kw: asked.append(title) or False)
    window.export()  # "Nein": shows the first page without a cut
    assert asked == ["Seiten ohne Schnitt"] and session.index == 1 and session.unsaved
    assert window._confirm_close() is False
    monkeypatch.setattr(module.messagebox, "askyesno", lambda *_a, **_kw: True)
    window.export()
    assert asked[-1] == "Export fertig" and not session.unsaved and window._confirm_close()
    [folder] = tmp_path.glob("Übungsseiten *")
    assert len(list(folder.glob("*.jpg"))) == 3


def test_theme_switch_redraws(window):
    window.apply_theme("mono_night")
    settle(window)
    assert window._canvas.find_all()
