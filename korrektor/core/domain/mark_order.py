"""Which mark lies on which (pure): the PDF, the preview and a click all follow this one order."""

from __future__ import annotations

from collections.abc import Iterable

from korrektor.core.domain.mark_symbols import is_highlight
from korrektor.core.domain.models import PdfAnnotation


def bottom_to_top(annotations: Iterable[PdfAnnotation]) -> list[PdfAnnotation]:
    """Highlighters first, so they never cover another mark; otherwise the order in which they were given."""
    return sorted(annotations, key=lambda mark: not is_highlight(mark.annotation_type, mark.content))
