# 构建 Windows 桌面版（需要已安装 requirements.lock 与 pyinstaller）
# 用法：powershell -ExecutionPolicy Bypass -File build_win.ps1
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

if ($env:MOOC_PYTHON) {
  $py = $env:MOOC_PYTHON
} else {
  if (-not (Test-Path '.venv\Scripts\python.exe')) { python -m venv .venv }
  $py = '.venv\Scripts\python.exe'
  & $py -m pip install -r requirements.lock
  if ($LASTEXITCODE -ne 0) { throw 'pip install failed' }
}

& $py scripts\stage_runtime.py
if ($LASTEXITCODE -ne 0) { throw 'staging failed' }
& $py -m PyInstaller --noconfirm --distpath dist\win --workpath build mooc-pilot.spec
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller build failed' }
& $py scripts\verify_package.py dist\win\mooc-pilot
if ($LASTEXITCODE -ne 0) { throw 'app directory verification failed' }
& $py scripts\package_release.py --app-dir dist\win\mooc-pilot --out dist\mooc-pilot-v1.0.0-win64.zip
if ($LASTEXITCODE -ne 0) { throw 'zip packaging failed' }
& $py scripts\verify_package.py dist\mooc-pilot-v1.0.0-win64.zip
if ($LASTEXITCODE -ne 0) { throw 'zip verification failed' }
if (-not $env:MOOC_SKIP_SMOKE) {
  & $py scripts\smoke_test.py --zip dist\mooc-pilot-v1.0.0-win64.zip
  if ($LASTEXITCODE -ne 0) { throw 'smoke test failed' }
}
Write-Host '完成：dist\win\mooc-pilot\mooc-pilot.exe'