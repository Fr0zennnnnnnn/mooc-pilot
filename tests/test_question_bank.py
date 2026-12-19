# -*- coding: utf-8 -*-
"""题库 + 众包同步的自测（不调任何大模型、不联网；用临时 DB 和本地端口 8791）。"""
import os, sys, json, time, tempfile, shutil, subprocess, urllib.request

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src')
TMP = tempfile.mkdtemp(prefix='qb_test_')
os.environ['CX_BANK_PATH'] = os.path.join(TMP, 'bank1.db')
os.environ['CX_SAMPLE_N'] = '3'
os.environ['CX_BANK_FUZZY'] = '1'
os.environ['CX_BANK_SHARE'] = '0'
sys.path.insert(0, SRC)

import question_bank as bank
import bank_sync
import homework_run as hr

PASS = []


def ok(name, cond, extra=''):
    PASS.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name + (('  ' + str(extra)) if extra and not cond else ''))


def mkq(qid, num, qtype, title, opts):
    return {'qid': qid, 'num': str(num), 'qtype': qtype, 'title': title,
            'options': [{'label': chr(65 + i), 'value': v, 'text': t, 'name': 'ans%d' % i} for i, (v, t) in enumerate(opts)]}


# ---------- 1. 题库单元测试 ----------
Q1 = mkq('q1', 1, 'single', '中国共产党人和平解决西安事变的方针是',
         [('A', '停止内战，一致抗日'), ('B', '打倒蒋介石，解放全中国'), ('C', '逼蒋抗日'), ('D', '联蒋抗日')])
Q2 = mkq('q2', 2, 'multiple', '党的三大优良作风包括',
         [('A', '理论联系实际'), ('B', '密切联系群众'), ('C', '批评与自我批评'), ('D', '实事求是')])
Q3 = mkq('q3', 3, 'judge', '改革开放是决定当代中国命运的关键一招。',
         [('true', '对'), ('false', '错')])

r1 = bank.record(Q1, ['C'], confidence='high', verified=True, course='形势与政策', source='test')
r2 = bank.record(Q2, ['A', 'B', 'C'], confidence='high', verified=True, course='形势与政策', source='test')
r3 = bank.record(Q3, ['true'], confidence='medium', verified=False, course='形势与政策', source='test')
ok('record insert x3', (r1, r2, r3) == ('insert', 'insert', 'insert'), (r1, r2, r3))
ok('low confidence skipped', bank.record(mkq('qx', 9, 'single', '低质量题', [('A', '甲'), ('B', '乙')]), ['A'], confidence='low') == 'skipped')

# 1a. 选项乱序后命中，且答案映射到新的 value
Q1s = mkq('q1b', 1, 'single', '中国共产党人和平解决西安事变的方针是',
          [('A', '联蒋抗日'), ('B', '逼蒋抗日'), ('C', '打倒蒋介石，解放全中国'), ('D', '停止内战，一致抗日')])
h = bank.lookup(Q1s)
ok('single hit after shuffle -> B', h and h['values'] == ['B'] and h['match'] == 'exact', h)

Q2s = mkq('q2b', 2, 'multiple', '党的三大优良作风包括',
          [('A', '实事求是'), ('B', '批评与自我批评'), ('C', '密切联系群众'), ('D', '理论联系实际')])
h = bank.lookup(Q2s)
ok('multiple hit after shuffle -> B,C,D', h and h['values'] == ['B', 'C', 'D'], h)

# 1b. 判断题：存的是「对」，页面写成「正确/错误」也能映射
Q3s = mkq('q3b', 3, 'judge', '改革开放是决定当代中国命运的关键一招。', [('A', '错误'), ('B', '正确')])
h = bank.lookup(Q3s)
ok('judge hit with 正确/错误 wording -> B', h and h['values'] == ['B'], h)

