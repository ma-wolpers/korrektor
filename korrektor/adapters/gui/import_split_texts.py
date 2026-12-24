"""German user-facing texts of the PDF import wizard (presentation only, Tk-free and unit-tested).

Kept out of the domain on purpose: these functions produce concrete UI
wording ("Seiten 2-6 und 13-19"), not import rules. All page numbers are
1-indexed pages of the (merged) import document, as everywhere in the
import flow.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from korrektor.adapters.gui.listing_texts import bullet_listing
from korrektor.core.domain.exam_import_plan import ExamImportPlan
from korrektor.core.domain.models import StudentExam
from korrektor.core.domain.pdf_split_groups import MAX_GROUPS, GroupedSplitPlan, GroupNameProblem
from korrektor.core.domain.pdf_split_naming import SplitFilePlan, SplitSection
from korrektor.infrastructure.pdf.pdf_merger import MergedSourceSpan
from korrektor.infrastructure.pdf.pdf_sources import PdfSourceProblem
from bw_gui.contracts.key_spec import KeySpec
from bw_gui.shortcuts import humanize_key_group, humanize_shortcut

ALREADY_RUNNING_TEXT = "Es läuft bereits ein PDF-Import. Bitte erst abschließen oder schließen."
_MAX_LISTED = 12


def key_help_text(
    *,
    page: tuple[KeySpec, KeySpec],
    mark: KeySpec,
    unmark: KeySpec,
    scroll: tuple[KeySpec, KeySpec],
    scroll_page: tuple[KeySpec, KeySpec],
) -> str:
    """Key line of the wizard, built from the bound ``KeySpec`` constants (never written as text).

    Key pairs go through bw-gui's `humanize_key_group` (one rule for every key line).
    Example: ``"Links/Rechts: Seite · Enter: hier aufteilen · Shift+Enter: zurücknehmen ·
    Hoch/Runter, Bild auf/Bild ab: Vorschau"``.
    """
    return (
        f"{humanize_key_group(page)}: Seite · {humanize_shortcut(mark)}: hier aufteilen · "
        f"{humanize_shortcut(unmark)}: zurücknehmen · {humanize_key_group(scroll)}, {humanize_key_group(scroll_page)}: Vorschau"
    )


def already_split_text(unmark: KeySpec) -> str:
    """Note after Enter on a page that already starts an Abgabe: names the key that undoes the split.

    Args:
        unmark: The bound undo key; its name is taken from the binding, never written as text.

    Example: ``"Hier beginnt bereits eine Abgabe – Shift+Enter nimmt sie zurück."``.
    """
    return f"Hier beginnt bereits eine Abgabe – {humanize_shortcut(unmark)} nimmt sie zurück."


def format_range(start: int, end: int) -> str:
    """``(4, 7)`` -> ``"4-7"``, ``(9, 9)`` -> ``"9"``."""
    return str(start) if start == end else f"{start}-{end}"


def format_page_ranges(ranges: Sequence[tuple[int, int]]) -> str:
    """Join ranges into German prose: ``"Seite 9"``, ``"Seiten 2-6 und 13-19"``, ``"Seiten 1-2, 5 und 9-10"``."""
    parts = [format_range(start, end) for start, end in ranges]
    if not parts:
        return ""
    is_single_page = len(ranges) == 1 and ranges[0][0] == ranges[0][1]
    prefix = "Seite" if is_single_page else "Seiten"
    if len(parts) == 1:
        return f"{prefix} {parts[0]}"
    return f"{prefix} {', '.join(parts[:-1])} und {parts[-1]}"


def section_label(section: SplitSection) -> str:
    """Short label of a section, e.g. ``"S. 4-7"``."""
    return f"S. {format_range(section.start_page, section.end_page)}"


def name_caption(section: SplitSection) -> str:
    """Caption in front of the name field, e.g. ``"Name (Abgabe S. 4-7):"``."""
    return f"Name (Abgabe {section_label(section)}):"


def origin_text(page: int, page_count: int, span: MergedSourceSpan | None, *, multiple_sources: bool) -> str:
    """Header line: ``"Seite 5/40"``, with several sources ``"Seite 5/40 · aus scan_02.pdf, S. 3/20"``."""
    text = f"Seite {page}/{page_count}"
    if multiple_sources and span is not None:
        text += f" · aus {span.path.name}, S. {span.local_page(page)}/{span.page_count}"
    return text


def duplicate_hint(other_sections: Sequence[SplitSection]) -> str:
    """Live hint while typing a name that other sections already use (single line on purpose)."""
    ranges = [(section.start_page, section.end_page) for section in other_sections]
    return f"⚠ Diesen Namen gibt es schon ({format_page_ranges(ranges)}) – wird beim Aufteilen zusammengeführt"


def invalid_name_hint() -> str:
    """Live hint for a name that sanitizes to no valid filename."""
    return "⚠ Ergibt keinen gültigen Dateinamen – bitte ändern, sonst lässt sich nicht aufteilen"


def existing_person_hint(persons: Sequence[StudentExam]) -> str:
    """Live hint when the typed name is already in the target exam: append, or why that will be refused (single line)."""
    if len(persons) > 1:
        return f"⚠ Passt auf mehrere Abgaben ({', '.join(person.pdf_filename for person in persons)}) – bitte genauer benennen"
    person = persons[0]
    if person.stats_report_appended:
        return f"⚠ {person.display_name} hat eine Auswertungsseite – zuerst entfernen, dann nachscannen"
    return f"{person.display_name} ist schon in der Klausur – Seiten werden angehängt"


def counter_text(section_count: int, plan: SplitFilePlan | GroupedSplitPlan, *, exam_count: int = 1) -> str:
    """Navigation bar summary, e.g. ``"5 Abgaben · 2 Klausuren · 2 verworfen · 1 Name doppelt"``.

    ``exam_count`` is the number of Klausuren that have sections; it is only
    mentioned from two on (one Klausur is the normal case).
    """
    parts = [f"{section_count} Abgabe" + ("" if section_count == 1 else "n")]
    if exam_count > 1:
        parts.append(f"{exam_count} Klausuren")
    if plan.discarded_sections:
        parts.append(f"{len(plan.discarded_sections)} verworfen")
    if plan.invalid_name_sections:
        count = len(plan.invalid_name_sections)
        parts.append(f"{count} Name{'' if count == 1 else 'n'} ungültig")
    if plan.merged_groups:
        count = len(plan.merged_groups)
        parts.append(f"{count} Name{'' if count == 1 else 'n'} doppelt")
    return " · ".join(parts)


def section_status(section: SplitSection, plan: SplitFilePlan | GroupedSplitPlan, *, in_exam: bool = False) -> str:
    """Status column of the section list: verworfen (no name) / ungültig / angehängt (``in_exam``: Nachscan) / zusammengeführt / empty."""
    if section in plan.discarded_sections:
        return "verworfen"
    if section in plan.invalid_name_sections:
        return "ungültig"
    if in_exam:
        return "angehängt"
    if any(section in group for group in plan.merged_groups):
        return "zusammengeführt"
    return ""


def group_label(index: int, name: str) -> str:
    """Klausur bar: the current section's Klausur, e.g. ``"2 · Bio 10b"`` (index 0-based, shown 1-based)."""
    return f"{index + 1} · {name}"


