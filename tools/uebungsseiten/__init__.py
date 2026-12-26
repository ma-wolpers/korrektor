"""Übungsseiten: Schülerlösungen ohne Namen als Bilder exportieren (Entwicklerwerkzeug, nicht Teil der App).

Vorarbeit für den automatischen Zuschnitt: Aus mehreren PDFs wird eine Seitenfolge,
ein Klick setzt je Seite die Schnittlinie, alles darüber (der Namensbereich) fällt weg.
Der Export enthält nur Pixel unterhalb des Schnitts und keine Dateinamen der Quellen.

Start: ``start-uebungsseiten.bat`` oder ``python -m tools.uebungsseiten`` im Repo-Ordner.
Das Werkzeug nutzt Korrektors PDF-Schicht; die App selbst importiert es nie.
"""
