"""Window „Originalseiten…“ of the Scan-Werkstatt (synthetic data only)."""

from __future__ import annotations

import pytest
from bw_gui.testing.theme_audit import audit_theme, format_findings
from bw_gui.theming import THEME_ORDER
from bw_gui.theming._theme_manager import get_theme  # the audit needs the theme's values; tests only
from bw_gui.widgets import Checkbox
from test_restore_originals_tk import _move_first_page_down, dialogs  # noqa: F401  (fixture)
from test_scan_workshop_tk import _wait_for_image, scan_window  # noqa: F401  (fixture)
from tk_test_support import pdf_texts, settle

from korrektor.adapters.gui.scan_originals_window import append_label


def _boxes(widget):
    for child in widget.winfo_children():
        if isinstance(child, Checkbox):
            yield child
        yield from _boxes(child)


@pytest.fixture
def edited(scan_window, dialogs):  # noqa: F811
    """Anna's page 1 was deleted and applied: her PDF is "A 2", "A 3"."""
    window, folder = scan_window
    window._scan_toggle_delete()
    assert window._apply_scan_workshop()
    settle(window)
    assert pdf_texts(folder / "a.pdf") == ["A 2", "A 3"]
    return window, folder


def _open(window):
    originals = window._open_scan_originals()
    settle(window, 300)
    return originals


def test_ticked_pages_are_appended_shown_and_applied(edited):
    window, folder = edited
    originals = _open(window)
    boxes = list(_boxes(originals.pages))
    assert [box.label for box in boxes] == ["Seite 1", "Seite 2", "Seite 3"]
    assert originals.append_button.instate(["disabled"]) and not hasattr(originals, "dropdown")
    for child in originals.pages.items:
        assert child.winfo_ismapped() and child.winfo_height() > 100
    boxes[0].invoke()
    assert originals.append_button.instate(["!disabled"])
    originals.append()
    settle(window)

    assert not originals.popup.winfo_exists()
    tree = window._scan_view.page_tree
    row = tree.item(tree.get_children()[-1], "values")
    assert (row[1], row[5]) == ("+1", "aus Original") and "Seite 3/3 (Original +1)" in window._scan_view.info_var.get()
    assert "1 Originalseite angehängt" in window._status_var.get() and pdf_texts(folder / "a.pdf") == ["A 2", "A 3"]
    window._scan_move_page(-1)
    window._scan_move_page(-1)
    window._toggle_scan_superpage()
    _wait_for_image(window)
    window._toggle_scan_superpage()
    assert window._apply_scan_workshop()
    assert pdf_texts(folder / "a.pdf") == ["A 1", "A 2", "A 3"]


def test_the_whole_abgabe_is_reset_and_strg_z_takes_it_back(edited):
    window, folder = edited
    _open(window).reset()
    settle(window)
    assert [window._scan_session.current_state.page_label(page) for page in window._scan_session.current_state.order] == ["+1", "+2", "+3"]
    window._controller.undo()
    assert window._scan_session.current_state.order == [1, 2] and not window._scan_session.changed_pdfs()
    _open(window).reset()
    assert window._apply_scan_workshop()
    assert pdf_texts(folder / "a.pdf") == ["A 1", "A 2", "A 3"]


def test_several_states_can_be_chosen(edited):
    window, _folder = edited
    _move_first_page_down(window)
    originals = _open(window)
    assert originals.dropdown.keys == (0, 1)
    originals._on_version_picked(1)
    settle(window, 200)
    assert len(list(_boxes(originals.pages))) == 2
    originals.popup._request_close()
    settle(window)
    assert not window._scan_session.changed_pdfs()


def test_where_it_does_not_apply_the_reason_is_said(edited, dialogs):  # noqa: F811
    window, _folder = edited
    window._scan_go_student(1)
    assert window._open_scan_originals() is None and "Für Ben gibt es keinen gesicherten Stand" in dialogs["infos"][-1]
    window._scan_go_student(-1)
    window._scan_session.locked["a.pdf"] = "Testgrund"
    assert window._open_scan_originals() is None and "Testgrund" in window._status_var.get()
    del window._scan_session.locked["a.pdf"]
    window._toggle_scan_superpage()
    assert window._open_scan_originals() is None and "Einzelseite" in window._status_var.get()


def test_the_button_is_visible_in_the_smallest_window(scan_window):  # noqa: F811
    window, _folder = scan_window
    window.root.geometry("980x640")
    settle(window, 250)
    row = window._scan_view.slot_dropdown.widget.master
    button = next(child for child in row.winfo_children() if child.winfo_class() == "TButton" and child.cget("text") == "Originalseiten…")
    assert button.winfo_width() >= button.winfo_reqwidth()
    assert button.winfo_rootx() + button.winfo_width() <= window.root.winfo_rootx() + window.root.winfo_width()


def test_button_text_counts_the_pages():
    assert [append_label(count) for count in (0, 1, 2)] == ["Seite anhängen", "Seite anhängen", "2 Seiten anhängen"]


def test_every_theme_colours_the_whole_window(edited):
    window, _folder = edited
    _move_first_page_down(window)  # two states, so the selection is on screen too
    original = window._tooltip_theme_key
    try:
        for theme_key in THEME_ORDER:
            window.apply_theme(theme_key)
            originals = _open(window)
            findings = audit_theme(originals.popup._popup_window, get_theme(theme_key).values())
            originals.popup._request_close()
            assert not findings, f"{theme_key}\n{format_findings(findings)}"
    finally:
        window.apply_theme(original)
