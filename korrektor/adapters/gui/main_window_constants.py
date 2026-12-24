from __future__ import annotations

from korrektor.core.domain.grading_scale import SCALE_TYPE_POINTS_0_15, SCALE_TYPE_SCHOOL_1_6
from korrektor.core.domain.model_students import LIVE_GRADE, LIVE_PERCENT, LIVE_POINTS
from korrektor.core.domain.score_filter import FilterOperator


SUPERSYMBOL_OPERATOR_BY_LABEL: dict[str, FilterOperator] = {
    "<": "<",
    "≤": "<=",
    "=": "==",
    "≥": ">=",
    ">": ">",
}
SUPERSYMBOL_OPERATOR_LABELS: tuple[str, ...] = tuple(SUPERSYMBOL_OPERATOR_BY_LABEL.keys())
# "Nach": the points, or one expectation of the Abhakeliste. A box is a count of
# 0/1, so its two states are comparisons of that count (score_filter docs).
SUPERSYMBOL_POINTS_CRITERION_LABEL = "Punkte"
SUPERSYMBOL_TICK_STATE_BY_LABEL: dict[str, tuple[FilterOperator, float]] = {
    "abgehakt": (">=", 1.0),
    "nicht abgehakt": ("==", 0.0),
}
SUPERSYMBOL_SUM_SCOPE_LABEL = "Summe aller Aufgaben"
SUPERSYMBOL_MAIN_TASK_SCOPE_LABEL = "Aufgabe {main} gesamt ({members})"
SUPERPOSITION_WHOLE_EXAM_LABEL = "Gesamte Klausur"

# Korrektur in two steps (like the Zuschnitt): bewerten, then Ergebnisse eintragen.
CORRECTION_STEP_TASKS = "tasks"
CORRECTION_STEP_RESULTS = "results"
# "Wert" choice of Schritt 2 -> LiveValue kind (korrektor/core/domain/model_students.py).
RESULTS_KIND_BY_LABEL: dict[str, str] = {"Note": LIVE_GRADE, "Prozent": LIVE_PERCENT, "Punkte": LIVE_POINTS}

CORRECTION_MARKER_COLORS: dict[str, str] = {
    "Rot": "#d62828",
    "Pink": "#ff4fa3",
    "Blau": "#1d4ed8",
    "Grün": "#2a9d8f",
    "Orange": "#f77f00",
    "Violett": "#7b2cbf",
    "Schwarz": "#111111",
}

CORRECTION_DEFAULT_COLOR_NAME = "Rot"
CORRECTION_DEFAULT_FONT_SIZE_PT = 14.0

GRADING_SCALE_TYPE_BY_LABEL: dict[str, str] = {
    "Punktnoten (0-15)": SCALE_TYPE_POINTS_0_15,
    "Schulnoten (sehr gut 1 - ungenügend 6)": SCALE_TYPE_SCHOOL_1_6,
}
GRADING_SCALE_TYPE_LABELS: tuple[str, ...] = tuple(GRADING_SCALE_TYPE_BY_LABEL.keys())
GRADING_SCALE_TYPE_LABEL_BY_VALUE: dict[str, str] = {value: label for label, value in GRADING_SCALE_TYPE_BY_LABEL.items()}

COMPETENCY_CHART_TYPE_LABELS: tuple[str, ...] = ("Spinnennetz", "Balken")
COMPETENCY_CHART_SCOPE_LABELS: tuple[str, ...] = ("Pro Aufgabe", "Pro Kategorie")
