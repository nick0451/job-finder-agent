@echo off
rem Double-click to set up (first run) and open the Job Finder dashboard.
title Job Finder Agent
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\windows\start.ps1" %*
if errorlevel 1 (
  echo.
  pause
)
