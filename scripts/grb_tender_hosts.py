"""研究類標案 → 計畫主持人：政府研究資訊系統 GRB 比對，輸出 public/data/gov_tender_hosts.json

採購網（pcc）公告沒有主持人欄位，GRB 才有，但只收「委託研究」類且收錄不完整。
範圍：gov_tender_firms 事務所得標、案名含「研究」者。只讀 DB，不寫回；前端讀靜態 JSON。

認定條件（寧缺勿錯，三項都要成立）：
  1. 案名相符（去年度／標點／「委託研究案」等套語後相似度 >= SIM_MIN）
  2. GRB「執行單位」就是得標事務所；GRB 沒寫明是誰（只填「法律事務所」「個人」或委託機關自己）時，改要求金額相同；
     案號與金額都相同者亦收
  3. GRB 計畫年度與決標年相差 <= 1 年，且計畫結束不早於決標
執行單位不符、其餘相符者不收，列在 --review 供人工看（多為校系承接、或同名計畫由別所執行）。

用法：
  python grb_tender_hosts.py            # 比對並輸出 JSON（GRB 回應快取在 _grb_cache.json）
  python grb_tender_hosts.py --review   # 另列出未採用的近似結果
需要 SUPABASE_URL / SUPABASE_SERVICE_KEY（環境變數或 scripts/.env）。無排程，標案月更後想更新再跑。
"""
import json
import os
import re
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, '..', 'public', 'data', 'gov_tender_hosts.json')
CACHE = os.path.join(HERE, '_grb_cache.json')
GRB = 'https://grbdef.stpi.niar.org.tw/searcher'
HEADERS = {'User-Agent': 'Mozilla/5.0', 'Origin': 'https://www.grb.gov.tw', 'Referer': 'https://www.grb.gov.tw/'}
SIM_MIN = 0.62
WORKERS = 3

_lock = threading.Lock()
_cache = {}
_failed = []  # 查詢失敗的關鍵字：跳過並在結尾列出；超過 MAX_FAILED 就中止、不輸出，避免把「查詢失敗」當成「查無」
MAX_FAILED = 5


def log(msg):
    print(f'[{time.strftime("%H:%M:%S")}] {msg}', flush=True)


# ---------- DB（唯讀） ----------
def load_env():
    path = os.environ.get('ENV_FILE') or os.path.join(HERE, '.env')
    if os.path.exists(path):
        for line in open(path, encoding='utf-8'):
            if '=' in line and not line.lstrip().startswith('#'):
                k, v = line.strip().split('=', 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"\''))


def fetch_tenders():
    base, key = os.environ['SUPABASE_URL'].strip().rstrip('/'), os.environ['SUPABASE_SERVICE_KEY'].strip()
    rows, off = [], 0
    while True:
        qs = urllib.parse.urlencode({
            'select': 'tender_key,firm_name,award_amount,gov_tenders!inner(title,award_year,award_date,job_number,unit_name)',
            'is_winner': 'is.true', 'firm_name': 'like.*事務所*', 'gov_tenders.title': 'like.*研究*',
            'order': 'tender_key,firm_seq', 'limit': 1000, 'offset': off})
        req = urllib.request.Request(f'{base}/rest/v1/gov_tender_firms?{qs}',
                                     headers={'apikey': key, 'Authorization': f'Bearer {key}'})
        with urllib.request.urlopen(req, timeout=60) as r:
            page = json.load(r)
        rows += page
        off += 1000
        if len(page) < 1000:
            return [{**x.pop('gov_tenders'), **x} for x in rows]


# ---------- GRB ----------
def grb_post(url, form, key):
    if key in _cache:
        return _cache[key]
    data = urllib.parse.urlencode(form).encode()
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=HEADERS, method='POST'), timeout=30) as r:
                res = json.load(r)
            break
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            if attempt == 3:
                raise RuntimeError(f'GRB 查詢失敗 {key}: {e}') from e
            time.sleep(2 * (attempt + 1))
    time.sleep(0.15)
    return res


