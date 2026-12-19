# -*- coding: utf-8 -*-
"""本地题库（可开关）：把每次做过的题（题干 + 选项 + 答案）沉淀下来，下次同题直接命中、不再调模型。

设计要点
  * 选项乱序安全：key 用「归一化题干 + 该题所有选项文本排序后」的哈希；答案按「选项文本」存，
    命中时再映射回当前页面的选项 value（提交值）。所以同一道题选项顺序变了也能命中。
  * 置信度门槛：只把 high/medium 的答案入库；lookup 也只用 high/medium（或 verified=1）的记录。
  * 冲突处理：同题又做出不同答案时，置信度更高者胜（同级保留旧答案并记 conflict_count）。
  * 可开关：环境变量 CX_BANK=0 关闭（做题流程里不做 lookup、不入库）。
  * 可导出/导入/共享：export / import 用 JSONL，crowd 共享走 bank_sync.py（默认不开启）。

用法：
  python question_bank.py stats
  python question_bank.py search 关键词
  python question_bank.py export out.jsonl|out.csv|out.md
  python question_bank.py import in.jsonl
  python question_bank.py clear --yes

环境变量：
  CX_BANK=1|0          是否启用题库（默认 1）
  CX_BANK_PATH=...     题库文件（默认 脚本目录下 题库.db）
  CX_BANK_FUZZY=1|0    是否允许近似题干匹配（默认 1，阈值 0.93）
"""
import os, sys, re, json, time, sqlite3, hashlib, difflib, argparse

BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get('CX_BANK_PATH') or os.path.join(BASE, '题库.db')
ENABLE = (os.environ.get('CX_BANK', '1') or '1') != '0'
FUZZY = (os.environ.get('CX_BANK_FUZZY', '1') or '1') != '0'
FUZZY_THRESHOLD = 0.93
GOOD_CONF = ('high', 'medium')
CONF_RANK = {'low': 0, 'medium': 1, 'high': 2}

SCHEMA = '''
CREATE TABLE IF NOT EXISTS questions (
  key TEXT PRIMARY KEY,
  qtype TEXT,
  stem TEXT,
  norm_stem TEXT,
  norm_len INTEGER,
  options_json TEXT,
  options_sorted_json TEXT,
  answer_json TEXT,
  confidence TEXT,
  verified INTEGER DEFAULT 0,
  hits INTEGER DEFAULT 1,
  agree_count INTEGER DEFAULT 1,
  conflict_count INTEGER DEFAULT 0,
  course TEXT DEFAULT '',
  source TEXT DEFAULT '',
  created_at REAL,
  updated_at REAL,
  pushed INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_qtype_len ON questions(qtype, norm_len);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
'''


# ----------------------------- 文本归一化 -----------------------------
_PUNC = str.maketrans({
    '（': '(', '）': ')', '，': ',', '。': '.', '：': ':', '；': ';', '！': '!', '？': '?',
    '“': '"', '”': '"', '‘': "'", '’': "'", '【': '[', '】': ']', '《': '<', '》': '>',
    '\u3000': ' ', '\u00a0': ' ', '－': '-', '—': '-', '–': '-', '…': '...',
})
_JUDGE_TRUE = ('对', '正确', '√', 'T', 'TRUE', '是')
_JUDGE_FALSE = ('错', '错误', '×', 'X', 'F', 'FALSE', '否')


def norm_text(s):
    """题干/选项归一化：去空白、统一全半角标点、去首尾标点、大小写统一。"""
    s = (s or '').replace('\u200b', '')
    s = re.sub(r'<[^>]+>', ' ', s)
    s = s.translate(_PUNC)
    s = re.sub(r'\s+', '', s)
    return s.strip('.,;:!?').lower()


def norm_option_text(s, qtype=''):
    """选项文本归一化。判断题把 对/正确/√…… 统一成 对/错。"""
    t = norm_text(s)
    if qtype == 'judge':
        up = t.upper()
        if up in _JUDGE_TRUE or t in _JUDGE_TRUE:
            return '对'
        if up in _JUDGE_FALSE or t in _JUDGE_FALSE:
            return '错'
    return t


