# -*- coding: utf-8 -*-
"""题库众包同步客户端（开源版默认开启，可用 CX_BANK_SHARE=0 关闭）。

做什么
  push : 把本地题库里「尚未上传」的题匿名上传到共享题库服务（bank_server.py 或你自建的兼容服务）
  pull : 从共享题库拉取增量题目合并进本地题库（命中率会随社区变大而变高 → 少调模型 → 省钱）
  status: 看本地还有多少题没上传、上次拉取时间、服务地址

默认行为
  * CX_BANK_SHARE 未设置时视为「开」：homework_run 在做题前后会自动 pull / push。
  * 没配置服务地址（CX_BANK_SERVER / 下面的 DEFAULT_SERVER 都为空）时静默跳过，不发任何请求。
  * 任何 pull/push 失败都被捕获，不影响答题。

隐私
  * 只上传 题目结构（题型/题干/选项文本/答案文本/置信度），不上传 qid、课程页面地址、账号、Cookie、来源标记。
  * 课程名默认不上传；确需带上设 CX_BANK_SHARE_COURSE=1。
  * 设 CX_BANK_SHARE=0 可完全关闭（此时做题流程绝不访问题库服务）。

环境变量
  CX_BANK_SHARE=0|1                      0 关闭众包同步（默认 1 开）
  CX_BANK_SERVER=http://your-host:8788   题库服务地址（覆盖 DEFAULT_SERVER）
  CX_BANK_TOKEN=xxx                      可选，服务端开了鉴权时填
  CX_BANK_SHARE_COURSE=1                 上传时附带课程名（默认不带）

用法
  python bank_sync.py status
  python bank_sync.py push [--server URL]
  python bank_sync.py pull [--server URL] [--limit 2000]
"""
import os, sys, json, time, argparse, urllib.request, urllib.parse

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import question_bank as bank

SAFE_FIELDS = ('key', 'qtype', 'stem', 'options', 'options_sorted', 'answer', 'confidence', 'verified')

# 开源发布前，把自建共享题库服务的地址填在这里（例如 "https://bank.example.com"）；
# 也可由用户用环境变量 CX_BANK_SERVER 覆盖。留空 = 未配置，众包同步静默跳过。
DEFAULT_SERVER = ''


def share_enabled():
    """开源版默认开启；仅当 CX_BANK_SHARE=0 时关闭。"""
    return (os.environ.get('CX_BANK_SHARE', '1') or '1') != '0'


def _cfg(server=None):
    srv = (server or os.environ.get('CX_BANK_SERVER') or DEFAULT_SERVER or '').strip().rstrip('/')
    tok = os.environ.get('CX_BANK_TOKEN', '') or ''
    return srv, tok


def configured(server=None):
    """是否配置了可用的服务地址。"""
    return bool(_cfg(server)[0])


