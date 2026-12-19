# -*- coding: utf-8 -*-
"""一键完成滑块验证码：读图 -> 定位缺口 -> 拖动滑块 -> 检查是否通过（若刷新则重试）。
成功标准：页面 URL 变为 /exam-ans/exam/test/reVersionTestStartNew...（随后考试开始计时）。
"""
import os, re, sys, json, time, urllib.request
import numpy as np
import cv2

BASE = os.path.dirname(os.path.abspath(__file__))
PORT = 8799
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'


def call(obj):
    req = urllib.request.Request('http://127.0.0.1:%d/cmd' % PORT, data=json.dumps(obj).encode('utf-8'),
                                 headers={'Content-Type': 'application/json'})
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with op.open(req, timeout=120) as r:
        return json.loads(r.read().decode('utf-8'))


def dl(u):
    req = urllib.request.Request(u, headers={'User-Agent': UA, 'Referer': 'https://mooc1.chaoxing.com/'})
    return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=30).read()


def get_state():
    js = ('JSON.stringify((()=>{const bg=document.querySelector("#cx_imgBg");const sld=document.querySelector(".cx_rightBtn");'
          'const r=e=>{if(!e)return null;const b=e.getBoundingClientRect();return [b.x,b.y,b.width,b.height]};'
          'return {url:location.href,bg:r(bg),sld:r(sld),bgurl:bg?getComputedStyle(bg).backgroundImage:null,'
          'imgurl:document.querySelector(".cx_imgBtn img")?document.querySelector(".cx_imgBtn img").src:null};})())')
    return json.loads(call({'action': 'eval', 'js': js})['value'])


def find_target(big, sml):
    alpha = sml[:, :, 3]
    ys, xs = np.where(alpha > 30)
    x0, x1, y0, y1 = int(xs.min()), int(xs.max()) + 1, int(ys.min()), int(ys.max()) + 1
    w = x1 - x0
    piece = sml[y0:y0 + w, x0:x0 + w, :3]
    pa = alpha[y0:y0 + w, x0:x0 + w]
    gray = cv2.cvtColor(big, cv2.COLOR_BGR2GRAY)
    eb = cv2.Canny(gray, 40, 120)
    eb = cv2.dilate(eb, np.ones((3, 3), np.uint8), 1)
    cnts, _ = cv2.findContours(eb, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    cands = []
    for c in cnts:
        a = cv2.contourArea(c)
        if 900 < a < 4200:
            bx, by, bw, bh = cv2.boundingRect(c)
            if 35 <= bw <= 80 and 35 <= bh <= 80:
                cands.append((int(a), int(bx), int(by), int(bw), int(bh)))
    res = cv2.matchTemplate(big, piece, cv2.TM_CCOEFF_NORMED, mask=pa)
    _, mx, _, loc = cv2.minMaxLoc(res)
    tmx = int(loc[0])
    # 综合：优先离模板匹配 x 最近的轮廓候选；否则用模板匹配 x
    if cands:
        cands.sort(key=lambda t: (abs(t[1] - tmx), -t[0]))
        pick = cands[0]
        hole_x, hw = pick[1], pick[3]
    else:
        hole_x, hw = tmx, w
    # 左对齐: D=hole_x-x0；中心对齐: D=(hole_x+hw/2)-(x0+w/2)
    d_left = hole_x - x0
    d_center = (hole_x + hw / 2) - (x0 + w / 2)
    d = (d_left + d_center) / 2.0
    return {'d': d, 'd_left': d_left, 'd_center': d_center, 'hole_x': hole_x, 'hw': hw,
            'tmx': tmx, 'tmscore': float(mx), 'x0': x0, 'piece_w': w, 'cands': cands[:4]}


def wait_exam_url(timeout=6.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            st = get_state()
            if 'reVersionTestStartNew' in st.get('url', ''):
                return True, st
            if 'examnotes' not in st.get('url', ''):
                return True, st
        except Exception:
            pass
        time.sleep(0.5)
    return False, None


if __name__ == '__main__':
    for attempt in range(1, 4):
        st = get_state()
        print('attempt', attempt, 'url:', st['url'][:80])
        if 'examnotes' not in st['url']:
            print('已离开考试须知页:', st['url'][:120]); break
        if not st.get('bgurl') or not st.get('imgurl'):
            print('没有验证码元素（可能弹窗未打开）:', st); break
        bu = re.search(r'url\("([^"]+)"\)', st['bgurl']).group(1)
        big = cv2.imdecode(np.frombuffer(dl(bu), np.uint8), cv2.IMREAD_COLOR)
        sml = cv2.imdecode(np.frombuffer(dl(st['imgurl']), np.uint8), cv2.IMREAD_UNCHANGED)
        t = find_target(big, sml)
        print('target:', json.dumps(t, ensure_ascii=False))
        sld = st['sld']; bg = st['bg']
        x1 = sld[0] + sld[2] / 2; y1 = sld[1] + sld[3] / 2
        D = int(round(t['d']))
        x2 = x1 + D
        print('drag %.1f,%.1f -> %.1f,%.1f (D=%d)' % (x1, y1, x2, y1, D))
        r = call({'action': 'drag', 'x1': x1, 'y1': y1, 'x2': x2, 'y2': y1, 'wait': 400})
        print('drag resp', r)
        ok, st2 = wait_exam_url(6.0)
        if ok:
            print('SUCCESS ->', (st2 or {}).get('url', '')[:160]); break
        print('not passed yet; wait 1.2s see if refreshed...')
        time.sleep(1.2)
        st3 = get_state()
        print('after:', st3.get('url', '')[:90], 'bgurl', (st3.get('bgurl') or '')[:100])