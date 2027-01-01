"""Real-Tk test of „Andere Abgabe…“ in the Scan-Werkstatt: button, questions, list and confirmation (synthetic data)."""

from __future__ import annotations

from form_dialog_fake import FakeForm
from test_scan_workshop_tk import scan_window  # noqa: F401  (fixture)
from tk_test_support import pdf_texts, settle

from korrektor.adapters.gui import dialog_services


def _buttons(widget) -> list:
    """Every widget with a text below ``widget``."""
    found = [child for child in widget.winfo_children() if "text" in child.keys() and str(child.cget("text"))]
    return found + [button for child in widget.winfo_children() for button in _buttons(child)]


def _button(window):
    return next(button for button in _buttons(window._scan_workshop_view) if str(button.cget("text")) == "Andere Abgabe…")


def test_a_page_goes_to_the_chosen_person_and_is_named_everywhere(scan_window, monkeypatch):  # noqa: F811
    window, folder = scan_window
    form, asked = FakeForm(), []
    monkeypatch.setattr(dialog_services.formdialog, "askform", form)
    monkeypatch.setattr(dialog_services.choicedialog, "askchoice", lambda *a, **k: asked.append(a) or None)
    window._scan_go_page(2)  # Anna's page 3; Ben has only two
    form.answers = [None]
    _button(window).invoke()
    assert not window._scan_session.changed_pdfs()  # cancelled

    form.answers = [[{"person": "b.pdf"}]]
    _button(window).invoke()
    settle(window)
    assert [option.label for option in form.calls[-1][1][0].fields[0].choices] == ["Ben"] and asked == []
    assert window._status_var.get() == "Seite liegt jetzt bei Ben als Seite 3, noch nicht übernommen"
    window._scan_go_student(1)
    tree = window._scan_view.page_tree
    assert tree.item(tree.get_children()[2], "values")[1:] == ("+3", "", "0°", "", "von Anna")

    details = window._plan_scan_workshop_apply()[2]
    assert "Zu einer anderen Abgabe gehen" in details and "Anna: Seite 3 → Ben, Seite 3" in details
    assert window._apply_scan_workshop()
    assert pdf_texts(folder / "a.pdf") == ["A 1", "A 2"] and pdf_texts(folder / "b.pdf") == ["B 1", "B 2", "A 3"]


def test_where_the_other_person_has_a_page_already_it_asks_and_can_swap(scan_window, monkeypatch):  # noqa: F811
    window, folder = scan_window
    form, answers = FakeForm(), ["swap", None]
    monkeypatch.setattr(dialog_services.formdialog, "askform", form)
    monkeypatch.setattr(dialog_services.choicedialog, "askchoice", lambda *a, **k: answers.pop())
    form.answers = [[{"person": "b.pdf"}], [{"person": "b.pdf"}]]
    window._hand_over_scan_page()
    assert not window._scan_session.changed_pdfs()  # cancelled at the second question
    window._hand_over_scan_page()
    assert window._status_var.get() == "Seite mit Ben getauscht, noch nicht übernommen"
    assert window._apply_scan_workshop()
    assert pdf_texts(folder / "a.pdf") == ["B 1", "A 2", "A 3"] and pdf_texts(folder / "b.pdf") == ["A 1", "B 2"]


def test_the_button_fits_into_a_small_window_and_explains_the_superseite(scan_window):  # noqa: F811
    window, _folder = scan_window
    window.root.geometry("900x420")
    settle(window, 250)
    right = window.root.winfo_rootx() + window.root.winfo_width()
    row = _button(window).master
    for child in row.winfo_children():
        assert child.winfo_ismapped() and child.winfo_rootx() + child.winfo_width() <= right, child
    window._toggle_scan_superpage()
    settle(window, 200)
    _button(window).invoke()
    assert "Einzelseite" in window._status_var.get()
    window._toggle_scan_superpage()
