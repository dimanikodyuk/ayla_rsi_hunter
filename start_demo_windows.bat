@echo off
chcp 65001 >nul
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 app.py --demo --open
) else (
  python app.py --demo --open
)
if errorlevel 1 pause
