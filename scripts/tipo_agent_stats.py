# -*- coding: utf-8 -*-
"""TIPO 代理人件數聚合＋名簿 join＋上傳 Supabase

輸入：scripts/.tipo_agents_work/{dataset}_{yr}.jsonl（tipo_agent_fetch.py 產出）
聚合：
  tipo_agent_stats：kind(tm|pt) × agent_name × year_tw → cases
                    ＋名簿 join（firm/identity，現任名簿口徑）
                    ＋is_lawyer（名簿身分為律師，或姓名＋事務所皆與 moj_lawyers 相符）
  tipo_firm_stats ：kind × firm × year_tw → cases（僅名簿可歸戶者）＋agents_n
kind 對應：tm = TmarkAppl；pt = PatentPub(發明) + PatentRightsM(新型) + PatentRightsD(設計)
年份：資料夾年 = 申請案號前三碼（民國申請年）

用法：
  python tipo_agent_stats.py build           # 只聚合、印摘要（不上傳）
  python tipo_agent_stats.py upload          # 聚合＋整表重建上傳
  python tipo_agent_stats.py retag --dry-run # 只用 DB 現有列重算 is_lawyer，印差異不寫入
  python tipo_agent_stats.py retag           # 同上並寫回（不需 .tipo_agents_work 原始檔）

只有姓名相同、事務所不符者不標律師，列進 scripts/_tipo_same_name.csv（未入 git）供人工確認；
確認是本人後加進 CONFIRMED_LAWYERS，再跑一次 retag。
"""
import os
import re
import sys
import json
import csv
import io
import requests
from collections import defaultdict

sys.stdout.reconfigure(line_buffering=True, encoding='utf-8')
from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env'))
SUPABASE_URL = os.environ['SUPABASE_URL'].strip()
SERVICE_KEY = os.environ['SUPABASE_SERVICE_KEY'].strip()
HB = {'apikey': SERVICE_KEY, 'Authorization': f'Bearer {SERVICE_KEY}'}

WORK_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.tipo_agents_work')
KIND_MAP = {'TmarkAppl': 'tm', 'PatentPub': 'pt', 'PatentRightsM': 'pt', 'PatentRightsD': 'pt'}
ROSTER_TM = 'https://tiponet.tipo.gov.tw/datagov/tm/121-106-001.csv'   # 商標代理人登錄名簿
ROSTER_PT = 'https://tiponet.tipo.gov.tw/datagov/pt/069-104-001.csv'   # 專利案件代理人
SAME_NAME_CSV = os.path.join(os.path.dirname(os.path.abspath(__file__)), '_tipo_same_name.csv')

# 人工確認為律師本人、但兩邊登記的事務所不同者：(姓名, TIPO 事務所) → 律師證號
CONFIRMED_LAWYERS = {
    # 智慧財產法院 101 年度行商更(一)字第 5 號：列名訴訟代理人，判決稱該方代理人屬聖島事務所
    ('楊祺雄', '聖島國際專利商標聯合事務所'): '(79)臺檢證字第1129號',
    # 2026-12-25 人工確認：兩邊事務所字號相同，且名冊上只有一位同名律師
    ('李世章', '連邦國際專利商標事務所'): '(80)臺檢證字第1669號',   # 名冊：連邦法律事務所
    ('彭國洋', '連邦國際專利商標事務所'): '101臺檢證字第9718號',   # 名冊：連邦法律事務所
    ('李保祿', '亞太國際專利商標事務所'): '(80)臺檢證字第1543號',   # 名冊：亞太國際商務法律事務所
    ('楊益松', '鉅霆國際專利事務所'): '(82)臺檢證字第2329號',   # 名冊：鉅霆法律事務所
    ('謝煒勇', '全泰國際專利商標事務所'): '100臺檢證字第9153號',   # 名冊：全泰國際法律事務所
    ('何崇民', '源道專利商標事務所'): '92臺檢證字第5952號',   # 名冊：源道聯合法律事務所
    ('張宇樞', '德鼎樞紐國際智慧財產事務所'): '(83)臺檢證字第2676號',   # 名冊：德鼎樞紐法律事務所
    ('李政憲', '勤律專利商標法律事務所'): '94臺檢證字第6688號',   # 名冊：勤律法律事務所
    ('蔡坤旺', '法瑪國際專利法律事務所'): '(81)臺檢證字第1973號',   # 名冊：法瑪法律事務所
    ('陳文郎', '聖島國際專利商標聯合事務所'): '(68)臺證字第2175號',   # 名冊：聖島國際法律事務所
    ('劉緒倫', '德律國際專利商標法律事務所'): '(73)臺檢證字第0363號',   # 名冊：德律聯合法律事務所
}


def norm_firm(s):
    """事務所比對用：去空白、臺→台、「事務所」後面的分所字樣（有無括號皆可）併回本所"""
    s = re.sub(r'\s+', '', s or '').replace('臺', '台')
    return re.sub(r'(?<=事務所).*分所[）)]?$', '', s)


