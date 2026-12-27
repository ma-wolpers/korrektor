from __future__ import annotations

from base64 import b64decode, b64encode
from collections.abc import Collection, Sequence
from pathlib import Path

from bw_gui.files import AppPaths, atomic_write_json, delete_file, read_json_or_default

from korrektor.core.domain.mark_samples import MarkSample

MOST_SAMPLES = 4000
"""The oldest ones are forgotten beyond this (about 8 MB)."""


class JsonMarkSampleRepository:
    """What Korrektor has learned from handwritten task marks, in `gelernte_marken.json` of the app data folder.

    Holds nothing but small pictures of line starts ("2a)") with what is written
    there and an anonymous name of the page (`mark_samples.page_key`); no names,
    no exam titles. It never leaves this computer. A broken file counts as
    empty: what was learned is a help, no data the teacher entered.
    """

    def __init__(self, *, app_name: str, base_dir: Path) -> None:
        self._file = AppPaths.discover(app_name, start_dir=base_dir).data_dir / "gelernte_marken.json"

    def load(self) -> list[MarkSample]:
        """All samples, the oldest first.

        Raises:
            FileServiceError: The file exists but cannot be read now (locked). It must not count as empty, or the next save would lose it.
        """
        raw = read_json_or_default(self._file, {}, tolerate={"missing", "invalid"})
        return [
            MarkSample(item["page"], (item["number"], item["letter"]), b64decode(item["strip"]), b64decode(item["features"]), item["model"])
            for item in raw.get("marks", [])
        ]

    def replace_pages(self, pages: Collection[str], samples: Sequence[MarkSample]) -> None:
        """Everything known about ``pages`` is now ``samples``."""
        before = self.load()
        after = [sample for sample in before if sample.page not in pages] + list(samples)
        if set(after) != set(before):
            self.save(after)

    def save(self, samples: Sequence[MarkSample]) -> None:
        """Store exactly ``samples``."""
        marks = [
            {
                "page": sample.page,
                "number": sample.written[0],
                "letter": sample.written[1],
                "strip": b64encode(sample.strip).decode(),
                "features": b64encode(sample.features).decode(),
                "model": sample.model,
            }
            for sample in samples[-MOST_SAMPLES:]
        ]
        atomic_write_json(self._file, {"marks": marks})

    def clear(self) -> None:
        """Forget everything."""
        delete_file(self._file, missing_ok=True)
