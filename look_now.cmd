@echo off
cd /d "%~dp0"
if not exist venv\Scripts\python.exe (echo Run install.cmd first. & pause & exit /b 1)
if not exist config.json copy config.example.json config.json >nul
venv\Scripts\python.exe finder.py --live --out shots\look_now
if exist shots\look_now\live_found.png start "" shots\look_now\live_found.png
pause
