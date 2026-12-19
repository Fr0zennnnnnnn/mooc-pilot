# -*- coding: utf-8 -*-
"""把项目里已有的历史答卷（已批改对过答案的）导入本地题库 题库.db 作为种子。
  1) exam_questions.json + exam_final_answers.json  -> 已验证的考试题（source=exam）
  2) _md_homework_all.json                           -> 已批改的选择/判断/多选（source=homework_md）
可重复运行（同题会累加 hits，不会重复插入）。用法：python seed_bank.py
"""
import os, sys, json
BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import question_bank as bank

QT = {'单选题': 'single', '多选题': 'multiple', '判断题': 'judge'}


def seed_exam():
    try:
        qs = json.load(open(os.path.join(BASE, 'exam_questions.json'), encoding='utf-8'))['questions']
        ans = json.load(open(os.path.join(BASE, 'exam_final_answers.json'), encoding='utf-8')).get('answers', {})
    except Exception as e:
        print('exam 种子跳过:', e)
        return
    n = 0
    for q in qs:
        vals = ans.get(str(q.get('qid')))
        if not vals or q.get('qtype') not in ('single', 'multiple', 'judge'):
            continue
        qq = {'qtype': q['qtype'], 'title': q.get('title') or '',
              'options': [{'value': o.get('value'), 'label': o.get('label'), 'text': o.get('text')} for o in q.get('options') or []]}
        if not all(str(v) in [str(o['value']) for o in qq['options']] for v in vals):
            continue
        r = bank.record(qq, vals, confidence='high', verified=True, course='形势与政策', source='exam:形势与政策')
        if r in ('insert', 'agree'):
            n += 1
    print('exam 种子写入/合并:', n, '条')


def seed_md_homework():
    p = os.path.join(BASE, '_md_homework_all.json')
    if not os.path.exists(p):
        print('无 _md_homework_all.json，跳过')
        return
    data = json.load(open(p, encoding='utf-8'))
    n = 0
    for it in data:
        qt = QT.get(it.get('qtype'))
        if not qt or it.get('stem_imgs') or it.get('opt_imgs'):
            continue
        opts = it.get('options') or []
        if not opts or not it.get('stem') or not it.get('right_answer'):
            continue
        letters = sorted(c for c in str(it['right_answer']) if c.isalpha())
        have = {o['letter']: o['text'] for o in opts}
        if not letters or not all(c in have for c in letters):
            continue
        qq = {'qtype': qt, 'title': it['stem'],
              'options': [{'value': o['letter'], 'label': o['letter'], 'text': o['text']} for o in opts]}
        good = (str(it.get('my_answer') or '') == str(it.get('right_answer') or ''))
        r = bank.record(qq, letters, confidence='high' if good else 'medium', verified=good,
                        course='模拟电子技术', source='homework_md:%s' % (it.get('source_work') or ''))
        if r in ('insert', 'agree'):
            n += 1
    print('md homework 种子写入/合并:', n, '条')


if __name__ == '__main__':
    seed_exam()
    seed_md_homework()
    print(json.dumps(bank.stats(), ensure_ascii=False))