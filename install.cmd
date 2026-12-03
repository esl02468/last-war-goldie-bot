@echo off
setlocal
cd /d "%~dp0"
echo === Last War Goldie Bot - install ===
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
%PY% --version || (echo Python 3.12 or newer is required. Get it from https://www.python.org/downloads/ ^(tick "Add python.exe to PATH" and keep tcl/tk^). & pause & exit /b 1)
if not exist venv (%PY% -m venv venv || (echo Could not create the virtual environment. & pause & exit /b 1))
venv\Scripts\python.exe -m pip install --upgrade pip
venv\Scripts\python.exe -m pip install -r requirements.txt || (echo Dependency install failed. & pause & exit /b 1)
if not exist config.json copy config.example.json config.json >nul
venv\Scripts\python.exe farm.py --install-shortcut
echo.
echo Done. Next: open Last War, then double-click "Farm Goldie" on your desktop.
echo The same shortcut stops it. The control panel also has a Farm until empty button.
echo See QUICKSTART.txt and README.md.
pause
