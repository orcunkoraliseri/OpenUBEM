@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0run_eu_windows.ps1" %*
echo.
pause