def _sha1(s):
    return hashlib.sha1(s.encode('utf-8')).hexdigest()[:24]


def question_key(qtype, stem, option_texts):
    """题库主键：题型 + 归一化题干 + 排序后的选项文本（防乱序/防同题干不同选项）。"""
    opts = sorted(norm_option_text(t, qtype) for t in option_texts)
    raw = (qtype or '') + '||' + norm_text(stem) + '||' + '||'.join(opts)
    return _sha1(raw)


# ----------------------------- 连接 -----------------------------
def _conn(path=None):
    p = path or DB_PATH
    c = sqlite3.connect(p, timeout=30)
    c.row_factory = sqlite3.Row
    c.executescript(SCHEMA)
    return c


def _clean_stem(s):
    return re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', s or '')).strip()


def _option_texts(q):
    return [str(o.get('text') or '') for o in (q.get('options') or [])]


def _answer_texts_from_values(q, values):
    """提交值 value -> 对应选项文本（判题统一成 对/错）。"""
    vmap = {}
    for o in q.get('options') or []:
        vmap[str(o.get('value'))] = str(o.get('text') or '')
    out = []
    for v in values or []:
        t = vmap.get(str(v))
        if t is None:
            return None
        out.append(t)
    return out


def _values_from_answer_texts(q, answer_texts):
    """题库里的选项文本 -> 当前题目选项的提交值 value；对不上返回 None（说明选项变了）。"""
    qtype = q.get('qtype') or ''
    cur = [(str(o.get('value')), norm_option_text(o.get('text'), qtype)) for o in (q.get('options') or [])]
    vals = []
    for at in answer_texts:
        want = norm_option_text(at, qtype)
        hit = [v for v, t in cur if t == want]
        if not hit:
            return None
        vals.extend(hit)
    return sorted(set(vals))


# ----------------------------- 查询 -----------------------------
def _row_to_hit(row, q, match, score=1.0):
    try:
        ans = json.loads(row['answer_json'])
    except Exception:
        return None
    vals = _values_from_answer_texts(q, ans)
    if not vals:
        return None
    # 单选/判断只能 1 个；多选不能只有 1 个（历史低质数据保护）
    if q.get('qtype') in ('single', 'judge') and len(vals) != 1:
        return None
    if q.get('qtype') == 'multiple' and len(vals) < 2:
        return None
    return {'values': vals, 'answer_texts': ans, 'key': row['key'], 'confidence': row['confidence'],
            'verified': bool(row['verified']), 'hits': row['hits'], 'match': match, 'score': round(score, 3),
            'source': row['source']}


def lookup(q, conn=None, fuzzy=None, path=None):
    """按题目查题库。q: {'qtype','title','options':[{'label','value','text'}]}
    命中返回 {'values':[...], 'match':'exact'|'fuzzy', ...}；未命中 None。"""
    if q.get('qtype') not in ('single', 'multiple', 'judge'):
        return None
    own = conn is None
    if own:
        conn = _conn(path)
    try:
        qtype = q['qtype']
        opts = _option_texts(q)
        key = question_key(qtype, q.get('title') or '', opts)
        row = conn.execute('SELECT * FROM questions WHERE key=?', (key,)).fetchone()
        if row is not None and (row['confidence'] in GOOD_CONF or row['verified']):
            return _row_to_hit(row, q, 'exact')
        use_fuzzy = FUZZY if fuzzy is None else fuzzy
        if not use_fuzzy:
            return None
        ns = norm_text(q.get('title') or '')
        L = len(ns)
        if L < 6:
            return None
        cur_opts = sorted(norm_option_text(t, qtype) for t in opts)
        rows = conn.execute(
            'SELECT * FROM questions WHERE qtype=? AND norm_len BETWEEN ? AND ? AND (confidence IN ("high","medium") OR verified=1)',
            (qtype, int(L * 0.85) - 3, int(L * 1.18) + 3)).fetchall()
        best, best_sc = None, 0.0
        for r in rows:
            try:
                ropts = json.loads(r['options_sorted_json'])
            except Exception:
                continue
            if ropts != cur_opts:
                continue
            sc = difflib.SequenceMatcher(None, ns, r['norm_stem'] or '').ratio()
            if sc > best_sc:
                best, best_sc = r, sc
        if best is not None and best_sc >= FUZZY_THRESHOLD:
            return _row_to_hit(best, q, 'fuzzy', best_sc)
        return None
    finally:
        if own:
            conn.close()


