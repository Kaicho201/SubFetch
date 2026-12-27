@echo off
setlocal
set "ROOT=%~dp0"
if exist "%ROOT%.venv\Scripts\pythonw.exe" (
    start "" "%ROOT%.venv\Scripts\pythonw.exe" -m subfetch.gui %*
) else (
    start "" pythonw -m subfetch.gui %*
)
