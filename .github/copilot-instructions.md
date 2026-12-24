# Copilot Instructions (korrektor)

Arbeite in einfacher, klarer Struktur.

Pflichtregeln:

1. Architektur-Referenz
- `docs/ARCHITEKTUR.md` beschreibt nur den aktuellen Zustand.
- Keine Abschluss-/Historienlisten im Architekturdokument.

2. Development-Log
- Bei Feature- und Architektur-Aenderungen immer `docs/DEVELOPMENT_LOG.md` im selben Zyklus aktualisieren.
- Bugfix-Only-Aenderungen sind davon ausgenommen.

3. Public Changelog
- Nutzerrelevante Aenderungen in `CHANGELOG.md` eintragen.

4. Zentrale UI-Module
- KeyBindings nur über den bw-gui-Keyboard-Contract (`bw_gui.contracts.keybinding`); Fenster-Kürzel zentral in `korrektor/adapters/gui/main_window_shortcut_table.py`.
- Pop-up-Regeln kommen aus bw-gui (`bw_gui.contracts.popup`, Overlay-Stack).
- Neue Shortcut-/Popup-Funktionen zuerst zentral registrieren, dann in Views anbinden.

5. Strict bw-gui-only-Policy
- Keine lokale tkinter/ttk-Widgetimplementierung in Repos.
- Neue wiederverwendbare GUI-Bausteine zuerst in bw-gui implementieren und erst danach in Repos anbinden.

6. Commit-/Push-Workflow
- Feature-Aenderungen als eigene Commits strukturieren.
- Push bleibt manuell; kein automatisches Pushen.

7. Guardrails sind bindend
- `tools/ci/check_ai_guardrails.py` muss lokal und in CI bestehen.