# 1c. 冲突策略：低置信新答案不覆盖已验证旧答案
rc = bank.record(Q1, ['D'], confidence='medium', verified=False)
ok('conflict kept old', rc == 'conflict_kept_old', rc)
ok('lookup still C', bank.lookup(Q1)['values'] == ['C'])
# 同级不覆盖；更高 verified 才覆盖需旧记录未验证：造一个 medium 未验证的新题
Q4 = mkq('q4', 4, 'single', '测试冲突覆盖题', [('A', '甲'), ('B', '乙')])
bank.record(Q4, ['A'], confidence='medium', verified=False)
rc2 = bank.record(Q4, ['B'], confidence='high', verified=True)
ok('conflict replaced by higher confidence', rc2 == 'conflict_replaced' and bank.lookup(Q4)['values'] == ['B'], rc2)

# 1d. 近似题干匹配（差一个字，选项相同）；但选项不同则不匹配
Q1f = mkq('q1f', 1, 'single', '中国共产党人和平解决西安事变的方针', [('A', '停止内战，一致抗日'), ('B', '打倒蒋介石，解放全中国'), ('C', '逼蒋抗日'), ('D', '联蒋抗日')])
h = bank.lookup(Q1f)
ok('fuzzy hit (1 char shorter stem)', h and h['match'] == 'fuzzy' and h['values'] == ['C'], h)
Q1f2 = mkq('q1f2', 1, 'single', '中国共产党人和平解决西安事变的方针', [('A', '停止内战，一致抗日'), ('B', '逼蒋抗日'), ('C', '逼蒋抗日或其他'), ('D', '联蒋抗日')])
ok('fuzzy rejects changed options', bank.lookup(Q1f2) is None)
Q1x = mkq('q1x', 1, 'single', '与西安事变完全无关的另一个题干内容', [('A', '停止内战，一致抗日'), ('B', '打倒蒋介石，解放全中国'), ('C', '逼蒋抗日'), ('D', '联蒋抗日')])
ok('fuzzy rejects unrelated stem', bank.lookup(Q1x) is None)

# 1e. 统计 / 搜索 / 导出导入
st = bank.stats()
ok('stats total=4', st['total'] == 4 and st['verified'] == 3, st)
ok('search 西安事变', len(bank.search('西安事变')) >= 1)
p_jsonl = os.path.join(TMP, 'exp.jsonl')
p_csv = os.path.join(TMP, 'exp.csv')
p_md = os.path.join(TMP, 'exp.md')
ok('export jsonl/csv/md', bank.export(p_jsonl) == 4 and bank.export(p_csv) == 4 and bank.export(p_md) == 4)
bank.DB_PATH = os.path.join(TMP, 'bank_import.db')
new, merged, skipped = bank.import_jsonl(p_jsonl)
ok('import into fresh db', (new, merged) == (4, 0), (new, merged, skipped))
ok('imported db lookup hit', bank.lookup(Q1s)['values'] == ['B'])

# ---------- 2. solve_all 集成测试（mock 模型） ----------
bank.DB_PATH = os.path.join(TMP, 'bank_int.db')
ANSWER_TEXTS = {'a1': ['逼蒋抗日'], 'a2': ['理论联系实际', '密切联系群众', '批评与自我批评']}
calls = {'solve': 0, 'verify': 0}


def fake_solve(q, i, hits=None, extra=''):
    calls['solve'] += 1
    want = ANSWER_TEXTS[q['qid']]
    letters = [o['label'] for o in q['options'] if o['text'] in want]
    return letters, '{"Answer":%s}' % json.dumps(letters)


def fake_verify(q, hits, cand_disp):
    calls['verify'] += 1
    return {'verdict': 'agree', 'answer': cand_disp, 'reason': ''}, '{"Verdict":"agree"}'


hr._solve_once = fake_solve
hr._verify_once = fake_verify
hr.get_corpus = lambda: []
hr.retrieve_for = lambda q, corpus=None, **k: []

