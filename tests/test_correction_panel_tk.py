"""Real-Tk check of the correction column as a module panel (synthetic exam, shared `korrektor_window`).

Default arrangement, the steps hiding what they do not use, a layout change
stored in the (temporary) settings, the module "Auswahl" following the
selection, the highlighted symbol and the ◄/► buttons beside the person
dropdown.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from test_correction_segments_tk import _add_marks, correction  # noqa: F401  (fixture)
from tk_test_support import settle

from korrektor.adapters.gui.main_window_constants import CORRECTION_STEP_RESULTS, CORRECTION_STEP_TASKS
from korrektor.adapters.gui.main_window_correction_marker_palette import PALETTE_ACTIVE_STYLE, PALETTE_STYLE
from korrektor.adapters.gui.main_window_correction_panel import panel_state_from_settings
from korrektor.core.domain.mark_symbols import MARK_SYMBOLS
from korrektor.core.domain.models import PdfAnnotation
from korrektor.infrastructure.repositories.json_app_settings_repository import AppRuntimeSettings
from bw_gui.widgets import LAYOUT_COLUMNS, LAYOUT_STACK, ModulePanelState


@pytest.fixture
def panel(correction):
    """The correction view's module panel; its arrangement is reset afterwards (the window is shared)."""
    window = correction
    yield window, window._correction_panel
    window._correction_panel.set_state(ModulePanelState(LAYOUT_STACK, frozenset({"supersymbol"})))


def _mapped(window, *keys) -> list[bool]:
    return [window._correction_panel.module(key).winfo_ismapped() for key in keys]


def test_without_stored_values_the_column_is_stacked_with_the_supersymbol_collapsed():
    default = panel_state_from_settings(AppRuntimeSettings(exam_index_dir=Path(".")))
    assert default == ModulePanelState(LAYOUT_STACK, frozenset({"supersymbol"}))
    stored = AppRuntimeSettings(exam_index_dir=Path("."), correction_panel_layout="gitter", correction_panel_collapsed=())
    assert panel_state_from_settings(stored) == ModulePanelState(LAYOUT_STACK, frozenset())


def test_steps_show_their_modules_and_the_layout_change_is_stored(panel):
    window, column = panel
    assert _mapped(window, "grade", "marks", "selection", "supersymbol", "results") == [True, True, True, True, False]
    assert column.module("supersymbol").collapsed is True

    window._switch_correction_step(CORRECTION_STEP_RESULTS)
    settle(window)
    assert _mapped(window, "grade", "supersymbol", "results") == [False, False, True]
    assert not window._marker_palette_grid.winfo_ismapped()
    window._switch_correction_step(CORRECTION_STEP_TASKS)
    settle(window)
    assert _mapped(window, "grade", "results") == [True, False] and window._marker_palette_grid.winfo_ismapped()

    column.select_layout(LAYOUT_COLUMNS)
    stored = window.deps.settings_repository.load()
    assert stored.correction_panel_layout == LAYOUT_COLUMNS and stored.correction_panel_collapsed == ("supersymbol",)


def test_the_selection_module_follows_the_selected_mark(panel):
    window, _column = panel
    assert all(str(button.cget("state")) == "disabled" for button in window._selection_buttons)
    assert window._correction_sync_info_var.get() == "Keine Markierung ausgewählt"
    _add_marks(window, PdfAnnotation("m1", "Anna.pdf", 1, "symbol", "✓", "#ff0000", 100, 100, task_code="1A", region_id="sup"))
    window._correction_selected_annotation_id = "m1"
    window._render_correction_annotations()
    assert all(str(button.cget("state")) == "normal" for button in window._selection_buttons)
    assert window._correction_sync_info_var.get() == "Sync: lokal"
    window._correction_selected_annotation_id = None
    window._render_correction_annotations()  # a deselection must disable them again
    assert all(str(button.cget("state")) == "disabled" for button in window._selection_buttons)


def test_the_chosen_symbol_is_highlighted_and_the_header_arrows_move_the_person(panel):
    window, _column = panel
    second = MARK_SYMBOLS[1].key
    window._set_correction_marker_tool(second)
    styles = {key: str(button.cget("style")) for key, button in window._marker_palette_buttons.items()}
    assert styles[second] == PALETTE_ACTIVE_STYLE
    assert {style for key, style in styles.items() if key != second} == {PALETTE_STYLE}

    buttons = [child for child in window._correction_student_nav_frame.winfo_children() if child.winfo_class() == "TButton"]
    next_button = next(button for button in buttons if button.cget("text") == "►")
    next_button.invoke()
    settle(window)
    assert window._current_correction_student().student_id == "ben"
