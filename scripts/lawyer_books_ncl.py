# -*- coding: utf-8 -*-
"""律師著作：每月從國家圖書館新書書目找名冊律師的新書，寫進 lawyer_books（一律先 pending）

來源：政府資料開放平臺 6730「臺灣出版新書預告書訊」（國圖 ISBN 申請資料，免費、免登入）。
  每月一檔，約在次月 26 日左右上架；平臺只列最近 12 個月。檔案網址沒有規律（115 年 5 月起是亂數），
  一律從平臺 API 讀清單，不要自己組網址。

書目只有作者姓名、沒有身分，同名的人很多，所以：
  - 只留「有理由相信是律師寫的」：法律類書、作者欄或書名寫到律師、或這位律師已有核對過的著作
  - 一律寫成 pending，前端不顯示；管理員在情報站「系統 → 著作待確認」按過才會出現在律師個人頁
  - 同名兩位以上：每位各寫一列 pending，確認其中一位時其他列自動變 rejected（RPC review_lawyer_book）
  - 不收考試用書、電子書（多半是舊書轉檔）、翻譯與繪圖者、機關出版品、論文集，以及作者超過 6 人的合輯

本機 Windows 排程 lawyer-books-monthly 每日觸發、腳本自判：
  - lawyer_book_batches 已有「上個月」那一檔 → 略過，不連外
  - 否則讀平臺清單，把還沒處理過的月份依序處理完；還沒上架就略過，隔天再看
不用 data_sources.last_scraped_at 判斷：要記的是「處理到哪個月」，不是「哪天跑過」。

log：scripts/lawyer_books_ncl.log（UTF-8 追加，不進 git）
最後一行固定 `[launcher] action=skip reason=…` 或 `[launcher] action=run run_rc=…`；run_rc 非 0 才是異常。

用法：
  python lawyer_books_ncl.py                     # 排程用（自判）
  python lawyer_books_ncl.py --check             # 只印判斷，不處理
  python lawyer_books_ncl.py --dry-run [--csv-dir 資料夾]   # 試算，印候選、不寫資料庫（資料夾內檔名 YYYYMM.csv）
"""
import csv
import datetime as dt
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(HERE, 'lawyer_books_ncl.log')
DATASET_API = 'https://data.gov.tw/api/v2/rest/dataset/6730'
SCRAPER = 'lawyer_books_ncl'
TPE = dt.timezone(dt.timedelta(hours=8))
MIN_ROWS = 1500          # 一個月正常 3,000–6,000 筆；遠低於此＝檔案壞了，不記為處理完
REQUIRED = ('申請書名', '作者', '出版機構', '版次', '預訂出版日', '分類號', 'ISBN', '資料類型', '建議上架分類')
UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'}

# 筆名或名冊用異體字登記的作者 → 證號（都已核對過，見 migration 303 的 match_note）
ALIASES = {
    '呂秋遠': '96臺檢證字第7669號', '呂錦峯': '(82)臺檢證字第2489號',
    '蘭天': '(80)臺檢證字第1530號', '法老王': '101臺檢證字第9993號',
    '蘇兒真': '(88)臺檢證字第4276號', '蔡蔡': '101臺檢證字第9670號',
}
VARIANTS = str.maketrans('峯羣温敍啓裡臺', '峰群溫敘啟裏台')

ROLE_OK = r'總主筆|主筆|合編著|編著|合著|原著|主編|總編輯|總策[劃畫]|策[劃畫]|編輯|編撰|編寫|撰寫|撰文|撰稿|撰|口述|合編|增訂|修訂|著作|著|作|編|文'
ROLE_NO = r'翻譯|編譯|譯|插畫|插圖|繪圖|繪|圖|攝影|朗讀|審定|審訂|審校|校訂|校閱|監修|推薦|導讀|設計|配音|主講|演出|作曲'
# 分類號 58 開頭＝法律。沒有分類號時看書名有沒有這些字
LAW_WORDS = re.compile(
    r'法律|律師|訴訟|法院|法庭|法官|檢察|判決|裁判|民法|刑法|憲法|行政法|國際私法|法典|民事|刑事|公司法|證券交易法|稅法|商標|專利|著作權|智慧財產|'
    r'遺產|遺囑|繼承|信託|監護|離婚|親權|契約|合約|租賃|勞基法|勞動法|勞動事件|勞資|職場霸凌|性騷擾|'
    r'個資|法遵|洗錢|仲裁|強制執行|都更|都市更新|危老|公寓大廈|政府採購|營建法規|法務|國民法官|(?<!書)法學')
