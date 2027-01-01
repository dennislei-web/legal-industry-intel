"""
勝敗判讀對照驗證：只靠「公開裁判書＋律師站哪一方」重算喆律的勝／一部／敗，
和 lawyer-dashboard 內部的 case_outcomes（用當事人姓名認我方、含未公開文件）逐份對照。

目的：量出「律師視角＋公開裁判書」這套方法的覆蓋率與判讀一致率，
再決定要不要把勝敗統計推到全體事務所（judgment_stats.py 月包管線）。

資料來源：
  公開面 = 司法院裁判書查詢 FJUD（全文關鍵字＝律師姓名＋裁判日期區間；500 筆上限自動切半）
  內部面 = Supabase case_outcomes / case_outcome_reviews（和本站同一個 project）
  判讀   = lawyer-dashboard/scripts/case_outcome_parse.py（唯讀引用，不複製進本 repo）

用法:
  python outcome_validate.py collect 2026-01-01 2026-10-31   # 查清單＋抓全文（可中斷續跑）
  python outcome_validate.py analyze                         # 律師視角判讀 → parsed.jsonl
  python outcome_validate.py compare 2026-01-01 2026-10-31   # 和內部結果對照，印彙總
  python outcome_validate.py run 2026-01-01 2026-10-31       # 三步一起

輸出只印件數與比例；逐份明細寫在 scripts/.outcome_validate/（已 gitignore，含內部案號，不可 commit）。
"""
import os
import re
import sys
import json
import time
import html as htmllib
from collections import Counter, defaultdict
from datetime import date
from urllib.parse import unquote

import requests
from dotenv import load_dotenv

HERE = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(HERE, '.env'), override=False)
SB_URL = os.environ['SUPABASE_URL'].strip()
SB_KEY = os.environ['SUPABASE_SERVICE_KEY'].strip()
SB_H = {'apikey': SB_KEY, 'Authorization': f'Bearer {SB_KEY}'}

WORK = os.environ.get('OUTCOME_WORK') or os.path.join(HERE, '.outcome_validate')
os.makedirs(WORK, exist_ok=True)
LISTING = os.path.join(WORK, 'listing.json')
DOCS = os.path.join(WORK, 'docs.jsonl')
PARSED = os.path.join(WORK, 'parsed.jsonl')

PARSER_DIR = os.environ.get('ZHELU_PARSER_DIR') or os.path.expanduser('~/projects/lawyer-dashboard/scripts')
FIRM_LIKE = os.environ.get('OUTCOME_FIRM_LIKE', '喆律*')

BASE = 'https://judgment.judicial.gov.tw/FJUD/'
UA = 'legal-industry-intel-research/1.0'
THROTTLE = 1.2


# ───────────────────────── 共用 ─────────────────────────
def sb_all(table, params):
    out, off = [], 0
    while True:
        r = requests.get(f'{SB_URL}/rest/v1/{table}', headers={**SB_H, 'Range': f'{off}-{off + 999}'},
                         params=params, timeout=120)
        r.raise_for_status()
        got = r.json()
        out.extend(got)
        if len(got) < 1000:
            return out
        off += 1000


def roster():
    rows = sb_all('moj_lawyers', {'select': 'name,office,state_desc', 'office': f'like.{FIRM_LIKE}'})
    return sorted({r['name'].strip() for r in rows if r.get('name')})


def norm_court(s):
    return re.sub(r'\s+', '', s or '').replace('台', '臺')


def court_eq(a, b):
    """法院名相同，或一邊多了簡易庭／分院後綴（「臺灣新北地方法院」vs「臺灣新北地方法院板橋簡易庭」）。"""
    a, b = norm_court(a), norm_court(b)
    return bool(a and b) and (a.startswith(b) or b.startswith(a))


TITLE_RE = re.compile(r'^(.+?)\s*(\d+)\s*年度\s*(.+?)\s*字第\s*(\d+)\s*號(.*)$')


def title_key(title):
    m = TITLE_RE.match(title.strip())
    if not m:
        return None
    return {'court': norm_court(m.group(1)), 'year': int(m.group(2)),
            'word': re.sub(r'\s+', '', m.group(3)), 'no': int(m.group(4)), 'tail': m.group(5).strip()}


def roc_parts(iso):
    y, m, d = (int(x) for x in iso.split('-'))
    return str(y - 1911), str(m), str(d)


# ───────────────────────── 公開面：FJUD ─────────────────────────
def hidden(text, name):
    m = re.search(r'name="%s"[^>]*value="([^"]*)"' % name, text)
    return m.group(1) if m else ''


