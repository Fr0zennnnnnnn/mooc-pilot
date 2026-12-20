# -*- coding: utf-8 -*-
"""Clean-folder smoke test for the packaged Windows desktop app.

Checks:
  1. mooc-pilot.exe --exec engine/main.py --help exits 0 and prints usage
  2. console starts from a fresh copy, /api/state reports engine_ready=true
  3. fresh data/config.ini defaults to submit=true
"""
from pathlib import Path
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile


def find_exe(root: Path) -> Path:
    hits = list(root.rglob('mooc-pilot.exe'))
    if not hits:
        raise SystemExit('mooc-pilot.exe not found under %s' % root)
    return hits[0]


def kill_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if os.name == 'nt':
        subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'], capture_output=True, timeout=20)
    else:
        proc.terminate()
    try:
        proc.wait(timeout=10)
    except Exception:
        pass


def main() -> int:
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument('--app-dir')
    g.add_argument('--zip')
    args = ap.parse_args()

    tmp_root = Path(tempfile.mkdtemp(prefix='mooc-pilot-smoke-'))
    proc = None
    try:
        if args.zip:
            with zipfile.ZipFile(args.zip) as z:
                z.extractall(tmp_root)
            exe = find_exe(tmp_root)
        else:
            src = Path(args.app_dir).resolve()
            dst = tmp_root / 'clean'
            shutil.copytree(src, dst)
            exe = find_exe(dst)
        app_dir = exe.parent
        stale = app_dir / 'data'
        if stale.exists():
            shutil.rmtree(stale)

        # 1) engine CLI through frozen launcher
        env = os.environ.copy()
        env['PYTHONUTF8'] = '1'
        env['PYTHONIOENCODING'] = 'utf-8'
        for k in list(env):
            if k.lower() in ('http_proxy', 'https_proxy', 'all_proxy'):
                env.pop(k, None)
        env['NO_PROXY'] = '127.0.0.1,localhost,::1'
        log1 = tmp_root / 'engine_help.log'
        env['MOOC_LOG'] = str(log1)
        r = subprocess.run([str(exe), '--exec', 'engine/main.py', '--help'],
                           cwd=str(app_dir), env=env, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=45)
        help_text = log1.read_text(encoding='utf-8', errors='replace') if log1.exists() else ''
        if r.returncode != 0 or 'usage:' not in help_text or 'Samueli924/chaoxing' not in help_text:
            print('FAIL engine --help rc=%s log=%r' % (r.returncode, help_text[:500]))
            return 1
        print('PASS engine/main.py --help exit=0 usage=present')
        data = app_dir / 'data'
        if data.exists():
            shutil.rmtree(data)

        # 2) fresh console launch
        proc = subprocess.Popen([str(exe), '--no-browser'], cwd=str(app_dir), env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        state = None
        for _ in range(80):
            if proc.poll() is not None:
                break
            for port in range(8787, 8817):
                try:
                    with urllib.request.urlopen('http://127.0.0.1:%d/api/state' % port, timeout=0.4) as resp:
                        s = json.loads(resp.read().decode('utf-8'))
                    if str(s.get('data_dir', '')).lower() == str(data).lower():
                        state = s
                        break
                except Exception:
                    continue
            if state:
                break
            time.sleep(0.5)
        if not state:
            print('FAIL console /api/state did not respond from fresh data dir')
            return 1
        cfg = data / 'config.ini'
        cfg_text = cfg.read_text(encoding='utf-8', errors='replace') if cfg.exists() else ''
        submit_line = next((l.strip() for l in cfg_text.splitlines() if l.strip().startswith('submit')), '')
        print('PASS /api/state engine_ready=%s submit=%s data_dir=%s' % (
            state.get('engine_ready'), (state.get('config') or {}).get('submit'), state.get('data_dir')))
        print('PASS fresh config line: %s' % submit_line)
        if state.get('engine_ready') is not True:
            print('FAIL engine_ready is not true')
            return 1
        if (state.get('config') or {}).get('submit') is not True or submit_line.replace(' ', '') != 'submit=true':
            print('FAIL fresh config submit is not true')
            return 1
        print('SMOKE OK')
        return 0
    finally:
        if proc is not None:
            kill_tree(proc)
        shutil.rmtree(tmp_root, ignore_errors=True)


if __name__ == '__main__':
    sys.exit(main())