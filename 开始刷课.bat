@echo off
chcp 936 >nul
cd /d "%~dp0"
title chaoxing launcher
python launcher.py
echo.
echo ==== launcher exited ====
pause >nul
