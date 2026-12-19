# -*- coding: utf-8 -*-
"""
chaoxing 题库代理：把程序发来的题目（含 <img> 图片公式）喂给视觉大模型，
再把答案包装成程序认识的 OpenAI 格式返回。

启动：python vl_proxy.py            （默认 127.0.0.1:8765）
程序侧：endpoint=http://127.0.0.1:8765/v1  key=sk-local  model=任意名称

环境变量（都有默认值）：
  DASHSCOPE_API_KEY    API key；不设则读取脚本同目录的 apikey.txt
  CX_API_URL           可选，OpenAI 兼容接口地址；默认阿里云百炼兼容地址
  CX_VL_MODEL          可选，视觉模型名；默认 qwen3-vl-plus
  CX_TEXT_MODEL        可选，文本模型名；默认 qwen-plus
  CX_SAMPLE_N          每题独立采样次数，默认 3（1~5）。并发采样，耗时≈1 次调用
  CX_LOW_CONF_ACTION   多次采样结论不一致时怎么办：skip=不返回答案（默认，不盲填）、best=仍返回最高票
低置信度的题会写进脚本同目录的 待确认题目.json / 待确认题目.md，等人工确认。
"""
import argparse
import base64
import json
import os
import re
import threading
import time
import urllib.request
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import answer_guard


def _load_key():
    """API key 只从环境变量或本地 apikey.txt 读取，不写死在源码里（准备开源）。"""
    k = (os.environ.get('DASHSCOPE_API_KEY') or '').strip()
    if k:
        return k
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'apikey.txt')
    try:
        return open(p, encoding='utf-8').read().strip()
    except OSError:
        return ''


def _env_int(name, default):
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


KEY = _load_key()
VL_MODEL = os.environ.get('CX_VL_MODEL') or 'qwen3-vl-plus'
TEXT_MODEL = os.environ.get('CX_TEXT_MODEL') or 'qwen-plus'
API_URL = os.environ.get('CX_API_URL') or 'https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions'
# 多次采样投票（self-consistency）：CROSS_SAMPLE_N 次独立采样，只采纳一致的答案
SAMPLE_N = max(1, min(5, _env_int('CX_SAMPLE_N', 3)))
# 低置信度题的处理：skip=不返回答案（不自动提交）、best=仍返回最高票答案
LOW_CONF_ACTION = (os.environ.get('CX_LOW_CONF_ACTION') or 'skip').strip().lower()
# 每次采样用不同温度制造多样性：第 1 次低温求稳，后续逐步放开
TEMPS = [0.0, 0.7, 1.0, 0.5, 0.9]
UNCERTAIN = answer_guard.UncertainLedger()
LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), '代理日志.log')

IMG_RE = re.compile(r'<img[^>]+src=["\']?([^"\'\s>]+)', re.I)
# 不走任何系统/环境代理：Windows 开了系统代理(Clash 127.0.0.1:7993)时，urllib 默认读注册表代理，
# 会把下载超星图片/调大模型也塞给 Clash，Clash 关闭时直接 WinError 10061、开着时绕远路
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
TAG_RE = re.compile(r'<[^>]+>')
TYPE_MAP = {'单选题': 'single', '多选题': 'multiple', '填空题': 'completion',
            '判断题': 'judgement'}
HEADERS_IMG = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                  '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
    'Referer': 'https://mooc1.chaoxing.com/',
    'Accept': 'image/avif,image/webp,image/png,image/svg+xml,image/*,*/*;q=0.8',
}
_cache = {}
LETTERS = 'ABCDEFGH'
LOOKUP_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'option_lookup.json')
_lookup_state = {'mtime': 0, 'data': {}}


def get_option_lookup():
    """option_lookup.json：由 answer_option_imgs.py 预先对“选项是图片”的题算好的答案"""
    try:
        m = os.path.getmtime(LOOKUP_PATH)
    except OSError:
        return {}
    if m != _lookup_state['mtime']:
        try:
            _lookup_state['data'] = json.load(open(LOOKUP_PATH, encoding='utf-8'))
        except Exception:
            _lookup_state['data'] = {}
        _lookup_state['mtime'] = m
    return _lookup_state['data']