def grb_search(kw):
    # rowsPerPage 只能用網站選單有的值（10/50 可，20 會回 500）
    key = 's:' + kw
    try:
        r = grb_post(GRB, {'keyword': kw, 'queryType': 'GRB05', 'projNums': '', 'planYearSt': '82',
                           'planYearEn': str(time.localtime().tm_year - 1911), 'excuOrganPrefix': '', 'planOrgans': '',
                           'nowPage': '1', 'rowsPerPage': '50', 'orderType': 'SIMILARITY'}, key)
    except RuntimeError as e:
        _failed.append(str(e))
        if len(_failed) > MAX_FAILED:
            raise
        return []
    if isinstance(r, dict):
        r = [{'id': o['id'], 'title': re.sub('<[^>]+>', '', o.get('title') or ''), 'year': o.get('planYear')}
             for o in r.get('obj') or []]
        with _lock:
            _cache[key] = r
    return r


def grb_detail(gid):
    key = f'd:{gid}'
    r = grb_post(f'{GRB}/{gid}', {}, key)
    if 'org' not in r:
        r = {'org': r.get('excuOrganName') or '', 'st': r.get('periodStym'), 'en': r.get('periodEnym'),
             'no': r.get('planNo') or '', 'amt': r.get('planAmt'), 'year': r.get('planYear'),
             'hosts': r.get('hostNameList') or r.get('host1NameC') or []}
        with _lock:
            _cache[key] = r
    return r


# ---------- 比對 ----------
def nfkc(s):
    return unicodedata.normalize('NFKC', s or '').replace('臺', '台')


CN_YEAR = r'(?:民國)?(?:\d{2,3}|[一二三四五六七八九十○〇零百]{2,5})年度?'


# 採購套語（非題目本身），會讓 GRB 的 AND 搜尋落空
BOILER = r'承辦廠商評選案?|第[一二三四]次公告|^\s*(本[會局院公司]+)?(辦理|委託研究|委研)|後續擴充|契約變更|刪減工作項目|[委採]購?案$|\d+式$'


def quoted(title):
    m = re.search(r'[「『"“\[]([^」』"”\]]{6,})[」』"”\]]', nfkc(title))
    return re.sub(BOILER, '', m.group(1) if m else nfkc(title))


def core(title):
    """案名去年度、括號註記、採購套語、標點，留實質題目"""
    t = re.sub(CN_YEAR, '', quoted(title))
    t = re.sub(r'\([^)]*\)', '', t)
    t = re.sub(r'委託(專業服務|研究|辦理|服務|律師)?|專業服務|勞務|採購|招標|科技計[畫劃]|研究計[畫劃]|計[畫劃]|研究|專案|案', '', t)
    return re.sub(r'[\W_]|\d', '', t)


def sim(a, b):
    a, b = core(a), core(b)
    if min(len(a), len(b)) < 4:
        return 0.0
    if a in b or b in a:
        return max(0.7, min(len(a), len(b)) / max(len(a), len(b)))
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def firm_core(name):
    n = re.sub(r'[\s()]', '', nfkc(name))
    n = n.split('事務所')[0]
    return re.sub(r'(國際|科技|商務|聯合|專利|商標|法律|律師|台灣|暨|個資|高)+$', '', n) or n


def org_unnamed(org, unit):
    """GRB 執行單位沒寫明是哪一所：只填類別，或填成委託機關"""
    m = re.search(r'\{(.*)\}', nfkc(org))
    name = (m.group(1) if m else nfkc(org)).strip()
    return name in ('法律事務所', '個人', '') or name == nfkc(unit)


def case_no(s):
    return re.sub(r'[\W_]', '', nfkc(s)).upper()


def keywords(title):
    t = re.sub(CN_YEAR, ' ', quoted(title))
    t = re.sub(r'\([^)]*\)|委託.{0,6}(案|計[畫劃])$|採購案$|計[畫劃]$|案$', ' ', t)
    t = re.sub(r'\s+', ' ', re.sub(r'[^\w]', ' ', t)).strip()
    c = core(title)
    return list(dict.fromkeys(k for k in (t[:40], c[:14], c[:8], c[-8:]) if len(k) >= 4))


