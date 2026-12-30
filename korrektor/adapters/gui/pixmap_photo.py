"""Rendered page pictures as Tk images: one place for the PPM hand-over.

Every preview in the Korrektor draws a PyMuPDF pixmap (or ready-made PPM
bytes) on a Tk canvas or label. Tk reads PPM directly, so the pictures pass
as ``PhotoImage(data=…, format="ppm")``. These two helpers are the only
place that knows that encoding; the callers only say *which* picture goes
to *which* widget.

The module does not import PyMuPDF: a pixmap is anything with
``tobytes("ppm")``, so importing this module stays cheap (no ``fitz`` at
window build time).
"""

from __future__ import annotations

from typing import Any, Protocol

from bw_gui.runtime import ui


class PpmSource(Protocol):
    """A picture that can encode itself as PPM (e.g. ``fitz.Pixmap``)."""

    def tobytes(self, output: str) -> bytes:  # pragma: no cover - protocol
        """Return the picture encoded in ``output`` format (here ``"ppm"``)."""
        ...


def photo_from_ppm(master: Any, data: bytes) -> Any:
    """Return a Tk image of ready-made PPM ``data``, owned by ``master``.

    Args:
        master: The widget (or root) the image belongs to. Tk images live in
            the interpreter of their master; passing the widget that shows
            the picture keeps it valid in an embedded module, too.
        data: The picture as PPM bytes (header ``P6`` plus pixels).

    Returns:
        A ``PhotoImage``. The caller must keep a reference to it as long as
        it is shown; Tk drops an image whose last Python reference is gone.
    """
    return ui.PhotoImage(master=master, data=data, format="ppm")


def photo_from_pixmap(master: Any, pixmap: PpmSource) -> Any:
    """Return a Tk image of ``pixmap`` (a rendered page), owned by ``master``.

    Args:
        master: The widget (or root) the image belongs to, see
            :func:`photo_from_ppm`.
        pixmap: A rendered picture with ``tobytes("ppm")``, usually a
            ``fitz.Pixmap`` without alpha (Tk's PPM reader has no alpha).

    Returns:
        A ``PhotoImage``; keep a reference while it is shown.
    """
    return photo_from_ppm(master, pixmap.tobytes("ppm"))
