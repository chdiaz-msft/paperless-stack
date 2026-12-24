@echo off
rem Double-click or run from cmd: starts the lab; extra arguments pass through (e.g. -NoRepository).
pwsh -NoProfile -ExecutionPolicy Bypass -File "%~dp0start-lab.ps1" %*
if errorlevel 1 pause
