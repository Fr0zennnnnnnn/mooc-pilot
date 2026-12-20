# -*- coding: utf-8 -*-
"""“选项是图片”的章节测验题：选项图地址来自 fetch_works.py 抓的 _works_all.json。
流程：支持图像输入的模型逐张转写题干图/选项图 -> 拼成文字题 -> 文本模型推理给字母。
结果写 option_img_answers.json（按题 id）与 option_lookup.json（代理查表用）。

配置（均为 OpenAI 兼容接口；环境变量优先，其次 config.ini [tiku]，最后保留旧版默认值）：
  OCR：CX_VL_API_URL / CX_VL_API_KEY / CX_OCR_MODEL（也可用 CX_OCR_API_URL / CX_OCR_API_KEY）
       对应 config.ini 的 ocr_endpoint / ocr_key / ocr_model
  文本：CX_API_URL / CX_API_KEY / CX_HW_MODEL 或 CX_TEXT_MODEL
       对应 config.ini 的 endpoint / key / model
  兼容旧变量：OPENAI_API_KEY、DASHSCOPE_API_KEY、CX_VL_MODEL；Key 也可放同目录 apikey.txt
  注意：OCR 需要支持图像输入的模型，纯文本模型无法识图。
"""
import os, re, json, time, base64, hashlib, urllib.request, threading, sys
from concurrent.futures import ThreadPoolExecutor, as_completed

import answer_guard

BASE = os.path.dirname(os.path.abspath(__file__))
IMGCACHE = os.path.join(BASE, '_imgcache')
os.makedirs(IMGCACHE, exist_ok=True)
OUT = os.path.join(BASE, 'option_img_answers.json')
OCR_CACHE = os.path.join(BASE, '_ocr_cache.json')
LOOKUP = os.path.join(BASE, 'option_lookup.json')
WORKS = os.path.join(BASE, '_works_all.json')
LOG = os.path.join(BASE, 'chaoxing.log')

DEFAULT_API_URL = 'https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions'
DEFAULT_OCR_MODEL = 'qwen-vl-ocr'
DEFAULT_SOLVER_MODEL = 'qwen-plus'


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


def _first_env(names):
    for name in names:
        v = (os.environ.get(name) or '').strip()
        if v:
            return v
    return ''


def _file_key():
    try:
        return open(os.path.join(BASE, 'apikey.txt'), encoding='utf-8').read().strip()
    except OSError:
        return ''


def resolve_solver_config():
    """文本推理模型配置。"""
    ini = _read_tiku_ini()
    env_url = _normalize_chat_url(os.environ.get('CX_API_URL'))
    ini_url = _normalize_chat_url(ini.get('endpoint'))
    env_key = _first_env(('CX_API_KEY', 'OPENAI_API_KEY', 'DASHSCOPE_API_KEY'))
    file_key = _file_key()
    env_model = _first_env(('CX_SOLVER_MODEL', 'CX_TEXT_MODEL', 'CX_HW_MODEL'))
    if env_url:
        url = env_url
        key = env_key or file_key
        model = env_model or DEFAULT_SOLVER_MODEL
    elif ini_url:
        url = ini_url
        key = (ini.get('key') or '').strip() or env_key or file_key
        model = env_model or (ini.get('model') or '').strip() or DEFAULT_SOLVER_MODEL
    else:
        url = DEFAULT_API_URL
        key = env_key or (ini.get('key') or '').strip() or file_key
        model = env_model or (ini.get('model') or '').strip() or DEFAULT_SOLVER_MODEL
    return url, key, model


def resolve_ocr_config():
    """图像 OCR 模型配置；未单独配置 OCR 接口时复用文本接口的地址和 Key。"""
    ini = _read_tiku_ini()
    env_ocr_url = _normalize_chat_url(os.environ.get('CX_VL_API_URL') or os.environ.get('CX_OCR_API_URL'))
    ini_ocr_url = _normalize_chat_url(ini.get('ocr_endpoint'))
    ocr_env_key = _first_env(('CX_VL_API_KEY', 'CX_OCR_API_KEY'))
    common_env_key = _first_env(('CX_API_KEY', 'OPENAI_API_KEY', 'DASHSCOPE_API_KEY'))
    file_key = _file_key()
    if env_ocr_url:
        url = env_ocr_url
        key = ocr_env_key or common_env_key or file_key
    elif ini_ocr_url:
        url = ini_ocr_url
        key = (ini.get('ocr_key') or '').strip() or ocr_env_key or common_env_key or file_key
    else:
        url, key, _ = resolve_solver_config()
    model = (_first_env(('CX_OCR_MODEL', 'CX_VL_MODEL')) or
             (ini.get('ocr_model') or '').strip() or DEFAULT_OCR_MODEL)
    return url, key, model


# 多次采样投票：独立采样 SOLVER_SAMPLES 次，一致才算高置信
SOLVER_SAMPLES = max(1, min(5, int(os.environ.get('CX_SAMPLE_N', '3') or 3)))
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'
IMGK = 'https://mooc1.chaoxing.com/'

