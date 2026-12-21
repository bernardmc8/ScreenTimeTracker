@echo off
rem Sets up Screen Time Tracker on this PC and starts it. Safe to run again.
rem It needs Python 3.11 or newer and installs nothing: it makes the shortcut
rem "Screen Time Tracker.lnk" in this folder, then starts the tracker.
setlocal
cd /d "%~dp0"

set "PY="
for %%C in ("py -3" "python") do if not defined PY (
  %%~C -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1 && set "PY=%%~C"
)
if not defined PY (
  echo Python 3.11 or newer was not found.
  echo Install it from https://www.python.org/downloads/ ^(tick "Add python.exe to PATH"^),
  echo then run this file again.
  pause
  exit /b 1
)

set "PYW="
for /f "usebackq delims=" %%P in (`%PY% -c "import sys, os; print(os.path.join(os.path.dirname(sys.executable), 'pythonw.exe'))"`) do set "PYW=%%P"
if not exist "%PYW%" (
  echo Could not find pythonw.exe next to Python. Reinstall Python and try again.
  pause
  exit /b 1
)

set "STT_DIR=%CD%"
set "STT_PYW=%PYW%"
powershell -NoProfile -Command "$s = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $env:STT_DIR 'Screen Time Tracker.lnk')); $s.TargetPath = $env:STT_PYW; $s.Arguments = '-m screentime tray'; $s.WorkingDirectory = $env:STT_DIR; $s.Save()"
if errorlevel 1 (
  echo Could not create the shortcut.
  pause
  exit /b 1
)

start "" "%PYW%" -m screentime tray
echo.
echo Screen Time Tracker is running: look for the clock icon in the system tray.
echo Next time, double-click "Screen Time Tracker" in this folder.
echo To start it at every login, right-click the tray icon and turn on "Start at login".
timeout /t 8 >nul
