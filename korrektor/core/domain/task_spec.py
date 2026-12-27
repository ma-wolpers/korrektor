"""Task input with shorthand: "4a-d:1,4,2,3;5a:2;6b-c:1,4" (pure, no GUI).

Grammar (binding, see ARCHITEKTUR "Aufgaben-Eingabe"):

- Entries are separated by ``;`` or line breaks; an entry is ``Codes[:Punkte]``.
- ``Codes`` is one code or a run at the *end* of the code: a single letter
  run (``4a-d``), a digit run (``2.1-4`` -> 2.1 … 2.4, ``1-3``) or the long
  form (``4a-4d``). Codes are canonical upper case (``4a`` -> ``4A``);
  reversed or mixed runs are rejected.
- Points for **one** code: ``,`` is the decimal comma (``5a:1,5`` = 1.5).
- Points for **n > 1** codes: exactly n values separated by ``,`` or one
  value for all; decimals inside such a list use ``.`` (``4a-b:1.5,2``).
- No ``:`` means "no points" (``None``) - only allowed where the caller
  accepts references to existing tasks. ``4a:`` (empty value) is an error.
- A code may occur only once per input.
- A code never contains ``,`` or whitespace: ``3d,e`` or ``3d e`` is an error
  (several tasks: ``3d:2; 3e:1`` or the run ``3d-e:2,1``), never one task.
- **Bonus:** a ``?`` directly after a value marks a bonus task (its points do not
  count into the exam's maximum): ``2c:2?``, ``5a:1,5?``. A shared value applies
  with its marker to all codes (``4a-c:2?`` = three bonus tasks); in a list only
  the marked value is bonus (``4a-c:1,2?,3`` = only 4B). ``?`` anywhere else - in a
  code (``2c?``) or twice (``2??``) - is an error.

`format_task_specs` is the inverse: it compresses consecutive codes back
into runs, so ``parse(format(parse(x))) == parse(x)`` for every valid ``x``.

`expand_main_task_references` runs *after* parsing, where the caller knows the
exam's tasks: a reference without points to a main task that does not exist
itself (``2``, also from a run ``1-4``) becomes its existing subtasks
(``2A; 2B``); see `subtask_codes` for what counts as a subtask.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from dataclasses import dataclass

_CODE_TAIL = re.compile(r"^(.*?)([A-Za-z]+|\d+)$")
_BONUS = "?"
_BONUS_HINT = "? markiert eine Bonusaufgabe und steht einmal direkt hinter den Punkten (z. B. 2c:2?)."


@dataclass(frozen=True)
class TaskSpec:
    """One parsed task: canonical ``code``, ``points`` (``None`` = reference to an existing task), ``bonus``."""

    code: str
    points: float | None
    bonus: bool = False


@dataclass(frozen=True)
class TaskSpecParseResult:
    """Parsed entries in input order, or a German ``error`` message (then ``items`` is empty)."""

    items: tuple[TaskSpec, ...]
    error: str | None = None


class _SpecError(ValueError):
    pass


def parse_task_specs(text: str, *, require_points: bool = True) -> TaskSpecParseResult:
    """Parse the task input (quick or form mode); see the module docstring for the grammar."""
    items: list[TaskSpec] = []
    seen: set[str] = set()
    try:
        for entry in (part.strip() for part in re.split(r"[;\n]", text)):
            if not entry:
                continue
            for spec in _parse_entry(entry, require_points):
                if spec.code in seen:
                    raise _SpecError(f"„{spec.code}“ kommt mehrfach vor.")
                seen.add(spec.code)
                items.append(spec)
    except _SpecError as exc:
        return TaskSpecParseResult(items=(), error=str(exc))
    return TaskSpecParseResult(items=tuple(items))


def _parse_entry(entry: str, require_points: bool) -> list[TaskSpec]:
    """One ``Codes[:Punkte]`` entry -> its task specs."""
    if entry.count(":") > 1:
        raise _SpecError(f"„{entry}“: zu viele Doppelpunkte (Form: 4a:2 oder 4a-c:1,2,1).")
    codes_text, _, points_text = entry.partition(":")
    codes = _expand_codes(codes_text.strip(), entry)
    if ":" not in entry:
        if require_points:
            raise _SpecError(f"„{entry}“: Punkte fehlen (z. B. {codes[0]}:2).")
        return [TaskSpec(code, None) for code in codes]
    points = _parse_points(points_text.strip(), len(codes), entry)
    return [TaskSpec(code, value, bonus) for code, (value, bonus) in zip(codes, points)]


def _expand_codes(text: str, entry: str) -> list[str]:
    """``4a-d`` -> ``[4A, 4B, 4C, 4D]``; a single code -> ``[CODE]``.

    Every resulting code is checked by `_reject_list_separators`, so a list
    attempt like ``3d,e`` fails instead of becoming one task ``3D,E``.
    """
    codes = _expand_code_run(text, entry)
    for code in codes:
        _reject_list_separators(code, entry)
    return codes


def _reject_list_separators(code: str, entry: str) -> None:
    """Reject a code containing ``,`` or whitespace: such input means several tasks, never one.

    Without this check ``3d,e:2,1`` became **one** task ``3D,E`` with 2.1
    points (``,`` is the decimal comma for a single code), and later
    references to ``3D`` failed as unknown. Only these two separators are
    rejected (user decision 2026-12-01); spaces *around* the run's ``-``
    (``4a - d``) are stripped before and stay allowed. GRENZE: other
    characters (``)``, ``/`` …) remain allowed in codes.
    """
    if "," in code or any(char.isspace() for char in code):
        raise _SpecError(
            f"„{entry}“: „{code}“ ist kein einzelner Aufgaben-Code. Mehrere Aufgaben mit ; trennen "
            "(z. B. 3d:2; 3e:1) oder als Bereich angeben (3d-e:2,1)."
        )


def _expand_code_run(text: str, entry: str) -> list[str]:
    """Expand the codes part of an entry (one code or a run at the code's end), without the separator check."""
    if not text:
        raise _SpecError(f"„{entry}“: Aufgaben-Code fehlt.")
    if _BONUS in text:
        raise _SpecError(f"„{entry}“: {_BONUS_HINT}")
    if text.count("-") > 1:
        raise _SpecError(f"„{entry}“: nur ein Bindestrich pro Bereich erlaubt (z. B. 4a-d).")
    if "-" not in text:
        return [text.upper()]
    left, right = (part.strip() for part in text.split("-"))
    match = _CODE_TAIL.match(left)
    if not right or match is None:
        raise _SpecError(f"„{entry}“: unvollständiger Bereich (z. B. 4a-d oder 2.1-4).")
    prefix, start = match.group(1), match.group(2)
    end_match = _CODE_TAIL.match(right)
    end = right
    if end_match is not None and end_match.group(1):
        if end_match.group(1).upper() != prefix.upper():
            raise _SpecError(f"„{entry}“: Anfang und Ende gehören nicht zur selben Aufgabe.")
        end = end_match.group(2)
    if start.isdigit() and end.isdigit():
        first, last = int(start), int(end)
        width = len(start) if start.startswith("0") else 0
        values = [str(number).zfill(width) for number in range(first, last + 1)]
    elif start.isalpha() and end.isalpha() and len(start) == 1 and len(end) == 1:
        first, last = ord(start.upper()), ord(end.upper())
        values = [chr(number) for number in range(first, last + 1)]
    else:
        raise _SpecError(f"„{entry}“: Bereich nur über einen Buchstaben (4a-d) oder Zahlen (2.1-4).")
    if not values:
        raise _SpecError(f"„{entry}“: Bereich läuft rückwärts.")
    return [f"{prefix}{value}".upper() for value in values]


def _parse_points(text: str, count: int, entry: str) -> list[tuple[float, bool]]:
    """``(points, bonus)`` for ``count`` codes: decimal comma for one code, list or shared value for several."""
    if not text:
        raise _SpecError(f"„{entry}“: Punktwert fehlt nach dem Doppelpunkt.")
    if count == 1:
        if text.count(",") > 1:
            raise _SpecError(f"„{entry}“: eine Aufgabe, aber mehrere Punktwerte.")
        return [_value(text, entry, decimal_comma=True)]
    parts = [part.strip() for part in text.split(",")]
    if len(parts) == 1:
        return [_value(parts[0], entry)] * count
    if any(not part for part in parts):
        raise _SpecError(f"„{entry}“: ein Punktwert fehlt.")
    if len(parts) != count:
        raise _SpecError(f"„{entry}“: {count} Aufgaben, aber {len(parts)} Punktwerte.")
    return [_value(part, entry) for part in parts]


def _value(text: str, entry: str, *, decimal_comma: bool = False) -> tuple[float, bool]:
    """One value with an optional trailing bonus marker: ``"2?"`` -> ``(2.0, True)``."""
    bonus = text.endswith(_BONUS)
    number_text = text[: -len(_BONUS)].strip() if bonus else text
    if _BONUS in number_text or not number_text:
        raise _SpecError(f"„{entry}“: {_BONUS_HINT}")
    if decimal_comma:
        number_text = number_text.replace(",", ".")
    return _number(number_text, entry), bonus


def _number(text: str, entry: str) -> float:
    """Parse one points value (``.`` as decimal point); must be a finite number >= 0."""
    try:
        value = float(text)
    except ValueError:
        raise _SpecError(f"„{entry}“: „{text}“ ist keine Zahl.") from None
    if not math.isfinite(value) or value < 0:
        raise _SpecError(f"„{entry}“: Punkte müssen eine Zahl ≥ 0 sein.")
    return value


def format_task_specs(items, *, separator: str = "; ") -> str:
    """Inverse of `parse_task_specs`: consecutive codes with the same prefix become runs.

    ``items`` may be `TaskSpec`s or ``(code, points[, bonus])`` tuples. Runs are
    only formed among entries that all have points or all have none; equal values
    with equal bonus markers collapse to one shared value (``4A-D:2``, ``4A-C:2?``),
    otherwise every value carries its own marker (``4A-C:2,2?,2``).
    """
    specs = [item if isinstance(item, TaskSpec) else TaskSpec(*item) for item in items]
    groups: list[list[TaskSpec]] = []
    for spec in specs:
        if groups and _continues_run(groups[-1][-1], spec):
            groups[-1].append(spec)
        else:
            groups.append([spec])
    return separator.join(_format_group(group) for group in groups)


def _continues_run(previous: TaskSpec, current: TaskSpec) -> bool:
    """True if ``current`` directly follows ``previous`` in a run (same prefix, next letter/number, both with or both without points)."""
    if (previous.points is None) != (current.points is None):
        return False
    before, after = _CODE_TAIL.match(previous.code), _CODE_TAIL.match(current.code)
    if before is None or after is None or before.group(1) != after.group(1):
        return False
    a, b = before.group(2), after.group(2)
    if a.isalpha() and b.isalpha() and len(a) == len(b) == 1:
        return ord(b) == ord(a) + 1
    if a.isdigit() and b.isdigit():
        same_width = len(a) == len(b) or not (a.startswith("0") or b.startswith("0"))
        return same_width and int(b) == int(a) + 1
    return False


def _format_group(group: list[TaskSpec]) -> str:
    """Format one run: a single code, ``4A-D`` without points, or with one shared or n individual values."""
    if len(group) == 1:
        spec = group[0]
        if spec.points is None:
            return spec.code
        return f"{spec.code}:{_format_number(spec.points, decimal=',')}{_BONUS if spec.bonus else ''}"
    match = _CODE_TAIL.match(group[-1].code)
    codes = f"{group[0].code}-{match.group(2)}"
    if group[0].points is None:
        return codes
    first = group[0]
    if all(spec.points == first.points and spec.bonus == first.bonus for spec in group):
        return f"{codes}:{_format_number(first.points, decimal='.')}{_BONUS if first.bonus else ''}"
    return f"{codes}:" + ",".join(f"{_format_number(spec.points, decimal='.')}{_BONUS if spec.bonus else ''}" for spec in group)


def _format_number(value: float, *, decimal: str) -> str:
    """``1.5`` with the given decimal separator (``,`` for a single code, ``.`` inside lists)."""
    return f"{value:g}".replace(".", decimal)


def task_sort_key(code: str) -> tuple:
    """Natural order of task codes: ``2 < 4A < 4B < 10A``; ``2.1 < 2.10``."""
    return tuple((0, int(part), "") if part.isdigit() else (1, 0, part) for part in re.findall(r"\d+|\D+", code.upper()))


def main_task_of(code: str) -> str:
    """Main task of a (sub)task: the code without its trailing letter run (``4A`` -> ``4``, ``2.1B`` -> ``2.1``)."""
    stripped = re.sub(r"[A-Za-z]+$", "", code.strip().upper())
    return stripped or code.strip().upper()


def _same_kind(before: str, after: str) -> bool:
    """True if both characters are digits or both are letters (no boundary between them)."""
    return (before.isdigit() and after.isdigit()) or (before.isalpha() and after.isalpha())


def codes_without_number(items: Iterable[TaskSpec], known_codes: Iterable[str]) -> list[str]:
    """Bare letters that only say which subtask is meant (``C``), not of which task.

    With points (``C:2``) or as a known code it is a task called "C".
    """
    known = set(known_codes)
    return [item.code for item in items if len(item.code) == 1 and item.code.isalpha() and item.points is None and item.code not in known]


def subtask_codes(code: str, existing_codes: Iterable[str]) -> list[str]:
    """Those of ``existing_codes`` that lie below ``code``, in natural order.

    A code lies below ``code`` if it starts with it and continues at a token
    boundary: ``2`` -> ``2A``, ``2B``, ``2.1``, ``2.1A``, but never ``21``
    (digit after digit) - and ``4A`` is not above ``4AB`` (letter after letter).
    ``code`` itself is never its own subtask.
    """
    main = code.strip().upper()
    if not main:
        return []
    found = {
        candidate
        for candidate in existing_codes
        if len(candidate) > len(main) and candidate.startswith(main) and not _same_kind(main[-1], candidate[len(main)])
    }
    return sorted(found, key=task_sort_key)


def parent_task_codes(code: str) -> list[str]:
    """The main tasks above ``code``, outermost first: ``2.1A`` -> ``[2, 2.1]``, ``4A`` -> ``[4]``, ``4`` -> ``[]``.

    Inverse of `subtask_codes`: every prefix that ends at a token boundary and
    with a digit or letter (``2.`` is skipped) is a parent.
    """
    code = code.strip().upper()
    return [
        code[:index]
        for index in range(1, len(code))
        if code[index - 1].isalnum() and not _same_kind(code[index - 1], code[index])
    ]


def expand_main_task_references(items: Iterable[TaskSpec], existing_codes: Iterable[str]) -> list[TaskSpec]:
    """Replace references to main tasks by their existing subtasks: ``2`` -> ``2A; 2B`` (input order kept).

    Only a reference without points whose code is **not** a task itself and
    that has subtasks (`subtask_codes`) is replaced; a code with points (a new
    task), an existing code and an unknown code without subtasks stay as they
    are (the latter is reported as unknown when saving). A subtask named
    explicitly anywhere in the input wins over the expansion (it keeps its
    points and bonus marker), and subtasks reached twice (``2`` and ``2.1``)
    appear once.
    """
    items = list(items)
    existing = set(existing_codes)
    explicit = {item.code for item in items}
    result: list[TaskSpec] = []
    seen: set[str] = set()
    for item in items:
        replacement = [item]
        if item.points is None and item.code not in existing:
            subtasks = subtask_codes(item.code, existing)
            if subtasks:
                replacement = [TaskSpec(code, None) for code in subtasks if code not in explicit]
        for spec in replacement:
            if spec.code not in seen:
                seen.add(spec.code)
                result.append(spec)
    return result
