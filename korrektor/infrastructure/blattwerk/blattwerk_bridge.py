"""Bridge to Blattwerk (sibling repo): read the "Klausur-Manifest" of a `.kbw` as JSON.

Blattwerk lives in its own repo and Python environment and is not installed
here, so it is not imported. Instead its own Python environment runs its CLI
``python -m blattwerk.cli.exam_manifest_cli --file <kbw>`` (contract: Blattwerk
`blattwerk/core/exam_manifest.py`; Blattwerk's package was ``app`` before Schulpilot Stufe 0.4) and this module reads the JSON from stdout.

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
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bw_gui.files import ExternalProgramError, ProgramTimeoutError, query, run_program

CLI_MODULE = "blattwerk.cli.exam_manifest_cli"
_CLI_FILE = Path("blattwerk") / "cli" / "exam_manifest_cli.py"
TIMEOUT_SECONDS = 60
NOT_FOUND_TEXT = (
    "Blattwerk wurde nicht gefunden. Der Korrektor erwartet es als Nachbarordner „blattwerk“ "
    "(neben dem Korrektor-Ordner) in einer aktuellen Version."
)


class BlattwerkUnavailable(RuntimeError):
    """Blattwerk could not deliver a manifest (not found, failed, no JSON); German message."""


def find_blattwerk(program_root: Path) -> Path | None:
    """The Blattwerk repo next to ``program_root`` (or one level higher), if it has the manifest CLI."""
    for candidate in (program_root.parent / "blattwerk", program_root.parent.parent / "blattwerk"):
        if query.is_file(candidate / _CLI_FILE):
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
    python = blattwerk_python(root)
    if python is None:
        raise BlattwerkUnavailable(f"In {root} fehlt Blattwerks Python-Umgebung (.venv).")
    try:
        completed = run_program(
            [python, "-m", CLI_MODULE, "--file", str(kbw)],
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
        root = find_blattwerk(self.program_root)
        if root is None:
            raise BlattwerkUnavailable(NOT_FOUND_TEXT)
        return read_manifest(kbw, root=root)
