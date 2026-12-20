# -*- coding: utf-8 -*-
"""Create clean runtime staging directories using an explicit whitelist."""
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
SRC_STAGE = ROOT / 'build' / 'src_bundle'
ENGINE_STAGE = ROOT / 'build' / 'engine_bundle'

ALLOWED_SRC = {
    '导出cookies.py',
    'answer_guard.py',
    'answer_option_imgs.py',
    'bank_server.py',
    'bank_sync.py',
    'config_template.ini',
    'course_materials.py',
    'cxlib.py',
    'exam_ctl.py',
    'exam_live.py',
    'exam_parse.py',
    'exam_slide_pass.py',
    'exam_solve.py',
    'fetch_works.py',
    'gui_server.py',
    'gui.html',
    'homework_run.py',
    'homework.py',
    'launcher.py',
    'microcourse.py',
    'mooc_pilot.py',
    'mysubmit.py',
    'question_bank.py',
    'seed_bank.py',
    'vl_proxy.py',
}

ALLOWED_ENGINE = {
    'main.py',
    'LICENSE',
    'requirements.txt',
    'api/__init__.py',
    'api/answer.py',
    'api/answer_check.py',
    'api/base.py',
    'api/captcha.py',
    'api/cipher.py',
    'api/config.py',
    'api/cookies.py',
    'api/cxsecret_font.py',
    'api/decode.py',
    'api/exceptions.py',
    'api/font_decoder.py',
    'api/live.py',
    'api/live_process.py',
    'api/logger.py',
    'api/notification.py',
    'api/process.py',
    'api/README.md',
    'resource/README.md',
    'resource/font_map_table.json',
}


def stage_dir(src_root: Path, stage_root: Path, allowed: set[str]) -> None:
    if not src_root.is_dir():
        raise SystemExit('missing source directory: %s' % src_root)
    missing = sorted(p for p in allowed if not (src_root / p).is_file())
    if missing:
        raise SystemExit('whitelisted source files missing: %s' % ', '.join(missing))
    if stage_root.exists():
        shutil.rmtree(stage_root)
    for rel in sorted(allowed):
        dst = stage_root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_root / rel, dst)
    actual = {p.relative_to(stage_root).as_posix() for p in stage_root.rglob('*') if p.is_file()}
    extra = sorted(actual - allowed)
    if extra:
        raise SystemExit('unexpected files in staging: %s' % ', '.join(extra))
    print('staged %d files -> %s' % (len(allowed), stage_root))


def main() -> int:
    stage_dir(ROOT / 'src', SRC_STAGE, ALLOWED_SRC)
    stage_dir(ROOT / 'engine', ENGINE_STAGE, ALLOWED_ENGINE)
    return 0


if __name__ == '__main__':
    sys.exit(main())