parsed1 = {'questions': [
    mkq('a1', 1, 'single', '中国共产党人和平解决西安事变的方针是',
        [('A', '停止内战，一致抗日'), ('B', '打倒蒋介石，解放全中国'), ('C', '逼蒋抗日'), ('D', '联蒋抗日')]),
    mkq('a2', 2, 'multiple', '党的三大优良作风包括',
        [('A', '理论联系实际'), ('B', '密切联系群众'), ('C', '批评与自我批评'), ('D', '实事求是')]),
]}
ans1, det1 = hr.solve_all(parsed1, verify=True, use_bank=True, source='integration-test')
ok('first run: model called 2*SAMPLES', calls['solve'] == 2 * hr.SAMPLES, calls)
ok('first run: answers C / ABC', ans1 == {'a1': ['C'], 'a2': ['A', 'B', 'C']}, ans1)
ok('first run: recorded into bank', all(d.get('bank_saved') == 'insert' for d in det1) and bank.stats()['total'] == 2, [d.get('bank_saved') for d in det1])

calls['solve'] = calls['verify'] = 0
parsed2 = {'questions': [
    mkq('a1', 1, 'single', '中国共产党人和平解决西安事变的方针是',
        [('A', '联蒋抗日'), ('B', '逼蒋抗日'), ('C', '打倒蒋介石，解放全中国'), ('D', '停止内战，一致抗日')]),
    mkq('a2', 2, 'multiple', '党的三大优良作风包括',
        [('A', '实事求是'), ('B', '批评与自我批评'), ('C', '密切联系群众'), ('D', '理论联系实际')]),
]}
ans2, det2 = hr.solve_all(parsed2, verify=True, use_bank=True, source='integration-test')
ok('second run: zero model calls', calls['solve'] == 0 and calls['verify'] == 0, calls)
ok('second run: hit bank with remapped values', ans2 == {'a1': ['B'], 'a2': ['B', 'C', 'D']}, ans2)
ok('second run: details marked bank', all('bank' in d and d['bank']['match'] == 'exact' for d in det2))

calls['solve'] = calls['verify'] = 0
parsed3 = {'questions': [mkq('a3', 3, 'single', '关闭题库开关后的新题', [('A', '甲'), ('B', '乙')])]}
ANSWER_TEXTS['a3'] = ['甲']
before = bank.stats()['total']
ans3, det3 = hr.solve_all(parsed3, verify=True, use_bank=False)
ok('bank disabled: model called, nothing recorded', calls['solve'] == hr.SAMPLES and bank.stats()['total'] == before and 'bank_saved' not in det3[0], (calls, bank.stats()))

