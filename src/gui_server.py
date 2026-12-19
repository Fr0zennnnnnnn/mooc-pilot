# -*- coding: utf-8 -*-
"""mooc-pilot 本地控制台（浏览器界面）。只监听 127.0.0.1。"""
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

APP_VERSION = '1.0.0'
DEFAULT_PORT = 8787

STATE = {
    'data': '',
    'frozen': False,
    'logdir': '',
    'job': None,  # {id, script, proc, log, started}
    'lock': threading.Lock(),
}


# ---------------------------------------------------------------- 基础工具

def exe_cmd(script, args=None):
    """构造执行某个脚本的子进程命令。"""
    args = list(args or [])
    if STATE['frozen']:
        return [sys.executable, '--exec', script] + args
    entry = os.path.join(STATE['data'], 'mooc_pilot.py')
    return [sys.executable, entry, '--exec', script] + args


def child_env(logfile):
    env = os.environ.copy()
    for k in list(env):
        if k.lower() in ('http_proxy', 'https_proxy', 'all_proxy'):
            env.pop(k, None)
    env['NO_PROXY'] = '127.0.0.1,localhost,::1'
    env['no_proxy'] = '127.0.0.1,localhost,::1'
    env['PYTHONUTF8'] = '1'
    env['PYTHONIOENCODING'] = 'utf-8'
    env['MOOC_LOG'] = logfile
    if not settings().get('bank_share', True):
        env['CX_BANK_SHARE'] = '0'
    else:
        env.pop('CX_BANK_SHARE', None)
    return env


def settings_path():
    return os.path.join(STATE['data'], 'gui_settings.json')


def settings():
    try:
        return json.load(open(settings_path(), encoding='utf-8'))
    except Exception:
        return {}


def save_settings(s):
    json.dump(s, open(settings_path(), 'w', encoding='utf-8'), ensure_ascii=False, indent=2)


def config_path():
    return os.path.join(STATE['data'], 'config.ini')


def read_ini(which='common'):
    """按行解析 config.ini 的指定段，保留注释。"""
    out = {}
    section = None
    path = config_path()
    if not os.path.exists(path):
        tpl = os.path.join(STATE['data'], 'config_template.ini')
        if os.path.exists(tpl):
            path = tpl
    for line in open(path, encoding='utf-8', errors='replace'):
        s = line.strip()
        if s.startswith('[') and s.endswith(']'):
            section = s[1:-1].strip().lower()
            continue
        if section != which or not s or s.startswith(';') or s.startswith('#'):
            continue
        if '=' in s:
            k, v = s.split('=', 1)
            out[k.strip()] = v.strip()
    return out


def write_ini(updates, which='common'):
    """只改指定段中已有的键；文件不存在则用模板生成。"""
    path = config_path()
    if not os.path.exists(path):
        tpl = os.path.join(STATE['data'], 'config_template.ini')
        if os.path.exists(tpl):
            open(path, 'w', encoding='utf-8').write(open(tpl, encoding='utf-8').read())
    if not os.path.exists(path):
        open(path, 'w', encoding='utf-8').write('[common]\n')
    lines = open(path, encoding='utf-8', errors='replace').read().splitlines()
    section = None
    seen = set()
    out = []
    for line in lines:
        s = line.strip()
        if s.startswith('[') and s.endswith(']'):
            if section == which:
                for k, v in updates.items():
                    if k not in seen:
                        out.append('%s = %s' % (k, v))
            section = s[1:-1].strip().lower()
            out.append(line)
            continue
        if section == which and s and not s.startswith((';', '#')) and '=' in s:
            k = s.split('=', 1)[0].strip()
            if k in updates:
                out.append('%s = %s' % (k, updates[k]))
                seen.add(k)
                continue
        out.append(line)
    if section == which:
        for k, v in updates.items():
            if k not in seen:
                out.append('%s = %s' % (k, v))
    open(path, 'w', encoding='utf-8', newline='\n').write('\n'.join(out) + '\n')


def ensure_tiku_config():
    """让引擎走本地代理，用户只需填写 API Key。"""
    path = config_path()
    if not os.path.exists(path):
        return
    lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
    wanted = {
        "provider": "AI",
        "endpoint": "http://127.0.0.1:8765/v1",
        "key": "sk-local",
        "model": "qwen-plus",
    }
    section = None
    seen = set()
    out = []
    for line in lines:
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            if section == "tiku":
                for k, v in wanted.items():
                    if k not in seen:
                        out.append("%s=%s" % (k, v))
            section = s[1:-1].strip().lower()
            out.append(line)
            continue
        if section == "tiku" and s and not s.startswith((";", "#")) and "=" in s:
            k = s.split("=", 1)[0].strip()
            if k in wanted:
                out.append("%s=%s" % (k, wanted[k]))
                seen.add(k)
                continue
        out.append(line)
    if section == "tiku":
        for k, v in wanted.items():
            if k not in seen:
                out.append("%s=%s" % (k, v))
    open(path, "w", encoding="utf-8", newline="\n").write("\n".join(out) + "\n")