# 已經有別的分類號（建築、心理、社會…）時，要更明確的字才算
LAW_STRONG = re.compile(
    r'法律|律師|訴訟|法院|法庭|法官|判決|民法|刑法|稅法|公司法|商標|專利|著作權|智慧財產|遺產|繼承|'
    r'證券交易法|勞基法|勞動法|勞資|職場霸凌|合約|都更|都市更新|危老|公寓大廈|政府採購|營建法規|國民法官|法務|(?<!書)法學')
COLLECTION = re.compile(r'論文集|研討會|研究年報|作品集|專輯|特刊|年誌|彙編|六法|紀念集|祝壽|法規彙')
AGENCY = re.compile(r'檢察署|司法院|法務部|法院$|國史館|檔案局|[部會署局處]$')
MAX_AUTHORS = 6


def log(msg):
    line = f'[{dt.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}'
    try:
        print(line, flush=True)
    except (AttributeError, OSError):   # pythonw 沒有 stdout
        pass
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(line + '\n')


# ── 連線 ────────────────────────────────────────────────────────────────
def load_env():
    env = {k: os.environ[k] for k in ('SUPABASE_URL', 'SUPABASE_SERVICE_KEY') if k in os.environ}
    path = os.path.join(HERE, '.env')
    if os.path.exists(path):
        with open(path, encoding='utf-8-sig') as f:
            for ln in f:
                if '=' in ln and not ln.strip().startswith('#'):
                    k, v = ln.strip().split('=', 1)
                    env[k.strip()] = v.strip().strip('"')
    return env