# ----------------------------- 入库 -----------------------------
def record(q, values, confidence='high', verified=False, course='', source='', conn=None, path=None):
    """把一道已作答的题写入题库（仅 confidence 在 high/medium 时写入）。
    返回 'insert' | 'agree' | 'conflict_kept_old' | 'conflict_replaced' | 'skipped'。"""
    if confidence not in GOOD_CONF:
        return 'skipped'
    if not values:
        return 'skipped'
    qtype = q.get('qtype')
    if qtype not in ('single', 'multiple', 'judge'):
        return 'skipped'
    ans_texts = _answer_texts_from_values(q, values)
    if not ans_texts:
        return 'skipped'
    ans_texts = [str(t) for t in ans_texts]
    stem = _clean_stem(q.get('title') or '')
    ns = norm_text(stem)
    opts = _option_texts(q)
    sorted_opts = sorted(norm_option_text(t, qtype) for t in opts)
    key = question_key(qtype, stem, opts)
    now = time.time()
    own = conn is None
    if own:
        conn = _conn(path)
    try:
        row = conn.execute('SELECT * FROM questions WHERE key=?', (key,)).fetchone()
        if row is None:
            conn.execute(
                '''INSERT INTO questions(key,qtype,stem,norm_stem,norm_len,options_json,options_sorted_json,
                       answer_json,confidence,verified,hits,agree_count,conflict_count,course,source,created_at,updated_at,pushed)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0)''',
                (key, qtype, stem, ns, len(ns), json.dumps(opts, ensure_ascii=False),
                 json.dumps(sorted_opts, ensure_ascii=False), json.dumps(ans_texts, ensure_ascii=False),
                 confidence, 1 if verified else 0, 1, 1, 0, course or '', source or '', now, now))
            conn.commit()
            return 'insert'
        old_ans = json.loads(row['answer_json'] or '[]')
        same = sorted(norm_option_text(t, qtype) for t in old_ans) == \
               sorted(norm_option_text(t, qtype) for t in ans_texts)
        if same:
            conn.execute('UPDATE questions SET hits=hits+1, agree_count=agree_count+1, updated_at=?, verified=?, confidence=?, pushed=0 WHERE key=?',
                         (now, 1 if (verified or row['verified']) else 0,
                          confidence if CONF_RANK.get(confidence, 0) > CONF_RANK.get(row['confidence'], 0) else row['confidence'],
                          key))
            conn.commit()
            return 'agree'
        # 冲突：置信度更高或新答案被 verify 认可才替换
        better = CONF_RANK.get(confidence, 0) > CONF_RANK.get(row['confidence'], 0) or \
            (verified and not row['verified'])
        if better:
            conn.execute('UPDATE questions SET answer_json=?, confidence=?, verified=?, conflict_count=conflict_count+1, hits=hits+1, updated_at=?, pushed=0 WHERE key=?',
                         (json.dumps(ans_texts, ensure_ascii=False), confidence, 1 if verified else 0, now, key))
            conn.commit()
            return 'conflict_replaced'
        conn.execute('UPDATE questions SET conflict_count=conflict_count+1, hits=hits+1, updated_at=? WHERE key=?', (now, key))
        conn.commit()
        return 'conflict_kept_old'
    finally:
        if own:
            conn.close()


