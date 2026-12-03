@echo off
cd /d "%~dp0"
if not exist venv\Scripts\python.exe (echo Run install.cmd first. & pause & exit /b 1)
if not exist config.json copy config.example.json config.json >nul
venv\Scripts\python.exe setup_wizard.py
