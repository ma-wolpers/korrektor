"""Bewertungskatalog: Aufgaben, Punkte und Erwartungen einer hinterlegten Klausurdatei (heute `.kbw`), pure.

Der Katalog ist der eigene, eingefrorene Vertrag des Korrektors
(``korrektor.grading-catalog`` v1). Woher er kommt, weiß dieses Modul nicht: Eine
Quelle hinter der Andockstelle `core/ports/catalog_source.CatalogSource` liefert ihn
(heute Blattwerk über die Brücke des Schulpiloten, die einzige Übersetzung
Klausur-Manifest → Katalog). Allein gestartet gibt es keine Quelle; ein in der
Klausurdatei gespeicherter Katalog arbeitet trotzdem weiter. Dieses Modul prüft den
Vertrag und macht daraus unveränderliche Werte; es berechnet nichts nach.

Felder von v1 (genau der Aufbau, den der Korrektor bis Schema 7 als rohes
Blattwerk-Manifest gespeichert hat; Zahlen als exakte Dezimal-Zeichenketten):

* ``schema``, ``version``, ``title``, ``subject``;
* ``errors``: Liste ``{code, message, line}`` - blockierende Fehler der Klausurdatei,
  ein Katalog mit Fehlern ist nicht benutzbar (`CatalogError`);
* ``tasks``: je bewertbarem Code ``{code, task, subtask, task_title, points, bonus,
  afb, part, expectations, expectations_max}``, optional ``scoring`` (Ankreuz-Wertung,
  noch ungelesen);
* ``task_expectations``: ``{task, expectations}`` - Hinweise auf Ebene einer Aufgabe
  mit Teilaufgaben, nie bewertet;
* Erwartung: ``{index, label, runs, plain, points, path, cap, deduction, kind,
  kind_symbol, kind_label}``, ``runs`` als ``{text, bold, italic, kind}``.

Unbekannte Felder werden ignoriert: Neue Felder kommen ohne Versionssprung hinzu, eine
neue Bedeutung bekannter Felder braucht Version 2.

Der Katalog ist **keine Aufgabenliste**: `ExamProject.tasks` entsteht weiter
nur im Zuschnitt (Aufgaben ohne Bereich werden entfernt,
`task_regions.prune_orphan_tasks`). Der Katalog liefert dort Punkte, Bonus und
Namen für Verweise ohne Punkte und in der Korrektur den Erwartungshorizont.

Geändert werden Erwartungen nur in der Klausurdatei, durch die Quelle selbst
(`catalog_edit`); danach kommt der neue Katalog wie beim Neu-Einlesen herein.

`CatalogLink` wird mit den *rohen* Katalogdaten in der Klausurdatei gespeichert
(exakt, versioniert), damit die Klausur ohne Quelle und ohne die `.kbw`
benutzbar bleibt; geändert wird er nur bewusst ("Neu einlesen", "Bearbeiten…").
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

CATALOG_SCHEMA = "korrektor.grading-catalog"
CATALOG_VERSION = 1


class CatalogError(ValueError):
    """The catalog cannot be used (wrong schema/version, blocking errors in the exam file); German message."""


@dataclass(frozen=True, slots=True)
class TextRun:
    """One piece of an expectation's text (``kind`` text/code/math; code and math stay raw)."""

    text: str
    bold: bool = False
    italic: bool = False
    kind: str = "text"


@dataclass(frozen=True, slots=True)
class Expectation:
    """One expectation of a (sub)task, as Blattwerk's expectation horizon lists it.

    ``points``: ``None`` without a points bracket; negative for a deduction
    (``deduction``). ``path``: letter of an alternative way (``"a"``…) or
    ``None`` (counts for every way). ``cap``: ``k`` of a summative option
    ``(x/kP)``. ``index``: position within its target (deductions included).
    ``kind``: Blattwerk's expectation type key (``"fachsprache"``, ``"lernhilfe"`` …)
    or ``None``; the Abhakeliste counts every deduction per mistake except the
    one-off Lernhilfe deduction (`expectation_scoring.is_counted`).
    """

    index: int
    plain: str
    runs: tuple[TextRun, ...]
    points: Decimal | None = None
    path: str | None = None
    cap: Decimal | None = None
    deduction: bool = False
    label: str | None = None
    kind_symbol: str | None = None
    kind_label: str | None = None
    kind: str | None = None


