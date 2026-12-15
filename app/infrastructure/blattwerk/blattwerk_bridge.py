"""Bridge to Blattwerk (sibling repo): read the "Klausur-Manifest" of a `.kbw` as JSON.

Blattwerk and Korrektor both have a top-level ``app`` package, so Blattwerk
cannot be imported here. Instead its own Python environment runs its CLI
``python -m app.cli.exam_manifest_cli --file <kbw>`` (contract: Blattwerk
`app/core/exam_manifest.py`) and this module reads the JSON from stdout.

Blattwerk is found like bw-gui (`bw_libs/shared_gui_core.py`): as the sibling
folder ``<parent>/blattwerk`` of this program, else one level higher - never a
machine-specific path. A valid installation has the CLI module and a
``.venv`` with Python. Every failure becomes a `BlattwerkUnavailable` with a
German message the GUI shows as is.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

CLI_MODULE = "app.cli.exam_manifest_cli"
_CLI_FILE = Path("app") / "cli" / "exam_manifest_cli.py"
TIMEOUT_SECONDS = 60
_PROGRAM_ROOT = Path(__file__).resolve().parents[3]


class BlattwerkUnavailable(RuntimeError):
    """Blattwerk could not deliver a manifest (not found, failed, no JSON); German message."""


def find_blattwerk(program_root: Path = _PROGRAM_ROOT) -> Path | None:
    """The Blattwerk repo next to ``program_root`` (or one level higher), if it has the manifest CLI."""
    for candidate in (program_root.parent / "blattwerk", program_root.parent.parent / "blattwerk"):
        if (candidate / _CLI_FILE).is_file():
            return candidate
    return None


def blattwerk_python(root: Path) -> Path | None:
    """Python of Blattwerk's own ``.venv`` (Windows or POSIX layout), if present."""
    for relative in (Path(".venv") / "Scripts" / "python.exe", Path(".venv") / "bin" / "python"):
        if (root / relative).is_file():
            return root / relative
    return None


def read_manifest(kbw: str | Path, *, root: Path | None = None) -> dict[str, Any]:
    """Run Blattwerk's manifest CLI for ``kbw`` and return the parsed JSON object.

    The manifest may still report ``errors`` (blocking diagnostics of the
    exam); judging them is `blattwerk_catalog.catalog_from_manifest`'s job.

    Raises:
        BlattwerkUnavailable: Blattwerk or its Python missing, the call failed,
            timed out or printed no JSON object.
    """
    root = root if root is not None else find_blattwerk()
    if root is None:
        raise BlattwerkUnavailable(
            "Blattwerk wurde nicht gefunden. Der Korrektor erwartet es als Nachbarordner „blattwerk“ "
            "(neben dem Korrektor-Ordner) in einer aktuellen Version."
        )
    python = blattwerk_python(root)
    if python is None:
        raise BlattwerkUnavailable(f"In {root} fehlt Blattwerks Python-Umgebung (.venv).")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        completed = subprocess.run(
            [str(python), "-m", CLI_MODULE, "--file", str(kbw)],
            cwd=root,
            capture_output=True,
            timeout=TIMEOUT_SECONDS,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            creationflags=flags,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise BlattwerkUnavailable(f"Blattwerk hat nach {TIMEOUT_SECONDS} s nicht geantwortet.") from exc
    except OSError as exc:
        raise BlattwerkUnavailable(f"Blattwerk konnte nicht gestartet werden: {exc}") from exc
    try:
        payload = json.loads(completed.stdout.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        detail = completed.stderr.decode("utf-8", errors="replace").strip().splitlines()[-1:] or ["keine Ausgabe"]
        raise BlattwerkUnavailable(f"Blattwerk hat keine Klausurdaten geliefert ({detail[0]}).") from exc
    if not isinstance(payload, dict):
        raise BlattwerkUnavailable("Blattwerk hat keine Klausurdaten geliefert.")
    return payload
