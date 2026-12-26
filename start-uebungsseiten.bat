@echo off
setlocal

rem Oeffnet das Werkzeug "Uebungsseiten" (tools/uebungsseiten).
pushd "%~dp0"
if exist ".venv\Scripts\pythonw.exe" (
  start "" ".venv\Scripts\pythonw.exe" -m tools.uebungsseiten
) else (
  start "" pyw -3 -m tools.uebungsseiten
)
popd

endlocal
