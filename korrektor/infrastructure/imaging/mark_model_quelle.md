# Herkunft des Zeichenmodells `mark_model.npz`

- **Trainingsdaten:** NIST Special Database 19, Handprinted Forms and Characters, 2nd Edition.
  National Institute of Standards and Technology, https://doi.org/10.18434/T4H01C
- **Was verändert wurde:** Aus den einzelnen Zeichen wurden künstliche Zeilenanfänge zusammengesetzt
  („Aufgabe 4“, „2a)“, „f(x)=…“), verkleinert, verzerrt und mit gezeichneten Klammern, Kreisen,
  Unterstreichungen und Karoresten ergänzt (`tools/autozuschnitt/artificial_lines.py`). Das Modell enthält nur
  die daraus gelernten Gewichte, keine Bilder.
- **Keine Schülerschrift:** Übungsseiten dienten nur zum Messen und Einstellen der Schwellen in `tuning.py`.
- **Bedingungen:** NIST erlaubt Bearbeitung und Weitergabe seiner Daten weltweit, wenn die Quelle genannt und
  Änderungen kenntlich gemacht werden (https://www.nist.gov/open/license). NIST hat dieses Modell weder geprüft
  noch empfohlen.
- `GRENZE:` NIST sagt nicht ausdrücklich, dass diese allgemeinen Bedingungen auch für Special Database 19 gelten.
- **Neu erzeugen:** `python -m tools.autozuschnitt.train_classifier --help`. Dieser Stand: 200 000 Zeilen (`--seed 2`),
  4 Durchgänge, 2 weitere mit `--start … --rate 1.5e-3`, dann `blend` aus beiden Ständen.
