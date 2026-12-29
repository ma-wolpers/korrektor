"""The tool bar of the correction (real Tk, synthetic exam, shared `korrektor_window`): what it offers, chooses and keeps."""

from __future__ import annotations

import pytest
from correction_mouse import Mouse
from test_correction_segments_tk import _add_marks, _saved_mark, correction  # noqa: F401  (fixture)
from tk_test_support import settle

from korrektor.adapters.gui.main_window_constants import CORRECTION_STEP_RESULTS, CORRECTION_STEP_TASKS
from korrektor.adapters.gui.main_window_correction_look import FONT_SLOT
from korrektor.adapters.gui.main_window_correction_tool_bar import BAR_SIDES, bar_side
from korrektor.core.domain.mark_colors import MARK_COLORS
from korrektor.core.domain.mark_tools import RATING_GROUP, TOOLS
from korrektor.core.domain.models import PdfAnnotation

from bw_gui.contracts.tool_bar import ToolKind
from bw_gui.runtime.overlay_stack import blocking, close_topmost


@pytest.fixture
def bar(correction, monkeypatch):  # noqa: F811
    """The window with a pointer nowhere near; bar and tool are as before afterwards (the window is shared)."""
    window = correction
    monkeypatch.setattr(type(window.tk_root), "winfo_pointerxy", lambda _self: (0, 0))
    yield window
    window._tool_bar_model.pin(None)
    window._set_tool_bar_side("right")
    window._show_mark_color(MARK_COLORS["Rot"])
    window._set_correction_marker_tool("check")


def _drawer(window, slot: str):
    window._tool_bar.open_drawer(slot)
    return window._tool_bar._drawers.floating


def test_every_tool_and_colour_is_offered_exactly_once(bar):
    offered = [item.key for slot in bar._tool_bar_model.slots for item in slot.items if item.kind is ToolKind.CHOICE]
    fonts = [item.key for item in bar._tool_bar_model.slot(FONT_SLOT).items]
    assert sorted(offered) == sorted([*(tool.key for tool in TOOLS), *MARK_COLORS.values(), *fonts])
    for slot in bar._tool_bar_model.slots:  # and every one of them has a picture
        if slot.has_drawer and slot.key != FONT_SLOT:  # the sizes there are numbers
            body = _drawer(bar, slot.key)
            assert all(str(body.tile(item.key).cget("image")) for item in slot.items)
    bar._tool_bar.close_drawer()


def test_the_signs_for_grading_have_a_place_each_and_the_current_one_is_marked(bar):
    for tool in RATING_GROUP.tools:
        bar._tool_bar.tile(tool.key).invoke()
        assert bar._correction_tool is tool
        marked = [slot.key for slot in bar._tool_bar_model.slots if str(bar._tool_bar.tile(slot.key).cget("style")).startswith("Selected")]
        assert marked == [tool.key]


def test_a_sign_from_a_drawer_is_set_by_the_next_click_and_stays_on_the_bar(bar):
    _drawer(bar, "arrows").tile("swap_h").invoke()
    assert bar._tool_bar.open_drawer_slot is None and bar._correction_tool.key == "swap_h"
    Mouse(bar).click((140.0, 130.0))
    assert bar._current_exam.pdf_annotations[-1].content == bar._correction_tool.content
    bar._set_correction_marker_tool("check")
    assert bar._tool_bar_model.face("arrows").key == "swap_h"
    assert bar.deps.settings_repository.load().correction_bar_last_used["arrows"] == "swap_h"


def test_opening_the_colours_changes_nothing_and_a_colour_goes_to_the_selection_in_one_step(bar):
    _add_marks(bar, PdfAnnotation("m1", "Anna.pdf", 1, "symbol", "✓", "#1d4ed8", 100, 100, task_code="1A", region_id="sup"))
    bar._mark_selection.select("m1")
    bar._render_correction_annotations()
    steps = len(bar.deps.undo_history._undo_stack)
    bar._tool_bar.tile("color").invoke()
    assert bar._annotation_by_id("m1").color_hex == "#1d4ed8" and len(bar.deps.undo_history._undo_stack) == steps
    bar._tool_bar._drawers.floating.tile(MARK_COLORS["Grün"]).invoke()
    assert _saved_mark(bar, "m1").color_hex == MARK_COLORS["Grün"] == bar._mark_color_hex
    assert len(bar.deps.undo_history._undo_stack) == steps + 1


def test_a_colour_chosen_while_typing_takes_over_the_text_and_colours_it(bar):
    bar._set_correction_marker_tool("text")
    Mouse(bar).click((140.0, 130.0))
    bar._mark_text_editor.field.set("Einheit")
    _drawer(bar, "color").tile(MARK_COLORS["Blau"]).invoke()
    (typed,) = bar._current_exam.pdf_annotations
    assert (typed.content, typed.color_hex) == ("Einheit", MARK_COLORS["Blau"]) and not bar._mark_text_editor.is_open


