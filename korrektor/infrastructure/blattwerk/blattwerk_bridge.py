"""Bridge to Blattwerk (sibling repo): read a `.kbw` as JSON and let Blattwerk compute changed expectations.

Blattwerk lives in its own repo and Python environment and is not installed
here, so it is not imported. Instead its own Python environment runs its CLI
``python -m blattwerk.cli.exam_manifest_cli --file <kbw>`` (contract: Blattwerk
`blattwerk/core/exam_manifest.py`) and this module reads the JSON from stdout.
Editing expectations works the same way with ``exam_expectations_cli``. That
CLI never changes the `.kbw`: it returns the new text, and the Korrektor
replaces the file (`ui_intent_controller_expectation_edit`).

Blattwerk is found as the sibling folder ``<parent>/blattwerk`` of this
program, else one level higher - never a
machine-specific path. The program folder comes from the start script
(``korrektor.py`` → `korrektor.app.run` → wiring → `BlattwerkBridge`), not from this
module's own location. A valid installation has the CLI module and a
``.venv`` with Python. The CLI runs through ``bw_gui.files.run_program`` (no
console window, time limit); every failure becomes a `BlattwerkUnavailable`
with a German message the GUI shows as is.
"""

from __future__ import annotations

import json
import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bw_gui.files import ExternalProgramError, ProgramTimeoutError, atomic_write_bytes, query, run_program, scratch_file

CLI_MODULE = "blattwerk.cli.exam_manifest_cli"
EDIT_CLI_MODULE = "blattwerk.cli.exam_expectations_cli"
TIMEOUT_SECONDS = 60
NOT_FOUND_TEXT = (
    "Blattwerk wurde nicht gefunden. Der Korrektor erwartet es als Nachbarordner „blattwerk“ "
    "(neben dem Korrektor-Ordner) in einer aktuellen Version."
)
TOO_OLD_TEXT = "Dieses Blattwerk kann Erwartungen noch nicht für den Korrektor ändern. Bitte Blattwerk aktualisieren."


class BlattwerkUnavailable(RuntimeError):
    """Blattwerk could not answer (not found, too old, failed, no JSON); German message."""


def _cli_file(root: Path, module: str) -> Path:
    """The source file of a CLI ``module`` in the Blattwerk repo ``root``."""
    return root.joinpath(*module.split(".")).with_suffix(".py")


def find_blattwerk(program_root: Path) -> Path | None:
    """The Blattwerk repo next to ``program_root`` (or one level higher), if it has the manifest CLI."""
    for candidate in (program_root.parent / "blattwerk", program_root.parent.parent / "blattwerk"):
        if query.is_file(_cli_file(candidate, CLI_MODULE)):
            return candidate
    return None


def blattwerk_python(root: Path) -> Path | None:
    """Python of Blattwerk's own ``.venv`` (Windows or POSIX layout), if present."""
    for relative in (Path(".venv") / "Scripts" / "python.exe", Path(".venv") / "bin" / "python"):
        if query.is_file(root / relative):
            return root / relative
    return None


def read_manifest(kbw: str | Path, *, root: Path) -> dict[str, Any]:
    """Run the manifest CLI of the Blattwerk repo ``root`` for ``kbw`` and return the parsed JSON object.

    The manifest may still report ``errors`` (blocking diagnostics of the
    exam); judging them is `blattwerk_catalog.catalog_from_manifest`'s job.
    Finding ``root`` next to Korrektor is `BlattwerkBridge`'s job.

    Raises:
        BlattwerkUnavailable: Blattwerk's Python missing, the call could not
            start, timed out or printed no JSON object.
    """
    return _run_cli(CLI_MODULE, ["--file", str(kbw)], root=root)


