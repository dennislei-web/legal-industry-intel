#!/usr/bin/env python3
"""法扶標註抽取（judgment_stats.extract_lawyers_laf，mig 326）的小測試。

  python test_laf_extract.py        # 不需要 pytest、不連資料庫；全部通過印 OK，否則 exit 1
  pytest test_laf_extract.py        # 也可以

當事人欄的版式取自 2025-06 月包實際出現的寫法，姓名一律換成虛構的。
"""
import os
import sys

os.environ.setdefault('SUPABASE_URL', 'http://localhost')
os.environ.setdefault('SUPABASE_SERVICE_KEY', 'x')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from judgment_stats import extract_lawyers, extract_lawyers_laf  # noqa: E402

# (說明, 當事人欄文字, 預期律師名單, 預期帶法扶標註者)
CASES = [
    ('寫法一 法扶律師（全形括號）',
     '被　　　告　甲○○\n選任辯護人　趙一明律師（法扶律師）\n',
     ['趙一明'], {'趙一明'}),
    ('寫法二 法律扶助律師（半形括號）',
     '被      告  甲○○\n選任辯護人  錢二華律師(法律扶助律師)\n',
     ['錢二華'], {'錢二華'}),
    ('寫法三 法律扶助',
     '原      告  乙○○\n訴訟代理人  孫三律師（法律扶助）\n',
     ['孫三'], {'孫三'}),
    ('寫法四 法扶',
     '原      告  乙○○\n訴訟代理人  李四維律師(法扶)\n',
     ['李四維'], {'李四維'}),
    ('寫法五 扶助律師',
     '聲  請  人  丙○○\n代  理  人  周五律師（扶助律師）\n',
     ['周五'], {'周五'}),
    ('寫法六 法律扶助基金會指派',
     '上  訴  人  丁○○\n訴訟代理人  吳六奇律師（法律扶助基金會指派）\n',
     ['吳六奇'], {'吳六奇'}),
    ('括號內有其他字',
     '被      告  甲○○\n選任辯護人  鄭七律師（法扶律師，嗣經終止委任）\n',
     ['鄭七'], {'鄭七'}),
    ('括號內有空白、右括號缺',
     '被      告  甲○○\n選任辯護人  王八德律師（法 扶 律 師\n',
     ['王八德'], {'王八德'}),
    ('同行多位，只有一位是法扶',
     '被      告  甲○○\n選任辯護人  馮九律師（法扶律師）　陳十全律師\n',
     ['馮九', '陳十全'], {'馮九'}),
    ('同行多位，法扶在後面那位',
     '被      告  甲○○\n選任辯護人  陳十全律師　馮九律師(法扶律師)\n',
     ['陳十全', '馮九'], {'馮九'}),
    ('續行縮排，各自標',
     '原      告  乙○○\n訴訟代理人  褚一律師\n            衛二安律師（法扶律師）\n            蔣三律師（兼送達代收人）\n被      告  戊○○\n',
     ['褚一', '衛二安', '蔣三'], {'衛二安'}),
    ('兩造各有律師，只有一造是法扶',
     '原      告  乙○○\n訴訟代理人  沈四律師(法律扶助)\n被      告  己公司\n法定代理人  庚○○\n訴訟代理人  韓五律師\n',
     ['沈四', '韓五'], {'沈四'}),
    ('括號自己佔一行，掛給上一行最後一位',
     '被      告  甲○○\n選任辯護人  楊六律師\n            （法扶律師）\n',
     ['楊六'], {'楊六'}),
    ('註記寫在姓名前面、佔掉標籤欄',
     '原      告  乙○○\n訴訟代理人  \n(法扶律師)  朱七律師\n被      告  辛○○\n',
     ['朱七'], {'朱七'}),
    ('前一位的括號不能算到下一位頭上',
     '被      告  甲○○\n選任辯護人  秦八律師（兼送達代收人）　尤九律師\n',
     ['秦八', '尤九'], set()),
    ('指定辯護不算',
     '被      告  甲○○\n指定辯護人  許十律師（義務辯護）\n',
     ['許十'], set()),
    ('公設辯護人不算',
     '被      告  甲○○\n指定辯護人  本院公設辯護人何一\n',
     [], set()),
    ('義務辯護律師不算',
     '被      告  甲○○\n指定辯護人  呂二律師（義務辯護律師）\n',
     ['呂二'], set()),
    ('一般委任沒有註記',
     '原      告  乙○○\n訴訟代理人  施三律師\n',
     ['施三'], set()),
    ('同一人出現兩次，一次有標就算',
     '上  訴  人  甲○○\n選任辯護人  張四律師\n上  訴  人  壬○○\n選任辯護人  張四律師（法扶律師）\n',
     ['張四'], {'張四'}),
    # 以下三種是「整位律師本來就抽不到」的寫法（姓名和律師之間夾了字）：名單與標註都應為空，
    # 重點是不能冒出「法扶」「扶助」之類的假名
    ('姓名後直接接法扶律師（高雄、臺南常見）',
     '被      告  甲○○\n選任辯護人  孔五法扶律師\n',
     [], set()),
    ('括號夾在姓名和律師之間',
     '被      告  甲○○\n選任辯護人  曹六（法扶）律師\n',
     [], set()),
    ('基金會指派寫在姓名前',
     '原      告  乙○○\n訴訟代理人  財團法人法律扶助基金會指派嚴七律師\n',
     [], set()),
]


def check(desc, text, names, laf):
    got_names, got_laf = extract_lawyers_laf(text)
    assert got_names == names, f'{desc}：名單 {got_names}，預期 {names}'
    assert got_laf == laf, f'{desc}：法扶 {got_laf}，預期 {laf}'
    assert extract_lawyers(text) == names, f'{desc}：extract_lawyers 與 extract_lawyers_laf 名單不同'
    assert not [n for n in got_names if '法扶' in n or '扶助' in n], f'{desc}：冒出假名 {got_names}'


def test_laf_extract():
    for case in CASES:
        check(*case)


if __name__ == '__main__':
    bad = 0
    for case in CASES:
        try:
            check(*case)
        except AssertionError as e:
            bad += 1
            print('FAIL', e)
    print(f'{len(CASES) - bad}/{len(CASES)} 通過' + ('' if bad else '　OK'))
    sys.exit(1 if bad else 0)
