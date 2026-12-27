@echo off
setlocal
set "APP_DIR=%~dp0"
if "%APP_DIR:~-1%"=="\" set "APP_DIR=%APP_DIR:~0,-1%"

echo Running SubFetch dependency check and repair...
powershell -NoProfile -ExecutionPolicy Bypass -File "%APP_DIR%\bootstrap_deps.ps1" -AppDir "%APP_DIR%"
set "RC=%ERRORLEVEL%"

if not "%RC%"=="0" (
    echo.
    echo Repair finished with exit code %RC%.
    echo See "%APP_DIR%\DEPENDENCIES_GUIDE.txt" and "%APP_DIR%\install.log" for help.
    start "" notepad.exe "%APP_DIR%\DEPENDENCIES_GUIDE.txt"
) else (
    echo.
    echo All SubFetch dependencies are ready! You can now launch SubFetch.exe.
)
pause
exit /b %RC%
