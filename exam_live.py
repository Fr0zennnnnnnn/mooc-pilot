# -*- coding: utf-8 -*-
"""长期在线的 Playwright 浏览器驱动（本地 HTTP 控制接口，127.0.0.1:8799）。

设计目的：在考试这类“有计时、不能中途退出”的页面里，浏览器会话必须一直活着；
本脚本在后台保持 Edge(headless) 会话，外部用 exam_ctl.py / HTTP 发指令：
  POST /cmd  body = JSON: {"action":"goto","url":...}
             action: goto | eval(js) | html(path) | screenshot(path) | click(selector)
                     | drag(x1,y1,x2,y2) | wait(ms) | frames | close | url
  GET  /ping -> pong
"""
import os, sys, json, time, threading, traceback, urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from playwright.sync_api import sync_playwright

BASE = os.path.dirname(os.path.abspath(__file__))
PORT = 8799
COOKIE_FILE = os.path.join(BASE, 'cookies.txt')
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'

_lock = threading.Lock()
_state = {'pw': None, 'br': None, 'ctx': None, 'page': None}


def load_cookies():
    raw = open(COOKIE_FILE, encoding='utf-8').read().strip()
    out = []
    for part in raw.split(';'):
        if '=' not in part:
            continue
        k, v = part.split('=', 1)
        out.append({'name': k.strip(), 'value': v.strip(), 'domain': '.chaoxing.com', 'path': '/'})
    return out


def ensure_browser():
    if _state['page'] is not None:
        return
    pw = sync_playwright().start()
    br = pw.chromium.launch(channel='msedge', headless=True,
                            args=['--disable-blink-features=AutomationControlled'])
    ctx = br.new_context(viewport={'width': 1366, 'height': 900}, locale='zh-CN',
                         user_agent=UA)
    ctx.add_cookies(load_cookies())
    page = ctx.new_page()
    _state.update({'pw': pw, 'br': br, 'ctx': ctx, 'page': page})


def human_drag(page, x1, y1, x2, y2, steps=28):
    """带缓动+小幅抖动的拖动，模拟人手轨迹"""
    import random
    page.mouse.move(x1, y1)
    page.wait_for_timeout(180 + random.randint(0, 120))
    page.mouse.down()
    page.wait_for_timeout(120 + random.randint(0, 80))
    n = steps
    for i in range(1, n + 1):
        t = i / n
        # ease-out cubic + 轻微过冲
        e = 1 - (1 - t) ** 2.2
        x = x1 + (x2 - x1) * e + random.uniform(-1.2, 1.2)
        y = y1 + (y2 - y1) * e + random.uniform(-2.2, 2.2)
        if i == n:
            x, y = x2, y2
        page.mouse.move(x, y)
        page.wait_for_timeout(random.randint(8, 26))
    page.wait_for_timeout(200 + random.randint(0, 150))
    page.mouse.up()


def handle(action, a):
    if action == 'restart':
        try:
            _state['ctx'].close(); _state['br'].close(); _state['pw'].stop()
        except Exception:
            pass
        _state.update({'pw': None, 'br': None, 'ctx': None, 'page': None})
        ensure_browser()
        return {'ok': True, 'restarted': True}
    ensure_browser()
    page = _state['page']
    if action == 'goto':
        r = page.goto(a['url'], timeout=a.get('timeout', 60000), wait_until=a.get('until', 'domcontentloaded'))
        if a.get('wait'):
            page.wait_for_timeout(a['wait'])
        return {'ok': True, 'status': r.status if r else None, 'url': page.url}
    if action == 'url':
        return {'ok': True, 'url': page.url, 'title': page.title()}
    if action == 'eval':
        js = a['js']
        v = page.evaluate(js)
        return {'ok': True, 'value': v}
    if action == 'html':
        path = a.get('path') or os.path.join(BASE, '_e_page.html')
        h = page.content()
        open(path, 'w', encoding='utf-8').write(h)
        return {'ok': True, 'len': len(h), 'path': path, 'url': page.url}
    if action == 'screenshot':
        path = a.get('path') or os.path.join(BASE, '_e_shot.png')
        page.screenshot(path=path, full_page=bool(a.get('full', False)))
        return {'ok': True, 'path': path}
    if action == 'click':
        page.locator(a['selector']).click(timeout=a.get('timeout', 10000))
        if a.get('wait'):
            page.wait_for_timeout(a['wait'])
        return {'ok': True}
    if action == 'drag':
        human_drag(page, a['x1'], a['y1'], a['x2'], a['y2'], a.get('steps', 28))
        if a.get('wait'):
            page.wait_for_timeout(a['wait'])
        return {'ok': True}
    if action == 'wait':
        page.wait_for_timeout(a.get('ms', 1000))
        return {'ok': True}
    if action == 'frames':
        return {'ok': True, 'frames': [f.url for f in page.frames]}
    if action == 'mouse':
        # 原始鼠标动作序列: [[x,y],...] 依次 move
        for i, p in enumerate(a['points']):
            page.mouse.move(p[0], p[1])
            page.wait_for_timeout(a.get('delay', 15))
        return {'ok': True}
    if action == 'close':
        try:
            _state['ctx'].close(); _state['br'].close(); _state['pw'].stop()
        except Exception:
            pass
        _state.update({'pw': None, 'br': None, 'ctx': None, 'page': None})
        return {'ok': True}
    return {'ok': False, 'error': 'unknown action ' + str(action)}


class H(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, code, obj):
        b = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path.startswith('/ping'):
            self._send(200, {'ok': True, 'page': _state['page'] is not None})
            return
        self._send(404, {'ok': False})

    def do_POST(self):
        try:
            n = int(self.headers.get('Content-Length', 0))
            body = json.loads(self.rfile.read(n).decode('utf-8') or '{}')
            with _lock:
                res = handle(body.get('action'), body)
            self._send(200, res)
        except Exception as e:
            self._send(200, {'ok': False, 'error': repr(e)[:500], 'tb': traceback.format_exc()[-800:]})


if __name__ == '__main__':
    srv = HTTPServer(('127.0.0.1', PORT), H)
    print('exam_live listening on', PORT, flush=True)
    srv.serve_forever()