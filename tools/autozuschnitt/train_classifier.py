"""Train the character model of the automatic Zuschnitt (needs PyTorch, runs outside Korrektor's environment).

::

    python -m tools.autozuschnitt.train_classifier pictures <glyph store> <folder> --lines 400000
    python -m tools.autozuschnitt.train_classifier train <folder> --epochs 6
    python -m tools.autozuschnitt.train_classifier blend <net.pt> <net.pt>

``pictures`` writes artificial line starts (`artificial_lines`) to disk, one
tenth of the NIST writers is only used for the test part. ``train`` fits the
network and writes ``mark_model.npz`` into the Korrektor package. ``blend``
averages the weights of a network and its further trained version, which reads
real pages better than either. No picture of a student is involved; the practice pages only measure the result
(`evaluate`).
"""

from __future__ import annotations

import argparse
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import torch
from torch import nn
from torch.nn import functional

from korrektor.infrastructure.imaging import tuning
from korrektor.infrastructure.imaging.mark_classifier import KINDS, LETTERS, MODEL_FOLDER, MODEL_NAME, NUMBERS
from tools.autozuschnitt.artificial_lines import examples
from tools.autozuschnitt.glyphs import GlyphStore

_LINES_PER_JOB = 500
_TEST_SHARE = 25
_COLUMN = 96
_WHOLE = 64
"""Features per column of the strip and of the strip as a whole."""
_CONTINUED = 0.77
"""Share of the empty line ends without a mark that get more writing, so that they are as rare as with a mark."""


