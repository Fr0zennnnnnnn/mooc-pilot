# -*- coding: utf-8 -*-
"""超星“微课”(microCourse / 速课) 任务点完成。

背景：chaoxing.exe 只支持 video/document，遇到 microCourse 会报 Unknown card type 并跳过，
      导致课程任务点刷不满（例如 6/10），作业/考试被“章节任务点未达标”拦截。

原理（2026-12 实测）：
  - 章节卡片里的微课附件（mArg.attachments 中 type=="microCourse"）带 jobid / jtoken / enc；
  - 网页端打开微课 iframe（modules/zt/microCourse/index-pc.html）后，把页面地址拼上
    isjob=true&joburl=<编码后的完成接口>，用户翻到 80% 时由 view.js 的 read_dotTask() 请求 joburl：
      GET /mooc-ans/job/microCourse?jobid={jobid}&knowledgeid={pid}&courseid={cid}
          &clazzid={clazzid}&jtoken={jtoken}&checkMicroTopic=true&microTopicId=
    返回 {"msg":"添加考核点成功","status":true} 即该任务点完成（重复请求返回“考核点已经完成”）。
  - 我们不需要真的翻页：直接用 cookies 调这个 GET 即可（服务端只校验参数，不校验翻页过程）。

用法：
  python microcourse.py --cards _s_cards_1244090006.html [_s_cards_...html ...]
  # 或者只看不提交：
  python microcourse.py --cards x.html --dry
"""
import os, re, sys, json, argparse, urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
COOKIE_PATH = os.path.join(BASE, 'cookies.txt')
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'
JOB_URL = 'https://mooc1.chaoxing.com/mooc-ans/job/microCourse'


def load_cookie():
    return open(COOKIE_PATH, encoding='utf-8').read().strip()


def parse_cards(html):
    """从章节 cards 页面提取 mArg JSON。"""
    m = re.search(r'mArg\s*=\s*(\{.*?\});', html, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except Exception:
        return None


def micro_attachments(marg):
    out = []
    for a in (marg or {}).get('attachments', []):
        if a.get('type') == 'microCourse':
            out.append(a)
    return out


def finish_url(att, marg):
    d = (marg or {}).get('defaults', {})
    kid = d.get('knowledgeid')
    cid = d.get('courseid')
    clz = d.get('clazzId')
    jid = att.get('jobid')
    jtok = att.get('jtoken')
    mtid = att.get('microTopicId', '') or ''
    return (JOB_URL + '?jobid=%s&knowledgeid=%s&courseid=%s&clazzid=%s&jtoken=%s'
            '&checkMicroTopic=true&microTopicId=%s' % (jid, kid, cid, clz, jtok, mtid))


def finish(att, marg, cookie=None, timeout=30):
    url = finish_url(att, marg)
    ck = cookie or load_cookie()
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Cookie': ck,
                                               'Referer': 'https://mooc1.chaoxing.com/'})
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with op.open(req, timeout=timeout) as r:
        return r.getcode(), r.read().decode('utf-8', 'replace')


def finish_from_cards_file(path, dry=False):
    html = open(path, encoding='utf-8', errors='replace').read()
    marg = parse_cards(html)
    if not marg:
        print('  [skip] 未找到 mArg:', path)
        return []
    res = []
    for att in micro_attachments(marg):
        title = (att.get('property') or {}).get('title') or att.get('jobid')
        if dry:
            print('  [dry]', title, '->', finish_url(att, marg))
            res.append((title, 'dry'))
            continue
        try:
            code, body = finish(att, marg)
        except Exception as e:
            code, body = -1, repr(e)
        print('  [微课] %s -> %s %s' % (title, code, body[:120]))
        res.append((title, body[:120]))
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--cards', nargs='+', required=True, help='章节 cards 页面 HTML 文件')
    ap.add_argument('--dry', action='store_true')
    a = ap.parse_args()
    for p in a.cards:
        print('==', os.path.basename(p))
        finish_from_cards_file(p, dry=a.dry)


if __name__ == '__main__':
    main()