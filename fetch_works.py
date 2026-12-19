# -*- coding: utf-8 -*-
"""用 cookies 抓取线性代数全部章节测验的原页面，保存题目与选项图片地址。"""
import os, re, json, time, urllib.request, urllib.parse
from bs4 import BeautifulSoup

BASE = os.path.dirname(os.path.abspath(__file__))
COOKIE = open(os.path.join(BASE, 'cookies.txt'), encoding='utf-8').read().strip()
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'
OUT = os.path.join(BASE, '_works_all.json')


def req(url, data=None, referer='https://mooc1.chaoxing.com/'):
    headers = {'User-Agent': UA, 'Cookie': COOKIE, 'Referer': referer, 'Accept': '*/*'}
    body = urllib.parse.urlencode(data).encode() if data else None
    r = urllib.request.Request(url, data=body, headers=headers)
    with urllib.request.urlopen(r, timeout=30) as resp:
        return resp.status, resp.read().decode('utf-8', 'replace')


def course_info():
    # 课程 ID 通过环境变量 CX_COURSE 传入（例如 set CX_COURSE=123456789）
    want = (os.environ.get('CX_COURSE') or '').strip()
    if not want:
        raise RuntimeError('请先设置环境变量 CX_COURSE=要抓取的课程ID')
    _, html = req('https://mooc2-ans.chaoxing.com/mooc2-ans/visit/courselistdata',
                  {'courseType': 1, 'courseFolderId': 0, 'query': '', 'superstarClass': 0},
                  referer='https://mooc2-ans.chaoxing.com/')
    soup = BeautifulSoup(html, 'html.parser')
    for c in soup.select('div.course'):
        ci = c.select_one('input.courseId')
        if ci and ci.get('value') == want:
            href = c.select_one('a')['href']
            return {'courseId': want, 'clazzId': c.select_one('input.clazzId')['value'],
                    'cpi': re.search(r'cpi=(\d+)', href).group(1)}
    raise RuntimeError('未找到课程 ' + want)


def chapter_points(course):
    url = f"https://mooc2-ans.chaoxing.com/mooc2-ans/mycourse/studentcourse?courseid={course['courseId']}&clazzid={course['clazzId']}&cpi={course['cpi']}&ut=s"
    _, html = req(url, referer='https://mooc2-ans.chaoxing.com/')
    soup = BeautifulSoup(html, 'html.parser')
    pts = []
    for unit in soup.select('div.chapter_unit'):
        for li in unit.find_all('li'):
            d = li.find('div')
            if not d or 'id' not in d.attrs:
                continue
            m = re.match(r'^cur(\d+)$', d['id'])
            if not m:
                continue
            a = d.select_one('a.clicktitle')
            pts.append((m.group(1), a.get_text(strip=True) if a else ''))
    return pts


def chapter_cards(course, pid):
    """返回 (defaults, attachments)"""
    out_att, defaults = [], {}
    for num in range(0, 4):
        params = {'clazzid': course['clazzId'], 'courseid': course['courseId'], 'knowledgeid': pid,
                  'ut': 's', 'cpi': course['cpi'], 'v': '2025-0424-1038-3', 'mooc2': 1, 'num': str(num)}
        _, ch = req('https://mooc1.chaoxing.com/mooc-ans/knowledge/cards?' + urllib.parse.urlencode(params))
        m = re.search(r'mArg=\{(.*?)\};', ch.replace(' ', ''))
        if not m:
            continue
        try:
            data = json.loads('{' + m.group(1) + '}')
        except Exception:
            continue
        defaults.update(data.get('defaults') or {})
        for a in (data.get('attachments') or []):
            if a not in out_att:
                out_att.append(a)
        # 该 num 已经拿到了附件(含 workid)就不用再问了
        if any((a.get('type') or '').lower() == 'workid' for a in out_att):
            break
    return defaults, out_att


def parse_work(html):
    soup = BeautifulSoup(html, 'html.parser')
    out = []
    for div in soup.select('div.singleQuesId'):
        qid = div.get('data', '')
        tm = div.find('div', class_='TiMu')
        qtype_code = tm.get('data', '') if tm else ''
        tdiv = div.find('div', class_='Zy_TItle')
        title_imgs = re.findall(r'<img[^>]+src="([^"]+)"', str(tdiv)) if tdiv else []
        plain = tdiv.get_text(' ', strip=True) if tdiv else ''
        opts = []
        ul = div.find('ul')
        if ul:
            for li in ul.find_all('li'):
                lab = li.find('span', class_='num_option')
                letter = (lab.get_text(strip=True) if lab else '')[:1]
                imgs = re.findall(r'<img[^>]+src="([^"]+)"', str(li))
                txt = li.get_text(' ', strip=True)
                opts.append({'letter': letter, 'imgs': imgs, 'text': txt.strip()})
        out.append({'id': qid, 'qtype': qtype_code, 'title_plain': plain, 'title_imgs': title_imgs, 'options': opts})
    return out


def main():
    course = course_info()
    print('course', course)
    pts = chapter_points(course)
    quiz_pts = [(pid, t) for pid, t in pts if ('测' in t) or ('作业' in t)]
    print('总章节', len(pts), ' 含“测/作业”的章节', len(quiz_pts))
    works = []
    for i, (pid, title) in enumerate(quiz_pts):
        try:
            defaults, atts = chapter_cards(course, pid)
            wjobs = [a for a in atts if (a.get('type') or '').lower() == 'workid']
            if not wjobs:
                continue
            for att in wjobs:
                prop = att.get('property') or {}
                jobid = att.get('jobid') or prop.get('_jobid') or prop.get('workid') or ''
                if not jobid:
                    continue
                workid = jobid.replace('work-', '')
                params = {'api': '1', 'workId': workid, 'jobid': jobid, 'originJobId': jobid,
                          'needRedirect': 'true', 'skipHeader': 'true',
                          'knowledgeid': str(defaults.get('knowledgeid', pid)),
                          'ktoken': defaults.get('ktoken', ''), 'cpi': str(defaults.get('cpi', course['cpi'])),
                          'ut': 's', 'clazzId': course['clazzId'], 'type': '', 'enc': att.get('enc', ''),
                          'mooc2': '1', 'courseid': course['courseId']}
                _, wh = req('https://mooc1.chaoxing.com/mooc-ans/api/work?' + urllib.parse.urlencode(params))
                qs = parse_work(wh)
                works.append({'pid': pid, 'chapter': title, 'workId': workid, 'jobid': jobid,
                              'enc': att.get('enc', ''), 'ktoken': defaults.get('ktoken', ''),
                              'questions': qs})
                print('[%d/%d] %s workId=%s 题数=%d 其中带图选项=%d' % (
                    i + 1, len(quiz_pts), title, workid, len(qs),
                    sum(1 for q in qs if any(o['imgs'] for o in q['options']))))
                time.sleep(0.2)
        except Exception as e:
            print('  !! 抓取失败', title, repr(e)[:120])
    json.dump(works, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('saved', OUT, 'works=', len(works))


if __name__ == '__main__':
    main()