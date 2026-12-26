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
