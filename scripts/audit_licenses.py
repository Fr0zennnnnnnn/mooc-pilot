# -*- coding: utf-8 -*-
"""Static license/compliance checks for the bundled GPL-3.0 engine."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    problems = []
    lic = ROOT / 'engine' / 'LICENSE'
    lic_text = lic.read_text(encoding='utf-8', errors='replace') if lic.exists() else ''
    if 'GNU GENERAL PUBLIC LICENSE' not in lic_text or 'Version 3' not in lic_text:
        problems.append('engine/LICENSE is not GPL-3.0 text')
    root_lic = (ROOT / 'LICENSE').read_text(encoding='utf-8', errors='replace') if (ROOT / 'LICENSE').exists() else ''
    if 'GNU GENERAL PUBLIC LICENSE' not in root_lic or 'Version 3' not in root_lic:
        problems.append('root LICENSE is not GPL-3.0 text')
    notice = (ROOT / 'NOTICE.md').read_text(encoding='utf-8', errors='replace') if (ROOT / 'NOTICE.md').exists() else ''
    if 'Samueli924/chaoxing' not in notice or 'GPL-3.0' not in notice:
        problems.append('NOTICE.md missing upstream attribution/GPL-3.0')
    readme = (ROOT / 'README.md').read_text(encoding='utf-8', errors='replace')
    if 'Samueli924/chaoxing' not in readme or 'GPL-3.0' not in readme or 'engine/LICENSE' not in readme:
        problems.append('README missing engine attribution or license reference')
    for p in sorted((ROOT / 'engine').rglob('*.py')):
        if 'Copyright' in p.read_text(encoding='utf-8', errors='replace') and 'GNU' not in p.read_text(encoding='utf-8', errors='replace'):
            problems.append('conflicting copyright header: %s' % p.relative_to(ROOT))
    print('engine_license=GPL-3.0 root_license=GPL-3.0 attribution=%s' % ('ok' if not problems else 'FAIL'))
    if problems:
        for x in problems:
            print('FAIL:', x)
        return 1
    print('LICENSE AUDIT OK (GPL-3.0 engine attribution and source present)')
    return 0


if __name__ == '__main__':
    sys.exit(main())