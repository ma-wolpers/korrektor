from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path

from bw_gui.files import AppPaths, atomic_write_json, ensure_dir, query, read_json_or_default

from korrektor.core.domain.mark_colors import DEFAULT_MARK_COLOR, normalized_mark_color
from korrektor.core.domain.mark_transform import DEFAULT_MARK_SIZE_PT, clamp_mark_size
from korrektor.core.domain.text_fonts import STANDARD_TEXT_FONT, offered_text_font


@dataclass(slots=True, frozen=True)
class AppRuntimeSettings:
    exam_index_dir: Path
    default_annotation_color: str = DEFAULT_MARK_COLOR
    default_annotation_pdf_font_size: float = DEFAULT_MARK_SIZE_PT
    default_annotation_text_font: str = STANDARD_TEXT_FONT
    # Scan-Werkstatt: Strg+←/→ step in degrees (product decision: default 2.0, allowed 0.1-45).
    scan_rotation_step_deg: float = 2.0
    # Scan-Werkstatt: Strg+Shift+Pfeile step in cm (product decision: default 0.5, allowed 0.1-5).
    scan_shift_step_cm: float = 0.5
    # Section "Darstellung" (theme, intensity, scaling, text font, reduce motion, window
    # geometry) as raw JSON scalars; keys, choices and defaults live only in bw-gui
    # (bw_gui.dialogs.appearance_settings), the GUI layer normalizes. Read-only: callers
    # pass a new dict through replace().
    appearance: dict[str, object] = field(default_factory=dict)
    # bw-gui export settings ("PDFs nach dem Export automatisch öffnen", "Gesperrte
    # Zieldatei") as raw values (None = not set); keys, values and defaults live only in
    # bw-gui (bw_gui.dialogs.export_settings), the GUI layer normalizes.
    export_open_after: bool | None = None
    export_locked_target_policy: str | None = None
    # Arrangement of the correction panel (bw-gui ModulePanel) as raw values; None = never
    # stored (the GUI then uses its defaults). Meaning and fallbacks live in the GUI layer.
    correction_panel_layout: str | None = None
    correction_panel_collapsed: tuple[str, ...] | None = None
    correction_panel_tab: str | None = None
    # Tool bar beside the exam page: its side, the pinned drawer, and the sign each group shows.
    # Raw values as well, None/empty = never stored.
    correction_bar_side: str | None = None
    correction_bar_pinned: str | None = None
    correction_bar_last_used: dict[str, object] = field(default_factory=dict)
    # Enter in the correction marks as finished and shows the next person (switch "Enter = weiter").
    correction_enter_goes_on: bool = True
    # Section "Löschfristen" as raw values; keys and defaults live only in stammbuch.retention.
    retention: dict[str, object] = field(default_factory=dict)
    # Smallest point step as the raw text ("0.5"); None = never chosen. Steps, default and
    # reading live only in stammbuch.point_step, the GUI layer reads it.
    point_step: str | None = None


