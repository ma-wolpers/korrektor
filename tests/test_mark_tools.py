"""Tools and their groups (`korrektor.core.domain.mark_tools`)."""

from __future__ import annotations

from korrektor.core.domain.mark_kinds import MarkKind
from korrektor.core.domain.mark_tools import MARK_TOOLS, RATING_GROUP, SELECT_TOOL, TEXT_TOOL, TOOL_GROUPS, TOOLS, text_tool


def test_every_tool_belongs_to_exactly_one_group() -> None:
    grouped = [tool.key for group in TOOL_GROUPS for tool in group.tools]
    assert sorted(grouped) == sorted(tool.key for tool in TOOLS)
    assert len({group.key for group in TOOL_GROUPS}) == len(TOOL_GROUPS)


def test_the_rating_signs_come_first_in_their_fixed_order() -> None:
    assert TOOL_GROUPS[0] is RATING_GROUP
    assert [tool.label for tool in RATING_GROUP.tools] == [
        "Richtig", "Falsch", "Teilrichtig", "Folgerichtig", "Stimmt, hilft aber nicht",
    ]


def test_every_tool_has_a_key_of_its_own() -> None:
    shortcuts = [tool.shortcut for tool in TOOLS]
    assert len(set(shortcuts)) == len(shortcuts)


def test_selecting_makes_nothing() -> None:
    assert SELECT_TOOL.kind is None
    assert SELECT_TOOL not in MARK_TOOLS


def test_a_ready_text_is_the_text_tool_with_its_words() -> None:
    ready = text_tool("Einheit fehlt")
    assert (ready.key, ready.kind, ready.content) == (TEXT_TOOL.key, MarkKind.TEXT, "Einheit fehlt")
    assert TEXT_TOOL.content == ""