# ----------------------------- 统计 / 搜索 / 导出 / 导入 -----------------------------
def stats(path=None):
    c = _conn(path)
    try:
        r = c.execute('SELECT COUNT(*) n, SUM(confidence="high") high, SUM(confidence="medium") med, SUM(confidence="low") low, '
                      'SUM(verified) ver, SUM(conflict_count) conf, SUM(pushed=0) unsynced FROM questions').fetchone()
        by = c.execute('SELECT source, COUNT(*) n FROM questions GROUP BY source ORDER BY n DESC').fetchall()
        return {'total': r['n'] or 0, 'high': r['high'] or 0, 'medium': r['med'] or 0, 'low': r['low'] or 0,
                'verified': r['ver'] or 0, 'conflicts': r['conf'] or 0, 'unsynced': r['unsynced'] or 0,
                'by_source': [(b['source'] or '', b['n']) for b in by]}
    finally:
        c.close()


def search(kw, limit=20, path=None):
    c = _conn(path)
    try:
        rows = c.execute("SELECT * FROM questions WHERE norm_stem LIKE ? ORDER BY hits DESC LIMIT ?",
                         ('%' + norm_text(kw) + '%', limit)).fetchall()
        out = []
        for r in rows:
            out.append({'key': r['key'], 'qtype': r['qtype'], 'stem': r['stem'],
                        'options': json.loads(r['options_json'] or '[]'),
                        'answer': json.loads(r['answer_json'] or '[]'),
                        'confidence': r['confidence'], 'hits': r['hits'], 'source': r['source']})
        return out
    finally:
        c.close()


def iter_items(conn, only_unsynced=False):
    sql = 'SELECT * FROM questions' + (' WHERE pushed=0' if only_unsynced else '') + ' ORDER BY updated_at'
    for r in conn.execute(sql).fetchall():
        yield {'key': r['key'], 'qtype': r['qtype'], 'stem': r['stem'],
               'options': json.loads(r['options_json'] or '[]'),
               'options_sorted': json.loads(r['options_sorted_json'] or '[]'),
               'answer': json.loads(r['answer_json'] or '[]'),
               'confidence': r['confidence'], 'verified': int(r['verified'] or 0),
               'hits': r['hits'], 'conflict_count': r['conflict_count'] or 0,
               'course': r['course'] or '', 'source': r['source'] or '',
               'updated_at': r['updated_at']}


def export(out_path, path=None, fmt=None):
    c = _conn(path)
    try:
        items = list(iter_items(c))
    finally:
        c.close()
    ext = (fmt or os.path.splitext(out_path)[1].lstrip('.') or 'jsonl').lower()
    if ext in ('jsonl', 'json'):
        with open(out_path, 'w', encoding='utf-8') as f:
            for it in items:
                f.write(json.dumps(it, ensure_ascii=False) + '\n')
    elif ext == 'csv':
        import csv
        with open(out_path, 'w', encoding='utf-8-sig', newline='') as f:
            w = csv.writer(f)
            w.writerow(['key', 'qtype', 'stem', 'options', 'answer', 'confidence', 'verified', 'hits', 'source'])
            for it in items:
                w.writerow([it['key'], it['qtype'], it['stem'], ' | '.join(it['options']),
                            ' | '.join(it['answer']), it['confidence'], it['verified'], it['hits'], it['source']])
    elif ext in ('md', 'markdown'):
        with open(out_path, 'w', encoding='utf-8') as f:
            f.write('# 题库导出（%d 题）\n\n' % len(items))
            for i, it in enumerate(items, 1):
                f.write('**%d. [%s] %s**\n\n' % (i, it['qtype'], it['stem']))
                for j, o in enumerate(it['options']):
                    f.write('- %s. %s\n' % (chr(65 + j), o))
                f.write('\n> 答案：%s（置信度 %s，来源 %s）\n\n' % ('、'.join(it['answer']), it['confidence'], it['source']))
    else:
        raise ValueError('不支持的导出格式: ' + ext)
    return len(items)


