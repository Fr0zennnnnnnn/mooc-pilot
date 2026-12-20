# -*- coding: utf-8 -*-
"""Create a deterministic release zip and SHA256SUMS."""
from pathlib import Path
import argparse
import hashlib
import os
import sys
import zipfile

FIXED_DT = (2020, 1, 1, 0, 0, 0)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--app-dir', default='dist/win/mooc-pilot')
    ap.add_argument('--out', default='dist/mooc-pilot-v1.0.0-win64.zip')
    ap.add_argument('--prefix', default='mooc-pilot')
    args = ap.parse_args()
    app_dir = Path(args.app_dir).resolve()
    out = Path(args.out).resolve()
    if not app_dir.is_dir():
        print('missing app dir: %s' % app_dir)
        return 2
    files = sorted((p for p in app_dir.rglob('*') if p.is_file()), key=lambda p: p.relative_to(app_dir).as_posix())
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + '.tmp')
    with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for p in files:
            rel = p.relative_to(app_dir).as_posix()
            info = zipfile.ZipInfo(args.prefix + '/' + rel, FIXED_DT)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            info.create_system = 0
            with p.open('rb') as src, z.open(info, 'w') as dst:
                while True:
                    chunk = src.read(1024 * 1024)
                    if not chunk:
                        break
                    dst.write(chunk)
    os.replace(tmp, out)
    digest = sha256(out)
    sums = out.parent / 'SHA256SUMS'
    sums.write_text('%s  %s\n' % (digest, out.name), encoding='utf-8', newline='\n')
    print('zip=%s files=%d bytes=%d' % (out, len(files), out.stat().st_size))
    print('sha256=%s' % digest)
    print('sums=%s' % sums)
    return 0


if __name__ == '__main__':
    sys.exit(main())