def ym(s):
    m = re.match(r'^(\d{2,3})(\d{2})$', str(s or ''))
    return (int(m.group(1)) + 1911) * 12 + int(m.group(2)) if m else None


def match(t):
    cands = {}
    for kw in keywords(t['title']):
        for o in grb_search(kw):
            s = sim(t['title'], o['title'])
            if s >= SIM_MIN and o.get('year') and abs(o['year'] + 1911 - t['award_year']) <= 1:
                cands[o['id']] = (s, o)
        if any(s >= 0.9 for s, _ in cands.values()):
            break
    ok, near = [], []
    fc = firm_core(t['firm_name'])
    award = t.get('award_date') and int(t['award_date'][:4]) * 12 + int(t['award_date'][5:7])
    for s, o in sorted(cands.values(), key=lambda x: -x[0])[:6]:
        d = grb_detail(o['id'])
        if not d['hosts']:
            continue
        no = len(case_no(t['job_number'])) >= 4 and case_no(t['job_number']) == case_no(d['no'])
        amt = bool(d['amt'] and t['award_amount'] and abs(d['amt'] * 1000 - t['award_amount']) <= max(1000, t['award_amount'] * 0.01))
        late = award and ym(d['en']) and ym(d['en']) < award
        rec = {'t': t, 'g': o, 'd': d, 'sim': round(s, 2), 'no': no, 'amt': amt}
        same = fc in nfkc(d['org']) or (amt and (no or org_unnamed(d['org'], t['unit_name'])))
        (ok if same and not late else near).append(rec)
    rank = lambda r: (r['no'], r['amt'], r['sim'], -abs(r['g']['year'] + 1911 - t['award_year']))
    return max(ok, key=rank) if ok else None, sorted(near, key=rank, reverse=True)[:1]


def main():
    load_env()
    if os.path.exists(CACHE):
        _cache.update(json.load(open(CACHE, encoding='utf-8')))
    tenders = fetch_tenders()
    log(f'案名含「研究」的事務所得標：{len(tenders)} 列')
    try:
        with ThreadPoolExecutor(WORKERS) as ex:
            res = list(ex.map(match, tenders))
    finally:
        json.dump(_cache, open(CACHE, 'w', encoding='utf-8'), ensure_ascii=False)

    for f in _failed:
        log(f)
    hosts = {}
    for t, (hit, near) in zip(tenders, res):
        if hit:
            hosts.setdefault(t['tender_key'], {})[t['firm_name']] = {'hosts': hit['d']['hosts'], 'grb': hit['g']['id']}
    out = {'source': '政府研究資訊系統 GRB', 'generated': time.strftime('%Y-%m-%d'),
           'scope': '事務所得標、案名含「研究」', 'checked': len(tenders),
           'matched': sum(len(v) for v in hosts.values()), 'tenders': hosts}
    with open(OUT, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, separators=(',', ':'), sort_keys=True)
    log(f"採用 {out['matched']} 列 → {os.path.relpath(OUT, HERE)}")

    if '--review' in sys.argv:
        for label, recs in (('採用', [h for h, _ in res if h]), ('未採用', [n[0] for h, n in res if not h and n])):
            print(f'## {label} {len(recs)}')
            for r in sorted(recs, key=lambda r: r['sim']):
                t, d = r['t'], r['d']
                print(f"{r['sim']} 案號{'=' if r['no'] else 'x'} 金額{'=' if r['amt'] else 'x'} | {t['award_date']} {t['firm_name']}《{t['title'][:50]}》"
                      f"→ {r['g']['year']} {d['org']}《{r['g']['title'][:50]}》{d['st']}-{d['en']} {'、'.join(d['hosts'])}")


if __name__ == '__main__':
    main()
