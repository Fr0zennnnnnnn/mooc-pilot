# 构建 Windows 桌面版（需要已安装 requirements 与 pyinstaller）
# 用法：powershell -ExecutionPolicy Bypass -File build_win.ps1
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (-not (Test-Path '.venv\Scripts\python.exe')) { python -m venv .venv }
$py = '.venv\Scripts\python.exe'
& $py -m pip install -r requirements.txt pyinstaller
$mods = Get-ChildItem 'src\*.py' | Where-Object { $_.BaseName -match '^[A-Za-z_][A-Za-z0-9_]*$' -and $_.Name -ne 'mooc_pilot.py' }
$args = @('-m', 'PyInstaller', '--noconfirm', '--onedir', '--windowed', '--name', 'mooc-pilot',
  '--distpath', 'dist\win', '--workpath', 'build', '--specpath', 'build',
  '--paths', (Resolve-Path 'src').Path, '--add-data', ((Resolve-Path 'src').Path + ';src'),
  '--collect-all', 'playwright', '--collect-all', 'cv2', '--collect-all', 'pypdf',
  '--collect-all', 'bs4', '--collect-all', 'PIL', '--collect-submodules', 'cryptography')
foreach ($m in $mods) { $args += @('--hidden-import', $m.BaseName) }
$args += 'src\mooc_pilot.py'
& $py @args
Write-Host '完成：dist\win\mooc-pilot\mooc-pilot.exe'