def http(url, data=None, method='GET', headers=None, timeout=120, tries=3):
    for i in range(1, tries + 1):
        try:
            req = urllib.request.Request(url, data=data, method=method, headers=headers or UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if i == tries or (e.code < 500 and e.code not in (408, 429)):
                raise RuntimeError(f'HTTP {e.code} {e.read()[:200].decode("utf-8", "replace")}') from None
        except (urllib.error.URLError, TimeoutError, OSError):
            if i == tries:
                raise
        time.sleep(10 * i)


class Rest:
    def __init__(self, env):
        self.base = env['SUPABASE_URL'].strip().rstrip('/') + '/rest/v1/'
        key = env['SUPABASE_SERVICE_KEY'].strip()
        self.h = {'apikey': key, 'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'}

    def all(self, table, select, order, extra=''):
        """逐頁取完（PostgREST 一次最多 1,000 列，order 要含唯一鍵）"""
        out = []
        while True:
            q = f'{table}?select={select}&order={order}&limit=1000&offset={len(out)}{extra}'
            page = json.loads(http(self.base + q, headers=self.h))
            out += page
            if len(page) < 1000:
                return out

    def write(self, path, body, method='POST', prefer='return=minimal'):
        data = json.dumps(body, ensure_ascii=False).encode('utf-8')
        raw = http(self.base + path, data=data, method=method, headers={**self.h, 'Prefer': prefer})
        return json.loads(raw) if raw else None


# ── 來源 ────────────────────────────────────────────────────────────────
def list_months():
    """平臺清單 → {'202610': url}。年月看 resourceNotes（民國；有一筆漏寫「月」字），不看網址"""
    j = json.loads(http(DATASET_API))
    out = {}
    for d in j['result']['distribution']:
        m = re.search(r'(\d{3})\s*年\s*(\d{1,2})', d.get('resourceNotes') or d.get('resourceDescription') or '')
        if m and 1 <= int(m[2]) <= 12:
            out[f'{int(m[1]) + 1911}{int(m[2]):02d}'] = d['resourceDownloadUrl']
    if not out:
        raise RuntimeError('平臺清單讀不到任何月份（格式可能改了）')
    return out


def parse_csv(raw):
    rows = list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'), newline='')))
    missing = [c for c in REQUIRED if not rows or c not in rows[0]]
    if missing:
        raise RuntimeError(f'書目檔缺欄位：{"、".join(missing)}')
    if len(rows) < MIN_ROWS:
        raise RuntimeError(f'書目檔只有 {len(rows)} 筆，少於 {MIN_ROWS}')
    return rows


# ── 作者與書名 ──────────────────────────────────────────────────────────
def split_authors(text):
    """作者欄 → [(姓名, 括號註記)]，只留寫作者。例：「張麗瑱(橘子姐), 王冠瑋(律師瑋哥)著; 某某譯」"""
    out = []
    for seg in re.split(r'[;；]', text or ''):
        seg = seg.strip().rstrip('.。')
        if re.search(rf'({ROLE_NO})\s*$', seg):
            continue
        seg = re.sub(rf'\s*(等)?\s*(合)?({ROLE_OK})\s*$', '', seg)
        for part in re.split(r'[,，、]', seg):
            notes = re.findall(r'[(（]([^)）]*)[)）]', part)
            name = re.sub(r'[(（][^)）]*[)）]?', '', part)
            name = re.sub(r'\s+', '', name)
            name = re.sub(r'等$', '', name)
            titled = re.sub(r'(大?律師|博士|教授|老師)$', '', name)
            notes += [name[len(titled):]] if titled != name else []
            for n in [titled] + [re.sub(r'(大?律師|本名|[:：\s])', '', x) for x in notes]:
                if re.fullmatch(r'[\u3400-\u9fff\U00020000-\U0003ffff]{2,4}', n):
                    out.append((n, ' '.join(notes)))
    return list(dict.fromkeys(out))


def clean_title(t):
    t = re.split(r'\s*=\s*', (t or '').strip())[0]
    t = re.sub(r'\s*[:：]\s*', '：', t)
    t = re.sub(r',\s*(?=[\u3400-\u9fff])', '，', t).replace('?：', '？').replace('!：', '！')
    return re.sub(r'\s+', ' ', t).strip(' ：')


def title_key(t):
    """比對同一本書用：只看主標題，去掉冊次、版次與標點"""
    t = re.sub(r'[(（][^)）]*(冊|版|套|卷|輯)[^)）]*[)）]', '', t)
    t = re.split(r'：|──|—|:|－－|？|！', t)[0]
    return re.sub(r'[^\w]', '', t).translate(VARIANTS).lower()


def is_revised(ed):
    ed = (ed or '').strip()
    return bool(ed) and not re.search(r'初版|^第?[一ㄧ1]版|^first|^1st', ed, re.I)


def category_of(rec, is_law):
    if rec['建議上架分類'] == '兒童讀物':
        return '童書'
    if rec['建議上架分類'] == '小說':
        return '小說'
    return '法律專書' if is_law else '其他'


def months_apart(a, b):
    return abs((int(a[:4]) - int(b[:4])) * 12 + int(a[5:7]) - int(b[5:7]))


# ── 比對 ────────────────────────────────────────────────────────────────
class Matcher:
    def __init__(self, lawyers, books):
        self.by_name, self.by_lic = {}, {}
        for r in lawyers:
            # 停業或除名的律師也可能出書，但要當同名候選時只看現役，避免清單變長
            rec = (r['lic_no'], r['name'], r.get('office_normalized') or r.get('office') or '')
            self.by_lic[r['lic_no']] = rec
            if r.get('state_desc') == '正常':
                self.by_name.setdefault(r['name'].translate(VARIANTS), []).append(rec)
        self.known = {}
        self.seen = {}
        self.isbns = {(b['lic_no'], b['isbn']) for b in books if b.get('isbn')}
        self.recent = {}         # 證號 → [(書名, 出版社, 出版年月)]，用來認出「送 ISBN 後改了書名」的同一本書
        for b in books:
            if b['verify_status'] == 'confirmed':
                self.known.setdefault(b['lic_no'], b['lawyer_name'])
                names = self.by_name.setdefault(b['lawyer_name'].translate(VARIANTS), [])
                if b['lic_no'] not in [x[0] for x in names]:   # 已核對過但不在現役名冊（例：轉任法官）
                    names.append(self.by_lic.get(b['lic_no'], (b['lic_no'], b['lawyer_name'], '')))
            self.seen.setdefault((b['lic_no'], title_key(b['title'])), []).append(b['pub_ym'])
            if b['verify_status'] != 'rejected':
                self.recent.setdefault(b['lic_no'], []).append((b['title'], b.get('publisher') or '', b['pub_ym']))
        self.aliases = {k.translate(VARIANTS): v for k, v in ALIASES.items()}
        self.stats = {}

    def count(self, k):
        self.stats[k] = self.stats.get(k, 0) + 1

    def find(self, name):
        n = name.translate(VARIANTS)
        if n in self.aliases:
            lic = self.aliases[n]
            return [self.by_lic.get(lic, (lic, self.known.get(lic, name), ''))]
        return self.by_name.get(n, [])

    def rows_of(self, rec, ym):
        """一筆書目 → 0 到多列 lawyer_books（pending）"""
        if rec['資料類型'] != '圖書':
            return []
        if rec['建議上架分類'] in ('考試用書', '漫畫書'):
            return []
        title = clean_title(rec['申請書名'])
        if COLLECTION.search(title) or (AGENCY.search(rec['出版機構'] or '') and rec.get('出版機構類型') != '一般出版社'):
            return []
        authors = split_authors(rec['作者'])
        if len(authors) > MAX_AUTHORS:
            return []
        cls = (rec['分類號'] or '').strip()
        is_law = cls.startswith('58') or bool((LAW_STRONG if cls else LAW_WORDS).search(title))
        m = re.match(r'(\d{4})-(\d{2})', rec['預訂出版日'] or '')
        pub = f'{m[1]}-{m[2]}' if m and '01' <= m[2] <= '12' else f'{ym[:4]}-{ym[4:]}'
        isbn = re.sub(r'\D', '', rec['ISBN'] or '')
        out = []
        for name, note in authors:
            cands = self.find(name)
            if not cands:
                continue
            same_name = len(cands)
            known = [c for c in cands if c[0] in self.known]
            says = '律師' in note or re.search(re.escape(name) + r'(大)?律師', title) is not None
            is_law_here = is_law or bool(known and LAW_WORDS.search(title))
            if not (says or is_law_here):
                # 和法律無關的書（小說、散文）只有已核對過的律師才列，而且要排除同名與多人合輯
                if not known or same_name > 1 or len(authors) > 3:
                    self.count('同名但看不出和法律有關')
                    continue
            if known:
                cands = known      # 同名裡已有人出過書，先只問那一位
            for lic, reg_name, office in cands:
                key = (lic, title_key(title))
                if '全套' in rec['申請書名'] and any(k[0] == lic and k[1].startswith(key[1]) for k in self.seen):
                    self.count('整套書，已列分冊')
                    continue
                if (lic, isbn) in self.isbns or any(months_apart(pub, p) <= 12 for p in self.seen.get(key, [])):
                    self.count('清單已有')
                    continue
                self.seen.setdefault(key, []).append(pub)
                why = []
                if lic in self.known:
                    why.append('這位律師已有核對過的著作')
                if says:
                    why.append('作者欄寫明是律師')
                if is_law_here:
                    why.append('法律類書')
                # 出版社名稱寫法不一（圓神／圓神出版社），只比前兩個字
                twin = [t for t, pb, p in self.recent.get(lic, [])
                        if pb[:2] and pb[:2] == (rec['出版機構'] or '').strip()[:2] and months_apart(pub, p) <= 2]
                if twin:
                    why.append(f'可能和已有的《{twin[0][:24]}》是同一本，書名改過')
                why.append('名冊只有一位' if same_name == 1 else f'名冊有 {same_name} 位同名')
                out.append({
                    'lic_no': lic, 'lawyer_name': reg_name, 'title': title,
                    'author_text': re.sub(r'\s+', ' ', rec['作者']).strip()[:300],
                    'publisher': (rec['出版機構'] or '').strip() or None, 'pub_ym': pub,
                    'category': category_of(rec, is_law_here), 'is_revised': is_revised(rec['版次']),
                    'isbn': isbn if len(isbn) == 13 else None,
                    'source_url': f'https://search.books.com.tw/search/query/key/{isbn}/cat/all' if len(isbn) == 13 else None,
                    'origin': 'ncl', 'origin_ym': f'{ym[:4]}-{ym[4:]}',
                    'match_basis': 'name_only', 'match_note': '；'.join(why), 'verify_status': 'pending',
                    '_office': office,
                })
        return out


def load_matcher(rest):
    lawyers = rest.all('moj_lawyers', 'lic_no,name,office_normalized,state_desc', 'lic_no.asc')
    books = rest.all('lawyer_books', 'id,lic_no,lawyer_name,title,publisher,pub_ym,isbn,verify_status', 'id.asc')
    if len(lawyers) < 10000:
        raise RuntimeError(f'名冊只讀到 {len(lawyers)} 位，不正常')
    log(f'名冊 {len(lawyers)} 位、既有著作 {len(books)} 列')
    return Matcher(lawyers, books)


def process(matcher, ym, raw):
    recs = parse_csv(raw)
    out = []
    for rec in sorted(recs, key=lambda r: '全套' in (r['申請書名'] or '')):   # 整套的排最後，分冊先列
        out += matcher.rows_of(rec, ym)
    return len(recs), out


# ── 主程式 ──────────────────────────────────────────────────────────────
def prev_month(today):
    y, m = (today.year, today.month - 1) if today.month > 1 else (today.year - 1, 12)
    return f'{y}{m:02d}'


def dry_run(rest, csv_dir):
    matcher = load_matcher(rest)
    if csv_dir:
        src = {f[:6]: open(os.path.join(csv_dir, f), 'rb').read()
               for f in sorted(os.listdir(csv_dir)) if re.fullmatch(r'\d{6}\.csv', f)}
    else:
        src = {ym: http(u) for ym, u in sorted(list_months().items())}
    total = 0
    for ym, raw in src.items():
        n, rows = process(matcher, ym, raw)
        total += len(rows)
        print(f'== {ym}：{n} 筆書目，候選 {len(rows)} 列')
        for r in rows:
            print('  ' + ' | '.join([r['pub_ym'], r['title'][:40], r['author_text'][:40], r['publisher'] or '',
                                     r['lawyer_name'], r['_office'], r['match_note'], '改版' if r['is_revised'] else '']))
    print(f'合計 {total} 列；{matcher.stats}')


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    args = sys.argv[1:]
    rest = Rest(load_env())
    if '--dry-run' in args:
        dry_run(rest, args[args.index('--csv-dir') + 1] if '--csv-dir' in args else None)
        return 0

    want = prev_month(dt.datetime.now(TPE))
    done = {r['ym'] for r in rest.all('lawyer_book_batches', 'ym', 'ym.asc')}
    if want in done:
        log(f'[launcher] action=skip reason=已處理到 {want}')
        return None
    months = list_months()
    todo = [ym for ym in sorted(months) if ym not in done]
    if '--check' in args or not todo:
        log(f'[launcher] action=skip reason={"--check，待處理 " + ",".join(todo) if todo else f"{want} 還沒上架（平臺最新 {max(months)}）"}')
        return None

    log(f'開始：待處理 {",".join(todo)}')
    matcher = load_matcher(rest)
    for ym in todo:
        n, rows = process(matcher, ym, http(months[ym]))
        body = [{k: v for k, v in r.items() if not k.startswith('_')} for r in rows]
        if body:
            rest.write('lawyer_books?on_conflict=lic_no,title,pub_ym', body,
                       prefer='resolution=ignore-duplicates,return=minimal')
        # 寫完書才記月份：中途失敗時隔天整月重跑，靠唯一鍵與比對既有清單不會重複
        rest.write('lawyer_book_batches', {'ym': ym, 'rows_read': n, 'rows_added': len(body)})
        log(f'{ym}：書目 {n} 筆，新增待確認 {len(body)} 列')
    now = dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    rest.write(f'data_sources?scraper_name=eq.{SCRAPER}', {'last_scraped_at': now}, method='PATCH')
    log(f'未列入：{matcher.stats}')
    return 0


if __name__ == '__main__':
    try:
        rc = main()
    except Exception as e:  # noqa: BLE001 — 排程沒有畫面，任何錯都要留在 log
        log(f'❌ {type(e).__name__}: {str(e)[:300]}')
        rc = 1
    if rc is not None and (rc or '--dry-run' not in sys.argv):   # None＝略過，前面已記 action=skip
        log(f'[launcher] action=run run_rc={rc}')
    sys.exit(rc or 0)
