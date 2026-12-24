"""Windows-safe exam folder names - the one rule for import subfolders and renamed exam folders."""

from __future__ import annotations

from korrektor.infrastructure.repositories.file_utils import sanitize_filename_stem


def folder_name_for(name: str) -> str | None:
    """Windows-safe folder name for ``name`` (spaces kept); ``None`` if nothing valid remains.

    Used for the per-Klausur subfolders of the PDF import and for renaming an
    exam folder ("Klausurdaten bearbeiten"), so both accept the same names.
    """
    return sanitize_filename_stem(name, replace_spaces_with=None)