mutex = threading.Lock()
ocr_cache = {}
if os.path.exists(OCR_CACHE):
    try:
        ocr_cache = json.load(open(OCR_CACHE, encoding='utf-8'))
    except Exception:
        ocr_cache = {}
answers = {}
if os.path.exists(OUT):
    try:
        answers = json.load(open(OUT, encoding='utf-8'))
    except Exception:
        answers = {}


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


def img_name(url):
    m = re.search(r'origin/([0-9a-f]+)', url)
    return m.group(1) if m else hashlib.md5(url.encode()).hexdigest()


def fetch_img(url):
    fn = os.path.join(IMGCACHE, img_name(url) + '.png')
    if os.path.exists(fn) and os.path.getsize(fn) > 500:
        return fn
    r = urllib.request.Request(url, headers={'User-Agent': UA, 'Referer': IMGK})
    data = urllib.request.urlopen(r, timeout=30).read()
    with open(fn, 'wb') as f:
        f.write(data)
    return fn


def data_url(fn):
    return 'data:image/png;base64,' + base64.b64encode(open(fn, 'rb').read()).decode()


def api_call(body, timeout=180, retries=3, role='text'):
    url, key, _ = resolve_ocr_config() if role == 'ocr' else resolve_solver_config()
    last = ''
    for i in range(retries):
        try:
            req = urllib.request.Request(url, data=json.dumps(body).encode('utf-8'),
                                         headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + key})
            resp = json.loads(urllib.request.urlopen(req, timeout=timeout).read().decode('utf-8'))
            return resp['choices'][0]['message']['content']
        except Exception as e:
            last = repr(e)[:200]
            time.sleep(1.5 * (i + 1))
    raise RuntimeError(last)


