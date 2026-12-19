# -*- coding: utf-8 -*-
"""答题质量守门员（answer_guard）

三件事：
1. consensus()           —— 多次采样投票（self-consistency），算一致率并给出置信度
2. UncertainLedger       —— 低置信度题目落盘到 待确认题目.json / 待确认题目.md，等人工确认
3. inspect_work_rules()  —— 提交前检查页面上的作答次数规则（addTimes / limitWorkSubmitTimes）
   + record_submission() —— 每次提交写一行 提交记录.jsonl

不依赖任何第三方库，可被 vl_proxy.py / mysubmit.py / answer_option_imgs.py 共用。
"""
from __future__ import annotations

import json
import os
import re
import threading
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UNCERTAIN_JSON = os.path.join(BASE_DIR, '待确认题目.json')
UNCERTAIN_MD = os.path.join(BASE_DIR, '待确认题目.md')
SUBMIT_LOG = os.path.join(BASE_DIR, '提交记录.jsonl')

_lock = threading.Lock()


# --------------------------------------------------------------------------
# 1) 投票
# --------------------------------------------------------------------------
def _norm_items(ans):
    """把一次作答规整成可比较的 tuple。

    ans 可以是 str（判断/填空/单字母）或 list/tuple（多选、选项文字）。
    """
    if isinstance(ans, (list, tuple, set)):
        items = sorted({str(x).strip() for x in ans if str(x).strip()})
        return tuple(items)
    s = str(ans).strip()
    return (s,) if s else ()


def consensus(samples, min_agree=2):
    """对多次独立采样投票。

    samples: list，每个元素是一次采样的答案（str 或 list）。
    返回 dict:
      answer      list    最高票答案（答案为空时 []）
      votes       dict    {答案 key 的 json 串: 票数}
      agreement   float   最高票占比 0~1
      confidence  str     'high'（全票一致）/ 'medium'（过半数且≥min_agree）/ 'low'（分歧）
      n_samples   int

    约定：
      - n == 1 时无法交叉验证，记 medium（不自动进待确认清单，除非调用方自己判）
      - n >= 2 且出现分歧 -> low
    """
    n = len(samples or [])
    votes = {}
    order = []
    for s in samples or []:
        k = _norm_items(s)
        if not k:
            continue
        if k not in votes:
            votes[k] = 0
            order.append(k)
        votes[k] += 1

    if not votes:
        return {'answer': [], 'votes': {}, 'agreement': 0.0,
                'confidence': 'low', 'n_samples': n}

    # 票数相同时取先出现的那个（采样顺序即温度由低到高）
    best = max(order, key=lambda k: (votes[k], -order.index(k)))
    top = votes[best]
    agreement = top / n

    if n < 2:
        conf = 'medium'
    elif top == n:
        conf = 'high'
    elif top >= max(2, min_agree) and top > n / 2:
        conf = 'medium'
    else:
        conf = 'low'

    return {
        'answer': list(best),
        'votes': {json.dumps(list(k), ensure_ascii=False): v for k, v in votes.items()},
        'agreement': round(agreement, 3),
        'confidence': conf,
        'n_samples': n,
    }


# --------------------------------------------------------------------------
# 2) 待确认清单
# --------------------------------------------------------------------------
class UncertainLedger:
    """低置信度题目落盘，供人工确认。

    记录字段：ts / key / title / qtype / options / samples / votes / confidence /
             agreement / source / status('pending'|'confirmed') / resolved_answer
    """

    def __init__(self, path=UNCERTAIN_JSON, md_path=UNCERTAIN_MD):
        self.path = path
        self.md_path = md_path

    def _load(self):
        if not os.path.exists(self.path):
            return []
        try:
            with open(self.path, encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            return []

    def add(self, record):
        """写入/更新一条待确认记录，返回该记录是否为新题。"""
        key = record.get('key') or record.get('title', '')[:40]
        record.setdefault('ts', time.strftime('%Y-%m-%d %H:%M:%S'))
        record['key'] = key
        record.setdefault('status', 'pending')
        with _lock:
            rows = self._load()
            for i, r in enumerate(rows):
                if r.get('key') == key and r.get('title') == record.get('title'):
                    if r.get('status') == 'pending':
                        rows[i] = record
                    self._write(rows)
                    return False
            rows.append(record)
            self._write(rows)
            return True

    def _write(self, rows):
        with open(self.path, 'w', encoding='utf-8') as f:
            json.dump(rows, f, ensure_ascii=False, indent=1)
        self._write_md(rows)

    def _write_md(self, rows):
        lines = ['# 待确认题目', '',
                 '> 由 answer_guard 自动生成；置信度 low 的题不会自动提交答案，请人工确认后再作答。', '']
        pending = [r for r in rows if r.get('status', 'pending') == 'pending']
        if not pending:
            lines.append('（暂无）')
        for i, r in enumerate(pending, 1):
            lines.append('## %d. %s' % (i, (r.get('title') or '')[:80]))
            lines.append('')
            lines.append('- 题型：%s' % r.get('qtype', ''))
            lines.append('- 来源：%s' % r.get('source', ''))
            lines.append('- 置信度：%s（一致率 %s，样本 %s）' % (
                r.get('confidence', ''), r.get('agreement', ''), r.get('n_samples', '')))
            lines.append('- 票型：%s' % json.dumps(r.get('votes', {}), ensure_ascii=False))
            ov = r.get('options') or []
            if ov:
                lines.append('- 选项：')
                for o in ov:
                    lines.append('  - %s' % o)
            lines.append('')
        with open(self.md_path, 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines) + '\n')


# --------------------------------------------------------------------------
# 3) 提交前规则检查 & 提交记录
# --------------------------------------------------------------------------
def inspect_work_rules(html):
    """从章节测验作答页提取作答次数规则。

    页面里有隐藏域：
      <input type="hidden" id="addTimes" value="0" />
      <input type="hidden" id="limitWorkSubmitTimes" value="100" />
    JS 判定逻辑为 ``if (addTimes > limitWorkSubmitTimes) 拒绝提交``。
    返回 dict: add_times / limit / remaining / can_submit / raw
    """
    def hidden(elem_id):
        m = re.search(r'id="%s"[^>]*value="([^"]*)"' % elem_id, html or '') \
            or re.search(r'value="([^"]*)"[^>]*id="%s"' % elem_id, html or '')
        return m.group(1).strip() if m else ''

    def to_int(s):
        return int(s) if s.isdigit() else None

    add_times = to_int(hidden('addTimes'))
    limit = to_int(hidden('limitWorkSubmitTimes'))
    remaining = (limit - add_times) if (add_times is not None and limit is not None) else None
    if add_times is None or limit is None:
        can_submit = True   # 页面没给规则，不拦截
    else:
        can_submit = add_times <= limit
    return {
        'add_times': add_times,
        'limit': limit,
        'remaining': remaining,
        'can_submit': can_submit,
    }


def record_submission(record, path=SUBMIT_LOG):
    """提交记录落盘（jsonl），方便复盘 / 开源后排查。"""
    record = dict(record)
    record.setdefault('ts', time.strftime('%Y-%m-%d %H:%M:%S'))
    with _lock:
        with open(path, 'a', encoding='utf-8') as f:
            f.write(json.dumps(record, ensure_ascii=False) + '\n')
    return record