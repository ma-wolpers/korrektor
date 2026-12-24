from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AppInfo:
    """Canonical identity metadata for the application."""

    name: str
    version: str
    appdata_folder: str
    window_title: str


# Single source of the version: APP_INFO uses it, and pyproject.toml reads it
# statically (setuptools ``attr`` needs a module-level name) for ``pip install -e``.
VERSION = "0.1.0-dev"

APP_INFO = AppInfo(
    name="Korrektor",
    version=VERSION,
    appdata_folder="korrektor",
    window_title="Korrektor",
)
