"""What artificial lines say: task marks in many spellings and everything that only looks like one (pure).

Spellings were collected from the practice pages. The texts behind and
between the marks are made up from a list of ordinary words of maths lessons.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

MAX_NUMBER = 20
LETTERS = "ABCDEFGHIJ"
"""Marks the model can read: numbers 1-20, letters A-J, and a number with a letter."""

RAISED = "^"
CIRCLED = "@"
"""Markers in the texts: the next character is an exponent; the next number is drawn inside a circle."""

_WORDS = """der die das ein eine ist sind war wird werden kann man und oder aber weil da dass wenn dann also nur nicht kein
keine mit ohne von vom zum zur bei bis auf aus an am im in für über unter nach vor wie was wo Der Die Das Ein Eine Es Er Sie
Man Wenn Da Dann Weil Also Hier Ich Bei Zuerst Danach Ja Nein Graph Funktion Funktionen Potenzfunktion Exponentialfunktion Median
Mittelwert arithmetisches Mittel Modus Spannweite Wert Werte Zahl Zahlen Summe Anzahl Daten Diagramm Säulendiagramm Klasse
Schüler Prozent Anteil Wahrscheinlichkeit Ergebnis Lösung Rechnung Probe Antwort Antwortsatz Gleichung Term Variable Faktor
Steigung Schnittpunkt Nullstelle Scheitelpunkt Achse Koordinaten Punkt Gerade Parabel Winkel Dreieck Kreis Fläche Umfang Volumen
Höhe Breite Länge Seite Seiten Meter Definitionsmenge Wertemenge Umkehrfunktion Wurzel Ableitung Grenzwert Verlauf Verschiebung
Streckung Stauchung Spiegelung achsensymmetrisch punktsymmetrisch symmetrisch zueinander verschoben gestreckt gestaucht gespiegelt
steigt fällt größer kleiner gleich positiv negativ unendlich immer nie mehr weniger viel wenig alle keiner jeder beide einzelne
Minuten Stunden Tage Woche Jahr Euro Geld Preis Kosten Haus Auto Baum Wasser Weg Zeit Text Autor Meinung Begründung Beispiel
Merkmal Unterschied Vergleich Tabelle Bild Karte Land Stadt Mensch Menschen Leben Natur Energie Kraft Masse Strom Stoff""".split()

_FORMULAS = (
    "f(x)=x^2", "g(x)=2(x-3)^2+1", "h(x)=-x^3", "f(x)=2^x", "k(x)=(x-2)^3+1", "f(10)=10000", "x=3", "x=-4", "y=2x+5", "a=3",
    "b=-2", "c=0", "a=5cm", "b=7", "a^2+b^2=c^2", "a+b=c", "d=12", "e=1", "3;4;4;6;7;12", "3,4,4,6,7", "1200", "15", "60:4=15",
    "3+4+4+6", "(2|1)", "(-1|1)", "P(0|4)", "S(3|1)", "3x-4=8", "2x=12", "5x+3", "10-4=6", "x^2=9", "D=R", "W=R", "1/2", "3/4",
    "25%", "12cm", "4m", "2,5", "7,25", "0,5", "=60", "=12,5", "+3", "-1", "x>0", "n=20", "p=0,3", "100", "24", "36", "1.000", "2024",
    "8:2", "9-3", "6m", "4x", "3a+2b", "ab", "bc", "a·b", "c·d",
)  # fmt: skip


@dataclass(frozen=True)
class MarkText:
    """A mark as written: the parts are separated by a gap; ``number``/``letter`` are 1-based, 0 = not written.

    ``letter_part`` is the index in ``text`` where the letter's own part
    starts if it stands apart (``2.) a)``), else -1.
    """

    text: str
    number: int
    letter: int
    letter_part: int = -1
    heading: bool = False


def _choice(rng: np.random.Generator, options, weights=None):
    """One of ``options``; ``weights`` need not add up to one."""
    if weights is None:
        return options[int(rng.integers(len(options)))]
    chances = np.asarray(weights, dtype=np.float64)
    return options[int(rng.choice(len(options), p=chances / chances.sum()))]


def _number_text(rng: np.random.Generator, number: int) -> tuple[str, bool]:
    """The number part and whether it is a heading of its own ("Aufgabe 4")."""
    word = _choice(rng, ("", "Aufgabe", "Aufg.", "Aufg", "A", "Nr.", "Nr", "aufgabe", "AUFGABE", "Auf."), (46, 32, 4, 1, 5, 5, 1, 1, 2, 1))
    if word:
        space = "" if (word == "A" and rng.random() < 0.8) or rng.random() < 0.1 else " "
        return f"{word}{space}{number}" + _choice(rng, ("", ")", ":", ".", ".)"), (60, 15, 15, 5, 5)), True
    if rng.random() < 0.12:
        return f"{CIRCLED}{number}" + _choice(rng, ("", ")", "."), (90, 5, 5)), False
    return f"{number}" + _choice(rng, (".", ")", ".)", ":", ""), (35, 30, 25, 6, 4)), False


def mark_text(rng: np.random.Generator) -> MarkText:
    """A random mark. Letters and numbers are spread fairly evenly: how likely a task is, the order decides later."""
    number = int(rng.integers(1, 13)) if rng.random() < 0.85 else int(rng.integers(13, MAX_NUMBER + 1))
    letter = int(rng.choice(len(LETTERS), p=(0.2, 0.2, 0.18, 0.12, 0.1, 0.07, 0.05, 0.04, 0.02, 0.02))) + 1
    character = LETTERS[letter - 1].lower() if rng.random() < 0.95 else LETTERS[letter - 1]
    letter_text = character + _choice(rng, (")", ".)", ".", ":", ""), (70, 12, 9, 5, 4))
    kind = rng.random()
    if kind < 0.36:
        return MarkText(letter_text, 0, letter, 0)
    number_text, heading = _number_text(rng, number)
    if kind < 0.74:
        return MarkText(number_text, number, 0, heading=heading)
    if not heading and rng.random() < 0.55:
        return MarkText(f"{number}{letter_text}", number, letter)
    gap = " " * int(rng.integers(1, 4))
    return MarkText(f"{number_text}{gap}{letter_text}", number, letter, len(number_text) + len(gap), heading)


def filler(rng: np.random.Generator) -> str:
    """Ordinary content of a solution: words, formulas or both."""
    parts = []
    for _ in range(int(rng.integers(1, 6))):
        parts.append(_choice(rng, _FORMULAS) if rng.random() < 0.3 else _choice(rng, _WORDS))
    return " ".join(parts)


_ABBREVIATIONS = ("d.h.", "z.B.", "d.h", "z.B", "u.a.", "bzw.", "ca.", "b.w.", "h ist", "d ist", "a ist", "e hoch")


def _bare_number(rng: np.random.Generator) -> str:
    """A number that is no mark: a result, part of a list, or the start of "3 nach unten"."""
    number = str(int(rng.integers(0, 21))) if rng.random() < 0.8 else str(int(rng.integers(21, 1300)))
    kind = rng.random()
    if kind < 0.3:
        return number
    if kind < 0.7:
        return f"{number} {filler(rng)}"
    mark = _choice(rng, (", ", "; ", " ", ",", ";", " + ", "+", " = "))
    return mark.join([number, *(str(int(rng.integers(0, 130))) for _ in range(int(rng.integers(1, 7))))])


def plain_line(rng: np.random.Generator) -> str:
    """A line without a mark, more often starting with what could be mistaken for one."""
    kind = rng.random()
    if kind < 0.17:
        return _bare_number(rng)
    if kind < 0.22:
        return f"{_choice(rng, _ABBREVIATIONS)} {filler(rng)}"
    if kind < 0.27:  # the rest of a word broken off at the end of the line above
        return filler(rng)[int(rng.integers(1, 6)) :].strip() or "en"
    if rng.random() < 0.4:
        return _choice(rng, _FORMULAS) + (" " + filler(rng) if rng.random() < 0.6 else "")
    return filler(rng)
