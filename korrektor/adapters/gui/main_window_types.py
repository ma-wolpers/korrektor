from __future__ import annotations

from dataclasses import dataclass

from korrektor.core.domain.mark_regions import SuggestedRegion
from korrektor.core.domain.models import TaskDefinition


DraftPlace = tuple[str, int, tuple[float, float, float, float]]
"""Where a draft lies: ``(student_pdf, page_number, box)``."""


@dataclass(slots=True)
class DraftRegion:
    """A box drawn in the Zuschnitt whose tasks are not saved yet (window memory only, see `zuschnitt_drafts`).

    ``student_pdf`` is ``""`` for a Superseiten draft. ``typed_text`` is the
    task editor's text while the draft was selected, unparsed: the window
    mirrors every change of the editor into it
    (`MainWindowZuschnittDraftsMixin._remember_draft_text`), so a rejected or
    not yet committed input comes back when the draft is selected again.
    ``suggestion`` is what "Aufgaben erkennen" suggested here, ``None`` for a
    frame drawn by hand (`zuschnitt_suggestions`).
    """

    draft_id: str
    student_pdf: str
    page_number: int
    box: tuple[float, float, float, float]
    area_codes: list[str]
    typed_text: str = ""
    suggestion: SuggestedRegion | None = None

    @property
    def unconfirmed(self) -> bool:
        """Still exactly as suggested, text and place: the teacher has not said yes to it."""
        return self.suggestion is not None and self.typed_text == self.suggestion.text and self.box == self.suggestion.box

    @property
    def place(self) -> DraftPlace:
        """The part of a draft that undo/redo restores; ``typed_text`` stays as it is."""
        return self.student_pdf, self.page_number, self.box


@dataclass(slots=True)
class CorrectionTemplate:
    """One region as used by Korrekturmodus.

    `region_id` is the stable technical identity (matches
    `RegionAssignment.region_id`) and is the key used in
    `MainWindow._correction_templates`. `area_code` is only the current
    human-visible label for that region — used for the Bereich-Auswahl UI
    and status text, never as a lookup key.
    """

    region_id: str
    area_code: str
    page_number: int
    box: tuple[float, float, float, float]
    tasks: list[TaskDefinition]


@dataclass(slots=True)
class CorrectionSegment:
    """One region crop on the correction canvas (several are stacked for a task spanning regions).

    ``clip_box`` is the PDF-point rectangle that was rendered, ``scale`` the
    pixels per point and ``y_offset`` the canvas y of the image's top edge;
    ``height`` is the image height in pixels. Canvas <-> PDF conversion of a
    point always goes through exactly one segment (see
    `MainWindowCorrectionSegmentsMixin`). ``region_id`` is empty for a
    full-page Supersymbol preview without a region and for the page of
    Korrektur-Schritt 2. ``holds_page_marks`` is set only for that page: it
    shows the Seitenmarken (``PdfAnnotation.page_level``) and nothing else, and
    region segments never show them.
    """

    region_id: str
    page_number: int
    clip_box: tuple[float, float, float, float]
    scale: float
    y_offset: float
    height: float
    is_single_page: bool = False
    holds_page_marks: bool = False