def import_jsonl(in_path, path=None, overwrite_conf=False):
    """导入 JSONL（export 出来的格式）。返回 (新增, 合并, 跳过)。"""
    c = _conn(path)
    new = merged = skipped = 0
    try:
        for line in open(in_path, encoding='utf-8'):
            line = line.strip()
            if not line:
                continue
            try:
                it = json.loads(line)
            except Exception:
                skipped += 1
                continue
            k = it.get('key') or question_key(it.get('qtype'), it.get('stem') or '', it.get('options') or [])
            if not it.get('answer') or not it.get('stem'):
                skipped += 1
                continue
            row = c.execute('SELECT * FROM questions WHERE key=?', (k,)).fetchone()
            now = time.time()
            if row is None:
                c.execute(
                    '''INSERT INTO questions(key,qtype,stem,norm_stem,norm_len,options_json,options_sorted_json,
                           answer_json,confidence,verified,hits,agree_count,conflict_count,course,source,created_at,updated_at,pushed)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,1,0,?,?,?,?,0)''',
                    (k, it.get('qtype'), it.get('stem'), norm_text(it.get('stem')), len(norm_text(it.get('stem'))),
                     json.dumps(it.get('options') or [], ensure_ascii=False),
                     json.dumps(it.get('options_sorted') or sorted(norm_option_text(t, it.get('qtype')) for t in (it.get('options') or [])), ensure_ascii=False),
                     json.dumps(it.get('answer'), ensure_ascii=False), it.get('confidence') or 'high',
                     int(it.get('verified') or 0), int(it.get('hits') or 1),
                     it.get('course') or '', it.get('source') or '', now, it.get('updated_at') or now))
                new += 1
            else:
                old = json.loads(row['answer_json'] or '[]')
                if sorted(old) == sorted(it.get('answer') or []):
                    c.execute('UPDATE questions SET hits=hits+?, agree_count=agree_count+? WHERE key=?',
                              (int(it.get('hits') or 1), int(it.get('hits') or 1), k))
                    merged += 1
                elif overwrite_conf and CONF_RANK.get(it.get('confidence') or '', 0) > CONF_RANK.get(row['confidence'], 0):
                    c.execute('UPDATE questions SET answer_json=?, confidence=?, updated_at=? WHERE key=?',
                              (json.dumps(it.get('answer'), ensure_ascii=False), it.get('confidence') or row['confidence'], now, k))
                    merged += 1
                else:
                    c.execute('UPDATE questions SET conflict_count=conflict_count+1 WHERE key=?', (k,))
                    skipped += 1
        c.commit()
    finally:
        c.close()
    return new, merged, skipped


def clear(path=None):
    c = _conn(path)
    try:
        c.execute('DELETE FROM questions')
        c.commit()
    finally:
        c.close()


def mark_pushed(keys, path=None):
    if not keys:
        return
    c = _conn(path)
    try:
        c.executemany('UPDATE questions SET pushed=1 WHERE key=?', [(k,) for k in keys])
        c.commit()
    finally:
        c.close()


# ----------------------------- CLI -----------------------------
def main():
    ap = argparse.ArgumentParser(description='本地题库管理')
    ap.add_argument('cmd', choices=['stats', 'search', 'export', 'import', 'clear'])
    ap.add_argument('arg', nargs='?')
    ap.add_argument('--yes', action='store_true')
    a = ap.parse_args()
    if a.cmd == 'stats':
        print(json.dumps(stats(), ensure_ascii=False, indent=1))
    elif a.cmd == 'search':
        for it in search(a.arg or ''):
            print('[%s|%s] %s' % (it['qtype'], it['confidence'], it['stem'][:70]))
            print('   选项:', ' / '.join(it['options'])[:160])
            print('   答案:', ' / '.join(it['answer']), ' 命中次数:', it['hits'])
    elif a.cmd == 'export':
        n = export(a.arg or os.path.join(BASE, '题库导出.jsonl'))
        print('已导出 %d 题 -> %s' % (n, a.arg))
    elif a.cmd == 'import':
        print('import:', import_jsonl(a.arg))
    elif a.cmd == 'clear':
        if a.yes:
            clear()
            print('题库已清空')
        else:
            print('要清空题库请加 --yes')


if __name__ == '__main__':
    main()