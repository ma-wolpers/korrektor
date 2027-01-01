"""How a page that came with a Nachscan is called in every list and view (Tk-free); which page that is says `core/domain/page_origin.py`."""

from __future__ import annotations

NEW_SIGN = "●"
"""The dot alone, where there is no room for a word; Segoe UI has it."""
NEW_TEXT, OLD_TEXT = f"{NEW_SIGN} neu", "alt"
"""A page of the last Nachscan, and one that was there before."""


def new_for_text(count: int) -> str:
    """On a Superseite: for how many persons the page is new ("● neu bei 3"), "" for nobody."""
    return f"{NEW_TEXT} bei {count}" if count else ""


def with_sign(text: str, new: bool) -> str:
    """Entry of a selection or name of a frame: ``text`` with the dot behind it if it is new ("Seite 3 ●")."""
    return f"{text} {NEW_SIGN}" if new else text
