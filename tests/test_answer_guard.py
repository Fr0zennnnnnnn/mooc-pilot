# -*- coding: utf-8 -*-
"""answer_guard + vl_proxy 多采样投票 的自测（不联网、不提交）"""
import io, json, os, sys

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src')
sys.path.insert(0, SRC)
BASE = SRC  # 测试产生的临时文件放 src/（已被 .gitignore 的 _* 规则忽略）

import answer_guard


def t_consensus():
    c = answer_guard.consensus([['D'], ['D'], ['D']])
    assert c['confidence'] == 'high' and c['answer'] == ['D'] and c['agreement'] == 1.0, c
    c = answer_guard.consensus([['D'], ['D'], ['B']])
    assert c['confidence'] == 'medium' and c['answer'] == ['D'], c
    c = answer_guard.consensus([['D'], ['B'], ['C']])
    assert c['confidence'] == 'low' and c['answer'] == ['D'], c
    c = answer_guard.consensus([['D']])
    assert c['confidence'] == 'medium' and c['agreement'] == 1.0, c
    c = answer_guard.consensus([['A', 'C'], ['C', 'A'], ['A', 'C']])
    assert c['confidence'] == 'high' and c['answer'] == ['A', 'C'], c
    c = answer_guard.consensus([])
    assert c['confidence'] == 'low' and c['answer'] == [], c
    print('consensus ok')


def t_rules():
    p = os.path.join(BASE, '_work_sample.html')  # 可选：放一份作业页面 HTML 可顺带验证真实页面
    if os.path.exists(p):
        h = io.open(p, encoding='utf-8').read()
        r = answer_guard.inspect_work_rules(h)
        assert r['add_times'] == 0 and r['limit'] == 100 and r['remaining'] == 100 and r['can_submit'], r
        print('rules(work html) ok:', r)
    # 次数用完的情况
    r = answer_guard.inspect_work_rules('<input type="hidden" id="addTimes" value="101" />'
                                        '<input type="hidden" id="limitWorkSubmitTimes" value="100" />')
    assert r['can_submit'] is False and r['remaining'] == -1, r
    r = answer_guard.inspect_work_rules('<html>no rules</html>')
    assert r['can_submit'] is True and r['add_times'] is None, r
    print('rules ok')


def t_ledger():
    path = os.path.join(BASE, '_tmp_test_uncertain.json')
    md = os.path.join(BASE, '_tmp_test_uncertain.md')
    for f in (path, md):
        if os.path.exists(f):
            os.remove(f)
    lg = answer_guard.UncertainLedger(path, md)
    rec = {'key': 'txt:test', 'title': '测试题', 'qtype': 'single', 'options': ['A. x', 'B. y'],
           'votes': {'["A"]': 1, '["B"]': 2}, 'agreement': 0.667, 'n_samples': 3,
           'samples': [['A'], ['B'], ['B']], 'confidence': 'low', 'source': 'test'}
    assert lg.add(rec) is True
    assert lg.add(rec) is False
    rows = json.load(open(path, encoding='utf-8'))
    assert len(rows) == 1 and rows[0]['status'] == 'pending'
    txt = io.open(md, encoding='utf-8').read()
    assert '测试题' in txt and '待确认' in txt
    os.remove(path); os.remove(md)
    print('ledger ok')


def t_proxy_vote():
    """把 ask() 换成假函数，验证 solve_question 的投票与低置信度分支"""
    import vl_proxy as P
    saved = (P.ask, P.SAMPLE_N, P.TEMPS)
    opts = ['A. 甲', 'B. 乙', 'C. 丙']

    # 1) 三次采样：甲 / 乙 / 乙 -> 过半数 medium，答案取 乙
    P.ask = lambda data_urls, prompt, temperature=0.1: (
        json.dumps({'Answer': ['丙'] if temperature == 1.0 else ['乙'] if temperature == 0.7 else ['甲']}),
        'fake')
    # 上式的 1.0 温度返回 丙，与 0.7 的 乙 不一致，构造 medium 需要两个乙：改成 1.0 也返回乙
    P.ask = lambda data_urls, prompt, temperature=0.1: (
        json.dumps({'Answer': ['乙'] if temperature in (0.7, 1.0) else ['甲']}), 'fake')
    P.SAMPLE_N = 3
    v = P.solve_question('single', '题干', opts, [])
    assert v['confidence'] == 'medium' and v['answer'] == ['乙'], v
    assert v['n_samples'] == 3 and len(v['samples']) == 3, v

    # 2) 三次全一致 -> high
    P.ask = lambda data_urls, prompt, temperature=0.1: (json.dumps({'Answer': ['甲']}), 'fake')
    v = P.solve_question('single', '题干', opts, [])
    assert v['confidence'] == 'high' and v['answer'] == ['甲'], v

    # 3) 三个温度三个不同答案 -> low
    P.ask = lambda data_urls, prompt, temperature=0.1: (
        json.dumps({'Answer': ['甲'] if temperature == 0.0 else ['乙'] if temperature == 0.7 else ['丙']}), 'fake')
    P.TEMPS = [0.0, 0.7, 1.0]
    v = P.solve_question('single', '题干', opts, [])
    assert v['confidence'] == 'low', v

    # 4) 单样本模式不崩
    P.SAMPLE_N = 1
    v = P.solve_question('single', '题干', opts, [])
    assert v['n_samples'] == 1 and v['answer'], v

    P.ask, P.SAMPLE_N, P.TEMPS = saved
    if not (isinstance(P.KEY, str) and len(P.KEY) > 0):
        print('proxy vote ok (未配置 API Key，跳过 key 检查)')
        return
    print('proxy vote ok')


if __name__ == '__main__':
    t_consensus()
    t_rules()
    t_ledger()
    t_proxy_vote()
    print('ALL OK')