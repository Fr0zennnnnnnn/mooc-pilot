# -*- coding: utf-8 -*-
"""自己提交超星章节测验（绕过 chaoxing.exe 的选项映射 bug 和填空字段 bug）"""
import os, re, json, html as htmlmod, time, sys, urllib.parse
BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import cxlib
import answer_guard

WORKS_PATH = os.path.join(BASE, '_works_all.json')


def load_works():
    return json.load(open(WORKS_PATH, encoding='utf-8'))


def get_work_row(chapter_norm=None, pid=None):
    for wk in load_works():
        if pid is not None and str(wk['pid']) == str(pid):
            return wk
        if pid is None and re.sub(r'\s+', '', wk['chapter']) == chapter_norm:
            return wk
    return None


def parse_page(h):
    st = {'ok': False}
    m = re.search(r'<form[^>]*action="([^"]+)"', h)
    st['action'] = htmlmod.unescape(m.group(1)) if m else None
    st['has_form'] = bool(m)
    fields = {}
    if m:
        seg = h[m.start():]
        seg = seg[:seg.find('</form>') + 7] if '</form>' in seg else seg
        for mm in re.finditer(r'<(input|textarea)\b[^>]*>', seg):
            tag = mm.group(0)
            nm = re.search(r'\bname="([^"]+)"', tag)
            if not nm:
                continue
            nm = htmlmod.unescape(nm.group(1))
            if mm.group(1) == 'input':
                vm = re.search(r'\bvalue="([^"]*)"', tag)
                val = htmlmod.unescape(vm.group(1)) if vm else ''
            else:
                # textarea content
                close = seg.find('</textarea>', mm.end())
                val = seg[mm.end():close] if close > 0 else ''
                val = htmlmod.unescape(val)
            fields[nm] = val
        # 另取不在 input 里的 hidden 状态值
        for key in ('addTimes', 'limitWorkSubmitTimes'):
            mm = re.search(r'id="%s"[^>]*value="([^"]*)"' % key, seg) or re.search(r'value="([^"]*)"[^>]*id="%s"' % key, seg)
            if mm:
                fields['__' + key] = mm.group(1)
    st['fields'] = fields
    # 题目
    qs = []
    for mm in re.finditer(r'<div class="singleQuesId" id="question(\d+)" data="(\d+)"\s*>', h):
        qid = mm.group(1)
        # 向后 3000 字符搜 TiMu data
        seg = h[mm.start():mm.start() + 4000]
        tm = re.search(r'class="TiMu[^"]*" data="(\d+)"', seg)
        tc = tm.group(1) if tm else None
        blank = len(re.findall(r'name="answerEditor%s(\d+)"' % qid, seg))
        qs.append({'qid': qid, 'tc': tc, 'blanks': blank})
    # 有些页面的 div 顺序：TiMu ... data=qid 在前面（"TiMu newTiMu ans-cc singleQuesId" data="qid"）
    if not qs:
        for mm in re.finditer(r'class="TiMu[^"]*singleQuesId[^"]*"\s+data="(\d+)"', h):
            qid = mm.group(1)
            tm = re.search(r'class="TiMu[^"]*"\s+data="(\d+)"', h[mm.start():mm.start() + 200])
            tc = tm.group(1) if tm else None
            blank = len(re.findall(r'name="answerEditor%s(\d+)"' % qid, h))
            qs.append({'qid': qid, 'tc': tc, 'blanks': blank})
    st['questions'] = qs
    st['status_text'] = '未达到及格线' if '未达到及格线' in h else ('已完成' if '已完成' in h else '?')
    st['view_mode'] = '查看已批阅作业' in h or 'addStudentWorkNewWeb' not in h
    return st


def fetch_state(wk, ktoken=None):
    code, final, h, ktok = cxlib.fetch_work(wk['pid'], wk['workId'], wk['jobid'], wk.get('enc'), ktoken)
    st = parse_page(h)
    st['code'] = code
    st['url'] = final
    st['ktok'] = ktok
    st['html'] = h
    # 提交前规则：已作答次数 addTimes / 次数上限 limitWorkSubmitTimes / 剩余次数
    st['rules'] = answer_guard.inspect_work_rules(h)
    return st


