# Korrektor

Korrektor ist eine Desktop-Anwendung zur Verwaltung und Korrektur von Klausur-PDFs.

## Status

Startimplementation (M1/M2-Basis) ist vorhanden:
- Klausuruebersicht
- Neue Klausur aus PDF-Ordner anlegen
- Standardseitenzahl ueber kuerzeste Klausur bestimmen
- Persistente JSON-Indexverwaltung
- Sofortspeicherung von Punkteingaben in CSV
- Detailansicht mit Warnhinweisen fuer offene Punkte

## Setup

1. Virtuelle Umgebung erstellen:
   - `py -3 -m venv .venv`
2. Aktivieren und Abhaengigkeiten installieren:
   - `.venv\\Scripts\\activate`
   - `pip install -r requirements.txt`
   - `pip install -r requirements-dev.txt`

## Start

- `start-korrektor.bat`
- oder `python korrektor.py`

## Aufgaben auf eigenem Papier zuschneiden

Im Zuschnitt, Schritt 2 („Einzelseiten“), findet „Aufgaben erkennen…“ Marken wie „Aufgabe 4“ oder „2a)“ und schlägt Rahmen vor:
1. Ist keine Blattwerk-Klausur verknüpft, einmal die Aufgabenliste eintippen, z. B. `1a-c:2; 2a:3`.
2. Jede Seite prüfen: Rahmen verschieben, Entf löscht einen falschen. Bei „C – Nummer fehlt“ die Aufgabennummer ergänzen.
3. „Seite übernehmen“ (Strg+Enter) speichert die Seite und geht zur nächsten. Vorher ist nichts gespeichert.

Korrektor lernt aus bestätigten Bereichen dazu; ältere Klausuren liest er über das Menü „Klausur“ ein. Alles bleibt auf dem Rechner.

## Übungsseiten vorbereiten

`start-uebungsseiten.bat` öffnet ein kleines Zusatzprogramm, das Schülerlösungen ohne Namen als Bilder exportiert:
1. „PDFs öffnen…“: mehrere auf einmal wählen; später geöffnete kommen hinten dazu.
2. Unter den Namen klicken: Alles darüber fällt weg. Rechtsklick entfernt den Schnitt.
3. Pfeiltasten blättern, Entf lässt eine Seite weg (nochmal Entf holt sie zurück).
4. „Exportieren…“ legt einen neuen Ordner „Übungsseiten <Datum>“ an. Die PDFs bleiben unverändert.

## Architektur

Schichtenmodell:
- Adapters (GUI + Wiring)
- Core (Domain, UseCases, Ports)
- Infrastructure (JSON/CSV/PDF Repositories)

Die GUI bleibt Orchestrator-nahe; fachliche Logik liegt in UseCases und Domain.