def fetch_all(path, order):
    """PostgREST 分頁讀全表（每頁 1000 列）"""
    out = []
    while True:
        r = requests.get(f'{SUPABASE_URL}/rest/v1/{path}&order={order}&offset={len(out)}&limit=1000',
                         headers=HB, timeout=120)
        r.raise_for_status()
        page = r.json()
        out.extend(page)
        if len(page) < 1000:
            return out


def load_moj_lawyers():
    """律師名冊：姓名 → [(證號, 事務所)]；只收狀態正常且未除名者"""
    m = defaultdict(list)
    for r in fetch_all('moj_lawyers?select=lic_no,name,office_normalized'
                       '&state_desc=eq.正常&deregistered_at=is.null', 'lic_no'):
        m[r['name'].strip()].append((r['lic_no'], r['office_normalized'] or ''))
    if len(m) < 10000:   # 名冊約 1.4 萬人；讀不完整時寧可中止，也不要把既有標籤洗掉
        sys.exit(f'律師名冊只讀到 {len(m)} 個姓名，疑似不完整，中止')
    return m


def is_lawyer_agent(name, firm, identity, moj):
    """名簿身分為律師、人工確認過，或姓名＋事務所皆與律師名冊相符。只有同名不算。"""
    if identity == '律師' or (name, firm) in CONFIRMED_LAWYERS:
        return True
    return bool(firm) and any(norm_firm(o) == norm_firm(firm) for _, o in moj.get(name, []))


def write_same_name(rows, moj):
    """只有同名的代理人清單（依總件數排序），供人工確認是否本人"""
    agg = defaultdict(int)
    for r in rows:
        if not r['is_lawyer'] and r['agent_name'] in moj:
            agg[(r['kind'], r['agent_name'], r['firm'] or '', r['identity'] or '名簿外')] += r['cases']
    with open(SAME_NAME_CSV, 'w', encoding='utf-8-sig', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['類別', '姓名', 'TIPO 事務所', 'TIPO 身分', '總件數', '名冊同名律師（證號／事務所）'])
        for (kind, name, firm, identity), n in sorted(agg.items(), key=lambda x: -x[1]):
            w.writerow(['商標' if kind == 'tm' else '專利', name, firm, identity, n,
                        '；'.join(f'{lic}／{o or "未提供"}' for lic, o in moj[name])])
    print(f'只有同名、未標律師：{len(agg)} 列 → {SAME_NAME_CSV}')


def load_rosters():
    """名簿 join 表：kind → name → (identity, firm)；同名多筆取件數歸戶不了就標 ambiguous"""
    out = {}
    for kind, url, name_col, firm_col, id_col in [
        ('tm', ROSTER_TM, '姓名', '執業處所名稱', '身分種類'),
        ('pt', ROSTER_PT, '姓名', '事務所名稱', '身份種類'),
    ]:
        r = requests.get(url, timeout=120)
        r.raise_for_status()
        rows = list(csv.DictReader(io.StringIO(r.content.decode('utf-8-sig'))))
        m = defaultdict(list)
        for row in rows:
            firm = (row[firm_col] or '').strip()
            if firm == '無':   # 名簿佔位值（未填執業處所），不可當事務所歸戶
                firm = ''
            m[row[name_col].strip()].append((row[id_col].strip(), firm))
        out[kind] = m
        print(f'名簿 {kind}: {len(rows)} 筆 / {len(m)} 唯一姓名')
    return out


