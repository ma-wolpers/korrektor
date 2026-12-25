"""Konfiguration der Korrektor-Guardrails (reine Daten, ``check_ai_guardrails.py``).

Pfadlisten, Marker und Allowlists, die die Checks auswerten. Aus
``check_ai_guardrails.py`` ausgelagert (300-Zeilen-Regel), Inhalt unverändert.
"""

# line-limit: data-only
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

GUARDRAIL_RELEVANT_PATHS = {
    "AGENTS.md",
    ".github/copilot-instructions.md",
    ".github/pull_request_template.md",
    ".github/workflows/quality-guardrails.yml",
    "docs/ARCHITEKTUR.md",
    "docs/DEVELOPMENT_LOG.md",
    "docs/GUI_MIGRATION_BACKLOG.md",
    "CHANGELOG.md",
    "tools/ci/check_ai_guardrails.py",
    "tools/ci/guardrail_checks.py",
    "tools/ci/guardrail_config.py",
    "tools/ci/guardrail_process.py",
    "tools/ci/guardrail_support.py",
    "korrektor/adapters/gui/main_window.py",
    "korrektor/adapters/gui/ui_intent_controller.py",
    "korrektor/adapters/gui/ui_intents.py",
    "korrektor/adapters/undo/history.py",
}
PROCESS_GUIDANCE_RULES = {
    "feature_commit": "Feature-Aenderungen werden in eigenstaendigen Commits",
    "manual_push": "Push erfolgt manuell",
}
SHORTCUT_COVERAGE_SOFT_CHECKS = (
    {
        "label": "global-create-exam",
        "intent_paths": ("korrektor/adapters/gui/ui_intents.py",),
        "intent_markers": ("GLOBAL_CREATE_EXAM", "global.create_exam"),
        "shortcut_paths": ("korrektor/adapters/gui/main_window.py",),
        "shortcut_markers": ("intent=UiIntent.GLOBAL_CREATE_EXAM",),
    },
    {
        "label": "global-export",
        "intent_paths": ("korrektor/adapters/gui/ui_intents.py",),
        "intent_markers": ("GLOBAL_EXPORT", "global.export"),
        "shortcut_paths": ("korrektor/adapters/gui/main_window.py",),
        "shortcut_markers": ("intent=UiIntent.GLOBAL_EXPORT",),
    },
    {
        "label": "global-escape",
        "intent_paths": ("korrektor/adapters/gui/ui_intents.py",),
        "intent_markers": ("GLOBAL_ESCAPE", "global.escape"),
        "shortcut_paths": ("korrektor/adapters/gui/main_window.py",),
        "shortcut_markers": ("intent=UiIntent.GLOBAL_ESCAPE",),
    },
    {
        "label": "global-undo",
        "intent_paths": ("korrektor/adapters/gui/ui_intents.py",),
        "intent_markers": ("GLOBAL_UNDO", "global.undo"),
        "shortcut_paths": ("korrektor/adapters/gui/main_window.py",),
        "shortcut_markers": ("intent=UiIntent.GLOBAL_UNDO",),
    },
    {
        "label": "global-redo",
        "intent_paths": ("korrektor/adapters/gui/ui_intents.py",),
        "intent_markers": ("GLOBAL_REDO", "global.redo"),
        "shortcut_paths": ("korrektor/adapters/gui/main_window.py",),
        "shortcut_markers": ("intent=UiIntent.GLOBAL_REDO",),
    },
    {
        "label": "correction-copy-annotation",
        "intent_paths": ("korrektor/adapters/gui/ui_intents.py",),
        "intent_markers": ("CORRECTION_COPY_ANNOTATION", "correction.copy_annotation"),
        "shortcut_paths": ("korrektor/adapters/gui/main_window.py",),
        "shortcut_markers": ("intent=UiIntent.CORRECTION_COPY_ANNOTATION",),
    },
    {
        "label": "correction-cut-annotation",
        "intent_paths": ("korrektor/adapters/gui/ui_intents.py",),
        "intent_markers": ("CORRECTION_CUT_ANNOTATION", "correction.cut_annotation"),
        "shortcut_paths": ("korrektor/adapters/gui/main_window.py",),
        "shortcut_markers": ("intent=UiIntent.CORRECTION_CUT_ANNOTATION",),
    },
    {
        "label": "correction-paste-annotation",
        "intent_paths": ("korrektor/adapters/gui/ui_intents.py",),
        "intent_markers": ("CORRECTION_PASTE_ANNOTATION", "correction.paste_annotation"),
        "shortcut_paths": ("korrektor/adapters/gui/main_window.py",),
        "shortcut_markers": ("intent=UiIntent.CORRECTION_PASTE_ANNOTATION",),
    },
    {
        "label": "debug-runtime-overlay",
        "intent_paths": ("korrektor/adapters/gui/ui_intents.py",),
        "intent_markers": ("DEBUG_RUNTIME_OVERLAY", "debug.runtime_overlay"),
        "shortcut_paths": ("korrektor/adapters/gui/main_window.py",),
        "shortcut_markers": ("intent=UiIntent.DEBUG_RUNTIME_OVERLAY",),
    },
    {
        "label": "debug-runtime-offline",
        "intent_paths": ("korrektor/adapters/gui/ui_intents.py",),
        "intent_markers": ("DEBUG_RUNTIME_OFFLINE", "debug.runtime_offline"),
        "shortcut_paths": ("korrektor/adapters/gui/main_window.py",),
        "shortcut_markers": ("intent=UiIntent.DEBUG_RUNTIME_OFFLINE",),
    },
)
# Rein interne Commits (Refactor, Tooling, Tests) brauchen keinen CHANGELOG-Eintrag, wenn ihr
# neu gestagter Eintrag in docs/DEVELOPMENT_LOG.md diesen Satz enthaelt. Gleiche Regel in allen
# Programmen der Familie (Vorbild Blattwerk); der CHANGELOG enthaelt nur Nutzerrelevantes.
CHANGELOG_OPT_OUT_MARKER = "Kein CHANGELOG-Eintrag"