def key_of(title, imgs):
    """题干键：有图用 img:<hash8[+hash8]>，无图用 txt:<去标点前28字>"""
    hs = []
    for u in imgs:
        m = re.search(r'origin/([0-9a-f]+)', u)
        if m:
            hs.append(m.group(1)[:8])
    if hs:
        return 'img:' + '+'.join(hs)
    return 'txt:' + re.sub(r'[【】\[\]()（）\s:：,，。.\'"“”]', '', title or '')[:28]


# 最近见过的题干键（按请求顺序），用于给同名题消歧
RECENT = deque(maxlen=80)
RECENT_LOCK = threading.Lock()
DISAMBIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'option_disambig.json')
_dis_state = {'mtime': 0, 'data': {}}


def get_disambig():
    try:
        m = os.path.getmtime(DISAMBIG_PATH)
    except OSError:
        return {}
    if m != _dis_state['mtime']:
        try:
            _dis_state['data'] = json.load(open(DISAMBIG_PATH, encoding='utf-8'))
        except Exception:
            _dis_state['data'] = {}
        _dis_state['mtime'] = m
    return _dis_state['data']


def lookup_option_answer(title, imgs):
    """按 题干图片hash 或 题干文字 查预计算的选项字母；同名歧义题用最近上下文消歧"""
    data = get_option_lookup()
    k = key_of(title, imgs)
    if k in data:
        return list(data[k])
    ent = get_disambig().get(k)
    if ent:
        cands = ent.get('candidates') or []
        with RECENT_LOCK:
            recent = list(RECENT)[:-1]   # 最后一项是当前这题自己
        best, best_idx = None, -1
        for c in cands:
            ks = set(c.get('quiz_keys') or [])
            idx = -1
            for i in range(len(recent) - 1, -1, -1):
                if recent[i] in ks:
                    idx = i
                    break
            if idx > best_idx:
                best, best_idx = c, idx
        if best is not None and best_idx >= 0:
            log(f'[消歧] {k} -> 按上文判定为 {best.get("chapter")} 的 {best.get("qid")} -> {best.get("answer")}')
            return list(best.get('answer') or [])
        # 没有上下文可用：退回到多数票
        cnt = {}
        for c in cands:
            t = tuple(c.get('answer') or [])
            cnt[t] = cnt.get(t, 0) + 1
        if cnt:
            pick = list(max(cnt.items(), key=lambda kv: kv[1])[0])
            log(f'[消歧] {k} -> 无上下文，按多数票 {pick}')
            return pick
    return None


def log(msg):
    line = time.strftime('%H:%M:%S ') + msg
    print(line, flush=True)
    try:
        with open(LOG, 'a', encoding='utf-8') as f:
            f.write(line + '\n')
    except Exception:
        pass


def image_data_url(url):
    if url in _cache:
        return _cache[url]
    req = urllib.request.Request(url, headers=HEADERS_IMG)
    with _OPENER.open(req, timeout=25) as r:
        raw = r.read()
        ctype = r.headers.get('Content-Type', 'image/png').split(';')[0]
    if not ctype.startswith('image'):
        ctype = 'image/png'
    data = f'data:{ctype};base64,' + base64.b64encode(raw).decode()
    _cache[url] = data
    return data


def ask(data_urls, prompt, temperature=0.1):
    if not KEY:
        raise RuntimeError('未配置 API key：请设置环境变量 DASHSCOPE_API_KEY，或在脚本目录放 apikey.txt')
    if data_urls:
        content = [{'type': 'image_url', 'image_url': {'url': u}} for u in data_urls]
        content.append({'type': 'text', 'text': prompt})
        model = VL_MODEL
    else:
        content = prompt
        model = TEXT_MODEL
    payload = {'model': model, 'messages': [{'role': 'user', 'content': content}],
               'max_tokens': 800, 'temperature': temperature}
    req = urllib.request.Request(API_URL, data=json.dumps(payload).encode(),
                                 headers={'Authorization': 'Bearer ' + KEY,
                                          'Content-Type': 'application/json'})
    with _OPENER.open(req, timeout=180) as r:
        js = json.load(r)
    return js['choices'][0]['message'].get('content') or '', model


