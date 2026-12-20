# -*- coding: utf-8 -*-
"""Hard post-build assertions for the desktop app directory and release zip."""
from pathlib import Path, PurePosixPath
import argparse
import fnmatch
import sys
import zipfile

FORBIDDEN_NAMES = {
    'config.ini',
    'apikey.txt',
    'cookies.txt',
    'gui_settings.json',
    '代理日志.log',
    '题库.db',
}
FORBIDDEN_SUFFIXES = ('.db', '.log', '.jsonl', '.pyc')
REQUIRED_REL = (
    'mooc-pilot.exe',
    '_internal/src/config_template.ini',
    '_internal/src/gui.html',
    '_internal/src/launcher.py',
    '_internal/engine/main.py',
    '_internal/engine/resource/font_map_table.json',
    '_internal/engine/LICENSE',
)


def normalize(rel: str) -> PurePosixPath:
    p = PurePosixPath(rel.replace('\\', '/')).as_posix().lstrip('./')
    parts = p.split('/')
    if 'mooc-pilot' in parts:
        idx = len(parts) - 1 - parts[::-1].index('mooc-pilot')
        p = '/'.join(parts[idx + 1:])
    return PurePosixPath(p)


def check_entries(entries: list[str], label: str) -> list[str]:
    problems = []
    norm = {}
    for raw in entries:
        rel = normalize(raw)
        if not rel.as_posix() or rel.as_posix() == '.':
            continue
        norm[rel.as_posix()] = raw
        name = rel.name
        low = name.lower()
        parts = rel.parts
        if name in FORBIDDEN_NAMES or fnmatch.fnmatch(low, 'cookies*.txt') or fnmatch.fnmatch(low, 'cookies*.json'):
            problems.append('forbidden file: %s' % rel)
        if low.endswith(FORBIDDEN_SUFFIXES):
            problems.append('forbidden suffix: %s' % rel)
        if '__pycache__' in parts:
            problems.append('pycache in package: %s' % rel)
        if parts and parts[0].lower() == 'data':
            problems.append('runtime data directory in package: %s' % rel)
        if name != 'config_template.ini' and low.startswith('config') and low.endswith('.ini'):
            problems.append('non-template config in package: %s' % rel)
    for req in REQUIRED_REL:
        if req not in norm:
            problems.append('missing required file: %s' % req)
    if '_internal/src/config_template.ini' in norm:
        raw = norm['_internal/src/config_template.ini']
        if raw not in ('',):
            pass
    return problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('target', help='app directory (containing mooc-pilot.exe) or release zip')
    args = ap.parse_args()
    target = Path(args.target).resolve()
    if not target.exists():
        print('ERROR target not found: %s' % target)
        return 2
    if target.is_dir():
        entries = [p.relative_to(target).as_posix() for p in target.rglob('*') if p.is_file()]
        label = 'directory'
        tpl = (target / '_internal/src/config_template.ini')
        tpl_text = tpl.read_text(encoding='utf-8', errors='replace') if tpl.exists() else ''
    else:
        with zipfile.ZipFile(target) as z:
            names = [i.filename for i in z.infolist() if not i.is_dir()]
            entries = names
            label = 'zip'
            tpl_name = next((n for n in names if normalize(n).as_posix() == '_internal/src/config_template.ini'), None)
            tpl_text = z.read(tpl_name).decode('utf-8', 'replace') if tpl_name else ''
    problems = check_entries(entries, label)
    if 'submit=true' not in tpl_text.replace(' ', ''):
        problems.append('config_template.ini does not default to submit=true')
    print('checked %s: %s (%d files)' % (label, target, len(entries)))
    if problems:
        for p in problems:
            print('FAIL:', p)
        return 1
    print('PACKAGE OK: 0 forbidden entries, all required files present, submit=true template')
    return 0


if __name__ == '__main__':
    sys.exit(main())