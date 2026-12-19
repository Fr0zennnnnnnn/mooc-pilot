# -*- coding: utf-8 -*-
"""exam_live.py 的命令行客户端。
  python exam_ctl.py ping
  python exam_ctl.py goto <url>
  python exam_ctl.py eval <js | @file.js>
  python exam_ctl.py html [path]
  python exam_ctl.py shot [path] [--full]
  python exam_ctl.py click <selector>
  python exam_ctl.py drag x1 y1 x2 y2
  python exam_ctl.py wait <ms>
  python exam_ctl.py frames
  python exam_ctl.py close
"""
import sys, os, json, urllib.request

PORT = 8799
URL = 'http://127.0.0.1:%d/cmd' % PORT


def call(obj):
    req = urllib.request.Request(URL, data=json.dumps(obj).encode('utf-8'),
                                 headers={'Content-Type': 'application/json'})
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with op.open(req, timeout=180) as r:
        return json.loads(r.read().decode('utf-8'))


def main():
    a = sys.argv[1:]
    if not a:
        print(__doc__); return
    cmd = a[0]
    if cmd == 'ping':
        op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        print(op.open('http://127.0.0.1:%d/ping' % PORT, timeout=5).read().decode())
        return
    if cmd == 'goto':
        print(json.dumps(call({'action': 'goto', 'url': a[1], 'wait': int(a[2]) if len(a) > 2 else 1500}), ensure_ascii=False)); return
    if cmd == 'eval':
        js = a[1]
        if js.startswith('@'):
            js = open(js[1:], encoding='utf-8').read()
        r = call({'action': 'eval', 'js': js})
        print(json.dumps(r, ensure_ascii=False)[:6000]); return
    if cmd == 'html':
        print(json.dumps(call({'action': 'html', 'path': a[1] if len(a) > 1 else None}), ensure_ascii=False)); return
    if cmd == 'shot':
        p = a[1] if len(a) > 1 and not a[1].startswith('--') else None
        full = '--full' in a
        print(json.dumps(call({'action': 'screenshot', 'path': p, 'full': full}), ensure_ascii=False)); return
    if cmd == 'click':
        print(json.dumps(call({'action': 'click', 'selector': a[1], 'wait': 800}), ensure_ascii=False)); return
    if cmd == 'drag':
        x1, y1, x2, y2 = map(float, a[1:5])
        print(json.dumps(call({'action': 'drag', 'x1': x1, 'y1': y1, 'x2': x2, 'y2': y2, 'wait': 400}), ensure_ascii=False)); return
    if cmd == 'wait':
        print(json.dumps(call({'action': 'wait', 'ms': int(a[1])}), ensure_ascii=False)); return
    if cmd == 'frames':
        print(json.dumps(call({'action': 'frames'}), ensure_ascii=False)[:2000]); return
    if cmd == 'close':
        print(json.dumps(call({'action': 'close'}), ensure_ascii=False)); return
    print('unknown', cmd)


if __name__ == '__main__':
    main()