def _run_cli(module: str, arguments: Sequence[str], *, root: Path) -> dict[str, Any]:
    """Run one of Blattwerk's JSON command lines with Blattwerk's own Python and return the JSON object.

    Raises:
        BlattwerkUnavailable: See `read_manifest`.
    """
    python = blattwerk_python(root)
    if python is None:
        raise BlattwerkUnavailable(f"In {root} fehlt Blattwerks Python-Umgebung (.venv).")
    try:
        completed = run_program(
            [python, "-m", module, *arguments],
            timeout=TIMEOUT_SECONDS,
            cwd=root,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
    except ProgramTimeoutError as exc:
        raise BlattwerkUnavailable(f"Blattwerk hat nach {TIMEOUT_SECONDS} s nicht geantwortet.") from exc
    except ExternalProgramError as exc:
        raise BlattwerkUnavailable(f"Blattwerk konnte nicht gestartet werden: {exc.__cause__ or exc}") from exc
    try:
        payload = json.loads(completed.stdout.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        detail = completed.stderr.decode("utf-8", errors="replace").strip().splitlines()[-1:] or ["keine Ausgabe"]
        raise BlattwerkUnavailable(f"Blattwerk hat keine Klausurdaten geliefert ({detail[0]}).") from exc
    if not isinstance(payload, dict):
        raise BlattwerkUnavailable("Blattwerk hat keine Klausurdaten geliefert.")
    return payload


@dataclass(frozen=True)
class BlattwerkBridge:
    """Blattwerk next to this Korrektor installation; built once by the wiring.

    Attributes:
        program_root: Korrektor's program folder (handed in by the start
            script). Blattwerk is looked up on every read, so installing it
            while Korrektor runs needs no restart.
    """

    program_root: Path

    def read_manifest(self, kbw: str | Path) -> dict[str, Any]:
        """Find Blattwerk next to `program_root` and read the manifest of ``kbw`` (see `read_manifest`).

        Raises:
            BlattwerkUnavailable: Blattwerk not found, or `read_manifest` failed.
        """
        return read_manifest(kbw, root=self._root())

    def read_expectations(self, kbw: str | Path) -> dict[str, Any]:
        """The editing view of ``kbw`` as raw JSON (`blattwerk_edit_contract.view_from_answer`).

        Raises:
            BlattwerkUnavailable: Blattwerk not found, too old or the call failed.
        """
        return self._run_edit_cli(kbw)

    def edit_expectations(self, kbw: str | Path, request: dict[str, Any]) -> dict[str, Any]:
        """Blattwerk's answer to an edit ``request``: the new text of ``kbw`` or its refusal; the file stays as it is.

        The request travels through a temporary file, because external
        programs get no standard input (`bw_gui.files.run_program`).

        Raises:
            BlattwerkUnavailable: See `read_expectations`.
        """
        with scratch_file("anfrage", suffix=".json") as path:
            atomic_write_bytes(path, json.dumps(request, ensure_ascii=False).encode("utf-8"))
            return self._run_edit_cli(kbw, "--request", str(path))

    def backup(self, kbw: str | Path) -> str | None:
        """Let Blattwerk make its backup copy of ``kbw`` ("Backup beim Speichern"); its path, ``None`` = setting off.

        Raises:
            BlattwerkUnavailable: The call or the copy failed.
        """
        answer = self._run_edit_cli(kbw, "--backup")
        for error in answer.get("errors") or []:
            raise BlattwerkUnavailable(str(error.get("message")))
        return answer.get("backup_path")

    def _run_edit_cli(self, kbw: str | Path, *arguments: str) -> dict[str, Any]:
        """Run the expectation CLI for ``kbw``; a Blattwerk without it is named as too old."""
        root = self._root()
        if not query.is_file(_cli_file(root, EDIT_CLI_MODULE)):
            raise BlattwerkUnavailable(TOO_OLD_TEXT)
        return _run_cli(EDIT_CLI_MODULE, ["--file", str(kbw), *arguments], root=root)

    def _root(self) -> Path:
        """The Blattwerk repo next to `program_root`, or `BlattwerkUnavailable`."""
        root = find_blattwerk(self.program_root)
        if root is None:
            raise BlattwerkUnavailable(NOT_FOUND_TEXT)
        return root