class MarkNet(nn.Module):
    """The network of `mark_classifier` with batch normalisation, which `exported` folds into the weights."""

    def __init__(self) -> None:
        super().__init__()
        sizes = {"c1": (1, 16), "c2": (16, 32), "c3": (32, 48), "c4": (48, 48), "c5": (48, 96)}
        self.convolutions = nn.ModuleDict({name: nn.Conv2d(*size, 3, padding=1, bias=False) for name, size in sizes.items()})
        self.convolutions["c6"] = nn.Conv2d(96, _COLUMN, (5, 3), padding=(0, 1), bias=False)
        self.convolutions["c7"] = nn.Conv2d(_COLUMN, _COLUMN, (1, 7), padding=(0, 3), bias=False)
        self.norms = nn.ModuleDict({name: nn.BatchNorm2d(layer.out_channels) for name, layer in self.convolutions.items()})
        columns = tuning.STRIP_WIDTH // 8
        self.look, self.place = nn.Linear(_COLUMN, 2, bias=False), nn.Parameter(torch.zeros(columns, 2))
        self.f1 = nn.Linear(_COLUMN * columns, _WHOLE)
        self.kind = nn.Linear(2 * _COLUMN + _WHOLE, KINDS)
        self.number, self.letter = nn.Linear(_COLUMN, NUMBERS), nn.Linear(_COLUMN, len(LETTERS))

    def forward(self, images: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        for name, layer in self.convolutions.items():
            images = functional.relu(self.norms[name](layer(images)))
            if name in ("c1", "c2", "c4"):
                images = functional.max_pool2d(images, 2)
        columns = functional.dropout(images[:, :, 0].permute(0, 2, 1), 0.1, self.training)
        seen = torch.einsum("bwi,bwc->bic", torch.softmax(self.look(columns) + self.place, 1), columns)
        whole = functional.relu(self.f1(columns.flatten(1)))
        features = functional.dropout(torch.cat([seen.flatten(1), whole], 1), 0.2, self.training)
        return self.kind(features), self.number(features[:, :_COLUMN]), self.letter(features[:, _COLUMN : 2 * _COLUMN])

    def exported(self) -> dict[str, np.ndarray]:
        """Weights in the layout `mark_classifier` computes with, half precision."""
        weights = {}
        for name, layer in self.convolutions.items():
            norm = self.norms[name]
            scale = norm.weight / torch.sqrt(norm.running_var + norm.eps)
            weights[f"{name}.w"] = (layer.weight * scale[:, None, None, None]).permute(2, 3, 1, 0)
            weights[f"{name}.b"] = norm.bias - norm.running_mean * scale
        for name in ("f1", "kind", "number", "letter"):
            layer = getattr(self, name)
            weights[f"{name}.w"], weights[f"{name}.b"] = layer.weight.T, layer.bias
        weights["look.w"], weights["look.b"] = self.look.weight.T, self.place
        return {name: values.detach().numpy().astype(np.float16) for name, values in weights.items()}


_store: GlyphStore | None = None


def _open_store(folder: Path) -> None:
    """Start a worker process."""
    global _store
    _store = GlyphStore(folder)


def _draw(job: tuple[Path, int, bool]) -> None:
    """Write pictures and labels of `_LINES_PER_JOB` artificial lines into one file."""
    path, seed, held_back = job
    rng = np.random.default_rng(seed)
    writers = _store.writers(held_back=held_back)
    found = [example for _ in range(_LINES_PER_JOB) for example in examples(rng, _store, writers)]
    unfinished = path.with_suffix(".tmp.npz")
    np.savez(unfinished, strips=np.stack([e.strip for e in found]), labels=np.array([(e.number, e.letter) for e in found], dtype=np.uint8))
    unfinished.replace(path)


def draw_pictures(glyphs: Path, folder: Path, lines: int, seed: int, processes: int) -> None:
    """Write ``train_*.npz``/``test_*.npz``; files that exist are kept, so an interrupted run simply goes on."""
    folder.mkdir(parents=True, exist_ok=True)
    jobs = []
    for number in range(lines // _LINES_PER_JOB):
        held_back = number % _TEST_SHARE == 0
        path = folder / f"{'test' if held_back else 'train'}_{seed}_{number:05d}.npz"
        if not path.exists():
            jobs.append((path, seed * 1_000_000 + number, held_back))
    with Pool(processes, _open_store, (glyphs,)) as pool:
        for done, _ in enumerate(pool.imap_unordered(_draw, jobs), start=1):
            if done % 20 == 0:
                print(f"{done}/{len(jobs)}", flush=True)


def _load(folder: Path, name: str) -> tuple[torch.Tensor, torch.Tensor]:
    """Strips and labels of one part ("train" or "test")."""
    strips, labels = [], []
    for path in sorted(folder.glob(f"{name}_*[0-9].npz")):
        with np.load(path) as data:
            strips.append(data["strips"])
            labels.append(data["labels"])
    return torch.from_numpy(np.concatenate(strips)), torch.from_numpy(np.concatenate(labels).astype(np.int64))


def _loss(outputs: tuple[torch.Tensor, ...], labels: torch.Tensor) -> torch.Tensor:
    """Negative log probability of what is written: number and letter only count where they are written."""
    kind, number, letter = outputs
    has_number, has_letter = labels[:, 0] > 0, labels[:, 1] > 0
    total = functional.cross_entropy(kind, has_number.long() + 2 * has_letter.long(), label_smoothing=0.02)
    if has_number.any():
        total = total + functional.cross_entropy(number[has_number], labels[has_number, 0] - 1, label_smoothing=0.02) * has_number.float().mean()
    if has_letter.any():
        total = total + functional.cross_entropy(letter[has_letter], labels[has_letter, 1] - 1, label_smoothing=0.02) * has_letter.float().mean()
    return total


def _continued(strips: torch.Tensor, labels: torch.Tensor) -> torch.Tensor:
    """Let the line go on behind most places without a mark whose strip ends empty.

    The artificial lines end soon, so strips without a mark are empty on the
    right twice as often as those with one. The model would take that for a
    sign ("nothing follows = no mark"), which it is not on real pages. The end
    of a strip with a mark, well behind the writing, evens out the shares.
    """
    written = strips.amax(1) > 0
    width = strips.shape[2]
    end = width - written.flip(1).long().argmax(1)
    end[~written.any(1)] = 0
    marks = (labels.sum(1) > 0).nonzero()[:, 0]
    if not len(marks):
        return strips
    hollow = (labels.sum(1) == 0) & (end < width - 30) & (torch.rand(len(strips)) < _CONTINUED)
    behind = torch.arange(width)[None] >= end[:, None] + 1.7 * tuning.STRIP_CHARACTER_PX
    return torch.where((hollow[:, None] & behind)[:, None], strips[marks[torch.randint(len(marks), (len(strips),))]], strips)


def _shaken(strips: torch.Tensor) -> torch.Tensor:
    """Every picture a little different in every epoch: slant, size, position, line width and strength."""
    images, count = strips[:, None].float() / 255.0, len(strips)
    spread = lambda width: (torch.rand(count) * 2 - 1) * width  # noqa: E731
    shape = tuning.STRIP_WIDTH / tuning.STRIP_HEIGHT
    turn = spread(0.03)
    wide, high = 1 + spread(0.14), 1 + spread(0.12)
    left = wide - 1 + spread(3.0 / tuning.STRIP_WIDTH * 2)  # widen from the left edge, where the mark starts
    grid = torch.stack(
        [torch.stack([wide, (spread(0.25) + turn) / shape, left], 1), torch.stack([-turn * shape, high, spread(0.1)], 1)], 1
    )
    images = functional.grid_sample(images, functional.affine_grid(grid, list(images.shape), align_corners=False), align_corners=False)
    chance = torch.rand(count)
    wider = functional.max_pool2d(images, 3, 1, 1)
    thinner = -functional.max_pool2d(-images, 3, 1, 1)
    images = torch.where((chance < 0.12)[:, None, None, None], 0.5 * (images + wider), images)
    images = torch.where((chance > 0.88)[:, None, None, None], 0.5 * (images + thinner), images)
    return (images * (0.7 + 0.6 * torch.rand(count, 1, 1, 1))).clamp(0, 1).contiguous(memory_format=torch.channels_last)


@torch.no_grad()
def test_report(net: MarkNet, strips: torch.Tensor, labels: torch.Tensor) -> str:
    """Shares read correctly on writers the network never saw."""
    net.eval()
    outputs = [net(part[:, None].float() / 255.0) for part in strips.split(512)]
    kind, number, letter = (torch.cat([o[i] for o in outputs]).argmax(1) for i in range(3))
    truth = (labels[:, 0] > 0).long() + 2 * (labels[:, 1] > 0).long()
    whole = (kind == truth) & ((labels[:, 0] == 0) | (number + 1 == labels[:, 0])) & ((labels[:, 1] == 0) | (letter + 1 == labels[:, 1]))
    mark = truth > 0
    return f"Marken ganz richtig {whole[mark].float().mean():.3f}, Nicht-Marken erkannt {whole[~mark].float().mean():.3f}"


def train(folder: Path, epochs: int, batch: int, rate: float, start: Path | None) -> None:
    """Fit the network and write the weights into the package after every epoch."""
    strips, labels = _load(folder, "train")
    test = _load(folder, "test")
    net = MarkNet().to(memory_format=torch.channels_last)  # on a CPU 1.7 times as fast as the usual layout
    if start is not None:
        net.load_state_dict(torch.load(start))
    steps = len(strips) // batch
    optimizer = torch.optim.AdamW(net.parameters(), rate, weight_decay=0.01)
    schedule = torch.optim.lr_scheduler.OneCycleLR(optimizer, rate, total_steps=steps * epochs, pct_start=0.15)
    for epoch in range(epochs):
        net.train()
        begin, order, running = time.time(), torch.randperm(len(strips)), 0.0
        for step in range(steps):
            chosen = order[step * batch : (step + 1) * batch]
            loss = _loss(net(_shaken(_continued(strips[chosen], labels[chosen]))), labels[chosen])
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
            schedule.step()
            running = loss.item() if not step else 0.98 * running + 0.02 * loss.item()
            if step % 200 == 0:
                print(f"  {epoch + 1}.{step:5d}/{steps} Fehler {running:.3f}, {(step + 1) * batch / (time.time() - begin):.0f} Bilder/s", flush=True)
        print(f"Durchgang {epoch + 1}: {test_report(net, *test)}, {time.time() - begin:.0f} s", flush=True)
        torch.save(net.state_dict(), folder / "net.pt")
        np.savez_compressed(MODEL_FOLDER.path_for_library(MODEL_NAME), **net.exported())


def blend(first: Path, second: Path) -> None:
    """Write the mean of two networks into the package; the second must be trained on from the first (``--start``)."""
    one, other = torch.load(first), torch.load(second)
    net = MarkNet()
    net.load_state_dict({name: (one[name] + value) / 2 if value.is_floating_point() else value for name, value in other.items()})
    np.savez_compressed(MODEL_FOLDER.path_for_library(MODEL_NAME), **net.exported())


def main() -> None:
    """Command line."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    pictures = commands.add_parser("pictures")
    pictures.add_argument("glyphs", type=Path)
    pictures.add_argument("folder", type=Path)
    pictures.add_argument("--lines", type=int, default=400_000)
    pictures.add_argument("--seed", type=int, default=1)
    pictures.add_argument("--processes", type=int, default=6)
    fit = commands.add_parser("train")
    fit.add_argument("folder", type=Path)
    fit.add_argument("--epochs", type=int, default=6)
    fit.add_argument("--batch", type=int, default=128)
    fit.add_argument("--rate", type=float, default=3e-3)
    fit.add_argument("--start", type=Path, help="weights of an earlier run (net.pt)")
    mix = commands.add_parser("blend")
    mix.add_argument("first", type=Path)
    mix.add_argument("second", type=Path)
    options = parser.parse_args()
    if options.command == "pictures":
        draw_pictures(options.glyphs, options.folder, options.lines, options.seed, options.processes)
    elif options.command == "blend":
        blend(options.first, options.second)
    else:
        train(options.folder, options.epochs, options.batch, options.rate, options.start)


if __name__ == "__main__":
    main()