def test_an_open_drawer_leaves_the_keys_alone_and_goes_with_escape_or_a_press_on_the_page(bar):
    _drawer(bar, "shapes")
    assert not blocking(bar._tool_bar, include_menus=True)()
    bar._on_escape(None)
    assert bar._tool_bar.open_drawer_slot is None and bar._correction_mode_active
    _drawer(bar, "shapes")
    Mouse(bar).click((140.0, 130.0))
    assert bar._tool_bar.open_drawer_slot is None and len(bar._current_exam.pdf_annotations) == 1


def test_schritt_2_offers_no_tools_and_schritt_1_has_them_back(bar):
    bar._tool_bar_model.pin("arrows")
    bar._switch_correction_step(CORRECTION_STEP_RESULTS)
    settle(bar)
    assert [slot.key for slot in bar._tool_bar_model.slots] == ["select", "color", "font", "undo", "redo"] and bar._tool_bar._drawers.pinned is None
    bar._tool_bar.tile("select").invoke()  # no tool there, and no command by accident
    assert bar._tool_bar.open_drawer_slot == "select" and "select" not in {item.key for item in bar._tool_bar_model.slot("select").items}
    bar._switch_correction_step(CORRECTION_STEP_TASKS)
    settle(bar)
    assert len(bar._tool_bar_model.slots) == 16 and bar._tool_bar_model.is_marked(bar._correction_tool.key) and bar._tool_bar._drawers.pinned is not None


@pytest.mark.parametrize("side", BAR_SIDES.values())
def test_the_bar_stands_at_the_chosen_edge_and_that_is_kept(bar, side):
    bar._set_tool_bar_side("left" if side != "left" else "right")
    bar._set_tool_bar_side(side)
    settle(bar)
    canvas, tools = bar._correction_canvas, bar._tool_bar
    beside = {"right": tools.winfo_x() >= canvas.winfo_x() + canvas.winfo_width(), "left": tools.winfo_x() + tools.winfo_width() <= canvas.winfo_x(),
              "bottom": tools.winfo_y() >= canvas.winfo_y() + canvas.winfo_height()}
    assert beside[side] and canvas.winfo_width() > 200
    assert bar.deps.settings_repository.load().correction_bar_side == side


def test_unknown_stored_values_are_ignored():
    assert bar_side(None) == bar_side("oben") == "right" and bar_side("left") == "left"


def test_the_settings_dialog_moves_the_bar(bar):
    values = bar._settings_dialog_values()
    assert values["correction_bar_side"] == "Rechts"
    bar._apply_settings_dialog_payload(values | {"correction_bar_side": "Unten"})
    assert bar._tool_bar.side == "bottom" and bar.deps.settings_repository.load().correction_bar_side == "bottom"
    assert not close_topmost(bar)


def test_the_commands_for_the_selection_do_what_their_buttons_did(bar):
    body = _drawer(bar, "select")
    commands = [command.item.key for command in bar._selection_commands_on_bar]
    assert commands == ["smaller", "larger", "rotate_left", "rotate_right", "flip_horizontal", "flip_vertical", "sync", "detach"]
    assert all(body.tile(key).instate(["disabled"]) for key in commands)
    assert bar._correction_sync_info_var.get() == "Keine Markierung ausgewählt"
    hints = len(bar._hover_tooltips)
    body = _drawer(bar, "select")
    assert len(bar._hover_tooltips) == hints  # those of the drawer before are gone
    _add_marks(bar, PdfAnnotation("m1", "Anna.pdf", 1, "symbol", "✓", "#d62828", 100, 100, task_code="1A", region_id="sup", font_size=20.0))
    bar._mark_selection.select("m1")
    bar._render_correction_annotations()
    assert all(body.tile(key).instate(["!disabled"]) for key in commands)

    for key in ("larger", "larger", "smaller", "rotate_left", "rotate_left", "rotate_right", "flip_horizontal", "flip_vertical"):
        body.tile(key).invoke()
    assert bar._tool_bar.open_drawer_slot == "select"  # still open: they are clicked several times
    mark = _saved_mark(bar, "m1")
    assert (mark.font_size, mark.rotation_deg % 360, mark.mirrored) == (22.0, 195.0, False)  # mirrored both ways = half a turn

    body.tile("sync").invoke()
    assert _saved_mark(bar, "m1").sync_group_id and bar._tool_bar_model.is_marked("sync")
    assert bar._correction_sync_info_var.get() == "Sync: aktiv (2 Kopien)"
    body.tile("detach").invoke()
    assert not _saved_mark(bar, "m1").sync_group_id and not bar._tool_bar_model.is_marked("sync")


def test_undo_and_redo_stand_on_the_bar_with_their_keys(bar):
    Mouse(bar).click((140.0, 130.0))
    assert [bar._tool_bar_model.item(key).name for key in ("undo", "redo")] == ["Rückgängig (Strg+Z)", "Wiederholen (Strg+Y)"]
    bar._tool_bar.tile("undo").invoke()
    assert bar._current_exam.pdf_annotations == []
    bar._tool_bar.tile("redo").invoke()
    assert len(bar._current_exam.pdf_annotations) == 1
