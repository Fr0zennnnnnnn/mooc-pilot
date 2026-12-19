# -*- coding: utf-8 -*-
"""共享题库参考服务端（单文件、零第三方依赖，仅用标准库 sqlite3 + http.server）。

用途：给你自己或开源社区部署一个「众包题库」中心。客户端 bank_sync.py 往这里 push / pull。
生产部署建议放在 Nginx / Caddy 反代后面，开启 HTTPS 并设置 BANK_SERVER_TOKEN。

启动：
  python bank_server.py --host 0.0.0.0 --port 8788 --db bank_server.db
  # 鉴权（可选，设置后客户端需带 CX_BANK_TOKEN 或请求头 X-Bank-Token）
  set BANK_SERVER_TOKEN=your-secret   （Windows cmd）
  $env:BANK_SERVER_TOKEN="your-secret" （PowerShell）

接口
  POST /api/bank/contribute   {"v":1,"items":[{key,qtype,stem,options,options_sorted,answer,confidence,verified}]}
      同一题多个用户提交不同答案时按票数累加，pull 时返回票数最高的答案。
  GET  /api/bank/pull?since=<epoch>&limit=2000   增量拉取（只返回 since 之后有更新的题）
  GET  /api/bank/stats        {"ok":true,"total":N}
  GET  /health                ok

安全限制
  * 单次 contribute 最多 2000 题；题干 ≤ 2000 字、选项 ≤ 10 个、答案 ≤ 10 个；
  * key 必须为 24 位十六进制（客户端 question_key 生成），qtype 仅限 single/multiple/judge；
  * 不存任何用户信息，仅在内存/日志里不记录请求 IP；如需限流请在外层网关做。
"""
import os, sys, json, time, sqlite3, argparse, threading
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE, 'bank_server.db')
TOKEN = os.environ.get('BANK_SERVER_TOKEN', '') or ''
MAX_ITEMS = 2000

SCHEMA = '''
CREATE TABLE IF NOT EXISTS records (
  key TEXT PRIMARY KEY,
  qtype TEXT NOT NULL,
  stem TEXT NOT NULL,
  options_json TEXT NOT NULL,
  options_sorted_json TEXT NOT NULL,
  answers_json TEXT NOT NULL,      -- {"答案A": 票数, "答案B": 票数}
  total_votes INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_updated ON records(updated_at);
'''

_lock = threading.Lock()


def _conn():
    c = sqlite3.connect(DB_PATH, timeout=30, check_same_thread=False)
    c.row_factory = sqlite3.Row
    c.executescript(SCHEMA)
    return c


def _valid_item(it):
    if not isinstance(it, dict):
        return False
    k = it.get('key')
    if not (isinstance(k, str) and len(k) == 24 and all(ch in '0123456789abcdef' for ch in k)):
        return False
    if it.get('qtype') not in ('single', 'multiple', 'judge'):
        return False
    stem = it.get('stem')
    if not isinstance(stem, str) or not stem.strip() or len(stem) > 2000:
        return False
    opts = it.get('options')
    if not isinstance(opts, list) or not (1 <= len(opts) <= 10) or not all(isinstance(o, str) and len(o) <= 1000 for o in opts):
        return False
    ans = it.get('answer')
    if not isinstance(ans, list) or not (1 <= len(ans) <= 10) or not all(isinstance(a, str) and len(a) <= 1000 for a in ans):
        return False
    return True


def _vkey(answer):
    return json.dumps(sorted(answer), ensure_ascii=False)


def merge_items(items):
    """按票数合并。返回 (接受数, 拒绝数)。"""
    conn = _conn()
    acc = rej = 0
    now = time.time()
    try:
        with _lock:
            for it in items[:MAX_ITEMS]:
                if not _valid_item(it):
                    rej += 1
                    continue
                k = it['key']
                vk = _vkey(it['answer'])
                row = conn.execute('SELECT * FROM records WHERE key=?', (k,)).fetchone()
                if row is None:
                    conn.execute('INSERT INTO records(key,qtype,stem,options_json,options_sorted_json,answers_json,total_votes,created_at,updated_at) '
                                 'VALUES(?,?,?,?,?,?,1,?,?)',
                                 (k, it['qtype'], it['stem'].strip(), json.dumps(it.get('options'), ensure_ascii=False),
                                  json.dumps(it.get('options_sorted') or [], ensure_ascii=False),
                                  json.dumps({vk: 1}, ensure_ascii=False), now, now))
                else:
                    votes = json.loads(row['answers_json'] or '{}')
                    votes[vk] = int(votes.get(vk, 0)) + 1
                    conn.execute('UPDATE records SET answers_json=?, total_votes=total_votes+1, updated_at=? WHERE key=?',
                                 (json.dumps(votes, ensure_ascii=False), now, k))
                acc += 1
            conn.commit()
    finally:
        conn.close()
    return acc, rej


