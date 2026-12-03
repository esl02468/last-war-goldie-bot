@echo off
cd /d "%~dp0"
if not exist venv\Scripts\python.exe (echo Run install.cmd first. & pause & exit /b 1)
if not exist config.json copy config.example.json config.json >nul
if exist STOP del STOP
echo Stop any time: move the mouse to the TOP-LEFT corner of the screen, press Ctrl+C here, or create a file named STOP in this folder.
echo Runs until stamina and your FREE stamina items are used up, then stops. Never buys anything.
echo Moving the mouse yourself just PAUSES the bot; it carries on after you leave the mouse alone for a while.
venv\Scripts\python.exe runner.py --until-empty %*
pause
