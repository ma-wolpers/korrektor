"""Gemeinsame Helfer der Korrektor-Guardrails: Repo/Git, Dateien lesen, AST-Abfragen.

Aus ``check_ai_guardrails.py`` ausgelagert (300-Zeilen-Regel), Inhalt unverändert.
"""

from __future__ import annotations

from pathlib import Path
import ast
import subprocess

from guardrail_config import (
    FUTURE_GUI_ENTRY_FILE_NAMES,
    FUTURE_GUI_SEARCH_ROOTS,
    GUI_CONTRACT_SCAN_ROOTS,
    ROOT,
    UI_BASECLASS_MODULE_ALIASES,
)


def _repo_root() -> Path:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=str(ROOT),
            check=True,
            capture_output=True,
            text=True,
        )
        return Path(result.stdout.strip())
    except Exception:
        return ROOT


def _staged_added_lines(repo_root: Path, rel_path: str) -> list[str]:
    """Return the lines that the staged diff adds to *rel_path* (without the leading ``+``).

    Used for the changelog opt-out marker in the staged development-log entry. Returns
    ``[]`` if git fails or nothing is staged for the file.

    Args:
        repo_root: Root directory of the git repository to query.
        rel_path: Repository-relative file path.
    """
    try:
        result = subprocess.run(
            ["git", "diff", "--cached", "-U0", "--", rel_path],
            cwd=str(repo_root),
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
    except Exception:
        return []
    return [line[1:] for line in result.stdout.splitlines() if line.startswith("+") and not line.startswith("+++")]


def _staged_files(repo_root: Path) -> set[str]:
    try:
        result = subprocess.run(
            ["git", "diff", "--cached", "--name-only"],
            cwd=str(repo_root),
            check=True,
            capture_output=True,
            text=True,
        )
        return {
            line.strip().replace("\\", "/")
            for line in result.stdout.splitlines()
            if line.strip()
        }
    except Exception:
        return set()


def _read(rel_path: str) -> str:
    path = ROOT / rel_path
    if not path.exists():
        raise RuntimeError(f"Missing required file: {rel_path}")
    return path.read_text(encoding="utf-8")


def _require_substring(text: str, needle: str, source: str, errors: list[str]) -> None:
    if needle not in text:
        errors.append(f"{source}: missing required text -> {needle}")


def _forbid_substring(text: str, needle: str, source: str, errors: list[str]) -> None:
    if needle in text:
        errors.append(f"{source}: forbidden fallback text present -> {needle}")


def _is_future_gui_entry_path(rel_path: str) -> bool:
    normalized = rel_path.replace("\\", "/")
    file_name = normalized.rsplit("/", 1)[-1]
    if file_name not in FUTURE_GUI_ENTRY_FILE_NAMES:
        return False
    return any(normalized.startswith(f"{root}/") for root in FUTURE_GUI_SEARCH_ROOTS)


def _iter_future_gui_entry_candidates() -> list[str]:
    candidates: set[str] = set()
    for rel_root in FUTURE_GUI_SEARCH_ROOTS:
        root_path = ROOT / rel_root
        if not root_path.exists():
            continue
        for file_path in root_path.rglob("*.py"):
            if file_path.name not in FUTURE_GUI_ENTRY_FILE_NAMES:
                continue
            candidates.add(file_path.relative_to(ROOT).as_posix())
    return sorted(candidates)


def _is_repo_gui_python_path(rel_path: str) -> bool:
    normalized = rel_path.replace("\\", "/")
    if not normalized.endswith(".py"):
        return False
    return any(normalized.startswith(f"{root}/") for root in GUI_CONTRACT_SCAN_ROOTS)


def _iter_repo_gui_python_files() -> list[str]:
    files: set[str] = set()
    for rel_root in GUI_CONTRACT_SCAN_ROOTS:
        root_path = ROOT / rel_root
        if not root_path.exists():
            continue
        for file_path in root_path.rglob("*.py"):
            files.add(file_path.relative_to(ROOT).as_posix())
    return sorted(files)


def _iter_facade_family_files(stem_prefix: str) -> list[str]:
    """Return every `korrektor/adapters/gui/<stem_prefix>*.py` file, facade included, sorted.

    `main_window.py`/`ui_intent_controller.py` are thin facades (see
    `docs/ARCHITEKTUR.md` "Datei-Organisation"): the actual contract
    snippets/methods these guardrails look for live scattered across their
    `main_window_*.py`/`ui_intent_controller_*.py` mixin files, not in the
    facade itself. Checks that used to read only the facade file now read
    the concatenation of this whole family instead, so they keep working
    as mixins are added/split further without needing to track which file
    each snippet currently lives in.
    """
    gui_dir = ROOT / "korrektor/adapters/gui"
    if not gui_dir.exists():
        return []
    return sorted(
        f"korrektor/adapters/gui/{path.name}"
        for path in gui_dir.glob(f"{stem_prefix}*.py")
    )


def _read_concatenated(rel_paths: list[str]) -> str:
    return "\n".join(_read(rel_path) for rel_path in rel_paths if (ROOT / rel_path).exists())


def _iter_python_files_under(rel_roots: tuple[str, ...]) -> list[str]:
    files: set[str] = set()
    for rel_root in rel_roots:
        root_path = ROOT / rel_root
        if not root_path.exists():
            continue
        for file_path in root_path.rglob("*.py"):
            files.add(file_path.relative_to(ROOT).as_posix())
    return sorted(files)


def _contains_direct_tkinter_import(module: ast.Module) -> bool:
    for node in module.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                name = alias.name
                if name == "tkinter" or name.startswith("tkinter.") or name == "ttk":
                    return True
        if isinstance(node, ast.ImportFrom):
            module_name = node.module or ""
            if (
                module_name == "tkinter"
                or module_name.startswith("tkinter.")
                or module_name == "ttk"
            ):
                return True
    return False


def _local_ui_bases(class_node: ast.ClassDef) -> list[str]:
    bases: list[str] = []
    for base in class_node.bases:
        if isinstance(base, ast.Attribute) and isinstance(base.value, ast.Name):
            if base.value.id in UI_BASECLASS_MODULE_ALIASES:
                bases.append(ast.unparse(base))
    return bases
