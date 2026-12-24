"""Bullet lists for dialog texts, capped so a long list never outgrows the dialog."""

from __future__ import annotations

from typing import Sequence

DEFAULT_LIST_LIMIT = 12


def bullet_listing(lines: Sequence[str], limit: int = DEFAULT_LIST_LIMIT) -> str:
    """Join ``lines`` as ``• ...`` bullet lines, at most ``limit`` of them plus ``… und N weitere``.

    Args:
        lines: The entries in display order (already sorted by the caller).
        limit: How many entries are shown before the rest is summed up in
            one ``… und N weitere`` line; values below 1 count as 1.

    Returns:
        The lines joined with newlines; ``""`` for no lines.

    The only place that caps a list in a dialog text of the GUI layer (each
    caller passes its own ``limit``). Outside it: the core's catalog
    validation (`blattwerk_catalog`, may not import the GUI) and the overview's
    "erste Meldung (N weitere)" summary, which is no list.
    """
    limit = max(1, limit)
    shown = [f"• {line}" for line in lines[:limit]]
    if len(lines) > limit:
        shown.append(f"… und {len(lines) - limit} weitere")
    return "\n".join(shown)
