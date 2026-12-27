"""Make the character model listen to what the teacher has confirmed (`core/domain/mark_samples`).

Only the last layer is adjusted, the one that turns features into numbers and
letters (`MarkClassifier.taught`); this takes a fraction of a second. Whether a
place is a mark at all stays with the shipped model: the samples hold far too few
of the many places without a mark, and learning that from them found fewer
marks (practice pages, persons for adjusting: 84 % right before, 50-83 % after).

With numbers and letters alone the gain is small. Learned from 202 marks of other
persons: 83.9 -> 85.0 % right for the persons for adjusting, 81.2 -> 83.8 % for
those held back; wrong suggestions 9.1 -> 9.0 % and 11.0 -> 10.1 %.
"""

from __future__ import annotations

import zlib
from collections.abc import Generator, Sequence
from dataclasses import replace

import numpy as np

from korrektor.core.domain.mark_samples import MarkSample, marks_to_learn
from korrektor.core.domain.mark_suggestions import SettledFrame
from korrektor.infrastructure.imaging import tuning
from korrektor.infrastructure.imaging.analysis_progress import Progress
from korrektor.infrastructure.imaging.mark_classifier import MarkClassifier, load_classifier
from korrektor.infrastructure.imaging.mark_reader import ReadPlaces

_FEATURES = np.float16
_PER_STEP = 8
"""Strips read again per step after a change of the model (about 0.1 s)."""


def samples_from(read: ReadPlaces, frames: Sequence[SettledFrame], page: str) -> list[MarkSample]:
    """The marks to learn from the saved ``frames`` of one read page; ``page`` is its `page_key`."""
    model = load_classifier().name
    return [
        MarkSample(
            page,
            written,
            zlib.compress(read.places[index].strip.tobytes()),
            read.places[index].reading.features.astype(_FEATURES).tobytes(),
            model,
        )
        for index, written in marks_to_learn(read.page, frames)
    ]


def _strip(sample: MarkSample) -> np.ndarray:
    """The picture of a sample."""
    return np.frombuffer(zlib.decompress(sample.strip), dtype=np.uint8).reshape(tuning.STRIP_HEIGHT, tuning.STRIP_WIDTH)


def learned_classifier(samples: Sequence[MarkSample]) -> Generator[Progress, None, tuple[MarkClassifier, list[MarkSample] | None]]:
    """The shipped model adjusted to ``samples``; yields progress in short steps.

    Returns:
        The model, and all samples with new features if some came from an
        older model (they have to be stored then), else ``None``.
    """
    shipped = load_classifier()
    old = [index for index, sample in enumerate(samples) if sample.model != shipped.name]
    current = list(samples)
    for first in range(0, len(old), _PER_STEP):
        yield Progress(first, len(old), "Gelerntes auf das neue Modell übertragen")
        part = old[first : first + _PER_STEP]
        for index, reading in zip(part, shipped.read([_strip(samples[index]) for index in part])):
            current[index] = replace(samples[index], features=reading.features.astype(_FEATURES).tobytes(), model=shipped.name)
    if not current:
        return shipped, None
    features = np.stack([np.frombuffer(sample.features, dtype=_FEATURES) for sample in current]).astype(np.float32)
    return shipped.taught(features, [sample.written for sample in current]), current if old else None