def consensus_answers(votes):
    """票数最高的答案；并列时取最先出现（dict 保序）的。"""
    best, bc = [], -1
    for vk, c in votes.items():
        if c > bc:
            best, bc = json.loads(vk), c
    return best, bc


def pull_items(since, limit=2000):
    conn = _conn()
    try:
        rows = conn.execute('SELECT * FROM records WHERE updated_at > ? ORDER BY updated_at ASC LIMIT ?',
                            (since, max(1, min(int(limit), 5000)))).fetchall()
        out = []
        for r in rows:
            votes = json.loads(r['answers_json'] or '{}')
            ans, cnt = consensus_answers(votes)
            out.append({'key': r['key'], 'qtype': r['qtype'], 'stem': r['stem'],
                        'options': json.loads(r['options_json'] or '[]'),
                        'options_sorted': json.loads(r['options_sorted_json'] or '[]'),
                        'answer': ans, 'votes': cnt, 'total_votes': r['total_votes'],
                        'confidence': 'high' if cnt >= 2 else 'medium', 'verified': 1 if cnt >= 2 else 0,
                        'updated_at': r['updated_at']})
        return out, time.time()
    finally:
        conn.close()


def stats():
    conn = _conn()
    try:
        return conn.execute('SELECT COUNT(*) n, COALESCE(SUM(total_votes),0) v FROM records').fetchone()
    finally:
        conn.close()


class Handler(BaseHTTPRequestHandler):
    server_version = 'chaoxing-bank-server/1'

    def log_message(self, fmt, *args):
        sys.stderr.write('[%s] %s\n' % (time.strftime('%H:%M:%S'), fmt % args))

    def _send(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _auth_ok(self):
        if not TOKEN:
            return True
        return (self.headers.get('X-Bank-Token') or '') == TOKEN

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == '/health':
            return self._send(200, {'ok': True})
        if not self._auth_ok():
            return self._send(401, {'ok': False, 'error': 'unauthorized'})
        if u.path == '/api/bank/stats':
            r = stats()
            return self._send(200, {'ok': True, 'total': r['n'], 'total_votes': r['v']})
        if u.path == '/api/bank/pull':
            q = parse_qs(u.query)
            try:
                since = float((q.get('since') or ['0'])[0])
            except Exception:
                since = 0.0
            limit = int((q.get('limit') or ['2000'])[0])
            items, now = pull_items(since, limit)
            return self._send(200, {'ok': True, 'now': now, 'items': items})
        return self._send(404, {'ok': False, 'error': 'not_found'})

    def do_POST(self):
        u = urlparse(self.path)
        if not self._auth_ok():
            return self._send(401, {'ok': False, 'error': 'unauthorized'})
        if u.path != '/api/bank/contribute':
            return self._send(404, {'ok': False, 'error': 'not_found'})
        try:
            n = int(self.headers.get('Content-Length') or 0)
            if n <= 0 or n > 20 * 1024 * 1024:
                return self._send(413, {'ok': False, 'error': 'payload_too_large'})
            data = json.loads(self.rfile.read(n).decode('utf-8', 'replace'))
            items = data.get('items') or []
            if not isinstance(items, list):
                return self._send(400, {'ok': False, 'error': 'items_must_be_list'})
            acc, rej = merge_items(items)
            return self._send(200, {'ok': True, 'accepted': acc, 'rejected': rej})
        except Exception as e:
            return self._send(400, {'ok': False, 'error': repr(e)[:200]})


def main():
    global DB_PATH, TOKEN
    ap = argparse.ArgumentParser(description='共享题库参考服务端')
    ap.add_argument('--host', default='127.0.0.1')
    ap.add_argument('--port', type=int, default=8788)
    ap.add_argument('--db', default=DB_PATH)
    a = ap.parse_args()
    DB_PATH = a.db
    _conn().close()
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    print('bank_server listening on http://%s:%d  db=%s  auth=%s' % (a.host, a.port, DB_PATH, 'on' if TOKEN else 'off'), flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()