"""Domain models per student: the student's PDF, per-task completion, placed correction marks."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from korrektor.core.domain.mark_colors import DEFAULT_MARK_COLOR
from korrektor.core.domain.mark_geometry import MarkGeometry, geometry_for, geometry_from_dict
from korrektor.core.domain.mark_kinds import MarkKind


@dataclass(slots=True)
class PersonTaskCompletion:
    """"Fertig" for one person on one (sub)task (schema v2; was per region before).

    ``task_code`` references `ExamProject.tasks` (canonical upper case).
    While finished, the person's points for that task are locked in the
    correction view. Schema-v1 completions per region were migrated to one
    entry per task of that region (`korrektor/core/domain/schema_migration.py`).
    """

    student_id: str
    task_code: str
    is_finished: bool = True

    def to_dict(self) -> dict[str, Any]:
        """Dict for ``person_task_completions``."""
        return {"student_id": self.student_id, "task_code": self.task_code, "is_finished": self.is_finished}

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "PersonTaskCompletion":
        """Parse one entry; the task code is canonicalised to upper case."""
        return cls(
            student_id=str(raw.get("student_id", "")).strip(),
            task_code=str(raw.get("task_code", "")).strip().upper(),
            is_finished=bool(raw.get("is_finished", True)),
        )


LIVE_POINTS = "points"
LIVE_PERCENT = "percent"
LIVE_GRADE = "grade"
_LIVE_KINDS = (LIVE_POINTS, LIVE_PERCENT, LIVE_GRADE)


@dataclass(frozen=True, slots=True)
class LiveValue:
    """Where the text of a Punkte-/Prozent-/Noten-Superposition mark comes from.

    The mark's ``content`` is only the last computed text; preview and "Alle
    PDFs überschreiben" recompute it from this source and the current points
    (`korrektor/core/domain/live_text.py`). ``task_codes`` empty = the whole exam;
    a grade always uses the whole exam. ``show_max`` = points as "7/10".
    """

    kind: str
    task_codes: tuple[str, ...] = ()
    show_max: bool = False

    def to_dict(self) -> dict[str, Any]:
        """JSON form inside ``PdfAnnotation.live_value``."""
        return {"kind": self.kind, "task_codes": list(self.task_codes), "show_max": self.show_max}

    @classmethod
    def from_dict(cls, raw: Any) -> "LiveValue | None":
        """Parse the JSON form; ``None`` for a missing or unknown source (the mark then stays plain text)."""
        if not isinstance(raw, dict) or raw.get("kind") not in _LIVE_KINDS:
            return None
        codes = tuple(str(code).strip().upper() for code in raw.get("task_codes", []) if str(code).strip())
        return cls(kind=str(raw["kind"]), task_codes=codes, show_max=bool(raw.get("show_max", False)))


@dataclass(slots=True)
class PdfAnnotation:
    """One placed correction mark/comment on a student's PDF page.

    `region_id` references `RegionAssignment.region_id` — the region's
    stable technical identity, used to resolve the annotation's clip box
    (see `MainWindow._resolve_annotation_clip_box`). It is not the
    (renameable, potentially reused) `assigned_area_codes` display label.
    `task_code` is a `TaskDefinition.code` and is unrelated to region
    identity; it is never rewritten by region relabeling.

    ``annotation_type`` is a `MarkKind`. ``font_size`` is the size of the mark and, for
    drawn shapes, their line width; ``geometry`` is the extent some marks have besides it
    (`mark_geometry`): always there for lines, boxes and freehand strokes, ``None`` for
    everything else. In JSON the key is missing if there is none, so the
    fingerprint of older marks (`pdf_mark_fingerprint`) stays the same.

    ``text_paper`` (missing in JSON = ``False``): a text lies on a light background.

    ``text_font`` (missing in JSON = empty): key of a text's font; empty is the font all texts
    had before one could choose, so they and their fingerprints stay as they are.

    Orientation is ``rotation_deg`` (counter-clockwise, any angle in [0, 360)) plus ``mirrored``:
    the mark is drawn mirrored horizontally first (if ``mirrored``), then rotated
    (see ``korrektor/core/domain/mark_transform.py``). ``mirrored`` is optional in JSON
    (missing = ``False``), so older exam files load unchanged.

    ``live_value`` (optional in JSON, missing = ``None``) marks a
    Superposition text whose ``content`` is recomputed from the current
    points (`LiveValue`); ``None`` = fixed content.

    ``page_level`` (optional in JSON, missing = ``False``) marks a *Seitenmarke*
    of Korrektur-Schritt 2 ("Ergebnisse eintragen"): it belongs to the whole page,
    not to a region, so ``region_id`` and ``task_code`` stay empty and its
    bounds are the page (`korrektor/core/domain/mark_bounds.py`). An empty
    ``region_id`` alone is *not* that flag - it means a legacy mark whose region
    is resolved by position.
    """

    annotation_id: str
    student_pdf: str
    page_number: int
    annotation_type: str
    content: str
    color_hex: str
    x: float
    y: float
    task_code: str = ""
    region_id: str = ""
    font_size: float = 20.0
    rotation_deg: float = 0.0
    sync_group_id: str = ""
    position_detached: bool = False
    mirrored: bool = False
    live_value: LiveValue | None = None
    page_level: bool = False
    geometry: MarkGeometry | None = None
    text_paper: bool = False
    text_font: str = ""

    def __post_init__(self) -> None:
        """Give the mark the geometry its kind and symbol have (`mark_geometry.geometry_for`)."""
        self.geometry = geometry_for(self.annotation_type, self.content, self.font_size, self.geometry)

    @property
    def is_free_text(self) -> bool:
        """True for a text somebody typed, which may therefore name a person (a value inserted by Korrektor does not)."""
        return self.annotation_type == MarkKind.TEXT and self.live_value is None

    @property
    def is_handwriting(self) -> bool:
        """True for a freehand stroke: it may be part of a name too, and unlike in a text nobody can replace it."""
        return self.annotation_type == MarkKind.INK

    def to_dict(self) -> dict[str, Any]:
        """JSON form; the keys added later (geometry, text_paper, text_font) only where they say something."""
        extras: dict[str, Any] = {}
        if self.geometry is not None:
            extras["geometry"] = self.geometry.to_dict()
        if self.text_paper:
            extras["text_paper"] = True
        if self.text_font:
            extras["text_font"] = self.text_font
        return {
            **extras,
            "annotation_id": self.annotation_id,
            "student_pdf": self.student_pdf,
            "page_number": self.page_number,
            "annotation_type": self.annotation_type,
            "content": self.content,
            "color_hex": self.color_hex,
            "x": self.x,
            "y": self.y,
            "task_code": self.task_code,
            "region_id": self.region_id,
            "font_size": self.font_size,
            "rotation_deg": self.rotation_deg,
            "sync_group_id": self.sync_group_id,
            "position_detached": self.position_detached,
            "mirrored": self.mirrored,
            "live_value": self.live_value.to_dict() if self.live_value is not None else None,
            "page_level": self.page_level,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "PdfAnnotation":
        """Parse one mark; missing keys get the values they had before they existed."""
        return cls(
            annotation_id=str(raw.get("annotation_id", "")).strip(),
            student_pdf=str(raw.get("student_pdf", "")).strip(),
            page_number=int(raw.get("page_number", 1)),
            annotation_type=str(raw.get("annotation_type", "")).strip().lower() or MarkKind.SYMBOL.value,
            content=str(raw.get("content", "")).strip(),
            color_hex=str(raw.get("color_hex", "")).strip() or DEFAULT_MARK_COLOR,
            x=float(raw.get("x", 0.0)),
            y=float(raw.get("y", 0.0)),
            task_code=str(raw.get("task_code", "")).strip().upper(),
            region_id=str(raw.get("region_id", "")).strip(),
            font_size=float(raw.get("font_size", 20.0)),
            rotation_deg=float(raw.get("rotation_deg", 0.0)),
            sync_group_id=str(raw.get("sync_group_id", "")).strip(),
            position_detached=bool(raw.get("position_detached", False)),
            mirrored=bool(raw.get("mirrored", False)),
            live_value=LiveValue.from_dict(raw.get("live_value")),
            page_level=bool(raw.get("page_level", False)),
            geometry=geometry_from_dict(raw.get("geometry")),
            text_paper=bool(raw.get("text_paper", False)),
            text_font=str(raw.get("text_font", "")).strip(),
        )


@dataclass(slots=True)
class StudentExam:
    """One student's PDF in an exam.

    Legacy contract: the former ``extra_pages`` attribute no longer exists. Extra pages are
    always *computed* (`korrektor.core.domain.page_coverage`: pages without a template region),
    so there is exactly one truth. ``from_dict`` ignores an old ``extra_pages`` key and
    ``to_dict`` no longer writes it - it disappears from a file on the next save.

    Page numbers (binding for the whole program): every ``page_number`` in the exam
    data is a **Platz** (1-based place in the exam), the same for all persons - never
    an index into the PDF. A page missing from the scan is a place listed in
    ``missing_pages``; the PDF holds only real pages. Only `pdf_page` translates a
    place into the PDF's page number (used by `infrastructure/pdf/student_page.py`).
    """

    student_id: str
    display_name: str
    pdf_filename: str
    pdf_page_count: int
    """Real pages of the student's PDF (JSON key ``page_count``); the number of places is `place_count`."""
    stats_report_appended: bool = False
    """Whether the Auswertungs-Statistikseite is currently appended as the last page of `pdf_filename`.

    Does **not** count towards `pdf_page_count` - that field bounds the exam's
    real Standardseiten (used for Bereichs-/Namenserfassungs-Navigation
    across the Reading/Naming/Region-Editor views), and an appended
    Statistikseite is not one. This flag alone is not treated as proof of
    the PDF's actual physical state - see
    `korrektor/infrastructure/pdf/pdf_document_writer.py`'s marker mechanism,
    which the append/remove controller cross-checks this flag against
    before ever mutating the file.
    """
    missing_pages: tuple[int, ...] = ()
    """Places without a page in the scan, ascending (checked by `validation.validate_regions`)."""
    added_pages: tuple[int, ...] = ()
    """Places whose page came later, with the last Nachscan or from another person's Abgabe, ascending. Only this fact; whether such a page still counts as
    new says `page_origin.new_places`. Empty in an exam nothing was added to."""
    person_id: str = ""
    """The person in Kartograph's register; empty while unknown. Korrektor itself never guesses it from the name."""

    @property
    def place_count(self) -> int:
        """Number of places: real pages plus known missing ones (the last place this person has)."""
        return self.pdf_page_count + len(self.missing_pages)

    def has_page(self, page_number: int) -> bool:
        """Whether the scan contains the page at place ``page_number``."""
        return 1 <= page_number <= self.place_count and page_number not in self.missing_pages

    def pages(self) -> list[int]:
        """The places that have a real page, ascending (``pages()[k]`` is the PDF's page ``k + 1``)."""
        return [page for page in range(1, self.place_count + 1) if page not in self.missing_pages]

    def nearest_page(self, page_number: int, direction: int = -1) -> int:
        """The real page at ``page_number``, else the next one in ``direction`` (-1/+1), else the nearest of all.

        For turning pages and page picks: missing places are passed over and the
        ends are kept. 1 for a person without any page.
        """
        pages = self.pages()
        ahead = [page for page in pages if (page - page_number) * direction >= 0]
        return min(ahead or pages, key=lambda page: abs(page - page_number), default=1)

    def pdf_page(self, page_number: int) -> int:
        """1-based page number inside the PDF for place ``page_number``.

        Raises:
            ValueError: no page there; the German text is meant for the user
                ("Seite 2 fehlt im Scan" or "hat keine Seite 9").
        """
        if page_number in self.missing_pages:
            raise ValueError(f"{self.display_name}: Seite {page_number} fehlt im Scan")
        if not 1 <= page_number <= self.place_count:
            raise ValueError(f"{self.display_name} hat keine Seite {page_number}")
        return page_number - sum(1 for missing in self.missing_pages if missing < page_number)

    def to_dict(self) -> dict[str, Any]:
        return {
            "student_id": self.student_id,
            "display_name": self.display_name,
            "pdf_filename": self.pdf_filename,
            "page_count": self.pdf_page_count,
            "stats_report_appended": self.stats_report_appended,
            "missing_pages": list(self.missing_pages),
            "added_pages": list(self.added_pages),
            "person_id": self.person_id,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "StudentExam":
        return cls(
            student_id=str(raw.get("student_id", "")).strip(),
            display_name=str(raw.get("display_name", "")).strip(),
            pdf_filename=str(raw.get("pdf_filename", "")).strip(),
            pdf_page_count=int(raw.get("page_count", 0)),
            stats_report_appended=bool(raw.get("stats_report_appended", False)),
            missing_pages=tuple(sorted(int(page) for page in raw.get("missing_pages") or [])),
            added_pages=tuple(sorted(int(page) for page in raw.get("added_pages") or [])),
            person_id=str(raw.get("person_id") or "").strip(),
        )
