# -*- coding: utf-8 -*-
"""对考试 80 题跑 v2 作答流水线（RAG + 3采样投票 + 复核），产出 exam_answers.json"""
import os, sys, json, time
BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import homework_run as hr


def main():
    pack = json.load(open(os.path.join(BASE, 'exam_questions.json'), encoding='utf-8'))
    qs = pack['questions']
    parsed = {'questions': []}
    for q in qs:
        opts = [{'label': o['label'] or chr(65 + i), 'value': o['value'], 'text': o['text'], 'name': ''}
                for i, o in enumerate(q['options'])]
        parsed['questions'].append({'qid': q['qid'], 'num': str(q['num']), 'qtype': q['qtype'],
                                    'title': q['title'], 'options': opts})
    t0 = time.time()
    # 题库默认开启（CX_BANK=0 关闭）：已做过的同题直接命中，省模型调用；新题作答后自动入库
    answers, details = hr.solve_all(parsed, verify=True, source='exam')
    json.dump({'answers': answers, 'details': details}, open(os.path.join(BASE, 'exam_answers.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)
    print('DONE %.1fs answers=%d' % (time.time() - t0, len(answers)), flush=True)


if __name__ == '__main__':
    main()