def search(session, kw, d1, d2):
    """全文關鍵字＋裁判日期區間 → (筆數, [(id, title)])。筆數 >= 500 時清單不完整，由呼叫端切半。"""
    r = session.get(BASE + 'Default_AD.aspx', timeout=30)
    data = {k: hidden(r.text, k) for k in
            ('__VIEWSTATE', '__VIEWSTATEGENERATOR', '__VIEWSTATEENCRYPTED', '__EVENTVALIDATION')}
    y1, m1, dd1 = roc_parts(d1)
    y2, m2, dd2 = roc_parts(d2)
    data.update({'judtype': 'JUDBOOK', 'whosub': '0', 'jud_court': '', 'jud_sys': '',
                 'jud_year': '', 'jud_case': '', 'jud_no': '', 'jud_no_end': '',
                 'dy1': y1, 'dm1': m1, 'dd1': dd1, 'dy2': y2, 'dm2': m2, 'dd2': dd2,
                 'jud_title': '', 'jud_jmain': '', 'jud_kw': kw, 'KbStart': '', 'KbEnd': '',
                 'sel_judword': 'comm', 'ctl00$cp_content$btnQry': '送出查詢'})
    r2 = session.post(BASE + 'Default_AD.aspx', data=data, timeout=30)
    # 筆數看結果頁的「查詢結果 N」。0 筆時清單頁不是空的（會列出別的裁判、頁面上還有固定的 500 筆說明），不能靠清單頁判斷
    flat = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', r2.text))
    mt = re.search(r'查詢結果\s*([\d,]+)', flat)
    total = int(mt.group(1).replace(',', '')) if mt else 0
    if total == 0 or total >= 500:
        return total, []
    hiddens = dict(re.findall(r'<input type="hidden" name="([^"]+)"[^>]*value="([^"]*)"', r2.text))
    r3 = session.post(BASE + 'qryresult.aspx', data=hiddens, timeout=30)
    mq = re.search(r'qryresultlst\.aspx\?ty=JUDBOOK&(?:amp;)?q=([0-9a-f]+)', r3.text)
    if not mq:
        raise AttributeError('結果頁沒有清單連結')
    q = mq.group(1)
    rows, page = [], 1
    while len(rows) < total:
        r4 = session.get(f'{BASE}qryresultlst.aspx?ty=JUDBOOK&q={q}&page={page}', timeout=30)
        got = re.findall(r'href="data\.aspx\?ty=JD&(?:amp;)?id=([^"&]+)[^"]*"[^>]*>\s*([^<]+?)\s*<', r4.text)
        if not got:
            break
        rows.extend((unquote(i), re.sub(r'\s+', ' ', t)) for i, t in got)
        page += 1
        time.sleep(THROTTLE)
    return total, rows


