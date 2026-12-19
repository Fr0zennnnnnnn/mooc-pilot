@echo off
chcp 936 >nul
setlocal
cd /d "%~dp0"
title chaoxing-helper 一键部署

echo ============================================
echo    chaoxing-helper 一键部署
echo ============================================
echo.

where python >nul 2>nul
if errorlevel 1 (
  echo [错误] 未找到 Python，请先安装 Python 3.10+ 并勾选 "Add python.exe to PATH"
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo [1/3] 创建虚拟环境 .venv ...
  python -m venv .venv
  if errorlevel 1 (
    echo [错误] 创建虚拟环境失败
    pause
    exit /b 1
  )
) else (
  echo [1/3] 虚拟环境已存在，跳过
)

echo [2/3] 安装依赖（首次约 1~2 分钟）...
".venv\Scripts\python.exe" -m pip install --upgrade pip -q
".venv\Scripts\python.exe" -m pip install -r requirements.txt -q
if errorlevel 1 (
  echo [提示] 默认源失败，改用清华镜像重试 ...
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
  if errorlevel 1 (
    echo [错误] 依赖安装失败，请检查网络
    pause
    exit /b 1
  )
)

echo [3/3] 初始化配置 ...
if not exist "src\config.ini" (
  copy /y "src\config_template.ini" "src\config.ini" >nul
  echo   已生成 src\config.ini
)
if not exist "src\apikey.txt" (
  type nul > "src\apikey.txt"
  echo   已生成空文件 src\apikey.txt
)
if not exist "src\config.ini" echo [错误] 复制配置模板失败
echo.
echo ================ 部署完成 ================
echo 接下来请手动做 3 件事：
echo   1. 编辑 src\config.ini      填你自己的学习通手机号和密码
echo      （或者运行 .venv\Scripts\python.exe src\导出cookies.py 生成 src\cookies.txt）
echo   2. 编辑 src\apikey.txt      粘贴你的千问 API Key（一行）
echo   3. 把 chaoxing.exe 放进 src\ 目录（第三方程序，不在仓库内）
echo.
echo 完成后双击 开始刷课.bat 即可启动。
echo ============================================
pause