def group_overview_text(names: Sequence[str], counts: Sequence[int]) -> str:
    """Klausur bar: every Klausur with its number of Abgaben, e.g. ``"1 Bio 10a (14) · 2 Bio 10b (9)"``."""
    return " · ".join(f"{index + 1} {name} ({count})" for index, (name, count) in enumerate(zip(names, counts)))


def group_name_problem_text(problem: GroupNameProblem) -> str:
    """Why a typed Klausur name was rejected (the name prompt is shown again afterwards)."""
    return {
        "invalid": "Dieser Name ergibt keinen gültigen Ordnernamen.",
        "duplicate": "Eine Klausur mit diesem Ordnernamen gibt es schon.",
        "too_many": f"Mehr als {MAX_GROUPS} Klausuren pro Import sind nicht möglich.",
    }[problem]


def _section_line(section: SplitSection, plan: SplitFilePlan | GroupedSplitPlan) -> str:
    """``"Seiten 3-4"``, with several Klausuren ``"Seiten 3-4 (Bio 10b)"`` (one entry for `bullet_listing`)."""
    line = format_page_ranges([(section.start_page, section.end_page)])
    group = plan.group_of(section) if isinstance(plan, GroupedSplitPlan) and len(plan.groups) > 1 else None
    return f"{line} ({group.name})" if group is not None else line


def discard_warning_text(plan: SplitFilePlan | GroupedSplitPlan) -> str:
    """Question before a split that drops unnamed sections (trash pages) - asked every time something is dropped."""
    lines = [_section_line(section, plan) for section in plan.discarded_sections]
    return (
        "Diese Abschnitte haben keinen Namen und werden verworfen (nirgendwo gespeichert):\n\n"
        + bullet_listing(lines, _MAX_LISTED)
        + "\n\nNur den Namen vergessen? Dann „Nein“ wählen und den Namen eintragen.\n\nVerwerfen und aufteilen?"
    )


