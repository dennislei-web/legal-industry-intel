#!/usr/bin/env python3
"""法扶標註（mig 326）的月包驗證：只讀月包、不寫資料庫。

  python laf_validate.py 202506              # 月包要先在 WORK_DIR（沒有就下載＋解壓）
  python laf_validate.py 202506 --staff      # 另讀名冊（唯讀）算法扶基金會專職律師的標註覆蓋率
  python laf_validate.py 202506 --missed 40  # 列出當事人欄有「法扶／扶助」但沒掛到任何律師的行
  python laf_validate.py 202506 --added 100  # 列出夾字寫法改寫後新增的名字（件數多的在前）與一行原文

印出：
  1. 與「不做夾字改寫」的舊抽取逐份比對：舊名單的人不能少、不能改名（應為 0）；
     新增的署名（李三法扶律師、何四（法扶律師）這類原本整位抽不到的）列出件數與占比
  2. 假名檢查：抽到的名字裡有沒有含「法扶／扶助」的
  3. 各案類的法扶署名件數與占比
  4. 地院刑事、當事人欄有「選任辯護人」的裁判書中，帶法扶標註的比例
     （官方對照：2025 年地院刑事「選任律師辯護-法律扶助」占選任律師被告人次 24.8%；
       單位不同——這裡是裁判書、官方是終結被告人次，而且裁定也算，只能看量級）
  5. --staff：登錄單位以「法律扶助基金會」「財團法人法律扶助基金會」開頭的律師，署名帶標註的比例
"""
import os
import re
import sys
import json
from collections import defaultdict

import requests
import urllib3

import judgment_stats as js

urllib3.disable_warnings()
RE_LAF_WORD = re.compile(r'法\s*扶|扶\s*助')


def old_extract_lawyers(jfull):
    """改版前的 extract_lawyers（沒有 _norm_laf_line 夾字改寫；原樣留在這裡當對照）"""
    names = []

    def add(seg):
        for m in js.RE_NAME_LAWYER.finditer(seg):
            n = re.sub(r'[\s　]', '', m.group(1))
            if 2 <= len(n) <= 4 and not js.RE_BAD_NAME.search(n) and n not in names:
                names.append(n)

    in_block = False
    for line in jfull[:4000].splitlines():
        flat = re.sub(r'[\s　]', '', line)
        if not flat:
            continue
        has_role = any(k in flat for k in js.LAWYER_ROLES)
        bare_agent = (not has_role and '代理人' in flat
                      and '法定代理人' not in flat and '送達代收' not in flat)
        if has_role or bare_agent:
            last = None
            for m in js.RE_ROLE_TOKEN.finditer(line):
                last = m
            add(line[last.end():] if last else line)
            in_block = True
        elif in_block:
            stripped = re.sub(r'[（(][^）)]*[）)]?', '', line)
            leftover = re.sub(r'[\s　]', '', js.RE_NAME_LAWYER.sub('', stripped))
            if js.RE_NAME_LAWYER.search(stripped) and not leftover:
                add(stripped)
            else:
                in_block = False
    return names


def staff_names():
    """法扶基金會專職律師（名冊登錄單位開頭判定；同名者剔除）"""
    rows = []
    for pat in ('法律扶助基金會*', '財團法人法律扶助基金會*'):
        r = requests.get(f'{js.SUPABASE_URL}/rest/v1/lawyers_with_stats',
                         params={'select': 'name,firm_name,name_ambiguous', 'firm_name': f'like.{pat}'},
                         headers=js.HEADERS_SB, timeout=60, verify=False)
        r.raise_for_status()
        rows += r.json()
    return {x['name'] for x in rows if not x['name_ambiguous']}