@dataclass(frozen=True, slots=True)
class CatalogTask:
    """One gradable code of the exam (``"2A"``, ``"3"``) with its points and expectations.

    ``points``: ``None`` if Blattwerk could not determine them (then the code
    cannot be taken over without points). ``expectations_max``: what all
    expectations together allow (Blattwerk's `expectation_points_total`).
    """

    code: str
    task: str
    subtask: str | None
    task_title: str
    points: Decimal | None
    bonus: bool
    afb: int | None
    part: str | None
    expectations: tuple[Expectation, ...]
    expectations_max: Decimal | None


@dataclass(frozen=True, slots=True)
class GradingCatalog:
    """All codes of one exam, in sheet order, plus task-level notes of tasks with subtasks."""

    title: str
    subject: str
    tasks: tuple[CatalogTask, ...]
    task_notes: dict[str, tuple[Expectation, ...]] = field(default_factory=dict)

    def task(self, code: str) -> CatalogTask | None:
        """The catalog entry of ``code`` (case-insensitive) or ``None``."""
        wanted = code.strip().upper()
        return next((item for item in self.tasks if item.code == wanted), None)

    def codes_of_task(self, number: str) -> list[str]:
        """Every code of main task ``number`` (``"2"`` -> ``["2A", "2B"]``; a task without subtasks -> ``["2"]``)."""
        return [item.code for item in self.tasks if item.task == number.strip()]

    def notes_for(self, code: str) -> tuple[Expectation, ...]:
        """Task-level expectations shown with ``code`` (only text, never scored; ``task_expectations`` in the module docstring)."""
        entry = self.task(code)
        return self.task_notes.get(entry.task, ()) if entry is not None else ()


def points_text(value: Decimal | float) -> str:
    """Points as the sheet writes them: decimal comma, real minus sign ("0,5", "−0,5", "2").

    The one points notation of the Blattwerk addon (dialogs, hints, horizon,
    reasons of the Abhakeliste) and of the correction's points field.
    """
    return f"{float(value):g}".replace(".", ",").replace("-", "−")


def parse_points_text(text: str) -> Decimal | None:
    """Typed points (inverse of `points_text`): comma or dot, any minus sign; ``None`` for an empty text.

    Raises:
        ValueError: not a finite number.
    """
    cleaned = text.strip().replace("−", "-").replace(",", ".")
    if not cleaned:
        return None
    value = decimal_or_none(cleaned)
    if value is None or not value.is_finite():
        raise ValueError(f"keine Punktzahl: {text!r}")
    return value


def catalog_from_dict(data: Any) -> GradingCatalog:
    """Check the catalog contract (module docstring) and build the catalog.

    The one parser of catalog data: stored links, a source's fresh read and an editing
    view all go through here, so a source can never hand in something the Korrektor
    would read differently later.

    GRENZE(katalog-quelle): the messages name Blattwerk, the only source so far (the
    texts of the whole addon do, `blattwerk_texts`); a second kind of source would need
    its name in the catalog.

    Raises:
        CatalogError: not a catalog, an unsupported version, or blocking
            errors of the exam file (their messages are listed).
    """
    if not isinstance(data, dict) or data.get("schema") != CATALOG_SCHEMA:
        raise CatalogError("Die Klausurdaten sind kein Bewertungskatalog des Korrektors.")
    if data.get("version") != CATALOG_VERSION:
        raise CatalogError(
            f"Der Bewertungskatalog hat Version {data.get('version')!r}, dieser Korrektor versteht Version "
            f"{CATALOG_VERSION}. Bitte Korrektor, Schulpilot und Blattwerk auf denselben Stand bringen."
        )
    errors = [error for error in data.get("errors") or [] if isinstance(error, dict)]
    if errors:
        lines = [f"- {error.get('code', '')}: {error.get('message', '')}" for error in errors[:5]]
        more = f"\n- … und {len(errors) - 5} weitere" if len(errors) > 5 else ""
        raise CatalogError("Die Blattwerk-Klausur hat Fehler (bitte in Blattwerk beheben):\n" + "\n".join(lines) + more)
    tasks = tuple(_task(raw) for raw in data.get("tasks") or [])
    notes = {str(raw.get("task")): _expectations(raw.get("expectations")) for raw in data.get("task_expectations") or []}
    return GradingCatalog(str(data.get("title") or ""), str(data.get("subject") or ""), tasks, notes)