def parse_tool_request(body):
    sys_txt, user_txt = '', ''
    for m in body.get('messages', []):
        c = m.get('content')
        if isinstance(c, list):
            c = ' '.join(x.get('text', '') for x in c if isinstance(x, dict))
        c = c or ''
        if m.get('role') == 'system':
            sys_txt += c
        else:
            user_txt += c

    qtype = 'unknown'
    for k, v in TYPE_MAP.items():
        if k in sys_txt or k in user_txt:
            qtype = v
            break

    raw = user_txt
    if raw.startswith('题目：'):
        raw = raw[3:]
    title, options = raw, ''
    for sep in ('\n选项：', '\n选项:', '选项：'):
        if sep in raw:
            title, options = raw.split(sep, 1)
            break

    title_imgs = IMG_RE.findall(title)
    imgs = title_imgs + IMG_RE.findall(options)
    clean_title = TAG_RE.sub('', title).strip()
    clean_title = re.sub(r'^\s*\d+\s*(?=【)', '', clean_title).strip()
    clean_title = re.sub(r'^【[^】]*】', '', clean_title).strip()
    clean_title = re.sub(r'\s+', ' ', clean_title)
    opt_lines = [o.strip() for o in options.split('\n') if o.strip()]
    return qtype, clean_title, opt_lines, imgs, title_imgs


def strip_letter(opt):
    return re.sub(r'^[A-Za-z][\.、\s]*', '', opt).strip()


def options_are_bare(opts):
    """选项无文字：程序会把选项开头的 A/B/C/D 剥掉，所以选项本身是图片时只剩空行
    （如 'A\nB\nC\nD' -> '\n\n\n'），解析出来就是空列表；也可能只剩字母本身。"""
    if not opts:
        return True
    return all(re.fullmatch(r'[A-Ha-h][\.、]?', o.strip()) for o in opts)


def build_prompt(qtype, title, opts, n_img):
    head = ['你是一名严谨的大学数学助教，正在填写线上章节测验。']
    if n_img:
        head.append(f'题干以图片形式给出（{n_img} 张），请先逐字读图，把公式在脑中展开成 LaTeX，再作答。')
    head.append(f'题干：{title}')
    if opts:
        head.append('选项：\n' + '\n'.join(opts))
    if qtype == 'single':
        head.append('这是单选题，只有一个正确选项。')
        head.append('答案必须与上面某个选项的文字完全一致（去掉开头的 A. 之类序号后），不要自己重写、不要给推导。')
    elif qtype == 'multiple':
        head.append('这是多选题，至少两个正确选项，答案必须与上面选项的文字完全一致，不要自己重写。')
    elif qtype == 'completion':
        head.append('这是填空题，只给最终结果（数字或最简表达式），不要推导过程，不要写"\\("括起来。多个空按顺序分别给出。')
    elif qtype == 'judgement':
        head.append('这是判断题，只能回答"正确"或"错误"。')
    head.append('输出格式：一个 JSON 对象，键名必须是 Answer，值是字符串数组；单选一个元素，多选多个元素。')
    head.append('只输出这个 JSON，不要 Markdown 代码块，不要解释。')
    return '\n'.join(head)


def norm(s):
    return re.sub(r'[\s=＝，,。;；]', '', str(s)).lower()


def match_option(ans, opts):
    stripped = [strip_letter(o) for o in opts]
    na = norm(ans)
    if not na:
        return None
    for o in stripped:
        if norm(o) == na:
            return o
    if len(ans) == 1 and ans.upper() in LETTERS:
        i = LETTERS.index(ans.upper())
        if i < len(stripped):
            return stripped[i]
    for o in stripped:
        no = norm(o)
        if no and (na in no or no in na):
            return o
    return None


