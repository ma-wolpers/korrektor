"""Real-Tk check of the correction column as a module panel (synthetic exam, shared `korrektor_window`).

No choice of layout, the steps hiding what they do not use, collapsed modules
stored in the (temporary) settings and the ◄/► buttons beside the person dropdown.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from test_correction_segments_tk import correction  # noqa: F401  (fixture)
from tk_test_support import settle

from korrektor.adapters.gui.main_window_constants import CORRECTION_STEP_RESULTS, CORRECTION_STEP_TASKS
from korrektor.adapters.gui.main_window_correction_panel import panel_state_from_settings
from korrektor.infrastructure.repositories.json_app_settings_repository import AppRuntimeSettings
from bw_gui.widgets import LAYOUT_STACK, ModulePanelState


@pytest.fixture
def panel(correction):
    """The correction view's module panel; what is collapsed is reset afterwards (the window is shared)."""
    window = correction
    yield window, window._correction_panel
    window._correction_panel.set_state(ModulePanelState(LAYOUT_STACK, frozenset({"supersymbol"})))


def _mapped(window, *keys) -> list[bool]:
    return [window._correction_panel.module(key).winfo_ismapped() for key in keys]


def test_without_stored_values_the_column_is_stacked_with_the_supersymbol_collapsed():
    default = panel_state_from_settings(AppRuntimeSettings(exam_index_dir=Path(".")))
    assert default == ModulePanelState(LAYOUT_STACK, frozenset({"supersymbol"}))
    stored = AppRuntimeSettings(exam_index_dir=Path("."), correction_panel_collapsed=())
    assert panel_state_from_settings(stored) == ModulePanelState(LAYOUT_STACK, frozenset())


def test_steps_show_their_modules_and_what_is_collapsed_is_stored(panel):
    window, column = panel
    assert _mapped(window, "grade", "supersymbol", "results") == [True, True, False]
    assert column.module("supersymbol").collapsed is True

    window._switch_correction_step(CORRECTION_STEP_RESULTS)
    settle(window)
    assert _mapped(window, "grade", "supersymbol", "results") == [False, False, True]
    window._switch_correction_step(CORRECTION_STEP_TASKS)
    settle(window)
    assert _mapped(window, "grade", "results") == [True, False]

    column.module("supersymbol").toggle()  # like a click on its title
    settle(window)
    assert window.deps.settings_repository.load().correction_panel_collapsed == ()
    assert _mapped(window, "grade", "supersymbol") == [True, True] and not column.module("supersymbol").collapsed


def test_the_column_offers_no_layouts_and_starts_with_its_first_module(panel):
    window, column = panel
    assert column.top_row.winfo_height() <= 1
    assert column.module("grade").winfo_rooty() - column.winfo_rooty() < 12


@pytest.mark.parametrize(("width", "one_row"), [(980, False), (1180, True)])
def test_the_header_cuts_nothing_off_and_is_one_row_in_the_usual_window(panel, width, one_row):
    window, _column = panel
    window._pdf_status_var.set("PDFs: 2 ausstehend")
    header, before = window._correction_header, window.tk_root.geometry()
    try:
        window.tk_root.geometry(f"{width}x740")
        settle(window)
        shown = [child for child in header.winfo_children() if child.winfo_ismapped()]
        assert len(shown) == 5 and max(child.winfo_x() + child.winfo_width() for child in shown) <= header.winfo_width()
        assert min(child.winfo_width() - child.winfo_reqwidth() for child in shown) >= 0
        rows = len({child.winfo_y() // 12 for child in shown})
        assert rows == 1 or not one_row
    finally:
        window.tk_root.geometry(before)
        settle(window)


def test_the_header_arrows_move_the_person(panel):
    window, _column = panel
    buttons = [child for child in window._correction_student_nav_frame.winfo_children() if child.winfo_class() == "TButton"]
    next_button = next(button for button in buttons if button.cget("text") == "►")
    next_button.invoke()
    settle(window)
    assert window._current_correction_student().student_id == "ben"