# ---------- 3. 众包同步（本地起参考服务端） ----------
PORT = 8791
SRV = 'http://127.0.0.1:%d' % PORT
srv_db = os.path.join(TMP, 'srv.db')
proc = subprocess.Popen([sys.executable, os.path.join(SRC, 'bank_server.py'), '--host', '127.0.0.1', '--port', str(PORT), '--db', srv_db],
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
try:
    up = False
    for _ in range(50):
        try:
            with urllib.request.urlopen(SRV + '/health', timeout=1) as r:
                if json.loads(r.read()).get('ok'):
                    up = True
                    break
        except Exception:
            time.sleep(0.2)
    ok('server up', up)

    bank.DB_PATH = os.path.join(TMP, 'bank_int.db')   # 2 题未上传
    r = bank_sync.push_unsynced(server=SRV)
    ok('push unsynced -> 2', r.get('ok') and r.get('pushed') == 2, r)
    ok('push again -> 0 (pushed flag)', bank_sync.push_unsynced(server=SRV).get('pushed') == 0)
    ok('local status unsynced=0', bank_sync.status(server=SRV)['unsynced'] == 0)

    bank.DB_PATH = os.path.join(TMP, 'bank_client2.db')
    r = bank_sync.pull(server=SRV)
    ok('pull into fresh db -> 2 new', r.get('ok') and r.get('new') == 2, r)
    h = bank.lookup(Q1s)
    ok('pulled item hits after shuffle', h and h['values'] == ['B'], h)
    r2 = bank_sync.pull(server=SRV)
    ok('second pull incremental -> 0', r2.get('ok') and r2.get('pulled') == 0, r2)

    # 众包投票：另一个用户对 a1 提交不同答案 2 次 -> 票数 2:1 胜出
    Q1_vote = mkq('a1v', 1, 'single', '中国共产党人和平解决西安事变的方针是',
                  [('A', '停止内战，一致抗日'), ('B', '打倒蒋介石，解放全中国'), ('C', '逼蒋抗日'), ('D', '联蒋抗日')])
    key = bank.question_key('single', Q1_vote['title'], [o['text'] for o in Q1_vote['options']])
    item = {'key': key, 'qtype': 'single', 'stem': Q1_vote['title'], 'options': [o['text'] for o in Q1_vote['options']],
            'options_sorted': sorted(bank.norm_option_text(o['text'], 'single') for o in Q1_vote['options']),
            'answer': ['联蒋抗日'], 'confidence': 'high', 'verified': 0}
    for _ in range(2):
        req = urllib.request.Request(SRV + '/api/bank/contribute', data=json.dumps({'v': 1, 'items': [item]}).encode('utf-8'),
                                     headers={'Content-Type': 'application/json'})
        urllib.request.urlopen(req, timeout=5).read()

    bank.DB_PATH = os.path.join(TMP, 'bank_client3.db')
    r = bank_sync.pull(server=SRV)
    h = bank.lookup(Q1_vote)
    ok('crowd voting: 2 votes beats 1 -> 联蒋抗日 (D)', r.get('new') == 2 and h and h['values'] == ['D'], (r, h))

    # 默认开启：不设 CX_BANK_SHARE 时，solve_all 应自动 pull（做题前）+ push（做完后）
    os.environ.pop('CX_BANK_SHARE', None)
    os.environ['CX_BANK_SERVER'] = SRV
    ok('default share_enabled=True', bank_sync.share_enabled() is True)
    bank.DB_PATH = os.path.join(TMP, 'bank_auto.db')
    ANSWER_TEXTS['z1'] = ['对']
    parsed_z = {'questions': [mkq('z1', 1, 'judge', '默认众包开启测试题：这是一道判断题', [('true', '对'), ('false', '错')])]}
    before_total = json.loads(urllib.request.urlopen(SRV + '/api/bank/stats', timeout=5).read())['total']
    calls['solve'] = calls['verify'] = 0
    az, dz = hr.solve_all(parsed_z, verify=True)
    after_total = json.loads(urllib.request.urlopen(SRV + '/api/bank/stats', timeout=5).read())['total']
    local_n = bank.stats()['total']
    ok('default-on: auto pull at start + auto push after solve',
       after_total == before_total + 1 and local_n == 3 and bank_sync.status()['unsynced'] == 0,
       (before_total, after_total, local_n, bank_sync.status()))
    ok('default-on: pulled items usable (exact hit next run)',
       bank.lookup(mkq('zq', 9, 'single', '中国共产党人和平解决西安事变的方针是',
                       [('A', '逼蒋抗日'), ('B', '联蒋抗日'), ('C', '停止内战，一致抗日'), ('D', '打倒蒋介石，解放全中国')])) is not None)

    # 非法数据拒收
    bad = {'key': 'zzz', 'qtype': 'single', 'stem': '', 'options': [], 'answer': []}
    req = urllib.request.Request(SRV + '/api/bank/contribute', data=json.dumps({'items': [bad]}).encode('utf-8'),
                                 headers={'Content-Type': 'application/json'})
    jr = json.loads(urllib.request.urlopen(req, timeout=5).read())
    ok('invalid item rejected', jr.get('accepted') == 0 and jr.get('rejected') == 1, jr)
finally:
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except Exception:
        proc.kill()

failed = [n for n, c in PASS if not c]
print('\n==== %d/%d passed ====' % (len(PASS) - len(failed), len(PASS)))
if failed:
    print('FAILED:', failed)
shutil.rmtree(TMP, ignore_errors=True)
sys.exit(1 if failed else 0)