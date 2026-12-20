# -*- coding: utf-8 -*-
"""超星“作业”(doHomeWorkNew) 全流程：抓题 -> 课程资料检索增强 + 多采样投票 -> 复核 -> 规则检查 -> 提交 -> 查分。

用法：
  python homework_run.py solve  --html _s_dohw2.html [--ans hw_answers.json] [--no-verify]
  python homework_run.py submit --html _s_dohw2.html --ans hw_answers.json

v2 优化（针对形势与政策作业 86 分 / 4 道自信错题的复盘）：
  1) 检索增强（RAG）：先把课程 PPT/讲稿文本（course_materials.py 抽取到 课程资料文本/）按字符二元组重叠
     检索出与题目最相关的原文页，塞进提示词并要求“如与记忆冲突以原文为准”。实测命中单选12 原句
     “必须将普惠共享作为‘人工智能+’的基本要求”。
  2) 反向提问提示：题干含 不属于/不正确/不是/错误/不包括/除外 时，追加“先列符合正面表述的，再取补集”。
  3) 多选题结构守卫：某次采样只给了 1 个字母 -> 追加提醒“多选题通常≥2 项”重采样一次；
     最终多选题答案仍只有 1 个字母 -> 置信度降为 low（进待确认清单）。
  4) 复核阶段（verify）：对每题再用独立的一次调用做“审题复核老师”，给题目+选项+参考答案+参考原文，
     要求逐项核对是否漏选/多选/看反；若 disagree -> 置信度降 low 并记录复核建议。

环境变量（也可在 config.ini 的 [tiku] 段配置 endpoint / key / model）：
  CX_SAMPLE_N=3            每题独立采样次数
  CX_LOW_CONF_ACTION=skip|best
  CX_HW_MODEL=...          文本模型名；兼容 CX_TEXT_MODEL，默认取 [tiku] model
  CX_API_URL=...           OpenAI 兼容接口地址；可写到 /v1，也可写完整 /chat/completions；默认取 [tiku] endpoint
  CX_API_KEY=...           API Key；兼容 OPENAI_API_KEY / DASHSCOPE_API_KEY，也可放同目录 apikey.txt
  CX_HW_MATERIALS=1        0 关闭课程资料检索增强
  CX_HW_VERIFY=1           0 关闭复核阶段
  CX_BANK=1                0 关闭本地题库（命中免调模型；作答后自动入库）
  CX_BANK_FUZZY=1          0 关闭近似题干匹配
  CX_BANK_SHARE=0          1（默认开）做题前后自动众包 pull/push 题库；0 关闭。未配置服务地址时静默跳过
"""
import os, sys, re, json, time, urllib.request, urllib.parse, argparse
from concurrent.futures import ThreadPoolExecutor

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import homework as hw
import answer_guard
import cxlib
try:
    import course_materials as cm
except Exception:
    cm = None
try:
    import question_bank as bank
except Exception:
    bank = None

COOKIE_PATH = os.path.join(BASE, 'cookies.txt')
DEFAULT_API_URL = 'https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions'
DEFAULT_MODEL = 'qwen-plus'
TEMS = [0.0, 0.7, 1.0, 0.5, 0.9]
SAMPLES = max(1, min(5, int(os.environ.get('CX_SAMPLE_N', '3') or 3)))
LOW_ACTION = (os.environ.get('CX_LOW_CONF_ACTION') or 'skip').strip().lower()
USE_MATERIALS = (os.environ.get('CX_HW_MATERIALS', '1') or '1') != '0'
USE_VERIFY = (os.environ.get('CX_HW_VERIFY', '1') or '1') != '0'
USE_BANK = (os.environ.get('CX_BANK', '1') or '1') != '0'
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'
NEG_WORDS = ('不属于', '不正确', '不符合', '不包括', '不是', '错误', '有误', '除外', '不能', '说法错')