def ocr_one(url):
    name = img_name(url)
    if name in ocr_cache:
        return ocr_cache[name]
    fn = fetch_img(url)
    ocr_model = resolve_ocr_config()[2]
    body = {'model': ocr_model, 'messages': [{'role': 'user', 'content': [
        {'type': 'image_url', 'image_url': {'url': data_url(fn)}},
        {'type': 'text', 'text': '请把图中内容完整转写出来（数学公式用 LaTeX），只输出内容本身，不要解释。'}]}]}
    txt = api_call(body, timeout=120, role='ocr').strip()
    with mutex:
        ocr_cache[name] = txt
        json.dump(ocr_cache, open(OCR_CACHE, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    return txt


def qtext_from_log():
    m = {}
    for line in open(LOG, encoding='utf-8', errors='replace'):
        if '当前题目信息 ->' not in line:
            continue
        mm = re.search(r"'id': '(\d+)', 'title': '((?:[^'\\]|\\.)*)', 'options': '((?:[^'\\]|\\.)*)', 'type': '([^']+)'", line)
        if mm:
            t = mm.group(2).replace("\\'", "'").strip()
            t = re.sub(r'^\d+【[^】]*】', '', t)   # 去掉 "1【单选题】"
            m[mm.group(1)] = (t, mm.group(4), mm.group(3))
    return m


def clean_title(t):
    t = re.sub(r'<img[^>]*>', '', t or '')
    return re.sub(r'\s+', ' ', t).strip()


def make_key_img(q):
    hs = [img_name(u)[:8] for u in q['title_imgs'] if re.search(r'origin/([0-9a-f]+)', u)]
    return 'img:' + '+'.join(hs) if hs else None


def make_key_txt(title):
    return 'txt:' + re.sub(r'[【】\[\]()（）\s:：,，。.\'"“”]', '', title)[:28]


TEMPS = [0.0, 0.7, 1.0, 0.5, 0.9]


def _solve_once(question, qtype, i):
    qtype_cn = '多选题（可能有两个或以上正确选项）' if qtype == 'multiple' else '单选题（只有一个正确选项）'
    sys_msg = ('你是严谨的大学线性代数助教。先自己运算推理，再给出正确选项。这是%s。'
               '最后必须以一行 JSON 结束：{"Answer":["A"]}（多选如 ["A","C"]）。' % qtype_cn)
    solver_model = resolve_solver_config()[2]
    body = {'model': solver_model, 'temperature': TEMPS[i % len(TEMPS)], 'messages': [
        {'role': 'system', 'content': sys_msg},
        {'role': 'user', 'content': question}]}
    txt = api_call(body, timeout=180, role='text')
    ms = re.findall(r'\{[^{}]*"Answer"[^{}]*\}', txt, re.S)
    letters = []
    if ms:
        try:
            ans = json.loads(ms[-1])['Answer']
            for a in ans:
                a = str(a).strip().upper()
                mm = re.match(r'^([A-H])', a)
                if mm:
                    letters.append(mm.group(1))
        except Exception:
            pass
    return sorted(set(letters)), txt


def solve_text(question, qtype):
    """多次独立采样投票（并发跑，耗时≈1次），返回 (letters, 第一份原文, vote)"""
    n = SOLVER_SAMPLES
    results, texts, errs = [], [], []
    if n <= 1:
        l, t = _solve_once(question, qtype, 0)
        results.append(l)
        texts.append(t)
    else:
        with ThreadPoolExecutor(max_workers=n) as ex:
            futs = [ex.submit(_solve_once, question, qtype, i) for i in range(n)]
            for f in futs:
                try:
                    l, t = f.result()
                    results.append(l)
                    texts.append(t)
                except Exception as e:
                    errs.append(repr(e)[:120])
    if not results:
        raise RuntimeError('; '.join(errs) or 'all samples failed')
    vote = answer_guard.consensus(results)
    if errs:
        if len(results) < 2:
            vote['confidence'] = 'low'
        elif vote['confidence'] == 'high':
            vote['confidence'] = 'medium'
        vote['errors'] = errs
    vote['samples'] = results
    return vote['answer'], (texts[0] if texts else ''), vote


def main(only_id=None, phase='all'):
    works = json.load(open(WORKS, encoding='utf-8'))
    logmap = qtext_from_log()
    targets = []
    for w in works:
        for q in w['questions']:
            if not any(o['imgs'] for o in q['options']):
                continue
            if only_id and q['id'] != only_id:
                continue
            targets.append((w['chapter'], q))
    log('带图选项题:', len(targets))

    # 1) OCR 所有图片（并发）
    urls = set()
    for chap, q in targets:
        urls.update(q['title_imgs'])
        for o in q['options']:
            urls.update(o['imgs'])
    todo = [u for u in urls if img_name(u) not in ocr_cache]
    log('OCR 需要处理:', len(todo), ' / 共', len(urls))
    if todo:
        with ThreadPoolExecutor(max_workers=4) as ex:
            futs = {ex.submit(ocr_one, u): u for u in todo}
            done = 0
            for f in as_completed(futs):
                done += 1
                try:
                    f.result()
                except Exception as e:
                    log('OCR 失败', img_name(futs[f])[:8], repr(e)[:100])
                if done % 40 == 0:
                    log('OCR 进度', done, '/', len(todo))

    # 2) 逐题拼文字题并让文本模型解答（并发 4 路）
    def one(item):
        idx, chap, q = item
        qid = q['id']
        if qid in answers and answers[qid].get('answer') and not only_id:
            return
        tl = logmap.get(qid)
        raw_title = (tl[0] if tl else '') or q.get('title_plain', '')
        title_parts = []
        if q['title_imgs']:
            for u in q['title_imgs']:
                title_parts.append(ocr_cache.get(img_name(u), ''))
        tt = clean_title(re.sub(r'<img[^>]*>', '', raw_title))
        if tt:
            title_parts.append(tt)
        title_text = ' '.join(x for x in title_parts if x).strip()
        qtype = {'0': 'single', '1': 'multiple'}.get(q['qtype']) or (tl[1] if tl else '') or 'single'

        opt_lines = []
        for o in q['options']:
            L = o['letter']
            otxt = ' '.join(ocr_cache.get(img_name(u), '') for u in o['imgs']).strip()
            if not otxt:
                otxt = clean_title(o.get('text', ''))
            opt_lines.append(f'{L}. {otxt}')
        question = '题目：' + title_text + '\n选项：\n' + '\n'.join(opt_lines)
        try:
            letters, raw, vote = solve_text(question, qtype)
        except Exception as e:
            letters, raw, vote = [], 'ERR ' + repr(e)[:150], None
        low = bool(vote) and vote.get('confidence') == 'low'
        log('[%d/%d] %s %s %s -> %s%s' % (
            idx + 1, len(targets), chap, qid, title_text[:24],
            letters or ('FAIL ' + raw[:80]),
            ' [低置信度，进待确认清单，不写查表]' if low else ''))
        keys = [k for k in (make_key_img(q), make_key_txt(title_text)) if k]
        if low:
            answer_guard.UncertainLedger().add({
                'key': keys[0] if keys else qid, 'title': title_text, 'qtype': qtype,
                'options': opt_lines, 'votes': vote.get('votes', {}),
                'agreement': vote.get('agreement', 0), 'n_samples': vote.get('n_samples', 0),
                'samples': vote.get('samples', []), 'confidence': 'low',
                'source': 'answer_option_imgs',
            })
        with mutex:
            answers[qid] = {'chapter': chap, 'title': title_text, 'qtype': qtype,
                            'answer': [] if low else letters,
                            'options': opt_lines, 'keys': keys, 'raw': raw[-300:],
                            'confidence': (vote or {}).get('confidence', ''),
                            'votes': (vote or {}).get('votes', {})}
            json.dump(answers, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

    with ThreadPoolExecutor(max_workers=4) as ex:
        list(ex.map(one, [(i, c, q) for i, (c, q) in enumerate(targets)]))

    table = {}
    for qid, r in answers.items():
        if r.get('answer'):
            for k in r.get('keys', []):
                table[k] = r['answer']
    json.dump(table, open(LOOKUP, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    log('done. answered', sum(1 for r in answers.values() if r.get('answer')), '/', len(answers), 'keys', len(table))


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else None)