def raw_text(value: object) -> str | None:
    """A stored raw text (type check only, the meaning is judged elsewhere); numbers are kept as their text, anything else is ``None``."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return str(value)
    return value if isinstance(value, str) and value.strip() else None


def raw_panel_key(value: object) -> str | None:
    """A stored layout/tab key: a non-empty string, otherwise ``None`` (type check only)."""
    return value if isinstance(value, str) and value else None


def raw_panel_keys(value: object) -> tuple[str, ...] | None:
    """Stored collapsed module keys: a list of strings, otherwise ``None`` (type check only)."""
    if not isinstance(value, list):
        return None
    return tuple(item for item in value if isinstance(item, str) and item)


_LEGACY_APPEARANCE_KEYS = ("text_font_family", "text_font_size")
"""Stored at the top level before 2026-12-27; read once into ``appearance``, never written there again."""


def raw_scalars(value: object) -> dict[str, object]:
    """A stored section as raw values: string keys with JSON scalars only (type check, no defaults); anything else is empty."""
    return {
        key: item for key, item in (value.items() if isinstance(value, dict) else ())
        if isinstance(key, str) and (item is None or isinstance(item, (str, int, float, bool)))
    }


def raw_appearance(value: object, legacy: dict | None = None) -> dict[str, object]:
    """Stored appearance values (`raw_scalars`).

    Args:
        value: The stored ``appearance`` object (anything else counts as empty).
        legacy: The whole stored file; its old top-level text font keys are taken over
            when ``appearance`` does not hold them yet (migration, idempotent).
    """
    result = raw_scalars(value)
    for key in _LEGACY_APPEARANCE_KEYS:
        old = (legacy or {}).get(key)
        if key not in result and isinstance(old, (str, int)) and not isinstance(old, bool):
            result[key] = old
    return result


def raw_export_open_after(value: object) -> bool | None:
    """Stored "open PDFs after export": a bool, otherwise ``None`` (type check only, no default)."""
    return value if isinstance(value, bool) else None


def raw_export_locked_target_policy(value: object) -> str | None:
    """Stored locked-target policy: a non-empty string, otherwise ``None`` (bw-gui validates the value)."""
    return value if isinstance(value, str) and value else None


SCAN_ROTATION_STEP_RANGE = (0.1, 45.0)
SCAN_SHIFT_STEP_RANGE = (0.1, 5.0)


def clamp_scan_shift_step(value: object) -> float:
    """Scan-Werkstatt shift step in cm, clamped to 0.1-5 (invalid input -> default 0.5)."""
    try:
        step = float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return 0.5
    return max(SCAN_SHIFT_STEP_RANGE[0], min(SCAN_SHIFT_STEP_RANGE[1], step))


def clamp_scan_rotation_step(value: object) -> float:
    """Scan-Werkstatt rotation step in degrees, clamped to 0.1-45 (invalid input -> default 2.0)."""
    try:
        step = float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return 2.0
    return max(SCAN_ROTATION_STEP_RANGE[0], min(SCAN_ROTATION_STEP_RANGE[1], step))


class JsonAppSettingsRepository:
    def __init__(self, *, app_name: str, base_dir: Path, default_exam_index_dir: Path) -> None:
        self._base_dir = query.real_path(base_dir)
        self._default_exam_index_dir = query.real_path(default_exam_index_dir)
        app_paths = AppPaths.discover(app_name, start_dir=self._base_dir)
        self._settings_file = app_paths.data_dir / "settings.json"

    def normalize_exam_index_dir(self, raw_path: str) -> Path:
        """Resolve ``raw_path`` (relative to the program folder) and create the folder.

        Raises:
            ValueError: ``raw_path`` is empty.
            FileServiceError: The folder could not be created.
        """
        normalized_raw = raw_path.strip()
        if not normalized_raw:
            raise ValueError("Bitte einen gültigen Ordnerpfad angeben.")

        candidate = Path(normalized_raw).expanduser()
        if not candidate.is_absolute():
            candidate = query.real_path(self._base_dir / candidate)
        else:
            candidate = query.real_path(candidate)

        return ensure_dir(candidate)

    def _default_settings(self) -> AppRuntimeSettings:
        """Defaults with the default exam index folder, which is created (the app needs it)."""
        ensure_dir(self._default_exam_index_dir)
        return AppRuntimeSettings(exam_index_dir=self._default_exam_index_dir)

    def load(self) -> AppRuntimeSettings:
        """Read the settings file; missing or invalid values fall back to defaults (rotation step clamped to `SCAN_ROTATION_STEP_RANGE`).

        A missing, unreadable or broken file means "defaults" (``read_json_or_default``);
        the exam index folder it names (or the default one) is created.
        """
        raw = read_json_or_default(self._settings_file, None, tolerate={"missing", "unreadable", "invalid"})
        if raw is None:
            return self._default_settings()

        raw_exam_index_dir = str(raw.get("exam_index_dir", "")).strip()
        if not raw_exam_index_dir:
            return self._default_settings()

        try:
            exam_index_dir = self.normalize_exam_index_dir(raw_exam_index_dir)
        except ValueError:
            exam_index_dir = ensure_dir(self._default_exam_index_dir)
        return AppRuntimeSettings(
            exam_index_dir=exam_index_dir,
            default_annotation_color=normalized_mark_color(raw.get("default_annotation_color")),
            default_annotation_pdf_font_size=clamp_mark_size(raw.get("default_annotation_pdf_font_size")),
            default_annotation_text_font=offered_text_font(raw.get("default_annotation_text_font")),
            scan_rotation_step_deg=clamp_scan_rotation_step(raw.get("scan_rotation_step_deg", 2.0)),
            scan_shift_step_cm=clamp_scan_shift_step(raw.get("scan_shift_step_cm", 0.5)),
            appearance=raw_appearance(raw.get("appearance"), raw),
            export_open_after=raw_export_open_after(raw.get("export_open_after")),
            export_locked_target_policy=raw_export_locked_target_policy(raw.get("export_locked_target_policy")),
            correction_panel_layout=raw_panel_key(raw.get("correction_panel_layout")),
            correction_panel_collapsed=raw_panel_keys(raw.get("correction_panel_collapsed")),
            correction_panel_tab=raw_panel_key(raw.get("correction_panel_tab")),
            correction_bar_side=raw_panel_key(raw.get("correction_bar_side")),
            correction_bar_pinned=raw_panel_key(raw.get("correction_bar_pinned")),
            correction_bar_last_used=raw_scalars(raw.get("correction_bar_last_used")),
            correction_enter_goes_on=raw.get("correction_enter_goes_on") is not False,
            retention=raw_scalars(raw.get("retention")),
            point_step=raw_text(raw.get("point_step")),
        )

    def save(self, settings: AppRuntimeSettings) -> AppRuntimeSettings:
        """Write all runtime settings atomically (Scan-Werkstatt steps, raw appearance, raw export settings and correction panel included).

        Callers that change only some values use `change`, so a value they do not know is never dropped.
        """
        normalized = ensure_dir(query.real_path(settings.exam_index_dir))
        payload = {
            "exam_index_dir": str(normalized),
            "default_annotation_color": normalized_mark_color(settings.default_annotation_color),
            "default_annotation_pdf_font_size": clamp_mark_size(settings.default_annotation_pdf_font_size),
            "default_annotation_text_font": offered_text_font(settings.default_annotation_text_font),
            "scan_rotation_step_deg": clamp_scan_rotation_step(settings.scan_rotation_step_deg),
            "scan_shift_step_cm": clamp_scan_shift_step(settings.scan_shift_step_cm),
            "appearance": raw_appearance(settings.appearance),
            "export_open_after": raw_export_open_after(settings.export_open_after),
            "export_locked_target_policy": raw_export_locked_target_policy(settings.export_locked_target_policy),
            "correction_panel_layout": raw_panel_key(settings.correction_panel_layout),
            "correction_panel_collapsed": (
                list(settings.correction_panel_collapsed) if settings.correction_panel_collapsed is not None else None
            ),
            "correction_panel_tab": raw_panel_key(settings.correction_panel_tab),
            "correction_bar_side": raw_panel_key(settings.correction_bar_side),
            "correction_bar_pinned": raw_panel_key(settings.correction_bar_pinned),
            "correction_bar_last_used": raw_scalars(settings.correction_bar_last_used),
            "correction_enter_goes_on": settings.correction_enter_goes_on,
            "retention": raw_scalars(settings.retention),
            "point_step": raw_text(settings.point_step),
        }
        atomic_write_json(self._settings_file, payload)
        return replace(
            settings,
            exam_index_dir=normalized,
            default_annotation_color=str(payload["default_annotation_color"]),
            default_annotation_pdf_font_size=float(payload["default_annotation_pdf_font_size"]),
            scan_rotation_step_deg=clamp_scan_rotation_step(settings.scan_rotation_step_deg),
            scan_shift_step_cm=clamp_scan_shift_step(settings.scan_shift_step_cm),
            appearance=payload["appearance"],
            export_open_after=payload["export_open_after"],
            export_locked_target_policy=payload["export_locked_target_policy"],
        )

    def change(self, **values: object) -> AppRuntimeSettings:
        """Store only these fields of `AppRuntimeSettings`, keeping every other stored setting.

        Writes nothing if they are stored so already.
        """
        stored = self.load()
        changed = replace(stored, **values)
        return stored if changed == stored else self.save(changed)