def read_key():
    p = os.path.join(STATE['data'], 'apikey.txt')
    try:
        return open(p, encoding='utf-8').read().strip()
    except Exception:
        return ''


def write_key(v):
    open(os.path.join(STATE['data'], 'apikey.txt'), 'w', encoding='utf-8').write((v or '').strip() + '\n')


def mask(s):
    if not s:
        return ''
    return s[:4] + '*' * max(0, len(s) - 8) + s[-4:] if len(s) > 8 else '*' * len(s)


def job_status():
    j = STATE['job']
    if not j:
        return {'running': False}
    proc = j['proc']
    alive = proc.poll() is None
    return {
        'running': alive,
        'id': j['id'],
        'name': j['name'],
        'script': j['script'],
        'started': j['started'],
        'code': None if alive else proc.returncode,
        'log': j['log'],
    }


def tail(path, offset=0, limit=200000):
    if not path or not os.path.exists(path):
        return {'text': '', 'offset': offset}
    size = os.path.getsize(path)
    if offset > size:
        offset = 0
    with open(path, 'rb') as f:
        f.seek(offset)
        data = f.read(limit)
    return {'text': data.decode('utf-8', 'replace'), 'offset': offset + len(data), 'total': size}


def new_log(name):
    os.makedirs(STATE['logdir'], exist_ok=True)
    safe = re.sub(r'[^A-Za-z0-9_.-]+', '_', name)
    p = os.path.join(STATE['logdir'], '%s_%s.log' % (time.strftime('%Y%m%d_%H%M%S'), safe))
    open(p, 'a', encoding='utf-8').close()
    return p


def start_job(script, args, name):
    with STATE['lock']:
        j = STATE['job']
        if j and j['proc'].poll() is None:
            return {'ok': False, 'error': '已有任务在运行：%s' % j['name']}
        if script == 'launcher.py' and not os.path.exists(os.path.join(STATE['data'], 'engine', 'main.py')) and not os.path.exists(os.path.join(os.path.dirname(STATE['data']), 'engine', 'main.py')):
            return {'ok': False, 'error': '未找到内置刷课引擎，请重新下载完整发布包'}
        log = new_log(name)
        cmd = exe_cmd(script, args)
        cwd = STATE['data']
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0
        try:
            proc = subprocess.Popen(cmd, cwd=cwd, env=child_env(log), stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                                    creationflags=flags)
        except Exception as e:
            return {'ok': False, 'error': '启动失败：%s' % e}
        STATE['job'] = {'id': str(int(time.time() * 1000)), 'name': name, 'script': script,
                        'proc': proc, 'log': log, 'started': time.time()}
        return {'ok': True, 'job': job_status()}


