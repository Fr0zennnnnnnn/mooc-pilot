# 构建 Windows 桌面版（需要已安装 requirements 与 pyinstaller）
# 用法：powershell -ExecutionPolicy Bypass -File build_win.ps1
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (-not (Test-Path '.venv\Scripts\python.exe')) { python -m venv .venv }
$py = '.venv\Scripts\python.exe'
& $py -m pip install -r requirements.txt pyinstaller
$mods = Get-ChildItem 'src\*.py' | Where-Object { $_.BaseName -match '^[A-Za-z_][A-Za-z0-9_]*$' -and $_.Name -ne 'mooc_pilot.py' }
$stage = Join-Path $PSScriptRoot 'build\src_bundle'
if (Test-Path $stage) { Remove-Item -Recurse -Force $stage }
New-Item -ItemType Directory -Force $stage | Out-Null
Get-ChildItem 'src' -File | Where-Object {
  $_.Name -notin @('config.ini','apikey.txt','cookies.txt','gui_settings.json') -and
  $_.Extension -notin @('.db','.log','.jsonl','.zip') -and
  $_.Name -notmatch '^(cookies|_)'
} | Copy-Item -Destination $stage
$args = @('-m', 'PyInstaller', '--noconfirm', '--onedir', '--windowed', '--name', 'mooc-pilot',
  '--distpath', 'dist\win', '--workpath', 'build', '--specpath', 'build',
  '--paths', (Resolve-Path 'src').Path, '--paths', (Resolve-Path 'engine').Path,
  '--add-data', ($stage + ';src'),
  '--add-data', ((Resolve-Path 'engine').Path + ';engine'),
  '--collect-submodules', 'api',
  '--collect-all', 'playwright', '--collect-all', 'cv2', '--collect-all', 'pypdf',
  '--collect-all', 'bs4', '--collect-all', 'PIL', '--collect-all', 'fontTools',
  '--collect-submodules', 'cryptography')
foreach ($m in $mods) { $args += @('--hidden-import', $m.BaseName) }
foreach ($m in @('tqdm','loguru','openai','httpx','pyaes','tenacity','lxml','requests','fontTools','typing_extensions')) { $args += @('--hidden-import', $m) }
$args += 'src\mooc_pilot.py'
& $py @args
Write-Host '完成：dist\win\mooc-pilot\mooc-pilot.exe'