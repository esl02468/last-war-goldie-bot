@echo off
cd /d "%~dp0"
if not exist venv\Scripts\pythonw.exe if not exist venv\Scripts\python.exe (
  echo Run install.cmd first.
  pause
  exit /b 1
)
if not exist config.json copy config.example.json config.json >nul
if exist STOP del STOP
rem Hidden by default: no black console. Logs go to bot.log. Press F12 to stop instantly.
if exist "%~dp0_run_hidden.vbs" (
  wscript //nologo "%~dp0_run_hidden.vbs" runner.py %*
  exit /b 0
)
rem Fallback: minimized console if the hidden launcher is missing.
if exist venv\Scripts\pythonw.exe (
  start "" venv\Scripts\pythonw.exe runner.py %*
) else (
  start "" /min venv\Scripts\python.exe runner.py %*
)
