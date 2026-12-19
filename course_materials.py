# -*- coding: utf-8 -*-
"""课程资料（PPT 预览 PDF / 讲稿 PDF）下载 + 文本抽取 + 简易检索。

用途：给作业/测验作答提供“课程原文”参考（RAG），修正模型对政治理论细节的稳定误记。

用法：
  python course_materials.py --cards _s_cards_1244090006.html [_s_cards_...html ...]   # 下载并抽取
  python course_materials.py --status                                                  # 看已缓存文本
产出的文本存到 课程资料文本/<objectid>__<文件名>.txt
"""
import os, re, sys, json, time, urllib.request, argparse, zipfile, io

BASE = os.path.dirname(os.path.abspath(__file__))
PDF_DIR = os.path.join(BASE, '_course_pdf')
TXT_DIR = os.path.join(BASE, '课程资料文本')
COOKIE_PATH = os.path.join(BASE, 'cookies.txt')
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'
os.makedirs(PDF_DIR, exist_ok=True)
os.makedirs(TXT_DIR, exist_ok=True)


def _cookie():
    return open(COOKIE_PATH, encoding='utf-8').read().strip()


def _get(url, binary=False, timeout=90, referer='https://mooc1.chaoxing.com/'):
    headers = {'User-Agent': UA, 'Cookie': _cookie(), 'Referer': referer}
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(url, headers=headers)
    with op.open(req, timeout=timeout) as r:
        data = r.read()
    return data if binary else data.decode('utf-8', 'replace')


def parse_cards(path):
    h = open(path, encoding='utf-8', errors='replace').read()
    m = re.search(r'mArg\s*=\s*(\{.*?\});', h, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except Exception:
        return None


def doc_attachments(marg):
    out = []
    for a in (marg or {}).get('attachments', []):
        if a.get('type') != 'document':
            continue
        prop = a.get('property') or {}
        oid = prop.get('objectid') or a.get('objectid')
        if not oid:
            continue
        out.append({'objectid': oid, 'name': prop.get('name') or prop.get('title') or oid,
                    'type': prop.get('type') or '', 'pagenum': prop.get('pagenum') or ''})
    return out


def get_status(objectid):
    u = 'https://mooc1.chaoxing.com/ananas/status/%s?flag=normal&_dc=%d' % (objectid, int(time.time() * 1000))
    return json.loads(_get(u))


def pdf_text(pdf_path):
    try:
        from pypdf import PdfReader
    except Exception as e:
        return None, 'no pypdf: %r' % (e,)
    r = PdfReader(pdf_path)
    pages = []
    for i, pg in enumerate(r.pages):
        try:
            t = pg.extract_text() or ''
        except Exception as e:
            t = ''
        t = re.sub(r'[ \t]+', ' ', t)
        t = re.sub(r'\n\s*\n+', '\n', t).strip()
        pages.append(t)
    return pages, None


def pptx_text(pptx_path):
    """无依赖抽取 pptx 文本：读 ppt/slides/slide*.xml 里的 <a:t>。"""
    out = {}
    try:
        z = zipfile.ZipFile(pptx_path)
    except Exception as e:
        return None, repr(e)
    names = [n for n in z.namelist() if re.match(r'ppt/slides/slide\d+\.xml$', n)]
    def key(n):
        return int(re.search(r'slide(\d+)\.xml', n).group(1))
    for n in sorted(names, key=key):
        xml = z.read(n).decode('utf-8', 'replace')
        parts = re.findall(r'<a:t>([^<]*)</a:t>', xml)
        t = re.sub(r'\s+', ' ', ' '.join(parts)).strip()
        out[key(n)] = t
    pages = [out[k] for k in sorted(out)]
    return pages, None


def fetch_doc(att):
    oid = att['objectid']
    txt_path = os.path.join(TXT_DIR, '%s__%s.txt' % (oid, re.sub(r'[\\/:*?"<>|]', '_', att['name'])))
    if os.path.exists(txt_path) and os.path.getsize(txt_path) > 200:
        return txt_path, 'cached'
    st = get_status(oid)
    pages = None
    err = None
    pdf_url = st.get('pdf')
    dl_url = st.get('download')
    # 优先下预览 PDF（小）
    if pdf_url:
        fn = os.path.join(PDF_DIR, oid + '.pdf')
        if not (os.path.exists(fn) and os.path.getsize(fn) > 10000):
            data = _get(pdf_url, binary=True, timeout=300)
            open(fn, 'wb').write(data)
        pages, err = pdf_text(fn)
    if (not pages) and dl_url:
        ext = os.path.splitext(att['name'])[1].lower() or '.bin'
        fn2 = os.path.join(PDF_DIR, oid + ext)
        if not (os.path.exists(fn2) and os.path.getsize(fn2) > 10000):
            data = _get(dl_url, binary=True, timeout=600)
            open(fn2, 'wb').write(data)
        if ext == '.pptx':
            pages, err = pptx_text(fn2)
    if not pages:
        return None, 'extract failed: %r' % (err,)
    buf = []
    for i, p in enumerate(pages):
        buf.append('—— 第%d页 ——\n%s' % (i + 1, p))
    open(txt_path, 'w', encoding='utf-8').write('\n\n'.join(buf))
    return txt_path, 'ok pages=%d' % len(pages)


# ----------------------------- 检索 -----------------------------
_idf_cache = {}


def _bigrams(s):
    s = re.sub(r'[^\u4e00-\u9fffA-Za-z0-9]', '', s or '')
    return {s[i:i + 2] for i in range(len(s) - 1)} if len(s) >= 2 else {s} if s else set()


def load_corpus():
    """返回 [(docname, chunk_text), ...]；按页切片。"""
    out = []
    if not os.path.isdir(TXT_DIR):
        return out
    for fn in sorted(os.listdir(TXT_DIR)):
        if not fn.endswith('.txt'):
            continue
        raw = open(os.path.join(TXT_DIR, fn), encoding='utf-8', errors='replace').read()
        parts = re.split(r'—— 第(\d+)页 ——', raw)
        # parts: [pre, pageno, text, pageno, text...]
        for i in range(1, len(parts) - 1, 2):
            pno, txt = parts[i], parts[i + 1].strip()
            if len(txt) < 10:
                continue
            out.append(('%s#p%s' % (fn.split('__')[0][:8], pno), txt))
    return out


def retrieve(question, corpus=None, topk=3, min_score=0.12):
    """按字符二元组重叠打分，返回 [(score, id, text), ...]"""
    corpus = corpus if corpus is not None else load_corpus()
    if not corpus:
        return []
    qb = _bigrams(question)
    if not qb:
        return []
    scored = []
    for cid, txt in corpus:
        tb = _bigrams(txt)
        if not tb:
            continue
        inter = len(qb & tb)
        sc = inter / (len(qb) ** 0.5 * max(1, len(tb)) ** 0.5)
        if sc >= min_score:
            scored.append((sc, cid, txt))
    scored.sort(reverse=True)
    return scored[:topk]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--cards', nargs='*', default=[])
    ap.add_argument('--status', action='store_true')
    a = ap.parse_args()
    if a.status:
        for fn in sorted(os.listdir(TXT_DIR)):
            p = os.path.join(TXT_DIR, fn)
            print(fn, os.path.getsize(p))
        return
    for p in a.cards:
        m = parse_cards(p)
        if not m:
            print('skip', p); continue
        for att in doc_attachments(m):
            print('==', att['name'], att['objectid'])
            print('   ->', fetch_doc(att))


if __name__ == '__main__':
    main()