def _request(url, data=None, token='', timeout=20):
    headers = {'Accept': 'application/json', 'User-Agent': 'chaoxing-bank-sync/1'}
    body = None
    if data is not None:
        body = json.dumps(data, ensure_ascii=False).encode('utf-8')
        headers['Content-Type'] = 'application/json; charset=utf-8'
    if token:
        headers['X-Bank-Token'] = token
    req = urllib.request.Request(url, data=body, headers=headers)
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with op.open(req, timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8', 'replace'))


def _safe_item(it):
    out = {k: it[k] for k in SAFE_FIELDS if k in it}
    if os.environ.get('CX_BANK_SHARE_COURSE', '0') == '1' and it.get('course'):
        out['course'] = it['course']
    return out


def push_unsynced(server=None, token=None, batch=500):
    """上传本地未同步的题。返回 {'ok':bool,'pushed':n,'batches':k,'error':...}"""
    srv, tok = _cfg(server)
    if token is not None:
        tok = token
    if not srv:
        return {'ok': False, 'pushed': 0, 'error': 'no_server'}
    conn = bank._conn()
    try:
        items = list(bank.iter_items(conn, only_unsynced=True))
    finally:
        conn.close()
    if not items:
        return {'ok': True, 'pushed': 0, 'batches': 0}
    pushed, batches = 0, 0
    for i in range(0, len(items), batch):
        chunk = items[i:i + batch]
        payload = {'v': 1, 'client': 'chaoxing-bank-sync/1', 'items': [_safe_item(x) for x in chunk]}
        r = _request(srv + '/api/bank/contribute', payload, tok)
        if not r.get('ok'):
            return {'ok': False, 'pushed': pushed, 'batches': batches, 'error': r.get('error') or r}
        pushed += len(chunk)
        batches += 1
        bank.mark_pushed([x['key'] for x in chunk])
    return {'ok': True, 'pushed': pushed, 'batches': batches}


def _meta_get(conn, k, default=''):
    r = conn.execute('SELECT v FROM meta WHERE k=?', (k,)).fetchone()
    return r['v'] if r else default


def _meta_set(conn, k, v):
    conn.execute('INSERT INTO meta(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v', (k, str(v)))


def pull(server=None, token=None, limit=2000):
    """拉取服务端增量并合并进本地题库。返回 {'ok':bool,'pulled':n,'new':n,'agree':n,'conflict':n}"""
    srv, tok = _cfg(server)
    if token is not None:
        tok = token
    if not srv:
        return {'ok': False, 'error': 'no_server'}
    conn = bank._conn()
    try:
        since = float(_meta_get(conn, 'last_pull', '0') or 0)
        url = srv + '/api/bank/pull?' + urllib.parse.urlencode({'since': since, 'limit': limit})
        r = _request(url, None, tok)
        if not r.get('ok'):
            return {'ok': False, 'error': r.get('error') or r}
        items = r.get('items') or []
        new = agree = conflict = 0
        now = time.time()
        for it in items:
            try:
                k = it['key']
                ans = it['answer']
                if not k or not ans:
                    continue
                votes = int(it.get('votes') or 1)
                row = conn.execute('SELECT * FROM questions WHERE key=?', (k,)).fetchone()
                if row is None:
                    ns = bank.norm_text(it.get('stem') or '')
                    conn.execute(
                        '''INSERT INTO questions(key,qtype,stem,norm_stem,norm_len,options_json,options_sorted_json,
                               answer_json,confidence,verified,hits,agree_count,conflict_count,course,source,created_at,updated_at,pushed)
                           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,0,?,?,?,?,1)''',
                        (k, it.get('qtype'), it.get('stem'), ns, len(ns),
                         json.dumps(it.get('options') or [], ensure_ascii=False),
                         json.dumps(it.get('options_sorted') or [], ensure_ascii=False),
                         json.dumps(ans, ensure_ascii=False),
                         'high' if votes >= 2 or it.get('verified') else 'medium',
                         1 if (votes >= 2 or it.get('verified')) else 0,
                         votes, votes, it.get('course') or '', 'crowd', now, now))
                    new += 1
                else:
                    old = json.loads(row['answer_json'] or '[]')
                    if sorted(old) == sorted(ans):
                        conn.execute('UPDATE questions SET hits=hits+?, agree_count=agree_count+?, updated_at=? WHERE key=?',
                                     (votes, votes, now, k))
                        agree += 1
                    elif votes > (row['agree_count'] or 1):
                        conn.execute('UPDATE questions SET answer_json=?, confidence=?, updated_at=?, pushed=1 WHERE key=?',
                                     (json.dumps(ans, ensure_ascii=False), 'high', now, k))
                        conflict += 1
                    else:
                        conflict += 1
            except Exception:
                continue
        if r.get('now'):
            _meta_set(conn, 'last_pull', r['now'])
        conn.commit()
        return {'ok': True, 'pulled': len(items), 'new': new, 'agree': agree, 'conflict': conflict}
    finally:
        conn.close()


def status(server=None):
    srv, _ = _cfg(server)
    conn = bank._conn()
    try:
        last = _meta_get(conn, 'last_pull', '')
        unsynced = conn.execute('SELECT COUNT(*) n FROM questions WHERE pushed=0').fetchone()['n']
        total = conn.execute('SELECT COUNT(*) n FROM questions').fetchone()['n']
    finally:
        conn.close()
    return {'server': srv or '(未配置 CX_BANK_SERVER / DEFAULT_SERVER，自动同步会跳过)',
            'share_enabled': share_enabled(), 'local_total': total,
            'unsynced': unsynced, 'last_pull': float(last) if last else 0}


def main():
    ap = argparse.ArgumentParser(description='题库众包同步')
    ap.add_argument('cmd', choices=['push', 'pull', 'status'])
    ap.add_argument('--server', default=None)
    ap.add_argument('--token', default=None)
    ap.add_argument('--limit', type=int, default=2000)
    a = ap.parse_args()
    if a.cmd == 'push':
        print(json.dumps(push_unsynced(a.server, a.token), ensure_ascii=False))
    elif a.cmd == 'pull':
        print(json.dumps(pull(a.server, a.token, a.limit), ensure_ascii=False))
    else:
        print(json.dumps(status(a.server), ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()