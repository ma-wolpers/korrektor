"""German texts of the Scan-Werkstatt: key line (built from the bindings) and page-list rows (Tk-free, unit-tested).

The keys are never written as text: every group names the intents whose
keys it shows, and the caller resolves them from the runtime registry
(`KeybindingRegistry.shortcut_for_intent`, the same source as menus and
tooltips). So the line always shows the keys that are really bound.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

from korrektor.adapters.gui.page_origin_texts import NEW_TEXT
from korrektor.adapters.gui.ui_intents import UiIntent
from korrektor.core.domain.models import StudentExam
from korrektor.core.domain.page_remap import MovedPage
from korrektor.core.domain.scan_page_order import NOTE_BLANK, MissingPage
from korrektor.infrastructure.pdf.page_editing import PageEdit
from bw_gui.contracts.key_spec import KeySpec
from bw_gui.shortcuts import humanize_key_group

SCAN_KEY_GROUPS: tuple[tuple[tuple[str, ...], str], ...] = (
    ((UiIntent.DETAIL_NAVIGATE_LEFT, UiIntent.DETAIL_NAVIGATE_RIGHT), "Person"),
    ((UiIntent.DETAIL_NAVIGATE_UP, UiIntent.DETAIL_NAVIGATE_DOWN), "Seite"),
    ((UiIntent.DETAIL_NAVIGATE_CTRL_UP, UiIntent.DETAIL_NAVIGATE_CTRL_DOWN), "umsortieren"),
    ((UiIntent.DETAIL_DELETE,), "löschen"),
    ((UiIntent.SCAN_INSERT_MISSING,), "fehlende Seite"),
    ((UiIntent.SCAN_ROTATE_CCW, UiIntent.SCAN_ROTATE_CW), "drehen"),
    ((UiIntent.SCAN_ROTATE_90_CCW, UiIntent.SCAN_ROTATE_90_CW), "90°"),
    ((UiIntent.SCAN_SHIFT_LEFT, UiIntent.SCAN_SHIFT_RIGHT, UiIntent.SCAN_SHIFT_UP, UiIntent.SCAN_SHIFT_DOWN), "verschieben"),
    ((UiIntent.SCAN_RESET_POSITION,), "Urposition"),
    ((UiIntent.SCAN_SUPERPAGE_TOGGLE,), "Superseite"),
    ((UiIntent.GLOBAL_UNDO, UiIntent.GLOBAL_REDO), "rückgängig/wiederholen"),
    ((UiIntent.CORRECTION_ZOOM_IN, UiIntent.CORRECTION_ZOOM_OUT, UiIntent.CORRECTION_ZOOM_RESET), "Zoom"),
)
"""Which intents' keys the line shows, in order, with their action word."""

_POINTER_HELP = "Mausrad: scrollen · Klick: Fadenkreuz"


def scan_key_help_text(shortcut_for_intent: Callable[[str], KeySpec | None]) -> str:
    """Key line, e.g. ``"Links/Rechts: Person · … · Strg++/-/0: Zoom · Mausrad: scrollen · Klick: Fadenkreuz"``.

    A group whose intents are all unbound is left out; mouse actions (no
    key binding) close the line as fixed text.
    """
    parts = []
    for intents, action in SCAN_KEY_GROUPS:
        keys = humanize_key_group([shortcut_for_intent(intent) for intent in intents])
        if keys:
            parts.append(f"{keys}: {action}")
    return " · ".join([*parts, _POINTER_HELP])


POINTS_PER_CM = 72.0 / 2.54

PAGE_LIST_COLUMNS: tuple[tuple[str, str, int], ...] = (
    ("pos", "Pos.", 36),
    ("orig", "Orig.", 44),
    ("slot", "GS", 32),
    ("rot", "Drehung", 56),
    ("shift", "Versch. cm", 70),
    ("status", "Status", 110),
)
"""Page list of the Scan-Werkstatt: column id, heading, width (``GS`` = Grundseite of the Auto-Justierung)."""


