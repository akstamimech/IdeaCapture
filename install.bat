@echo off
setlocal
cd /d "%~dp0"
echo.
echo === Idea Capture setup ===
echo.

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (
    where python >nul 2>nul && set "PY=python"
)
if not defined PY (
    echo Python 3 was not found. Install it from python.org, then run this again.
    pause
    exit /b 1
)

if exist ".venv\Scripts\python.exe" (
    echo Stopping any running copy of Idea Capture...
    ".venv\Scripts\python.exe" "%~dp0idea_capture.py" --quit
    timeout /t 2 /nobreak >nul
)

if not exist ".venv\Scripts\python.exe" (
    echo Creating a private Python environment...
    %PY% -m venv .venv || goto :fail
)

echo Installing dependencies, this can take a few minutes...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto :fail

echo Adding Idea Capture to Startup so it runs when you log in...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0make_shortcut.ps1" || goto :fail

echo Starting Idea Capture...
start "" ".venv\Scripts\pythonw.exe" "%~dp0idea_capture.py" --show

echo.
echo Done. Press your capture hotkey anytime (Win+Alt+I unless you changed it in config.json).
echo Win+Alt+C opens a check-in.
echo The first voice note downloads the speech model (about 500 MB), once.
pause
exit /b 0

:fail
echo.
echo Setup failed. Scroll up for the error, or send it to Claude.
pause
exit /b 1