def _task(raw: dict) -> CatalogTask:
    return CatalogTask(
        code=str(raw.get("code", "")).strip().upper(),
        task=str(raw.get("task", "")).strip(),
        subtask=raw.get("subtask") or None,
        task_title=str(raw.get("task_title") or "").strip(),
        points=decimal_or_none(raw.get("points")),
        bonus=bool(raw.get("bonus", False)),
        afb=raw.get("afb") if isinstance(raw.get("afb"), int) else None,
        part=raw.get("part") or None,
        expectations=_expectations(raw.get("expectations")),
        expectations_max=decimal_or_none(raw.get("expectations_max")),
    )


def _expectations(raw_items: Any) -> tuple[Expectation, ...]:
    items = []
    for raw in raw_items or []:
        runs = tuple(
            TextRun(str(run.get("text", "")), bool(run.get("bold")), bool(run.get("italic")), str(run.get("kind") or "text"))
            for run in raw.get("runs") or []
        )
        items.append(Expectation(
            index=int(raw.get("index", len(items))),
            plain=str(raw.get("plain") or "".join(run.text for run in runs)),
            runs=runs,
            points=decimal_or_none(raw.get("points")),
            path=raw.get("path") or None,
            cap=decimal_or_none(raw.get("cap")),
            deduction=bool(raw.get("deduction", False)),
            label=raw.get("label") or None,
            kind_symbol=raw.get("kind_symbol") or None,
            kind_label=raw.get("kind_label") or None,
            kind=raw.get("kind") or None,
        ))
    return tuple(items)


def decimal_or_none(raw: Any) -> Decimal | None:
    """Exact decimal from the catalog's strings; anything else is ``None``."""
    if raw is None or isinstance(raw, bool):
        return None
    try:
        return Decimal(str(raw))
    except InvalidOperation:
        return None


@dataclass(slots=True)
class CatalogLink:
    """The exam file (`.kbw`) behind an exam: where it was read from, when, and the raw catalog (stored in the exam file).

    ``source`` is the absolute path as chosen; ``read_at`` an ISO time stamp;
    ``catalog_data`` the catalog exactly as the source delivered it (module docstring),
    so comparing two links compares what the source said. The catalog is parsed from
    it on first use. Stored under the exam's key ``catalog_link`` as
    ``{"source", "read_at", "catalog"}`` (schema 8; before, ``blattwerk`` with
    ``manifest``, `schema_migration.migrate_v7_catalog`).
    """

    source: str
    read_at: str
    catalog_data: dict[str, Any]
    _catalog: GradingCatalog | None = field(default=None, repr=False, compare=False)

    @property
    def catalog(self) -> GradingCatalog:
        """The parsed catalog (`catalog_from_dict`, raises `CatalogError` for unusable data)."""
        if self._catalog is None:
            self._catalog = catalog_from_dict(self.catalog_data)
        return self._catalog

    def to_dict(self) -> dict[str, Any]:
        """The stored form (see the class docstring)."""
        return {"source": self.source, "read_at": self.read_at, "catalog": self.catalog_data}

    @classmethod
    def from_dict(cls, raw: Any) -> CatalogLink | None:
        """The stored link, or ``None`` for a missing/foreign value (the exam then simply has no `.kbw`)."""
        if not isinstance(raw, dict) or not isinstance(raw.get("catalog"), dict):
            return None
        return cls(str(raw.get("source", "")).strip(), str(raw.get("read_at", "")).strip(), raw["catalog"])