def _read_tiku_ini():
    out = {}
    for path in (os.path.join(BASE, 'config.ini'), os.path.join(os.getcwd(), 'config.ini')):
        if not os.path.isfile(path):
            continue
        section = None
        try:
            for line in open(path, encoding='utf-8', errors='replace'):
                s = line.strip()
                if s.startswith('[') and s.endswith(']'):
                    section = s[1:-1].strip().lower()
                    continue
                if section == 'tiku' and s and not s.startswith((';', '#')) and '=' in s:
                    k, v = s.split('=', 1)
                    out[k.strip()] = v.strip()
        except OSError:
            continue
        if out:
            break
    return out


def _normalize_chat_url(url):
    u = (url or '').strip().rstrip('/')
    if not u:
        return ''
    return u if u.endswith('/chat/completions') else u + '/chat/completions'


def _env_key():
    for name in ('CX_API_KEY', 'OPENAI_API_KEY', 'DASHSCOPE_API_KEY'):
        k = (os.environ.get(name) or '').strip()
        if k:
            return k
    return ''


def _file_key():
    try:
        return open(os.path.join(BASE, 'apikey.txt'), encoding='utf-8').read().strip()
    except OSError:
        return ''


def resolve_api_config():
    """解析 OpenAI 兼容接口配置：环境变量优先，其次 config.ini [tiku]，最后旧版默认值。"""
    ini = _read_tiku_ini()
    env_url = _normalize_chat_url(os.environ.get('CX_API_URL'))
    ini_url = _normalize_chat_url(ini.get('endpoint'))
    env_model = (os.environ.get('CX_HW_MODEL') or os.environ.get('CX_TEXT_MODEL') or '').strip()
    if env_url:
        url = env_url
        key = _env_key() or _file_key()
        model = env_model or DEFAULT_MODEL
    elif ini_url:
        url = ini_url
        key = (ini.get('key') or '').strip() or _env_key() or _file_key()
        model = env_model or (ini.get('model') or '').strip() or DEFAULT_MODEL
    else:
        url = DEFAULT_API_URL
        key = _env_key() or (ini.get('key') or '').strip() or _file_key()
        model = env_model or (ini.get('model') or '').strip() or DEFAULT_MODEL
    return url, key, model


def load_key():
    return resolve_api_config()[1]


def model_name():
    return resolve_api_config()[2]


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


# ----------------------------- 网络 -----------------------------
def http_headers(referer='https://mooc1.chaoxing.com/'):
    ck = open(COOKIE_PATH, encoding='utf-8').read().strip()
    return {'User-Agent': UA, 'Cookie': ck, 'Referer': referer}


def fetch_html(url, headers=None, timeout=40):
    req = urllib.request.Request(url, headers=headers or http_headers())
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with op.open(req, timeout=timeout) as r:
        return r.getcode(), r.read().decode('utf-8', 'replace'), r.geturl()


def api_call(body, timeout=120, retries=3):
    url, key, _ = resolve_api_config()
    last = ''
    for i in range(retries):
        try:
            req = urllib.request.Request(url, data=json.dumps(body).encode('utf-8'),
                                         headers={'Content-Type': 'application/json',
                                                  'Authorization': 'Bearer ' + key})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                js = json.loads(r.read().decode('utf-8'))
            return js['choices'][0]['message']['content']
        except Exception as e:
            last = repr(e)[:200]
            time.sleep(1.5 * (i + 1))
    raise RuntimeError(last)


# ----------------------------- 课程资料 RAG -----------------------------
_CORPUS = None


def get_corpus():
    global _CORPUS
    if not USE_MATERIALS or cm is None:
        return []
    if _CORPUS is None:
        try:
            _CORPUS = cm.load_corpus()
        except Exception:
            _CORPUS = []
    return _CORPUS


def is_neg(q):
    return any(w in (q.get('title') or '') for w in NEG_WORDS)


def retrieve_for(q, corpus=None, topk=3, min_score=0.10):
    corpus = corpus if corpus is not None else get_corpus()
    if not corpus:
        return []
    txt = q['title'] + ' ' + ' '.join(o['text'] for o in q['options'])
    try:
        hits = cm.retrieve(txt, corpus, topk=topk, min_score=min_score)
    except Exception:
        return []
    return hits