def normalize(ans_list, qtype, opts):
    out = []
    for a in ans_list:
        a = str(a).strip().strip('"').strip("'").strip()
        if not a:
            continue
        if qtype in ('single', 'multiple'):
            m = match_option(a, opts)
            a = m if m else a
        elif qtype == 'judgement':
            if a in ('正确', '对', '是', '√', 'T', 'true', 'True'):
                a = '正确'
            elif a in ('错误', '错', '否', '×', 'F', 'false', 'False'):
                a = '错误'
        if a and a not in out:
            out.append(a)
    return out


def extract_json(text):
    text = (text or '').strip()
    m = re.search(r'```(?:json)?\s*(.*?)\s*```', text, re.S)
    if m:
        text = m.group(1).strip()
    for cand in (text,):
        try:
            return json.loads(cand)
        except Exception:
            pass
    m = re.search(r'\{[^{}]*"Answer"[^{}]*\}', text, re.S)
    if m:
        try:
            return json.loads(m.group(0))
        except Exception:
            pass
    m = re.search(r'\{.*\}', text, re.S)
    if m:
        try:
            return json.loads(m.group(0))
        except Exception:
            pass
    return None


def _sample_once(qtype, title, opts, data_urls, prompt, i):
    text, model = ask(data_urls, prompt, temperature=TEMPS[i % len(TEMPS)])
    js = extract_json(text)
    raw = js.get('Answer', []) if isinstance(js, dict) else []
    return normalize(raw, qtype, opts), model


def solve_question(qtype, title, opts, data_urls):
    """独立采样 SAMPLE_N 次（并发跑，耗时≈1 次调用），按 answer_guard.consensus 投票。

    返回 vote dict: answer / votes / agreement / confidence / n_samples / samples / model
    """
    n = SAMPLE_N
    prompt = build_prompt(qtype, title, opts, len(data_urls))
    results, models, errs = [], [], []
    if n <= 1:
        ans, model = _sample_once(qtype, title, opts, data_urls, prompt, 0)
        results.append(ans)
        models.append(model)
    else:
        with ThreadPoolExecutor(max_workers=n) as ex:
            futs = [ex.submit(_sample_once, qtype, title, opts, data_urls, prompt, i)
                    for i in range(n)]
            for f in futs:
                try:
                    ans, model = f.result()
                    results.append(ans)
                    models.append(model)
                except Exception as e:
                    errs.append(repr(e)[:120])
    if not results:
        raise RuntimeError('all samples failed: ' + '; '.join(errs))

    vote = answer_guard.consensus(results)
    # 有采样失败时更保守：全票一致最多算 medium，只剩 1 个样本算 low
    if errs:
        if len(results) < 2:
            vote['confidence'] = 'low'
        elif vote['confidence'] == 'high':
            vote['confidence'] = 'medium'
        vote['errors'] = errs
    vote['samples'] = [list(r) for r in results]
    vote['model'] = models[0] if models else ''
    return vote


