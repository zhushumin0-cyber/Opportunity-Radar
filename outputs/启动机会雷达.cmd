@echo off
cd /d "%~dp0.."
where pythonw >nul 2>nul
if %errorlevel%==0 (
  start "Opportunity Radar" pythonw -m radar.desktop
) else (
  python -m radar.desktop
)

