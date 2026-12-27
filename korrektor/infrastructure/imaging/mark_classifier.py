"""Read task marks with a small neural network, computed with numpy alone.

The network looks at one strip (`mark_candidates.cut_strip`) and answers three
questions: what kind of mark is this (none, number, letter, both), which number
(1-20), which letter (A-J)? `MarkReading.score` combines them into the
probability of any written form, so ``7C`` needs no class of its own and the
order of the tasks can weigh all readings, not just the best one.

A number may stand right at the start ("4.") or far behind a word
("Aufgabe 4"). So the network first decides which columns of the strip to look
at, once for the number and once for the letter, and reads only there; a 4 then
is the same 4 everywhere.

The weights (``mark_model.npz``) are trained by
``tools/autozuschnitt/train_classifier.py``; where the training pictures come
from is written in ``mark_model_quelle.md`` next to them.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from io import BytesIO

import numpy as np

from bw_gui.files import AssetRoot
from korrektor.core.domain.mark_sequence import Written

MODEL_FOLDER = AssetRoot(__file__)
MODEL_NAME = "mark_model.npz"
NUMBERS = 20
LETTERS = "ABCDEFGHIJ"
KINDS = 4
"""Order of the "kind" outputs: no mark, number, letter, number with letter."""

_BATCH = 32
_HOLD = 30.0
_LEARN_STEPS = 150
"""How strongly learning holds on to the trained weights (about as much as 30 samples weigh), and its steps."""


@dataclass(frozen=True)
class MarkReading:
    """What the network sees in one strip, as log probabilities, plus its ``features`` (to compare strips with each other)."""

    kind: np.ndarray
    number: np.ndarray
    letter: np.ndarray
    features: np.ndarray

    def score(self, number: int, letter: str) -> float:
        """Log probability that exactly this is written: ``(2, "")``, ``(0, "C")``, ``(2, "C")`` or ``(0, "")`` for no mark.

        Numbers and letters the network does not know have the probability 0.
        """
        if number > NUMBERS or (letter and letter not in LETTERS):
            return -np.inf
        total = float(self.kind[(1 if number else 0) + (2 if letter else 0)])
        if number:
            total += float(self.number[number - 1])
        if letter:
            total += float(self.letter[LETTERS.index(letter)])
        return total


def _log_softmax(values: np.ndarray) -> np.ndarray:
    """Log probabilities along the last axis."""
    values = values - values.max(axis=-1, keepdims=True)
    return values - np.log(np.exp(values).sum(axis=-1, keepdims=True))


def _convolve(images: np.ndarray, weight: np.ndarray, bias: np.ndarray, padding: tuple[int, int]) -> np.ndarray:
    """Convolution with a ReLU behind it; ``images`` is ``(batch, height, width, channels)``.

    ``weight`` is stored as ``(kernel height, kernel width, in, out)``. Every
    kernel position is one matrix product, which leaves the work to BLAS and
    needs no large table of image patches.
    """
    rows, columns, _, channels = weight.shape
    images = np.pad(images, ((0, 0), (padding[0],) * 2, (padding[1],) * 2, (0, 0)))
    height, width = images.shape[1] - rows + 1, images.shape[2] - columns + 1
    result = np.broadcast_to(bias, (images.shape[0], height, width, channels)).copy()
    for row in range(rows):
        for column in range(columns):
            result += images[:, row : row + height, column : column + width] @ weight[row, column]
    return np.maximum(result, 0.0, out=result)


def _adjusted(weight: np.ndarray, bias: np.ndarray, features: np.ndarray, classes: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """An output layer that also fits the samples (``features`` -> ``classes``) but stays close to what it was.

    Logistic regression with a penalty on the distance to the old weights,
    solved by accelerated gradient descent; with few samples hardly anything changes.
    """
    if not len(classes):
        return weight, bias
    scale = float(np.sqrt((features**2).mean())) or 1.0
    inputs = np.hstack([features / scale, np.ones((len(features), 1))])
    old = np.vstack([weight * scale, bias]).astype(np.float64)
    wanted = np.eye(old.shape[1])[classes]
    step = 1 / (0.5 * np.linalg.eigvalsh(inputs.T @ inputs)[-1] + _HOLD)
    current = ahead = old
    for turn in range(_LEARN_STEPS):
        error = np.exp(_log_softmax(inputs @ ahead)) - wanted
        following = ahead - step * (inputs.T @ error + _HOLD * (ahead - old))
        current, ahead = following, following + turn / (turn + 3) * (following - current)
    return (current[:-1] / scale).astype(np.float32), current[-1].astype(np.float32)


def _pool(images: np.ndarray) -> np.ndarray:
    """Largest value of every 2 × 2 block."""
    batch, height, width, channels = images.shape
    return images.reshape(batch, height // 2, 2, width // 2, 2, channels).max(axis=(2, 4))


class MarkClassifier:
    """The trained network. Create it with `load_classifier`; ``name`` changes with the shipped model."""

    def __init__(self, weights: dict[str, np.ndarray], name: str) -> None:
        self._weights = {key: values.astype(np.float32) for key, values in weights.items()}
        self.name = name

    def taught(self, features: np.ndarray, written: Sequence[Written]) -> MarkClassifier:
        """This network with its outputs for numbers and letters adjusted to samples (`MarkReading.features` and what is written there)."""
        size = self._weights["number.w"].shape[0]
        numbers = np.array([number - 1 if number <= NUMBERS else -1 for number, _letter in written])
        letters = np.array([LETTERS.index(letter) if letter and letter in LETTERS else -1 for _number, letter in written])
        weights = dict(self._weights)
        for head, seen, classes in (("number", features[:, :size], numbers), ("letter", features[:, size : 2 * size], letters)):
            known = classes >= 0
            weights[f"{head}.w"], weights[f"{head}.b"] = _adjusted(weights[f"{head}.w"], weights[f"{head}.b"], seen[known], classes[known])
        return MarkClassifier(weights, self.name)

    def read(self, strips: list[np.ndarray]) -> list[MarkReading]:
        """Read strips of `STRIP_HEIGHT` × `STRIP_WIDTH` pixels (uint8, 0 = paper)."""
        readings: list[MarkReading] = []
        for first in range(0, len(strips), _BATCH):
            readings += self._read_batch(np.stack(strips[first : first + _BATCH]))
        return readings

    def _read_batch(self, strips: np.ndarray) -> list[MarkReading]:
        """One pass through the network; layer names as in the training script."""
        w = self._weights
        images = strips[..., None].astype(np.float32) / 255.0
        for layer, pooled in (("c1", True), ("c2", True), ("c3", False), ("c4", True), ("c5", False)):
            images = _convolve(images, w[f"{layer}.w"], w[f"{layer}.b"], (1, 1))
            if pooled:
                images = _pool(images)
        images = _convolve(images, w["c6.w"], w["c6.b"], (0, 1))
        columns = _convolve(images, w["c7.w"], w["c7.b"], (0, 3))[:, 0]
        look = columns @ w["look.w"] + w["look.b"]  # (strip, column, number or letter): how much to look there
        look = np.exp(look - look.max(axis=1, keepdims=True))
        seen = np.einsum("bwi,bwc->ibc", look / look.sum(axis=1, keepdims=True), columns)
        whole = np.maximum(columns.reshape(len(columns), -1) @ w["f1.w"] + w["f1.b"], 0.0)
        features = np.concatenate([*seen, whole], axis=1)
        answers = (("kind", features), ("number", seen[0]), ("letter", seen[1]))
        kind, number, letter = (_log_softmax(seen_by @ w[f"{head}.w"] + w[f"{head}.b"]) for head, seen_by in answers)
        return [MarkReading(*parts) for parts in zip(kind, number, letter, features)]


@lru_cache(maxsize=1)
def load_classifier() -> MarkClassifier:
    """The network shipped with Korrektor (loaded once)."""
    content = MODEL_FOLDER.read_bytes(MODEL_NAME)
    with np.load(BytesIO(content)) as data:
        return MarkClassifier(dict(data), hashlib.sha256(content).hexdigest()[:12])