CHANGELOG_RELEVANT_PREFIXES = (
    "korrektor/adapters/gui/",
)
CHANGELOG_CODEV_RELEVANT_PATHS = {
    "AGENTS.md",
    ".github/copilot-instructions.md",
    ".github/pull_request_template.md",
    "tools/ci/check_ai_guardrails.py",
    "docs/GUI_MIGRATION_BACKLOG.md",
    "korrektor/adapters/undo/history.py",
}
LAUFKERN_FALLBACK_SCAN_ROOTS = ("korrektor",)
FUTURE_GUI_SEARCH_ROOTS = (
    "korrektor/adapters/gui",
    "korrektor/ui",
)
FUTURE_GUI_ENTRY_FILE_NAMES = {
    "main_window.py",
    "ui.py",
    "blatt_ui.py",
    "screen_builder.py",
}
FUTURE_GUI_ENTRY_BASELINES: set[str] = set()
FUTURE_GUI_REQUIRED_SHARED_SNIPPETS = (
    "from bw_gui.runtime import",
    "from bw_gui.menu import",
    "open_tabbed_settings_dialog",
    "compose_hover_text",
    "HoverTooltip",
)
GUI_CONTRACT_SCAN_ROOTS = FUTURE_GUI_SEARCH_ROOTS
UI_BASECLASS_MODULE_ALIASES = {"ui", "widgets", "tui"}
LEGACY_UI_BASECLASS_ALLOWLIST: set[str] = set()
SHARED_PRIMITIVE_CLASS_NAMES = {"TkRootHost", "ScrollablePopupWindow", "WrappedTextField", "ScrollableFrame"}
SHARED_PRIMITIVE_CLASS_ALLOWLIST: set[str] = set()
GUI_MIGRATION_BACKLOG_PATH = "docs/GUI_MIGRATION_BACKLOG.md"
_FACADE_FAMILY_STEMS = {
    "korrektor/adapters/gui/main_window.py": "main_window",
    "korrektor/adapters/gui/ui_intent_controller.py": "ui_intent_controller",
}