def retry_choice(qtype, title, opts, data_urls):
    """选项匹配失败时，让模型只返回字母"""
    head = ['再看一遍题目，只从下面选项中挑正确答案。']
    if data_urls:
        head.append('题干见图片。')
    head.append(f'题干：{title}')
    head.append('选项：\n' + '\n'.join(opts))
    head.append('只输出正确选项的字母：单选一个字母；多选把字母连写（例如 ABD）。不要输出别的任何字符。')
    text, _ = ask(data_urls, '\n'.join(head))
    picked = re.findall(r'[A-H]', text.upper())
    res = []
    for p in picked:
        i = LETTERS.index(p)
        if i < len(opts):
            res.append(strip_letter(opts[i]))
    return res


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, obj):
        data = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._send(200, {'status': 'ok', 'service': 'chaoxing-vl-proxy'})

    def do_POST(self):
        n = int(self.headers.get('Content-Length', 0))
        raw = self.rfile.read(n)
        t0 = time.time()
        try:
            body = json.loads(raw.decode('utf-8'))
        except Exception:
            self._send(400, {'error': {'message': 'bad json'}})
            return

        answer = []
        try:
            qtype, title, opts, imgs, title_imgs = parse_tool_request(body)
            # 记录本题题干键（无论走哪条路都记），给同名题消歧用
            with RECENT_LOCK:
                RECENT.append(key_of(title, title_imgs))
            data_urls = []
            for u in imgs[:4]:
                try:
                    data_urls.append(image_data_url(u))
                except Exception as e:
                    log(f'[图] 下载失败 {e}')

            if qtype in ('single', 'multiple') and options_are_bare(opts):
                # 选项是图片，程序只传了字母看不到内容；查预计算表(抓超星原页面拿选项图 OCR 再解)
                hit = lookup_option_answer(title, title_imgs)
                if hit:
                    answer = hit
                    log(f'[{qtype}] 选项为图片 -> 查表: {title[:30]} -> {answer}')
                else:
                    log(f'[{qtype}] 选项为图片、无文字且表里没查到，跳过（需手动作答）: {title[:40]}')
                    answer = []
            elif imgs and not data_urls:
                log(f'[{qtype}] 题目有图但全部下载失败，跳过作答')
                answer = []
            else:
                vote = solve_question(qtype, title, opts, data_urls)
                model = vote['model']
                answer = vote['answer']

                if qtype in ('single', 'multiple') and opts:
                    ok = bool(answer) and all(match_option(a, opts) for a in answer)
                    if not ok:
                        log(f'[{qtype}] 采样答案未匹配选项，兜底重试: {str(answer)[:60]}')
                        r = retry_choice(qtype, title, opts, data_urls)
                        if r:
                            answer = r
                            vote['confidence'] = 'low'   # 走兜底重试的按低置信处理
                # 低置信度（多次采样有分歧）：写入待确认清单；skip 策略下不返回答案
                if vote['confidence'] == 'low':
                    UNCERTAIN.add({
                        'key': key_of(title, title_imgs), 'title': title, 'qtype': qtype,
                        'options': opts, 'votes': vote.get('votes', {}),
                        'agreement': vote.get('agreement', 0), 'n_samples': vote.get('n_samples', 0),
                        'samples': vote.get('samples', []), 'confidence': 'low',
                        'source': 'vl_proxy', 'policy': LOW_CONF_ACTION,
                    })
                    log(f'[{qtype}] 低置信度（票型 {vote.get("votes")}）已记入待确认题目；策略={LOW_CONF_ACTION} 题干={title[:30]}')
                    if LOW_CONF_ACTION == 'skip':
                        answer = []
                log(f'[{qtype}] 图{len(data_urls)}张 {model} 置信={vote["confidence"]} '
                    f'一致率={vote["agreement"]} {time.time()-t0:.1f}s -> '
                    + json.dumps({'Answer': answer}, ensure_ascii=False)[:160])
        except Exception as e:
            log(f'[异常] {type(e).__name__}: {e}')
            answer = []

        content = json.dumps({'Answer': answer}, ensure_ascii=False)
        self._send(200, {
            'id': 'chatcmpl-proxy-' + str(int(t0 * 1000)),
            'object': 'chat.completion',
            'created': int(t0),
            'model': 'vl-proxy',
            'choices': [{'index': 0, 'finish_reason': 'stop',
                         'message': {'role': 'assistant', 'content': content}}],
            'usage': {'prompt_tokens': 0, 'completion_tokens': 0, 'total_tokens': 0},
        })


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=8765)
    ap.add_argument('--host', default='127.0.0.1')
    a = ap.parse_args()
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    log(f'代理已启动 http://{a.host}:{a.port}/v1  视觉模型={VL_MODEL}')
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()