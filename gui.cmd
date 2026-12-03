@echo off
cd /d "%~dp0"
if not exist venv\Scripts\pythonw.exe (echo Run install.cmd first. & pause & exit /b 1)
if not exist config.json copy config.example.json config.json >nul
start "" venv\Scripts\pythonw.exe gui.py
