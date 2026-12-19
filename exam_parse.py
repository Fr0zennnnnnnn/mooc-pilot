# -*- coding: utf-8 -*-
"""解析整卷预览页 HTML -> exam_questions.json"""
import io, os, re, json, sys
from bs4 import BeautifulSoup

BASE = os.path.dirname(os.path.abspath(__file__))
h = io.open(BASE + r'\_e_preview_page.html', encoding='utf-8').read()
soup = BeautifulSoup(h, 'html.parser')
blocks = soup.select('div.questionLi')
print('blocks', len(blocks))


def norm(s):
    s = re.sub(r'[\u00a0\u200b-\u200f\ufeff]+', ' ', s or '')
    s = re.sub(r'\s+', ' ', s)
    return s.strip()


qs = []
for i, b in enumerate(blocks):
    qid = b.get('data')
    m = b.select_one('h3.mark_name')
    # 标题文本：h3 里的 div(overflow hidden) 内
    td = None
    for d in m.find_all('div'):
        if 'overflow' in (d.get('style') or ''):
            td = d
            break
    title = norm(td.get_text(' ', strip=True)) if td else norm(m.get_text(' ', strip=True))
    qtype_cn = ''
    tn = b.find('input', attrs={'name': 'typeName' + qid})
    if tn:
        qtype_cn = tn.get('value', '')
    if not qtype_cn:
        al = b.select_one('span[aria-label]')
        mm = re.search(r'\((.+?)，', al.get('aria-label', '')) if al else None
        qtype_cn = mm.group(1) if mm else ''
    # 分值
    sc = b.find('input', attrs={'name': 'score' + qid}) or b.find('input', attrs={'name': 'questionScore'})
    score = float(sc.get('value')) if (sc and sc.get('value')) else None
    opts = []
    for o in b.select('div.answerBg'):
        sp = o.select_one('span[data]')
        val = sp.get('data') if sp else ''
        lab = norm(sp.get_text(' ', strip=True)) if sp else ''
        tx = o.select_one('div.answer_p')
        text = norm(tx.get_text(' ', strip=True)) if tx else ''
        oc = o.get('onclick', '')
        opts.append({'value': val, 'label': lab, 'text': text, 'onclick': oc[:60]})
    if qtype_cn == '单选题':
        qt = 'single'
    elif qtype_cn == '多选题':
        qt = 'multiple'
    elif qtype_cn == '判断题':
        qt = 'judge'
    else:
        qt = qtype_cn
    qs.append({'num': i + 1, 'qid': qid, 'qtype': qt, 'qtype_cn': qtype_cn,
               'score': score, 'title': title, 'options': opts})

json.dump({'n': len(qs), 'questions': qs}, open(BASE + r'\exam_questions.json', 'w', encoding='utf-8'),
          ensure_ascii=False, indent=1)
from collections import Counter
print(Counter(q['qtype'] for q in qs))
print('score sum:', sum(q['score'] or 0 for q in qs))
for q in qs:
    if q['qtype'] in ('multiple', 'judge'):
        print('---', q['num'], q['qid'], q['qtype'], q['score'], q['title'][:60])
        for o in q['options']:
            print('    ', o['value'], '|', o['label'], '|', o['text'][:60], '|', o['onclick'])
        if q['num'] > 45 and q['qtype'] == 'multiple':
            break
print('=== all titles ===')
for q in qs:
    print('%2d [%s %s] %s' % (q['num'], q['qtype'], q['score'], q['title'][:80]))