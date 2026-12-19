# -*- coding: utf-8 -*-
"""超星“作业”(doHomeWorkNew) 自动作答/提交。

页面结构（2026-12 实测，形势与政策）：
  - 单选：<div class="TiMu singleQuesId" data="qid"> ... <input type=radio name="answer{qid}" value="实际答案字母"></label>显示字母 A
  - 多选：<input type=checkbox name="answercheck{qid}" value="实际答案字母"> 显示字母 A；隐藏域 <input id="answer{qid}">
  - 注意：randomOptions=true 时选项被打乱，**input 的 value 才是提交用的答案字母**，显示字母只是序号。
  - 提交：POST <form1 action>（addStudentWorkNewWeb?...）+ &ua=pc&formType=post&saveStatus=1&version=1

对外函数：
  parse_homework(html) -> dict(meta, questions)
  build_post(parsed, answers) -> data(dict/list)
  solve(parsed, ...) -> answers & 置信度（复用 answer_guard.consensus + 多次采样）
"""
import os, re, json, html as htmlmod, urllib.parse
BASE = os.path.dirname(os.path.abspath(__file__))


def clean_text(s):
    s = re.sub(r'<br\s*/?>', ' ', s or '')
    s = re.sub(r'<[^>]+>', ' ', s)
    s = htmlmod.unescape(s or '')
    return re.sub(r'\s+', ' ', s).strip()


def parse_homework(h):
    """解析作业页，返回 {'meta':..., 'questions':[...]}"""
    # ---- 表单/隐藏域 ----
    m = re.search(r'<form[^>]*action="([^"]+)"[^>]*id="form1"', h) or \
        re.search(r'<form[^>]*id="form1"[^>]*action="([^"]+)"', h) or \
        re.search(r'<form[^>]*action="(addStudentWorkNewWeb[^"]*)"', h)
    action = htmlmod.unescape(m.group(1)) if m else None
    fields = {}
    for mm in re.finditer(r'<input[^>]*type="hidden"[^>]*>', h):
        tag = mm.group(0)
        nm = re.search(r'\bname="([^"]+)"', tag)
        if not nm:
            continue
        nm = nm.group(1)
        vm = re.search(r'\bvalue="([^"]*)"', tag)
        fields[nm] = htmlmod.unescape(vm.group(1)) if vm else ''
    # ---- 题目 ----
    pos = [x.start() for x in re.finditer(r'<div class="TiMu\b', h)]
    questions = []
    for i, p in enumerate(pos):
        seg = h[p:pos[i + 1] if i + 1 < len(pos) else len(h)]
        qm = re.match(r'<div class="TiMu[^"]*"\s+data="(\d+)"', seg)
        if not qm:
            continue
        qid = qm.group(1)
        tm = re.search(r'<div class="Zy_TItle[^"]*"[^>]*>(.*?)</div>\s*</div>', seg, re.S)
        if not tm:
            tm = re.search(r'<div class="Zy_TItle[^"]*"[^>]*>(.*?)</div>', seg, re.S)
        title_html = tm.group(1) if tm else ''
        num = re.search(r'<i[^>]*>\s*(\d+)\s*</i>', title_html)
        num = num.group(1) if num else str(i + 1)
        title_html = re.sub(r'<i[^>]*>\s*\d+\s*</i>', '', title_html, count=1)
        title = clean_text(title_html)
        title = re.sub(r'[（(]\s*[\d.]+\s*分\s*[)）]\s*$', '', title).strip()
        # 题型：从隐藏 answertype{qid} 或 input 类型判断
        t = re.search(r'name="answertype%s"[^>]*value="(\d+)"' % qid, h) or \
            re.search(r'id="answertype%s"[^>]*value="(\d+)"' % qid, h)
        atype = t.group(1) if t else None
        inp = re.search(r'<input[^>]*name="answer%s"[^>]*type="radio"' % qid, seg) or \
            re.search(r'<input[^>]*type="radio"[^>]*name="answer%s"' % qid, seg)
        is_multi = (atype == '1') or ('answercheck%s' % qid in seg)
        qtype = 'multiple' if is_multi else ('single' if inp else ('judge' if atype == '3' else (atype or 'single')))
        opts = []
        # 选项：<li ...> <label ...><input ... value="X" ...>&nbsp;&nbsp;显示字母</label> <a ...>文本</a>
        for om in re.finditer(r'<li[^>]*>(.*?)</li>', seg, re.S):
            oseg = om.group(1)
            im = re.search(r'<input[^>]*>', oseg)
            if not im:
                continue
            itag = im.group(0)
            vm = re.search(r'\bvalue="([^"]*)"', itag)
            val = htmlmod.unescape(vm.group(1)) if vm else ''
            ltm = re.search(r'</label>\s*<?[^>]*>?\s*&?nbsp;?;?\s*&?nbsp;?\s*([A-Z])', oseg)
            # 显示字母：label 标签文本（&nbsp;&nbsp;A）
            lm = re.search(r'<label[^>]*>.*?</label>', oseg, re.S)
            lab = clean_text(lm.group(0)) if lm else ''
            lm2 = re.search(r'([A-Z])', lab)
            label = lm2.group(1) if lm2 else ''
            am = re.search(r'<a[^>]*class="[^"]*after[^"]*"[^>]*>(.*?)</a>', oseg, re.S)
            txt = clean_text(am.group(1)) if am else ''
            name = ''
            nm = re.search(r'\bname="([^"]+)"', itag)
            if nm:
                name = nm.group(1)
            opts.append({'label': label, 'text': txt, 'value': val, 'name': name})
        questions.append({'qid': qid, 'num': num, 'qtype': qtype, 'title': title, 'options': opts})
    parsed = {'action': action, 'fields': fields, 'questions': questions}
    return parsed


