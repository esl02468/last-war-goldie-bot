@echo off
cd /d "%~dp0"
if not exist venv\Scripts\python.exe (echo Run install.cmd first. & pause & exit /b 1)
venv\Scripts\python.exe tests\test_finder.py
echo Marked pictures are in tests\out
pause