def search_split(session, kw, d1, d2):
    total, rows = search(session, kw, d1, d2)
    if total < 500:
        return rows
    a, b = date.fromisoformat(d1), date.fromisoformat(d2)
    if a >= b:
        print(f'  [警告] {d1} 單日仍達 500 筆，清單不完整')
        return rows
    mid = date.fromordinal((a.toordinal() + b.toordinal()) // 2)
    time.sleep(THROTTLE)
    return (search_split(session, kw, d1, mid.isoformat())
            + search_split(session, kw, date.fromordinal(mid.toordinal() + 1).isoformat(), d2))


def page_text(page_html):
    """裁判書頁面 → 純文字（一段一行）。<abbr>/<span>/<a> 是行內標記要直接拿掉，不能換行。"""
    i = page_html.find('class="htmlcontent"')
    if i < 0:
        return ''
    j = page_html.find('class="text-pre', i)
    seg = page_html[page_html.find('>', i) + 1: j if j > 0 else len(page_html)]
    seg = re.sub(r'</?(?:abbr|span|a|b|u|i|font|strong)\b[^>]*>', '', seg)
    seg = re.sub(r'<br\s*/?>|</div>|</p>|</tr>|</li>', '\n', seg)
    seg = re.sub(r'<[^>]+>', '', seg)
    seg = htmllib.unescape(seg).replace('\xa0', ' ')
    return '\n'.join(l.rstrip() for l in seg.split('\n') if l.strip())


def collect(d1, d2):
    names = roster()
    print(f'名冊 {len(names)} 位；裁判日期 {d1} ~ {d2}')
    listing = json.load(open(LISTING, encoding='utf-8')) if os.path.exists(LISTING) else {'done': [], 'docs': {}}
    s = requests.Session()
    s.headers['User-Agent'] = UA
    for n, name in enumerate(names, 1):
        tag = f'{name}|{d1}|{d2}'
        if tag in listing['done']:
            continue
        for attempt in range(3):
            try:
                # 只查姓名會撈到同名的當事人、書記官與更長的名字（「林昀」單月 220 筆、加「律師」剩 1 筆）
                rows = search_split(s, name + '律師', d1, d2)
                break
            except (requests.RequestException, AttributeError) as e:
                print(f'  查詢重試（第 {attempt + 1} 次）：{type(e).__name__}')
                time.sleep(20)
                s = requests.Session()
                s.headers['User-Agent'] = UA
        else:
            print(f'  [略過] 第 {n} 位查詢失敗')
            continue
        for jid, title in rows:
            d = listing['docs'].setdefault(jid, {'title': title, 'hits': []})
            if name not in d['hits']:
                d['hits'].append(name)
        listing['done'].append(tag)
        json.dump(listing, open(LISTING, 'w', encoding='utf-8'), ensure_ascii=False)
        print(f'  {n}/{len(names)} 位：+{len(rows)} 筆，累計不重複 {len(listing["docs"])} 份')
        time.sleep(THROTTLE)

    have = set()
    if os.path.exists(DOCS):
        for l in open(DOCS, encoding='utf-8'):
            have.add(json.loads(l)['id'])
    # 刑事裁定（羈押、附民移送、定應執行刑…）內部也不讀內容，省下不抓
    todo = [(jid, d) for jid, d in listing['docs'].items()
            if jid not in have and not d['title'].rstrip().endswith('刑事裁定')]
    skipped = sum(1 for d in listing['docs'].values() if d['title'].rstrip().endswith('刑事裁定'))
    print(f'清單 {len(listing["docs"])} 份（刑事裁定 {skipped} 份不抓）；待抓全文 {len(todo)} 份')
    with open(DOCS, 'a', encoding='utf-8') as f:
        for i, (jid, d) in enumerate(todo, 1):
            url = BASE + 'data.aspx?ty=JD&id=' + requests.utils.quote(jid, safe='')
            text = ''
            for attempt in range(3):
                try:
                    r = s.get(url, timeout=30)
                    r.raise_for_status()
                    text = page_text(r.text)
                    break
                except requests.RequestException:
                    time.sleep(10)
            f.write(json.dumps({'id': jid, 'title': d['title'], 'hits': d['hits'], 'text': text},
                               ensure_ascii=False) + '\n')
            f.flush()
            if i % 50 == 0:
                print(f'  全文 {i}/{len(todo)}')
            time.sleep(THROTTLE)
    print('collect 完成')


# ───────────────────────── 律師視角判讀 ─────────────────────────
def analyze():
    sys.path.insert(0, PARSER_DIR)
    import case_outcome_parse as cp
    from judgment_stats import extract_lawyers_sided
    names = set(roster())
    by_len = sorted(names, key=len, reverse=True)
    n = 0
    stat = Counter()
    with open(PARSED, 'w', encoding='utf-8') as out:
        for l in open(DOCS, encoding='utf-8'):
            d = json.loads(l)
            n += 1
            rec = {'id': d['id'], 'title': d['title'], 'key': title_key(d['title'])}
            text = d.get('text') or ''
            if not text:
                rec['skip'] = '沒抓到全文'
            else:
                sided = extract_lawyers_sided(text)
                ours = {nm: c for nm, c in sided.items() if nm in names}
                if not ours:
                    rec['skip'] = '姓名不在代理人／辯護人欄'
                else:
                    rec['camps'] = sorted(set(ours.values()))
                    rec['n_ours'] = len(ours)
                    # 和 lawyer-dashboard tokenize_names() 同一套：去行內空白 → 名字換記號
                    lines = []
                    for ln in text.split('\n'):
                        s = re.sub(r'\s+', '', ln).translate(cp.S2T)
                        for nm in by_len:
                            if nm in ours and nm in s:
                                s = s.replace(nm, '〔本所律師〕')
                        lines.append(s)
                    kind = 'ruling' if d['title'].rstrip().endswith('裁定') else 'judgment'
                    try:
                        p = cp.parse_document({1: lines}, kind)
                    except Exception as e:  # noqa: BLE001  判讀程式沒遇過的版式
                        p = {'ok': False, 'note': f'判讀出錯（{type(e).__name__}）'}
                    for k in ('ok', 'area', 'div', 'type', 'level', 'result', 'ratio', 'crim_level', 'part_acquit',
                              'victim', 'our_roles', 'side_basis', 'procedural', 'nondecision', 'appeal_maintain',
                              'appellant', 'note', 'date'):
                        if p.get(k) is not None:
                            rec[k] = p[k]
            stat[rec.get('skip') or ('讀出結果' if rec.get('result') else
                                     ('程序裁定／非結果文件' if rec.get('procedural') or rec.get('nondecision')
                                      else ('刑事只讀出程度' if rec.get('crim_level') else '讀不出')))] += 1
            out.write(json.dumps(rec, ensure_ascii=False) + '\n')
    print(f'analyze：{n} 份')
    for k, v in stat.most_common():
        print(f'  {k}: {v}')


# ───────────────────────── 對照 ─────────────────────────
def pct(a, b):
    return f'{a / b * 100:.0f}%' if b else '-'


def dist(counter):
    tot = sum(counter.get(k, 0) for k in ('勝', '一部', '敗'))
    return '  '.join(f'{k} {counter.get(k, 0)}（{pct(counter.get(k, 0), tot)}）' for k in ('勝', '一部', '敗')) + f'  共 {tot}'


def compare(d1, d2):
    pub = [json.loads(l) for l in open(PARSED, encoding='utf-8')]
    listing = json.load(open(LISTING, encoding='utf-8'))
    listed = defaultdict(set)
    for jid, d in listing['docs'].items():
        k = title_key(d['title'])
        if k:
            listed[(k['year'], k['word'], k['no'])].add(k['court'])

    rows = sb_all('case_outcomes', {'select': 'case_id,area,end_way,result,crim_level,victim,our_side,side_basis,'
                                              'final,docs,closed_at,parse_status', 'order': 'case_id'})
    rev = {r['case_id']: r for r in sb_all('case_outcome_reviews',
                                           {'select': 'case_id,parse_wrong,correct_result', 'order': 'case_id'})}
    print(f'內部 case_outcomes {len(rows)} 件')

    # 內部每份讀過的文件：(年, 字, 號) → [(案件列, 文件摘要)]
    idx = defaultdict(list)
    for c in rows:
        for doc in c.get('docs') or []:
            cno = doc.get('case_no')
            if isinstance(cno, dict) and cno.get('year') and cno.get('word') and cno.get('no'):
                idx[(cno['year'], cno['word'], cno['no'])].append((c, doc))

    def pick(key):
        cands = idx.get((key['year'], key['word'], key['no'])) or []
        same = [x for x in cands if court_eq(x[1].get('court'), key['court'])]
        # 不同法院會撞同一個案號（新北 114 訴 2528 ≠ 別院 114 訴 2528）：法院要相同；
        # 內部那份法院名沒辨識到時才退而只比案號
        blank = [x for x in cands if not x[1].get('court')]
        return (same or blank or [None])[0], bool(same)

    # ── 一、覆蓋率：內部在這段期間、讀過內容的法院文件，公開清單裡找不找得到 ──
    cov = defaultdict(lambda: [0, 0])
    for c in rows:
        for doc in c.get('docs') or []:
            cno = doc.get('case_no')
            if doc.get('kind') not in ('judgment', 'ruling', 'protect') or not isinstance(cno, dict):
                continue
            if not (doc.get('date') and d1 <= doc['date'] <= d2):
                continue
            if doc.get('procedural') or doc.get('nondecision'):
                continue
            g = (doc.get('area') or c.get('area') or '?', '判決' if doc['kind'] == 'judgment' else '裁定／保護令')
            cov[g][0] += 1
            cov[g][1] += any(court_eq(doc.get('court'), ct) or not doc.get('court')
                             for ct in listed.get((cno.get('year'), cno.get('word'), cno.get('no')), ()))
    print('\n一、覆蓋率（內部這段期間讀過內容的判決、裁定 → 用律師姓名在公開裁判書查不查得到）')
    for g in sorted(cov):
        a, b = cov[g]
        print(f'  {g[0]} {g[1]}: {b}/{a}（{pct(b, a)}）')
    ta, tb = sum(v[0] for v in cov.values()), sum(v[1] for v in cov.values())
    print(f'  合計: {tb}/{ta}（{pct(tb, ta)}）')

    # ── 二、逐份一致率 ──
    detail = []
    conf = defaultdict(Counter)        # area → (內部, 公開) 次數
    side_ok = Counter()
    unmatched = Counter()
    pub_all = defaultdict(Counter)     # 公開面全部讀出結果（不管有沒有對到內部）
    pub_matched = defaultdict(Counter)
    int_matched = defaultdict(Counter)
    for p in pub:
        if p.get('skip') or not p.get('key'):
            continue
        area = p.get('area') or '?'
        if p.get('result'):
            pub_all[area][p['result']] += 1
        hit, court_same = pick(p['key'])
        if not hit:
            unmatched['讀出結果' if p.get('result') else '沒讀出結果'] += 1
            continue
        c, doc = hit
        r_int = doc.get('result')
        fin = (c.get('final') or {}).get('case_no') or {}
        is_final = (fin.get('year'), fin.get('word'), fin.get('no')) == (p['key']['year'], p['key']['word'], p['key']['no'])
        if is_final and rev.get(c['case_id'], {}).get('parse_wrong') and rev[c['case_id']].get('correct_result') in ('勝', '一部', '敗'):
            r_int = rev[c['case_id']]['correct_result']      # 主管改過的以主管為準
        r_pub = p.get('result')
        detail.append({'case_id': c['case_id'], 'area': area, 'title': p['title'], 'internal': r_int, 'public': r_pub,
                       'internal_side': c.get('our_side') if is_final else None, 'public_side': p.get('our_roles'),
                       'internal_basis': c.get('side_basis'), 'court_same': court_same,
                       'pub_note': p.get('note'), 'pub_crim': p.get('crim_level'), 'int_crim': doc.get('crim_level')})
        conf[area][(r_int or '無', r_pub or '無')] += 1
        if r_int and r_pub:
            pub_matched[area][r_pub] += 1
            int_matched[area][r_int] += 1
        if area == '刑事' and doc.get('victim') is not None and p.get('victim') is not None:
            side_ok['刑事立場相同' if doc['victim'] == p['victim'] else '刑事立場相反'] += 1

    print(f'\n二、逐份對照：公開面對到內部文件 {len(detail)} 份；公開有、內部沒有 {sum(unmatched.values())} 份'
          f'（其中讀出結果 {unmatched["讀出結果"]}）')
    for area in sorted(conf):
        cm = conf[area]
        both = sum(v for (a, b), v in cm.items() if a != '無' and b != '無')
        same = sum(v for (a, b), v in cm.items() if a == b and a != '無')
        adj = sum(v for (a, b), v in cm.items() if a != b and '無' not in (a, b) and '一部' in (a, b))
        opp = both - same - adj
        print(f'  {area}：兩邊都讀出 {both} 份，相同 {same}（{pct(same, both)}），差一級 {adj}，勝敗相反 {opp}；'
              f'只有內部讀出 {sum(v for (a, b), v in cm.items() if a != "無" and b == "無")}，'
              f'只有公開讀出 {sum(v for (a, b), v in cm.items() if a == "無" and b != "無")}，'
              f'兩邊都沒讀出 {cm.get(("無", "無"), 0)}')
        for a in ('勝', '一部', '敗', '無'):
            print('      內部' + a + ' → 公開 ' + '  '.join(f'{b} {cm.get((a, b), 0)}' for b in ('勝', '一部', '敗', '無')))
    if side_ok:
        print(f'  刑事我方立場（辯護／告訴）：相同 {side_ok["刑事立場相同"]}、相反 {side_ok["刑事立場相反"]}')

    # ── 三、比例對照 ──
    print('\n三、勝／一部／敗比例')
    for area in sorted(set(pub_all) | set(int_matched)):
        print(f'  {area}')
        print(f'    公開面全部（含對不到內部的）: {dist(pub_all[area])}')
        print(f'    對得到的那些・公開判讀      : {dist(pub_matched[area])}')
        print(f'    對得到的那些・內部判讀      : {dist(int_matched[area])}')

    # 內部同期間全部（含公開查不到的）
    int_all = defaultdict(Counter)
    for c in rows:
        for doc in c.get('docs') or []:
            if doc.get('result') and doc.get('date') and d1 <= doc['date'] <= d2 and doc.get('kind') in ('judgment', 'ruling', 'protect'):
                int_all[doc.get('area') or c.get('area') or '?'][doc['result']] += 1
    print('  內部同期間全部文件（含公開查不到的）')
    for area in sorted(int_all):
        print(f'    {area}: {dist(int_all[area])}')

    import csv
    path = os.path.join(WORK, 'compare_detail.csv')
    with open(path, 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, fieldnames=list(detail[0].keys()) if detail else ['case_id'])
        w.writeheader()
        w.writerows(detail)
    print(f'\n逐份明細：{path}（含內部案號，勿 commit）')


def main():
    a = sys.argv[1:]
    if not a:
        print(__doc__)
        return
    cmd = a[0]
    if cmd in ('collect', 'run'):
        collect(a[1], a[2])
    if cmd in ('analyze', 'run'):
        analyze()
    if cmd in ('compare', 'run'):
        compare(a[1], a[2])


if __name__ == '__main__':
    main()