def build():
    agg = defaultdict(int)          # (kind, name, yr) -> cases
    coverage = defaultdict(lambda: [0, 0])  # (kind, yr) -> [有代理案, 總案]
    for fn in sorted(os.listdir(WORK_DIR)):
        m = re.match(r'([A-Za-z]+)_(\d{3})\.jsonl$', fn)
        if not m:
            continue
        ds, yr = m.group(1), int(m.group(2))
        kind = KIND_MAP.get(ds)
        if not kind:
            continue
        with open(os.path.join(WORK_DIR, fn), encoding='utf-8') as fh:
            for line in fh:
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                cov = coverage[(kind, yr)]
                cov[1] += 1
                if row['agents']:
                    cov[0] += 1
                    seen = set()
                    for name, _addr in row['agents']:
                        if name not in seen:   # 同案同名只記一次
                            seen.add(name)
                            agg[(kind, name, yr)] += 1
    print('--- 覆蓋率（有代理案/總案）---')
    for (kind, yr), (a, b) in sorted(coverage.items()):
        print(f'  {kind} {yr}: {a:,}/{b:,} ({a/b*100:.0f}%)' if b else f'  {kind} {yr}: 0')

    rosters = load_rosters()
    moj = load_moj_lawyers()

    # 名簿姓名含 '?'：TIPO 匯出碰到罕用/異體字（如「啓」U+5553）會替換成半形問號，
    # 導致與申請案端姓名 join 落空。把 '?' 當萬用字元回貼：在申請案端姓名中
    # 唯一匹配才歸戶，多重匹配視為歧義不歸戶（避免錯併同名不同人）。
    agg_names = defaultdict(set)
    for (kind, name, _yr) in agg:
        agg_names[kind].add(name)
    for kind, m in rosters.items():
        for wname in [n for n in m if '?' in n]:
            pat = re.compile('^' + re.escape(wname).replace(r'\?', '.') + '$')
            hits = [n for n in agg_names[kind] if '?' not in n and n not in m and pat.match(n)]
            if len(hits) == 1:
                m[hits[0]] = m[wname]
                print(f'  名簿?回貼 {kind}: {wname} → {hits[0]}')
            elif len(hits) > 1:
                print(f'  名簿?歧義 {kind}: {wname} → {hits}（不歸戶）')

    agent_rows = []
    firm_agg = defaultdict(lambda: [0, set()])   # (kind, firm, yr) -> [cases, {agents}]
    for (kind, name, yr), n in agg.items():
        entries = rosters[kind].get(name, [])
        identity = entries[0][0] if len(entries) == 1 else (entries[0][0] if entries and all(e[0] == entries[0][0] for e in entries) else None)
        firm = entries[0][1] if len(entries) == 1 else None
        agent_rows.append({
            'kind': kind, 'agent_name': name, 'year_tw': yr, 'cases': n,
            'firm': firm or None, 'identity': identity,
            'is_lawyer': is_lawyer_agent(name, firm, identity, moj),
        })
        if firm:
            fa = firm_agg[(kind, firm, yr)]
            fa[0] += n
            fa[1].add(name)
    firm_rows = [{'kind': k, 'firm': f, 'year_tw': y, 'cases': v[0], 'agents_n': len(v[1])}
                 for (k, f, y), v in firm_agg.items()]
    print(f'agent rows: {len(agent_rows):,}  firm rows: {len(firm_rows):,}')
    write_same_name(agent_rows, moj)

    # 摘要：114 商標 TOP10 代理人 / 事務所
    top = sorted([r for r in agent_rows if r['kind'] == 'tm' and r['year_tw'] == 114], key=lambda r: -r['cases'])[:10]
    print('--- 114 商標代理 TOP10 ---')
    for r in top:
        print(f'  {r["agent_name"]}（{r["identity"] or "名簿外"}／{r["firm"] or "-"}）: {r["cases"]:,}')
    return agent_rows, firm_rows


def upload(agent_rows, firm_rows):
    for table, rows in [('tipo_agent_stats', agent_rows), ('tipo_firm_stats', firm_rows)]:
        r = requests.delete(f'{SUPABASE_URL}/rest/v1/{table}?id=gte.0', headers=HB, timeout=300)
        print(f'{table} 清空: {r.status_code}')
        for i in range(0, len(rows), 3000):
            chunk = rows[i:i + 3000]
            r = requests.post(f'{SUPABASE_URL}/rest/v1/{table}', headers={**HB, 'Content-Type': 'application/json', 'Prefer': 'return=minimal'}, json=chunk, timeout=300)
            if r.status_code not in (200, 201):
                print(f'{table} 批次 {i} 失敗: {r.status_code} {r.text[:200]}')
                sys.exit(1)
        print(f'{table} 上傳 {len(rows):,} 列完成')


def retag(dry_run):
    """用 DB 現有列重算 is_lawyer，只 PATCH 有變動的列"""
    moj = load_moj_lawyers()
    rows = fetch_all('tipo_agent_stats?select=id,kind,agent_name,firm,identity,cases,is_lawyer', 'id')
    changed = {True: [], False: []}
    for r in rows:
        want = is_lawyer_agent(r['agent_name'], r['firm'], r['identity'], moj)
        if want != r['is_lawyer']:
            changed[want].append(r)
            r['is_lawyer'] = want
    for want, rs in changed.items():
        people = sorted({(r['agent_name'], r['firm'] or '') for r in rs})
        print(f'is_lawyer → {want}: {len(rs)} 列 / {len(people)} 人')
        for name, firm in people:
            print(f'  {name}（{firm or "-"}）')
        if dry_run:
            continue
        ids = [str(r['id']) for r in rs]
        for i in range(0, len(ids), 200):
            r = requests.patch(f'{SUPABASE_URL}/rest/v1/tipo_agent_stats?id=in.({",".join(ids[i:i + 200])})',
                               headers={**HB, 'Content-Type': 'application/json', 'Prefer': 'return=minimal'},
                               json={'is_lawyer': want}, timeout=120)
            r.raise_for_status()
    write_same_name(rows, moj)
    print('dry-run，未寫入' if dry_run else '已寫入')


if __name__ == '__main__':
    mode = sys.argv[1] if len(sys.argv) > 1 else 'build'
    if mode == 'retag':
        retag('--dry-run' in sys.argv)
        sys.exit()
    a, f = build()
    if mode == 'upload':
        upload(a, f)
