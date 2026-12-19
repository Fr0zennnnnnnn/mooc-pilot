@echo off
chcp 936 >nul
setlocal
cd /d "%~dp0src"
title chaoxing-helper
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1

if exist "%~dp0.venv\Scripts\python.exe" (
  "%~dp0.venv\Scripts\python.exe" launcher.py
) else (
  echo [提示] 未检测到 .venv，用系统 Python 启动；首次使用建议先双击 一键部署.bat
  python launcher.py
)

echo.
echo ==== 已退出（可关闭本窗口） ====
pause >nul