def stop_job():
    j = STATE['job']
    if not j or j['proc'].poll() is not None:
        return {'ok': True, 'msg': '没有正在运行的任务'}
    pid = j['proc'].pid
    try:
        if os.name == 'nt':
            subprocess.run(['taskkill', '/PID', str(pid), '/T', '/F'], capture_output=True, timeout=15,
                           creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        else:
            j['proc'].terminate()
    except Exception as e:
        return {'ok': False, 'error': str(e)}
    return {'ok': True}


def run_quick(script, args, timeout=25):
    log = new_log('quick')
    try:
        r = subprocess.run(exe_cmd(script, args), cwd=STATE['data'], env=child_env(log),
                           capture_output=True, timeout=timeout,
                           creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0)
        out = (r.stdout or b'').decode('utf-8', 'replace') + (r.stderr or b'').decode('utf-8', 'replace')
        if not out.strip():
            out = tail(log).get('text', '')
        return {'ok': r.returncode == 0, 'code': r.returncode, 'output': out}
    except subprocess.TimeoutExpired:
        return {'ok': False, 'error': '执行超时', 'output': ''}
    except Exception as e:
        return {'ok': False, 'error': str(e), 'output': ''}


# ---------------------------------------------------------------- HTTP 处理

HTML = ''


def load_html():
    for cand in (os.path.join(STATE['data'], 'gui.html'), os.path.join(os.path.dirname(os.path.abspath(__file__)), 'gui.html')):
        if os.path.exists(cand):
            return open(cand, encoding='utf-8').read()
    return '<h1>gui.html missing</h1>'


def api_state():
    cfg = read_ini()
    tiku = read_ini('tiku')
    key = read_key()
    j = job_status()
    engine = os.path.join(STATE['data'], 'engine', 'main.py')
    if not os.path.exists(engine):
        engine = os.path.join(os.path.dirname(STATE['data']), 'engine', 'main.py')

    def clean(v, bad):
        return '' if v in bad else v

    return {
        'version': APP_VERSION,
        'frozen': STATE['frozen'],
        'data_dir': STATE['data'],
        'config': {
            'username': clean(cfg.get('username', ''), ('xxx', None)),
            'password': clean(cfg.get('password', ''), ('xxx', None)),
            'course_list': clean(cfg.get('course_list', ''), ('xxx,xxx,xxx', None)),
            'speed': cfg.get('speed', '1'),
            'jobs': cfg.get('jobs', '4'),
            'use_cookies': (cfg.get('use_cookies', 'false').lower() == 'true'),
            'submit': (tiku.get('submit', 'false').lower() == 'true'),
        },
        'has_key': bool(key),
        'key_masked': mask(key),
        'engine_ready': os.path.exists(engine),
        'bank_share': settings().get('bank_share', True),
        'job': j,
    }


class Handler(BaseHTTPRequestHandler):
    server_version = 'mooc-pilot'

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype='application/json; charset=utf-8'):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode('utf-8')
        elif isinstance(body, str):
            body = body.encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get('Content-Length') or 0)
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode('utf-8'))
        except Exception:
            return {}

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        try:
            if u.path in ('/', '/index.html'):
                return self._send(200, HTML, 'text/html; charset=utf-8')
            if u.path == '/api/state':
                return self._send(200, api_state())
            if u.path == '/api/logs':
                j = STATE['job']
                if not j:
                    return self._send(200, {'running': False, 'text': '', 'offset': 0})
                off = int((q.get('offset') or ['0'])[0])
                st = job_status()
                t = tail(j['log'], off)
                t['running'] = st['running']
                t['code'] = st.get('code')
                t['name'] = j['name']
                return self._send(200, t)
            return self._send(404, {'error': 'not found'})
        except Exception as e:
            return self._send(500, {'error': str(e)})

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        try:
            b = self._body()
            if u.path == '/api/config':
                upd = {}
                if 'username' in b:
                    upd['username'] = str(b['username']).strip()
                if 'password' in b and b['password'] != '':
                    upd['password'] = str(b['password'])
                if 'course_list' in b:
                    upd['course_list'] = str(b['course_list']).strip()
                if 'speed' in b:
                    try:
                        sp = max(0.5, min(2.0, float(b['speed'])))
                    except Exception:
                        sp = 1
                    upd['speed'] = ('%g' % sp)
                if 'jobs' in b:
                    try:
                        jn = max(1, min(10, int(b['jobs'])))
                    except Exception:
                        jn = 4
                    upd['jobs'] = str(jn)
                if 'use_cookies' in b:
                    upd['use_cookies'] = 'true' if b['use_cookies'] else 'false'
                write_ini(upd)
                if 'submit' in b:
                    write_ini({'submit': 'true' if b['submit'] else 'false'}, 'tiku')
                if 'apikey' in b and str(b['apikey']).strip():
                    write_key(b['apikey'])
                ensure_tiku_config()
                s = settings()
                if 'bank_share' in b:
                    s['bank_share'] = bool(b['bank_share'])
                save_settings(s)
                return self._send(200, {'ok': True, 'state': api_state()})
            if u.path == '/api/start':
                ensure_tiku_config()
                return self._send(200, start_job('launcher.py', [], '刷课'))
            if u.path == '/api/stop':
                return self._send(200, stop_job())
            if u.path == '/api/bank':
                cmd = b.get('cmd', 'stats')
                args = []
                if cmd == 'stats':
                    args = ['stats']
                elif cmd == 'search':
                    kw = str(b.get('arg', '')).strip()
                    if not kw:
                        return self._send(200, {'ok': False, 'error': '请输入关键词'})
                    args = ['search', kw]
                elif cmd == 'export':
                    fmt = b.get('fmt', 'md')
                    path = os.path.join(STATE['data'], '导出题库.' + ('jsonl' if fmt == 'jsonl' else fmt))
                    args = ['export', path]
                else:
                    return self._send(200, {'ok': False, 'error': '不支持的命令'})
                return self._send(200, run_quick('question_bank.py', args))
            if u.path == '/api/open_folder':
                os.startfile(STATE['data'])  # noqa
                return self._send(200, {'ok': True})
            return self._send(404, {'error': 'not found'})
        except Exception as e:
            return self._send(500, {'ok': False, 'error': str(e)})


def pick_port():
    for port in range(DEFAULT_PORT, DEFAULT_PORT + 30):
        with socket.socket() as s:
            if s.connect_ex(('127.0.0.1', port)) != 0:
                return port
    return 0


def run(data, frozen=False):
    global HTML
    STATE['data'] = data
    STATE['frozen'] = frozen
    STATE['logdir'] = os.path.join(data, '_gui_logs')
    HTML = load_html()
    port = pick_port()
    if not port:
        print('no free port')
        return 1
    srv = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    url = 'http://127.0.0.1:%d/' % port
    print('[mooc-pilot] console: %s' % url)
    print('[mooc-pilot] data dir: %s' % data)
    if '--no-browser' not in sys.argv:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0