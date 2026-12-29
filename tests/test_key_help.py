"""Hilfe → Tastenkürzel: every binding explains itself, and the lines come from the bindings."""

from __future__ import annotations

import re

import pytest

from bw_gui.contracts.key_spec import KeySpec
from bw_gui.contracts.keybinding import KeyBindingDefinition
from korrektor.adapters.gui.key_help import AREAS, CORRECTION, CORRECTION_TOOLS, EVERYWHERE, SCAN_WORKSHOP, KeyHelp, key_help_lines
from korrektor.core.domain.mark_tools import TOOLS


def _binding(name: str, key: str) -> KeyBindingDefinition:
    return KeyBindingDefinition(name, (KeySpec.parse(key),), "intent")


def test_a_key_stands_in_every_area_it_means_something_in_and_a_group_on_one_line():
    bindings = [_binding("left", "Left"), _binding("right", "Right"), _binding("undo", "Ctrl+Z")]
    lines = key_help_lines(bindings, {
        "left": (KeyHelp(SCAN_WORKSHOP, "Seite", "page"), KeyHelp(CORRECTION, "Person", "person")),
        "right": (KeyHelp(SCAN_WORKSHOP, group="page"), KeyHelp(CORRECTION, group="person")),
        "undo": (KeyHelp(EVERYWHERE, "Rückgängig"),),
    })
    assert lines[EVERYWHERE] == ["Strg+Z   Rückgängig"]
    assert lines[SCAN_WORKSHOP] == ["Links/Rechts   Seite"] and lines[CORRECTION] == ["Links/Rechts   Person"]


def test_a_binding_that_explains_nothing_is_an_error():
    with pytest.raises(KeyError):
        key_help_lines([_binding("undo", "Ctrl+Z")], {})


def test_the_menu_lists_every_binding_of_the_window(korrektor_window):
    window = korrektor_window
    keys, about = window._menu_items_help()
    assert (keys.type, keys.label, about.label) == ("submenu", "Tastenkürzel", "Über Korrektor")
    assert tuple(area.label for area in keys.items) == AREAS
    lines = {area.label: [row.label for row in area.items] for area in keys.items}
    assert all(lines.values()) and {row.type for area in keys.items for row in area.items} == {"disabled"}
    assert set(window._key_help) == {binding.binding_id for binding in window._runtime_shortcuts.all()}
    assert len(lines[CORRECTION_TOOLS]) == len(TOOLS)
    assert "Enter   Speichern, fertig und nächste Person" in lines[CORRECTION]
    assert "Strg+Shift+Pfeile   Seite verschieben" in lines[SCAN_WORKSHOP]


def test_no_text_names_a_key_itself(korrektor_window):
    """The key comes from the binding; written into the text as well it could contradict it."""
    texts = [meaning.label for meanings in korrektor_window._key_help.values() for meaning in meanings]
    assert not [text for text in texts if re.search(r"Strg|Umschalt|Shift|Entf|Esc\b|Taste", text.replace("Tasten-Diagnose", ""))]
