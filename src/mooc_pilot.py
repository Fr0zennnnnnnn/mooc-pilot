# -*- coding: utf-8 -*-
"""mooc-pilot 桌面版入口。

双击 mooc-pilot.exe 启动本地控制台（浏览器界面）；
子进程通过 `mooc-pilot.exe --exec <script.py> [args...]` 执行实际脚本。
"""
import os
import runpy
import shutil
import sys

APP_NAME = 'mooc-pilot'


def is_frozen():
    return getattr(sys, 'frozen', False)


def bundle_dir():
    return getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))


def app_root():
    if is_frozen():
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def data_dir():
    """运行期数据目录：配置、apikey、题库等运行数据都放这里。"""
    if is_frozen():
        return os.path.join(app_root(), 'data')
    return os.path.join(app_root(), 'src')


def _ensure_stdio():
    log = os.environ.get('MOOC_LOG')
    if log:
        try:
            stream = open(log, 'a', encoding='utf-8', buffering=1)
            sys.stdout = stream
            sys.stderr = stream
        except Exception:
            pass
    if sys.stdout is None:
        sys.stdout = open(os.devnull, 'a', encoding='utf-8', buffering=1)
    if sys.stderr is None:
        sys.stderr = sys.stdout
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass


def prepare_runtime():
    """首次启动或升级后，把内置脚本复制到 data 目录（不覆盖配置和题库）。"""
    data = data_dir()
    os.makedirs(data, exist_ok=True)
    if is_frozen():
        src = os.path.join(bundle_dir(), 'src')
        if os.path.isdir(src):
            for name in os.listdir(src):
                if name == 'mooc_pilot.py':
                    continue
                s = os.path.join(src, name)
                d = os.path.join(data, name)
                if not os.path.isfile(s):
                    continue
                try:
                    if os.path.exists(d) and os.path.getsize(d) == os.path.getsize(s):
                        continue
                    shutil.copyfile(s, d)
                except Exception:
                    pass
        # 防止浏览器缓存旧界面
        eng_src = os.path.join(bundle_dir(), 'engine')
        eng_dst = os.path.join(data, 'engine')
        if os.path.isdir(eng_src):
            for root, _, files in os.walk(eng_src):
                rel = os.path.relpath(root, eng_src)
                out = os.path.join(eng_dst, rel) if rel != '.' else eng_dst
                os.makedirs(out, exist_ok=True)
                for name in files:
                    s = os.path.join(root, name)
                    d = os.path.join(out, name)
                    try:
                        if os.path.exists(d) and os.path.getsize(d) == os.path.getsize(s):
                            continue
                        shutil.copyfile(s, d)
                    except Exception:
                        pass
    tpl = os.path.join(data, 'config_template.ini')
    cfg = os.path.join(data, 'config.ini')
    if not os.path.exists(cfg) and os.path.exists(tpl):
        shutil.copyfile(tpl, cfg)
    key = os.path.join(data, 'apikey.txt')
    if not os.path.exists(key):
        open(key, 'w', encoding='utf-8').close()
    return data


def run_worker(script, args):
    _ensure_stdio()
    data = prepare_runtime()
    os.chdir(data)
    if data not in sys.path:
        sys.path.insert(0, data)
    path = os.path.join(data, script)
    if not os.path.exists(path):
        sys.stderr.write('找不到脚本: %s\n' % path)
        return 2
    script_dir = os.path.dirname(path)
    if script_dir not in sys.path:
        sys.path.insert(0, script_dir)
    sys.argv = [path] + list(args)
    try:
        runpy.run_path(path, run_name='__main__')
        return 0
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
    except Exception:
        import traceback
        traceback.print_exc()
        return 1


def main():
    argv = sys.argv[1:]
    if argv and argv[0] == '--exec':
        if len(argv) < 2:
            sys.stderr.write('用法: --exec <script.py> [args...]\n')
            return 2
        return run_worker(argv[1], argv[2:])

    _ensure_stdio()
    data = prepare_runtime()
    if data not in sys.path:
        sys.path.insert(0, data)
    import gui_server
    return gui_server.run(data, frozen=is_frozen())


if __name__ == '__main__':
    sys.exit(main())