def format_cm(points: float) -> str:
    """Shift in points -> field text in cm with decimal comma ("0,5", "12,25", "0")."""
    return f"{round(points / POINTS_PER_CM, 2) + 0.0:g}".replace(".", ",")


def scale_text(edit: PageEdit) -> str:
    """The scale of a page as the Scan-Werkstatt shows it, e.g. "Größe 103 %"; "" when unscaled.

    Only the Auto-Justierung with the printed Blattwerk exam scales a page
    (it enlarges a shrunk print back to the template's size); there is no
    field for it, so this text is the only place the user sees it.
    """
    return f"Größe {edit.scale * 100:.0f} %" if edit.is_scaled else ""


def copy_text(kept_label: str) -> str:
    """Why a page is proposed for deletion: it is a second scan of the page ``kept_label``; "" if it is none."""
    return f"Dopplung von {kept_label}" if kept_label else ""


def page_row(
    position: int, original: MissingPage | int | str, edit: PageEdit, slot: int | None, note: str, *, from_backup: bool = False,
    copy_of: str = "", new: bool = False, owner: str = "",
) -> tuple[object, ...]:
    """Values of one page-list row, in `PAGE_LIST_COLUMNS` order.

    Status joins the pending state ("gelöscht"/"geändert") and the
    Auto-Justierung hint ("unsicher", "keine Grundseite", ...), e.g.
    "geändert · unsicher"; a white page's "leer" is already said by "gelöscht".
    A gap has no original number and nothing to turn: "fehlt im Scan".
    ``original`` is the label of a real page (`PdfEditState.page_label`); a page
    brought back from a backup says "aus Original". ``copy_of``: label of the page this one is a
    second scan of ("gelöscht · Dopplung von 3"). ``new``: came with the last Nachscan ("● neu · geändert").
    ``owner``: the person who handed the page over ("von Anna").
    """
    if isinstance(original, MissingPage):
        return (position, "–", "" if slot is None else slot, "", "", "gelöscht" if edit.deleted else "fehlt im Scan")
    state = "gelöscht" if edit.deleted else ("geändert" if edit.changes_geometry else "")
    hint = "" if edit.deleted and note == NOTE_BLANK else note
    shift = f"{edit.offset_x_pt / POINTS_PER_CM:+.1f}/{edit.offset_y_pt / POINTS_PER_CM:+.1f}" if edit.is_shifted else ""
    status = " · ".join(part for part in (NEW_TEXT if new else "", "aus Original" if from_backup else "", f"von {owner}" if owner else "", state, scale_text(edit), copy_text(copy_of), hint) if part)
    return (position, original, "" if slot is None else slot, f"{edit.rotation_deg:g}°", shift, status)


MOVE_PROBLEM_TEXTS: dict[str, str] = {
    "extra_behind": "Klausurseiten stehen immer vor den anderen Seiten. Gehört eine Seite dazu, wähle bei „Grundseite“ ihre Nummer.",
    "no_target": "Superseite: nicht verschoben - nicht jede Person hat die Zielposition",
    "mixed_slots": "Superseite: nicht verschoben - hier liegen verschiedene Grundseiten übereinander, bitte in der Einzelseite umsortieren",
}
"""Status text per `scan_workshop_session_slots.MoveProblem`; in the single page only for "extra_behind" (at the end it just stops)."""


def slot_scope_text(number: int, persons: int) -> str:
    """Info line part for a Grundseite: which one, and how many persons an edit changes ("GS 2 · gilt für 28 Personen").

    ``persons`` is 0 for a locked person (nothing can be edited): then only the number.
    """
    if not persons:
        return f"GS {number}"
    return f"GS {number} · gilt für {persons} Person{'' if persons == 1 else 'en'}"


NO_SLOT_KEY = 0
"""Key of the entry "keine" in the Grundseite selection (Grundseiten ids start at 1)."""


