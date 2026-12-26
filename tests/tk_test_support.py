"""Shared helpers for real-Tk tests against Korrektor's `MainWindow` (synthetic data only).

Used together with the session-scoped ``korrektor_window`` fixture from
`conftest.py`. Key events go to the *focused* widget, so tests that send
key events take the OS focus and are opt-in via ``TK_FOCUS_TESTS=1``
(`FOCUS_ONLY`), the same convention as in bw-gui.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import fitz
import pytest

FOCUS_ONLY = pytest.mark.skipif(
    os.environ.get("TK_FOCUS_TESTS") != "1",
    reason="sends key events to the focused widget; run with TK_FOCUS_TESTS=1",
)


def build_pdf(path: Path, pages: int, tag: str, *, locked: bool = False) -> Path:
    """Write an A4 PDF whose pages contain the text ``"{tag} {n}"`` (optionally password-protected)."""
    document = fitz.open()
    for index in range(pages):
        document.new_page(width=595, height=842).insert_text((50, 80), f"{tag} {index + 1}", fontsize=30)
    if locked:
        document.save(path, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="x", owner_pw="y")
    else:
        document.save(path)
    document.close()
    return path


def pdf_texts(path: Path) -> list[str]:
    """Return the stripped text of every page of ``path``."""
    document = fitz.open(path)
    try:
        return [document.load_page(index).get_text().strip() for index in range(document.page_count)]
    finally:
        document.close()


def settle(window, ms: int = 80) -> None:
    """Process Tk events for ``ms`` milliseconds so debounced ``after`` callbacks can run."""
    deadline = time.monotonic() + ms / 1000
    while time.monotonic() < deadline:
        window.update()
        time.sleep(0.005)
    window.update()


ALT = 0x20000  # Tk's Alt bit on Windows (bw-gui `modifiers_from_event`)


def draw_box(window, start: tuple[int, int], end: tuple[int, int], *, state: int = 0) -> None:
    """Drag on the reading canvas from ``start`` to ``end`` (canvas pixels); ``state`` = held modifiers, e.g. ``ALT``.

    The release is held back in case the mouse only dropped out
    (``bind_drag(resume_within=...)``); the window losing the focus ends that wait.
    """
    canvas = window._reading_canvas
    canvas.event_generate("<ButtonPress-1>", x=start[0], y=start[1], state=state)
    canvas.event_generate("<B1-Motion>", x=end[0], y=end[1])
    canvas.event_generate("<ButtonRelease-1>", x=end[0], y=end[1])
    canvas.winfo_toplevel().event_generate("<FocusOut>")
    settle(window)


def click_at(window, x: int, y: int) -> None:
    """Move onto ``(x, y)`` (Tk picks the "current" item on motion) and click there."""
    canvas = window._reading_canvas
    canvas.event_generate("<Motion>", x=x, y=y)
    canvas.event_generate("<ButtonPress-1>", x=x, y=y)
    canvas.event_generate("<ButtonRelease-1>", x=x, y=y)
    settle(window)