def context_block(hits):
    if not hits:
        return ''
    lines = ['参考原文（来自本课程 PPT/讲稿；与你的记忆冲突时以此原文为准）：']
    for i, (sc, cid, txt) in enumerate(hits, 1):
        t = re.sub(r'\s+', ' ', txt).strip()
        lines.append('【参考%d｜%s】%s' % (i, cid, t[:600]))
    return '\n'.join(lines)


def negation_note(q):
    if not is_neg(q):
        return ''
    if q['qtype'] == 'multiple':
        return '注意：本题是反向提问（问“不属于/不正确/不包括”等），且是多选题（可能有多项不符合）。请先逐项判断哪些选项符合正面表述，再选出不符合的项，不要只选一项。'
    return '注意：本题是反向提问（问“不属于/不正确/不包括”等），请先逐项判断哪些选项符合正面表述，再选出不符合的那一项。'


def build_user_prompt(q, hits=None):
    parts = [hw.question_prompt(q)]
    if hits:
        parts.append(context_block(hits))
    note = negation_note(q)
    if note:
        parts.append(note)
    return '\n'.join(parts)


def _parse_letters(txt):
    ms = re.findall(r'\{[^{}]*"Answer"[^{}]*\}', txt, re.S)
    letters = []
    if ms:
        try:
            ans = json.loads(ms[-1])['Answer']
            for a in ans:
                mm = re.match(r'^([A-H])', str(a).strip().upper())
                if mm:
                    letters.append(mm.group(1))
        except Exception:
            pass
    return sorted(set(letters))


def _solve_once(q, i, hits=None, extra=''):
    qtype_cn = '多选题（可能有两个或以上正确选项）' if q['qtype'] == 'multiple' else '单选题（只有一个正确选项）'
    sys_msg = ('你是严谨的大学《形势与政策》课程助教。先回想教材原文与权威表述，再作答。这是%s。'
               '只按题目里显示的选项字母（A/B/C/D/E）作答，不要受选项内容顺序影响。'
               '最后必须以一行 JSON 结束：{"Answer":["A"]}（多选如 ["B","D"]）。' % qtype_cn)
    user = build_user_prompt(q, hits)
    if extra:
        user += '\n' + extra
    body = {'model': model_name(), 'temperature': TEMS[i % len(TEMS)], 'messages': [
        {'role': 'system', 'content': sys_msg},
        {'role': 'user', 'content': user}]}
    txt = api_call(body)
    return _parse_letters(txt), txt


def value_to_display(q, vals):
    """提交值字母 -> 页面显示字母（映射逆变换）。"""
    inv = {}
    for o in q['options']:
        inv[o['value']] = o['label']
    return sorted(inv.get(v, v) for v in vals)


def _verify_once(q, hits, cand_disp):
    qtype_cn = '多选题' if q['qtype'] == 'multiple' else '单选题'
    sys_msg = ('你是审题复核老师。请逐项核对题目、选项与参考答案，重点检查：'
               '1) 是否看反了题干（如“不属于/不正确/不包括”）；2) 多选题是否漏选或多选；'
               '3) 是否被相近表述带偏、是否与课程原文冲突。这是%s。'
               '只输出一行 JSON：同意则 {"Verdict":"agree"}；不同意则 '
               '{"Verdict":"disagree","Answer":["A","C"],"Reason":"一句话原因"}。' % qtype_cn)
    user = build_user_prompt(q, hits) + '\n\n参考答案：' + ''.join(cand_disp) + '\n请复核。'
    body = {'model': model_name(), 'temperature': 0.0, 'messages': [
        {'role': 'system', 'content': sys_msg},
        {'role': 'user', 'content': user}]}
    txt = api_call(body)
    m = re.search(r'\{[^{}]*"Verdict"[^{}]*\}', txt, re.S)
    out = {'verdict': 'unknown', 'answer': [], 'reason': ''}
    if m:
        try:
            j = json.loads(m.group(0))
            out['verdict'] = str(j.get('Verdict', '')).lower()
            ans = j.get('Answer') or []
            out['answer'] = sorted({re.match(r'^([A-H])', str(a).strip().upper()).group(1)
                                    for a in ans if re.match(r'^([A-H])', str(a).strip().upper())})
            out['reason'] = str(j.get('Reason', ''))[:200]
        except Exception:
            pass
    return out, txt