def main():
    ym = sys.argv[1]
    n_missed = int(sys.argv[sys.argv.index('--missed') + 1]) if '--missed' in sys.argv else 0
    n_added = int(sys.argv[sys.argv.index('--added') + 1]) if '--added' in sys.argv else 0
    staff = staff_names() if '--staff' in sys.argv else set()
    js.download(ym)
    root_dir = js.extract_month(ym)

    n_docs = n_diff = n_lost = n_old = 0
    added = defaultdict(int)     # 新增的名字 → 件數
    added_line = {}
    bad_names = defaultdict(int)
    tot = defaultdict(int)       # cat → 律師署名件數
    laf_n = defaultdict(int)     # cat → 其中法扶
    dc_sel = dc_sel_laf = 0      # 地院刑事＋選任辯護人：裁判書數／帶法扶
    st_tot = defaultdict(int)
    st_laf = defaultdict(int)
    missed = []
    n_missed_docs = 0
    for root, _d, files in os.walk(root_dir):
        for fn in files:
            if not fn.endswith('.json'):
                continue
            try:
                with open(os.path.join(root, fn), encoding='utf-8-sig') as f:
                    doc = json.load(f)
            except (json.JSONDecodeError, OSError):
                continue
            jfull = doc.get('JFULL') or ''
            if not jfull:
                continue
            n_docs += 1
            names, laf = js.extract_lawyers_laf(jfull)
            old = old_extract_lawyers(jfull)
            n_old += len(old)
            if names != old:
                n_diff += 1
                if [n for n in names if n in old] != old:
                    n_lost += 1
                for n in names:
                    if n not in old:
                        added[n] += 1
                        if n not in added_line:
                            added_line[n] = next((ln.strip()[:60] for ln in jfull[:4000].splitlines()
                                                  if n in re.sub(r'[\s　]', '', ln) and '扶' in ln), '')
            for n in names:
                if RE_LAF_WORD.search(n):
                    bad_names[n] += 1
            head_c = js.RE_WS.sub('', jfull[:60])
            mc = js.RE_COURT.search(head_c)
            court = js.normalize_court(mc.group(1)) if mc else '未知法院'
            cat = js.classify(head_c, (doc.get('JCASE') or '').strip(), doc.get('JID') or '')
            for n in names:
                tot[cat] += 1
                if n in laf:
                    laf_n[cat] += 1
                if n in staff:
                    key = '最高法院' if court.startswith('最高') else cat
                    st_tot[key] += 1
                    if n in laf:
                        st_laf[key] += 1
            # 當事人欄（主文之前）
            cut = re.search(r'\n\s*主\s*文', jfull[:4000])
            party = jfull[:cut.start()] if cut else jfull[:1500]
            if cat == '刑事' and court.endswith('地方法院') and re.search(r'選\s*任\s*辯\s*護\s*人', party) and names:
                dc_sel += 1
                if laf:
                    dc_sel_laf += 1
            if not laf and RE_LAF_WORD.search(party):
                n_missed_docs += 1
                if len(missed) < n_missed:
                    for line in party.splitlines():
                        if RE_LAF_WORD.search(line):
                            missed.append(f'{doc.get("JID")}｜{line.strip()[:70]}')
                            break

    print(f'{ym}：{n_docs} 份裁判書')
    n_add = sum(added.values())
    print(f'1. 舊名單的人少了或改了名的裁判書：{n_lost}（應為 0）')
    print(f'   夾字改寫後新增署名：{n_add} 件、{len(added)} 個名字、{n_diff} 份裁判書'
          f'（占改寫前律師署名 {n_old} 件的 {n_add * 100 / max(n_old, 1):.2f}%）')
    for n in sorted(added, key=lambda x: -added[x])[:n_added]:
        print(f'   + {n} {added[n]}｜{added_line[n]}')
    print(f'2. 含「法扶／扶助」的假名：{dict(bad_names) or 0}（應為 0）')
    print('3. 各案類法扶署名')
    for cat in sorted(tot, key=lambda c: -tot[c]):
        print(f'   {cat}：{laf_n[cat]:>6} / {tot[cat]:>7}（{laf_n[cat] * 100 / tot[cat]:.1f}%）')
    a, b = sum(laf_n.values()), sum(tot.values())
    print(f'   合計：{a} / {b}（{a * 100 / max(b, 1):.1f}%）')
    print(f'4. 地院刑事、有選任辯護人且抽得到律師的裁判書：{dc_sel_laf} / {dc_sel}'
          f'（{dc_sel_laf * 100 / max(dc_sel, 1):.1f}%；官方 2025 年被告人次口徑 24.8%）')
    print(f'   當事人欄有「法扶／扶助」字樣、卻沒有任何律師被標到的裁判書：{n_missed_docs}')
    if staff:
        print(f'5. 法扶基金會專職律師 {len(staff)} 位（名冊姓名唯一者）的署名')
        for k in sorted(st_tot, key=lambda c: -st_tot[c]):
            print(f'   {k}：{st_laf[k]} / {st_tot[k]}（{st_laf[k] * 100 / st_tot[k]:.0f}%）')
        a, b = sum(st_laf.values()), sum(st_tot.values())
        print(f'   合計：{a} / {b}（{a * 100 / max(b, 1):.0f}%；先前 FJUD 抽樣約七成）')
    for line in missed:
        print('   ·', line)


if __name__ == '__main__':
    main()