def slot_choices(slot_order: Sequence[int]) -> list[tuple[int, str]]:
    """Entries ``(id, label)`` of the Grundseite selection: "keine", then the current numbers in order."""
    return [(NO_SLOT_KEY, "keine"), *((slot, str(number)) for number, slot in enumerate(slot_order, start=1))]


def missing_page_text(position: int, *, for_everyone: bool = False) -> str:
    """What the preview shows instead of a page that is not in the scan."""
    return f"Seite {position} fehlt {'in allen Scans' if for_everyone else 'im Scan'}"


def slot_assigned_text(number: int | None, displaced_page: MissingPage | str | None) -> str:
    """Status text after the user changed a page's Grundseite; names the page (label) of this person that lost it, or the filled gap."""
    if number is None:
        return "Seite gehört zu keiner Grundseite mehr und steht jetzt hinter den Klausurseiten; an ihrer Stelle ist eine Lücke"
    text = f"Seite gehört jetzt zu Grundseite {number}"
    if isinstance(displaced_page, MissingPage):
        return f"{text} und füllt dort die Lücke"
    return text if displaced_page is None else f"{text}; die bisherige (Original {displaced_page}) steht jetzt hinter den Klausurseiten"


def moved_score_lines(
    students: Sequence[StudentExam], moved: Mapping[str, tuple[MovedPage, ...]], scores: Mapping[str, Mapping[str, float]]
) -> list[str]:
    """``"Anna: Seite 2 wird Seite 3 (Aufgabe 2A)"`` for every moved page whose tasks already have points of that person."""
    lines = []
    for student in students:
        scored = {code.upper() for code in scores.get(student.student_id, {})}
        pages = [page.text() for page in moved.get(student.student_id, ()) if scored & set(page.task_codes)]
        if pages:
            lines.append(f"{student.display_name}: {', '.join(pages)}")
    return lines


def _common(values: list, fmt) -> str:
    """Formatted value if all are equal, "versch." if not, "" for none."""
    distinct = set(values)
    if not distinct:
        return ""
    return fmt(distinct.pop()) if len(distinct) == 1 else "versch."


def superpage_row(
    position: int, edits: list[PageEdit], slots: list[int | None], notes: list[str], missing: int = 0, new: int = 0
) -> tuple[object, ...]:
    """Values of one Superseite page-list row (one row per position), in `PAGE_LIST_COLUMNS` order.

    "Orig." shows how many persons have this position; GS/Drehung/Versch.
    show the common value or "versch."; Status counts new, missing (gaps),
    deleted and changed pages and the review hints, e.g. "2 fehlen · 1 unsicher".
    """
    deleted = sum(edit.deleted for edit in edits)
    changed = sum(not edit.deleted and edit.changes_geometry for edit in edits)
    hints: dict[str, int] = {}
    for note, edit in zip(notes, edits):
        if note and not (edit.deleted and note == NOTE_BLANK):
            hints[note] = hints.get(note, 0) + 1
    parts = [f"{new} neu" if new else "", f"{missing} {'fehlt' if missing == 1 else 'fehlen'}" if missing else "", f"{deleted} gelöscht" if deleted else "", f"{changed} geändert" if changed else ""]
    parts += [f"{count} {note}" for note, count in hints.items()]
    shifts = [(round(edit.offset_x_pt / POINTS_PER_CM, 1), round(edit.offset_y_pt / POINTS_PER_CM, 1)) for edit in edits]
    return (
        position,
        f"{len(edits)}×",
        _common([slot for slot in slots if slot is not None], str) if any(slot is not None for slot in slots) else "",
        _common([round(edit.rotation_deg, 1) for edit in edits], lambda value: f"{value:g}°"),
        _common(shifts, lambda value: f"{value[0]:+.1f}/{value[1]:+.1f}" if value != (0.0, 0.0) else ""),
        " · ".join(part for part in parts if part),
    )