def question_prompt(q):
    """把一道题拼成给模型的文本：选项按页面显示字母排列。"""
    lines = [f'题目：{q["title"]}', '选项：']
    for o in q['options']:
        lines.append(f'{o["label"]}. {o["text"]}')
    return '\n'.join(lines)


def map_display_to_value(q, letters):
    """模型按“显示字母”作答 -> 提交用 value 字母列表(已排序去重)。"""
    m = {o['label']: o['value'] for o in q['options']}
    vals = []
    for L in letters:
        v = m.get(L) or m.get(L.strip().upper())
        if v:
            vals.append(v)
    return sorted(set(vals))


def build_post(parsed, answers):
    """answers: {qid: [提交用字母...]}（单选 1 个；多选多个）
    返回 urlencoded 字符串（保留重复 key，如 answercheck<qid>）。"""
    fields = dict(parsed['fields'])
    qids = [q['qid'] for q in parsed['questions']]
    pairs = []
    for k, v in fields.items():
        if k.startswith('answer') and k[6:].isdigit():
            continue  # 重建
        if k == 'answerwqbid':
            continue
        pairs.append((k, v))
    pairs.append(('answerwqbid', ','.join(qids) + ','))
    qmap = {q['qid']: q for q in parsed['questions']}
    for qid, vals in answers.items():
        q = qmap.get(qid)
        if q is None:
            continue
        if isinstance(vals, str):
            vals = [vals]
        vals = [str(v) for v in vals]
        if q['qtype'] == 'multiple':
            pairs.append(('answer' + qid, ''.join(sorted(vals))))
            for v in vals:
                pairs.append(('answercheck' + qid, v))
        else:
            pairs.append(('answer' + qid, vals[0] if vals else ''))
    pairs.append(('pyFlag', ''))
    return urllib.parse.urlencode(pairs)


def submit_url(action, base='https://mooc1.chaoxing.com/mooc-ans/work/'):
    u = urllib.parse.urljoin(base, action or '')
    sep = '&' if '?' in u else '?'
    return u + sep + 'ua=pc&formType=post&saveStatus=1&version=1'


if __name__ == '__main__':
    import io
    p = parse_homework(io.open(os.path.join(BASE, '_s_dohw2.html'), encoding='utf-8').read())
    print('action:', p['action'])
    print('fields:', {k: v for k, v in p['fields'].items() if not k.startswith('answer')})
    print('n questions:', len(p['questions']))
    from collections import Counter
    print('types:', Counter(q['qtype'] for q in p['questions']))
    for q in p['questions'][:3] + p['questions'][20:22]:
        print('---', q['num'], q['qid'], q['qtype'], q['title'][:40])
        for o in q['options']:
            print('    ', o['label'], '->', o['value'], '|', o['text'][:30])