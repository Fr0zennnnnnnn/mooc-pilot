# -*- coding: utf-8 -*-
"""抓取/提交 超星章节测验 的小工具"""
import os, re, json, urllib.parse, urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
COOKIE_PATH = os.path.join(BASE, 'cookies.txt')
COOKIE = open(COOKIE_PATH, encoding='utf-8').read().strip() if os.path.exists(COOKIE_PATH) else ''
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'
_op = urllib.request.build_opener(urllib.request.ProxyHandler({}))

# 默认是线性代数那门课；换课程时用环境变量 CX_CLAZZ / CX_COURSE / CX_CPI 覆盖
CLAZZ = os.environ.get('CX_CLAZZ', '')
COURSE = os.environ.get('CX_COURSE', '')
CPI = os.environ.get('CX_CPI', '')


def http(url, data=None, headers=None, timeout=30):
    h = {'User-Agent': UA, 'Cookie': COOKIE, 'Referer': 'https://mooc1.chaoxing.com/'}
    if headers:
        h.update(headers)
    if data is not None and not isinstance(data, bytes):
        data = urllib.parse.urlencode(data).encode('utf-8')
    req = urllib.request.Request(url, data=data, headers=h)
    with _op.open(req, timeout=timeout) as r:
        raw = r.read()
        return r.getcode(), r.geturl(), raw.decode('utf-8', 'replace')


def fresh_cards(pid):
    """返回 (ktoken, att_work, full_json)"""
    p = {'clazzid': CLAZZ, 'courseid': COURSE, 'knowledgeid': pid, 'ut': 's',
         'cpi': CPI, 'v': '2025-0424-1038-3', 'mooc2': 1, 'num': '0'}
    code, _, ch = http('https://mooc1.chaoxing.com/mooc-ans/knowledge/cards?' + urllib.parse.urlencode(p))
    m = re.search(r'mArg=\{(.*?)\};', ch.replace(' ', ''))
    data = json.loads('{' + m.group(1) + '}')
    ktok = data['defaults']['ktoken']
    atts = [a for a in data['attachments'] if 'work' in (a.get('type') or '')]
    return ktok, atts, data


def fetch_work(pid, workid, jobid, enc, ktoken=None):
    if ktoken is None:
        ktoken, atts, _ = fresh_cards(pid)
        for a in atts:
            if a.get('jobid') == jobid or a.get('jobid') == 'work-' + workid:
                enc = a.get('enc') or enc
    p = {'api': '1', 'workId': workid, 'jobid': jobid, 'originJobId': jobid, 'needRedirect': 'true',
         'skipHeader': 'true', 'knowledgeid': pid, 'ktoken': ktoken, 'cpi': CPI, 'ut': 's',
         'clazzId': CLAZZ, 'type': '', 'enc': enc or '', 'mooc2': '1', 'courseid': COURSE}
    url = 'https://mooc1.chaoxing.com/mooc-ans/api/work?' + urllib.parse.urlencode(p)
    code, final, html = http(url, headers={'Referer': 'https://mooc1.chaoxing.com/mooc-ans/knowledge/cards'})
    return code, final, html, ktoken