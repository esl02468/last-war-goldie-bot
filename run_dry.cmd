@echo off
cd /d "%~dp0"
if not exist venv\Scripts\python.exe (echo Run install.cmd first. & pause & exit /b 1)
if not exist config.json copy config.example.json config.json >nul
venv\Scripts\python.exe bot.py --dry
if exist debug.png start "" debug.png
pause
