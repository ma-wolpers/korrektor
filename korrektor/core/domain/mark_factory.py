"""Making correction marks: a new one and a copy (pure, the only two ways to get an id)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any
from uuid import uuid4

from korrektor.core.domain.mark_kinds import MarkKind
from korrektor.core.domain.mark_symbols import default_rotation_deg
from korrektor.core.domain.models import PdfAnnotation


def _new_id() -> str:
    """A fresh ``annotation_id``."""
    return f"ann-{uuid4().hex[:12]}"


def new_mark(kind: MarkKind, content: str, **fields: Any) -> PdfAnnotation:
    """A new mark; a symbol gets its standard angle, and every mark its geometry (`PdfAnnotation`).

    Args:
        kind: What it is.
        content: Symbol identity or text; empty for a freehand stroke.
        **fields: The other fields of `PdfAnnotation` (page, place, colour, size …).
            ``student_pdf`` may be left out for a mark that is only copied to persons.
    """
    rotation = default_rotation_deg(content) if kind is MarkKind.SYMBOL else 0.0
    return PdfAnnotation(
        **{"annotation_id": _new_id(), "student_pdf": "", "rotation_deg": rotation, **fields},
        annotation_type=kind.value, content=content,
    )


def clone_mark(base: PdfAnnotation, **changes: Any) -> PdfAnnotation:
    """A copy of ``base`` with its own id; every field not named in ``changes`` is kept, also ones added later.

    The copy belongs to no sync group unless ``changes`` says so.
    """
    return replace(base, **{"annotation_id": _new_id(), "sync_group_id": "", "position_detached": False, **changes})