# ----------------------------- 作答 -----------------------------
def solve_all(parsed, verify=None, use_bank=None, source='', course=''):
    """source/course 只写进题库记录的元信息（便于按课程筛选、导出）。"""
    qs = parsed['questions']
    ledger = answer_guard.UncertainLedger()
    corpus = get_corpus()
    if verify is None:
        verify = USE_VERIFY
    if use_bank is None:
        use_bank = USE_BANK
    use_bank = bool(use_bank and bank is not None)
    # 众包题库同步：开源版默认开启（CX_BANK_SHARE=0 才关闭）；未配置服务地址则静默跳过
    share = (os.environ.get('CX_BANK_SHARE', '1') or '1') != '0'
    bank_sync_mod = None
    if use_bank and share:
        try:
            import bank_sync as bank_sync_mod
        except Exception:
            bank_sync_mod = None
    if not use_bank or not share or bank_sync_mod is None or not bank_sync_mod.configured():
        bank_sync_mod = None
    log('课程资料检索增强: %s（语料 %d 段）' % ('开' if corpus else '关/无资料', len(corpus)))
    log('本地题库: %s' % ('开（命中免调模型，作答后自动入库）' if use_bank else '关'))
    log('众包题库同步: %s' % ('开（做题前拉取增量、做完上传新题）' if bank_sync_mod else
                          ('关（CX_BANK_SHARE=0）' if not share else '未配置服务地址，跳过')))
    if bank_sync_mod is not None:
        try:
            log('题库共享拉取: %s' % (bank_sync_mod.pull(),))
        except Exception as e:
            log('题库共享拉取失败（忽略，不影响作答）: %r' % (e,))
    bank_hits = [0]

    def one(q):
        if use_bank:
            try:
                bh = bank.lookup(q)
            except Exception:
                bh = None
            if bh:
                bank_hits[0] += 1
                return q, None, {'bank_hit': bh}, '', [], None
        hits = retrieve_for(q, corpus)
        res, texts, errs = [], [], []
        with ThreadPoolExecutor(max_workers=SAMPLES) as ex:
            futs = [ex.submit(_solve_once, q, i, hits) for i in range(SAMPLES)]
            for f in futs:
                try:
                    l, t = f.result()
                    if q['qtype'] == 'multiple' and len(l) == 1:
                        # 多选题只给了 1 个字母 -> 加提醒重采一次
                        l2, t2 = _solve_once(q, SAMPLES, hits,
                                             extra='提醒：这是多选题，通常有 2 个及以上正确选项，请重新核对每个选项，不要只选一项。')
                        if len(l2) > 1:
                            l, t = l2, t2
                    res.append(l)
                    texts.append(t)
                except Exception as e:
                    errs.append(repr(e)[:120])
        vals = [hw.map_display_to_value(q, l) for l in res]
        vote = answer_guard.consensus(vals)
        if errs:
            if len(res) < 2:
                vote['confidence'] = 'low'
            elif vote['confidence'] == 'high':
                vote['confidence'] = 'medium'
            vote['errors'] = errs
        if q['qtype'] == 'multiple' and len(vote.get('answer') or []) == 1:
            vote['confidence'] = 'low'
            vote['flag'] = 'multi_single_letter'
        # 复核
        vr = None
        if verify:
            try:
                cand_disp = value_to_display(q, vote.get('answer') or [])
                vr, vraw = _verify_once(q, hits, cand_disp)
                vvals = hw.map_display_to_value(q, vr.get('answer') or [])
                if vr.get('verdict') == 'disagree':
                    vote['verify'] = vr
                    vote['verify_value_answer'] = vvals
                    vote['confidence'] = 'low'
                    vote['flag'] = (vote.get('flag') or '') + '+verify_disagree'
            except Exception as e:
                vr = {'verdict': 'error', 'reason': repr(e)[:100]}
        return q, res, vote, (texts[0] if texts else ''), hits, vr

    results = list(ThreadPoolExecutor(max_workers=4).map(one, qs))
    answers, details = {}, []
    for q, disp_samples, vote, raw, hits, vr in results:
        opt_lines = ['%s. %s' % (o['label'], o['text']) for o in q['options']]
        if vote.get('bank_hit'):
            bh = vote['bank_hit']
            answers[q['qid']] = bh['values']
            details.append({'qid': q['qid'], 'num': q['num'], 'qtype': q['qtype'], 'title': q['title'],
                            'options': opt_lines, 'display_samples': [], 'value_answer': bh['values'],
                            'votes': {}, 'agreement': 1.0, 'n_samples': 0,
                            'confidence': bh['confidence'], 'raw': '', 'rag_hits': [], 'verify': None,
                            'bank': {'match': bh['match'], 'score': bh['score'], 'key': bh['key'],
                                     'hits': bh['hits'], 'answer_texts': bh['answer_texts']}})
            log('#%-2s 题库命中[%s %.2f] -> %s  （免调模型）' % (
                q['num'], bh['match'], bh['score'], ','.join(bh['values'])))
            continue
        low = vote['confidence'] == 'low'
        rec = {'qid': q['qid'], 'num': q['num'], 'qtype': q['qtype'], 'title': q['title'],
               'options': opt_lines, 'display_samples': disp_samples,
               'value_answer': vote['answer'], 'votes': vote['votes'],
               'agreement': vote['agreement'], 'n_samples': vote['n_samples'],
               'confidence': vote['confidence'], 'raw': (raw or '')[-300:],
               'rag_hits': [(round(sc, 3), cid) for sc, cid, _ in hits],
               'verify': (vote.get('verify') or (vr if isinstance(vr, dict) else None))}
        details.append(rec)
        if low:
            ledger.add({'key': 'hw:%s' % q['qid'], 'title': q['title'], 'qtype': q['qtype'],
                        'options': opt_lines, 'votes': vote['votes'],
                        'agreement': vote['agreement'], 'n_samples': vote['n_samples'],
                        'samples': disp_samples, 'confidence': 'low', 'source': 'homework_run',
                        'flag': vote.get('flag', ''),
                        'verify_value_answer': vote.get('verify_value_answer', [])})
            if LOW_ACTION == 'best' and vote['answer']:
                answers[q['qid']] = vote['answer']
            log('[低置信] #%s %s 票型=%s flag=%s verify=%s' % (
                q['num'], q['title'][:24], vote['votes'], vote.get('flag', ''), vr))
        else:
            answers[q['qid']] = vote['answer']
            if use_bank:
                try:
                    ok_verify = isinstance(vr, dict) and vr.get('verdict') == 'agree'
                    rec['bank_saved'] = bank.record(q, vote['answer'], confidence=vote['confidence'],
                                                    verified=ok_verify, course=course, source=source or 'homework_run')
                except Exception as e:
                    rec['bank_saved'] = 'err:%r' % (e,)
        log('#%-2s %s %s %s 一致率=%s rag=%s%s' % (
            q['num'], '多选' if q['qtype'] == 'multiple' else '单选',
            ','.join(vote['answer']) or '?', vote['confidence'], vote['agreement'],
            rec['rag_hits'][:2] if rec['rag_hits'] else '-',
            (' verify=%s' % vr.get('verdict')) if isinstance(vr, dict) else ''))
    if use_bank:
        try:
            st = bank.stats()
            log('题库：本次命中 %d/%d 题，当前共 %d 题（高置信 %d，已验证 %d）' % (
                bank_hits[0], len(qs), st['total'], st['high'], st['verified']))
        except Exception:
            pass
        if bank_sync_mod is not None:
            try:
                log('题库共享上传: %s' % (bank_sync_mod.push_unsynced(),))
            except Exception as e:
                log('题库共享上传失败（忽略，不影响作答）: %r' % (e,))
    return answers, details


