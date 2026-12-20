# -*- mode: python ; coding: utf-8 -*-
"""
Checked-in PyInstaller spec for mooc-pilot desktop app.

Prerequisite: python scripts/stage_runtime.py
Build:
  pyinstaller --noconfirm --distpath dist/win --workpath build mooc-pilot.spec
"""
from pathlib import Path
import re

from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = Path(SPECPATH).resolve()
SRC_STAGE = ROOT / 'build' / 'src_bundle'
ENGINE_STAGE = ROOT / 'build' / 'engine_bundle'

if not (SRC_STAGE / 'gui.html').is_file() or not (ENGINE_STAGE / 'main.py').is_file():
    raise SystemExit('staging directories missing; run: python scripts/stage_runtime.py')

datas = [
    (str(SRC_STAGE), 'src'),
    (str(ENGINE_STAGE), 'engine'),
]
binaries = []
hiddenimports = []

for pkg in ('playwright', 'cv2', 'pypdf', 'bs4', 'PIL', 'fontTools'):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

hiddenimports += collect_submodules('api')
hiddenimports += collect_submodules('cryptography')
hiddenimports += [
    'tqdm', 'loguru', 'openai', 'httpx', 'pyaes', 'tenacity',
    'lxml', 'requests', 'fontTools', 'typing_extensions',
]
for p in sorted((ROOT / 'src').glob('*.py')):
    if p.stem != 'mooc_pilot' and re.match(r'^[A-Za-z_][A-Za-z0-9_]*$', p.stem):
        hiddenimports.append(p.stem)

a = Analysis(
    [str(ROOT / 'src' / 'mooc_pilot.py')],
    pathex=[str(ROOT / 'src'), str(ROOT / 'engine')],
    binaries=binaries,
    datas=datas,
    hiddenimports=sorted(set(hiddenimports)),
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='mooc-pilot',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='mooc-pilot',
)