def build_post(st, answers, qids_order=None, pyflag=''):
    """answers: {qid: value}；value 为 list 时表示填空题各空"""
    data = {}
    for k, v in st['fields'].items():
        if k.startswith('__'):
            continue
        if re.fullmatch(r'(answer|answertype|answerEditor|tiankongsize)\d+', k):
            continue
        data[k] = v
    qids = [q['qid'] for q in st['questions']]
    for q in st['questions']:
        qid = q['qid']
        data['answertype' + qid] = q['tc'] or ''
    for qid, val in answers.items():
        if isinstance(val, (list, tuple)):
            data['tiankongsize' + qid] = str(len(val))
            for i, b in enumerate(val, 1):
                data['answerEditor%s%d' % (qid, i)] = str(b)
        else:
            data['answer' + qid] = str(val)
    data['answerwqbid'] = ','.join(qids) + ','
    data['pyFlag'] = pyflag
    return data


def submit(st, answers, pyflag='', force=False):
    rules = st.get('rules') or answer_guard.inspect_work_rules(st.get('html', ''))
    if not rules.get('can_submit', True) and not force:
        raise RuntimeError(
            '提交被拦截：作答次数已达上限 addTimes=%s / limitWorkSubmitTimes=%s（确认要提交请传 force=True）'
            % (rules.get('add_times'), rules.get('limit')))
    data = build_post(st, answers, pyflag=pyflag)
    action = st.get('action') or ''
    # 优先用页面表单自己的 action（不同题型入口 addStudentWorkNewWeb / addStudentWorkNew 都可能），兜底旧地址
    if action:
        url = urllib.parse.urljoin('https://mooc1.chaoxing.com/mooc-ans/work/', action)
    else:
        url = 'https://mooc1.chaoxing.com/mooc-ans/work/addStudentWorkNew'
    headers = {
        'X-Requested-With': 'XMLHttpRequest',
        'Accept': 'application/json, text/javascript, */*; q=0.01',
        'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8',
        'Origin': 'https://mooc1.chaoxing.com',
        'Referer': st.get('url') or 'https://mooc1.chaoxing.com/',
    }
    code, final, body = cxlib.http(url, data=data, headers=headers, timeout=60)
    answer_guard.record_submission({
        'module': 'mysubmit', 'url': url, 'http': code, 'resp': body[:300],
        'rules': rules, 'n_answer': len(answers),
        'qids': [q['qid'] for q in st.get('questions', [])],
    })
    return code, body


def grade_detail(h):
    """返回 {qid: {'dui': n, 'cuo': n, 'mine': text}}"""
    pos = [(m.start(), m.group(1)) for m in re.finditer(r'<div class="singleQuesId" id="question(\d+)"', h)]
    res = {}
    for i, (p, qid) in enumerate(pos):
        seg = h[p:pos[i + 1][0] if i + 1 < len(pos) else len(h)]
        seg = re.sub(r'<script[\s\S]*?</script>', '', seg)
        # 只取到“预览网页”/“暂时保存”之前
        txt = re.sub(r'<[^>]+>', ' ', seg)
        txt = re.sub(r'&nbsp;', ' ', txt)
        txt = re.sub(r'\s+', ' ', txt)
        mine = ''
        m = re.search(r'我的答案[：:]\s*(.{0,160})', txt)
        if m:
            mine = m.group(1).strip()
        res[qid] = {'dui': seg.count('marking_dui'), 'cuo': seg.count('marking_cuo'), 'mine': mine[:160]}
    return res


def do_submit(chapter=None, wk=None, answers=None, wait=2.5, force=False):
    if wk is None:
        wk = get_work_row(chapter)
    st = fetch_state(wk)
    code, body = submit(st, answers, force=force)
    time.sleep(wait)
    st2 = fetch_state(wk)
    return {'code': code, 'body': body[:300], 'before': st['status_text'],
            'after': st2['status_text'], 'view': st2['view_mode'],
            'grade': grade_detail(st2['html']), 'html': st2['html'], 'state': st2}