# ----------------------------- 提交 -----------------------------
def do_submit(parsed, answers, html, force=False):
    rules = answer_guard.inspect_work_rules(html)
    if not rules.get('can_submit', True) and not force:
        raise RuntimeError('提交被拦截：作答次数规则 addTimes=%s limit=%s' % (rules.get('add_times'), rules.get('limit')))
    if not parsed.get('action'):
        raise RuntimeError('页面没有找到 form1 action，无法提交')
    url = hw.submit_url(parsed['action'])
    data = hw.build_post(parsed, answers)
    headers = http_headers(referer='https://mooc1.chaoxing.com/')
    headers.update({'X-Requested-With': 'XMLHttpRequest',
                    'Accept': 'application/json, text/javascript, */*; q=0.01',
                    'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8',
                    'Origin': 'https://mooc1.chaoxing.com'})
    req = urllib.request.Request(url, data=data.encode('utf-8'), headers=headers)
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with op.open(req, timeout=60) as r:
        body = r.read().decode('utf-8', 'replace')
    answer_guard.record_submission({'module': 'homework_run', 'url': url, 'http': 200,
                                    'resp': body[:300], 'rules': rules, 'n_answer': len(answers)})
    return body


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['solve', 'submit'])
    ap.add_argument('--html', default=os.path.join(BASE, '_s_dohw2.html'))
    ap.add_argument('--ans', default=os.path.join(BASE, 'hw_answers.json'))
    ap.add_argument('--force', action='store_true')
    ap.add_argument('--no-verify', action='store_true')
    ap.add_argument('--no-bank', action='store_true', help='关闭本地题库（不查也不存）')
    ap.add_argument('--bank-only', action='store_true', help='只跑题库命中，未命中的题不调模型（预览命中率用）')
    ap.add_argument('--source', default='', help='写进题库的来源标记，如 exam:形势与政策')
    a = ap.parse_args()
    html = open(a.html, encoding='utf-8', errors='replace').read()
    parsed = hw.parse_homework(html)
    if a.cmd == 'solve':
        if a.bank_only:
            if bank is None:
                raise RuntimeError('question_bank 模块不可用')
            ans, hit = {}, []
            for q in parsed['questions']:
                bh = bank.lookup(q)
                if bh:
                    ans[q['qid']] = bh['values']
                    hit.append((q['num'], bh['match'], bh['score'], bh['values']))
            for h in hit:
                log('#%-2s 题库命中[%s %.2f] -> %s' % (h[0], h[1], h[2], ','.join(h[3])))
            log('题库命中 %d/%d 题' % (len(hit), len(parsed['questions'])))
            return
        answers, details = solve_all(parsed, verify=(False if a.no_verify else None),
                                     use_bank=(False if a.no_bank else None), source=a.source)
        json.dump({'answers': answers, 'details': details}, open(a.ans, 'w', encoding='utf-8'),
                  ensure_ascii=False, indent=1)
        low = [d for d in details if d['confidence'] == 'low']
        log('作答完成: %d/%d, 低置信度 %d 题' % (len(answers), len(parsed['questions']), len(low)))
        if low:
            log('低置信度题: ' + ', '.join('#%s' % d['num'] for d in low))
        return
    pack = json.load(open(a.ans, encoding='utf-8'))
    answers = pack['answers']
    miss = [q['qid'] for q in parsed['questions'] if q['qid'] not in answers or not answers[q['qid']]]
    if miss:
        raise RuntimeError('还有 %d 题没有答案，先处理: %s' % (len(miss), miss))
    body = do_submit(parsed, answers, html, force=a.force)
    log('提交返回:', body[:500])


if __name__ == '__main__':
    main()