SINGLE_EXAM_ONLY_TEXT = "Die Abgaben kommen in die geöffnete Klausur - bitte alle Abschnitte derselben Klausur zuordnen."


def exam_import_question(exam_name: str, import_plan: ExamImportPlan, plan: GroupedSplitPlan) -> str:
    """The one question before a split into an existing exam: Nachscans, new submissions and dropped pages.

    A mistyped name shows up here as a "neue Abgabe" that should have been a Nachscan.
    """
    blocks = [
        ("An vorhandene Abgaben angehängt", [f"{a.student.display_name}: {format_page_ranges(a.page_ranges)}" for a in import_plan.appends]),
        ("Neue Abgaben", [f"{new.display_name}: {format_page_ranges(new.page_ranges)}" for new in import_plan.new_files]),
        ("Ohne Namen, werden verworfen", [_section_line(section, plan) for section in plan.discarded_sections]),
    ]
    text = f"In „{exam_name}“ übernehmen?"
    for heading, lines in blocks:
        if lines:
            text += f"\n\n{heading} ({len(lines)}):\n{bullet_listing(lines, _MAX_LISTED)}"
    if import_plan.appends:
        text += "\n\nDie bisherigen PDFs werden im Klausurordner unter .korrektor_originale gesichert."
    return text


def invalid_names_text(plan: SplitFilePlan | GroupedSplitPlan) -> str:
    """Error text: some names yield no valid filename, so the split is refused until they are changed."""
    lines = [f"{_section_line(section, plan)}: „{section.name}“" for section in plan.invalid_name_sections]
    return (
        "Diese Namen ergeben keinen gültigen Dateinamen:\n\n"
        + bullet_listing(lines, _MAX_LISTED)
        + "\n\nBitte die Namen ändern (oder leeren, um die Seiten zu verwerfen)."
    )


NOTHING_TO_WRITE_TEXT = "Kein Abschnitt hat einen Namen – beim Aufteilen würde nichts gespeichert."


def source_problems_text(problems: Sequence[PdfSourceProblem]) -> str:
    """Error text listing every unusable source PDF (nothing is imported)."""
    lines = [f"• {problem.path.name}: {problem.reason}" for problem in problems]
    return (
        "Diese Datei(en) können nicht importiert werden:\n\n"
        + "\n".join(lines)
        + "\n\nBitte die Auswahl ohne diese Datei(en) wiederholen."
    )


def split_summary_text(plan: SplitFilePlan | GroupedSplitPlan, output_dir: Path, created_count: int) -> str:
    """Final message of the standalone wizard: count, folder(s), discarded pages, merged names, suffixed files."""
    text = f"{created_count} Datei(en) erstellt in:\n{output_dir}"
    if isinstance(plan, GroupedSplitPlan) and plan.uses_subfolders:
        folders = [f"• {group.folder}: {len(group.plan.files)} Datei(en)" for group in plan.written_groups]
        text += "\n\nJe Klausur ein Ordner:\n" + "\n".join(folders)
    if plan.discarded_sections:
        ranges = [(section.start_page, section.end_page) for section in plan.discarded_sections]
        text += f"\n\nVerworfen (ohne Namen): {format_page_ranges(ranges)}"
    if plan.merged_groups:
        merged = [
            f"{group[0].name}: {format_page_ranges([(s.start_page, s.end_page) for s in group])}"
            for group in plan.merged_groups
        ]
        text += "\n\nZusammengeführt:\n" + bullet_listing(merged, _MAX_LISTED)
    if plan.suffixed_files:
        suffixed = [f"{planned.display_name} → {planned.filename}" for planned in plan.suffixed_files]
        text += "\n\nWegen gleicher Dateinamen umbenannt:\n" + bullet_listing(suffixed, _MAX_LISTED)
    return text


def write_error_text(cause: BaseException, leftover_files: Sequence[Path]) -> str:
    """Error text after a failed write; the rollback removed everything except ``leftover_files``."""
    text = f"Beim Schreiben ist ein Fehler aufgetreten:\n{cause}\n\n"
    if leftover_files:
        text += "Diese Dateien konnten nicht wieder entfernt werden – bitte prüfen:\n" + "\n".join(
            f"• {path}" for path in leftover_files
        )
    else:
        text += "Es wurden keine Dateien angelegt. Grenzen und Namen sind unverändert."
    return text
