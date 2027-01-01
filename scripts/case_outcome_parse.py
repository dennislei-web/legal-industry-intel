"""
案件結果：把辨識出的判決書、裁定、處分書文字讀成結構化的結果（純函式：不連網、不讀寫檔案、不印東西）。

輸入的文字裡，已知的人名先換成記號（sync_case_outcomes.tokenize_names）：
  〔我方〕＝CRM 的當事人、〔對造〕＝CRM 的對造、〔本所律師〕＝本案的本所律師。
這裡再把記號換成私用區的單字（W、T、L），主文裡的「原告」「被告」「聲請人」…也照表頭換成 W／T，
之後所有規則都用「我方／對造」來寫，不必管我方在這件是原告還是被告。

口徑（2026-12-11 與主持律師定案，詳見 docs/案件結果.md）：
  - 我方的請求被准＝勝、被駁回＝敗；對造的請求被駁回＝勝、被准＝敗；金錢一部准＝一部（比例＝判准／請求，
    讀不到請求金額時用訴訟費用負擔比例）；親權歸我方＝勝、歸對造＝敗、共同＝一部；整件：全勝＝勝、全敗＝敗、其他＝一部
  - 上訴駁回：維持原審（有原審就照抄原審結果；沒有就我方上訴＝敗、對造上訴＝勝）；廢棄改判：照改判的主文重讀
  - 刑事辯護分級：偵查＝不起訴／緩起訴／起訴（含聲請簡易判決處刑）；審判＝無罪類（無罪、免訴、不受理）／有罪緩刑（含免刑）／
    有罪可易科（六個月以下得易科、拘役、罰金）／有罪入監；多個罪名取最差的一級、另標「一部無罪」。
    換成勝敗：無罪類、不起訴＝勝，緩起訴、有罪緩刑、有罪可易科＝一部，有罪入監、起訴＝敗
  - 刑事告訴（我方是被害人）：起訴、有罪＝勝；緩起訴＝一部；不起訴、無罪＝敗
"""
import re
from datetime import date

PARSER_VERSION = "1.3"         # 2026-12-15 加案由判我方（只影響原本卡在認不出我方的刑事案，沒升版、另外重跑那些案）；1.3（2026-12-11）：檔名像法院文件、內容其實是書狀的不當結果；民事只有裁定時也讀裁定（docs_to_read）
W, T, L = "", "", ""          # 我方、對造、本所律師
RW, RT = "", ""                       # 從身分詞換來的我方、對造（後面緊接著名字記號時以名字為準）
SIDE = {W: "我方", T: "對造"}
OPP = {W: T, T: W}

FW = str.maketrans("０１２３４５６７８９，．：；（）", "0123456789,.:;()")
# 辨識偶爾吐出簡體字（「驳回」「诉讼费用」）：只換法院文書裡不會出現的簡體字；「余」「于」「后」是正體也用的字，不換
S2T = str.maketrans("驳诉请费负担应给赔偿罚缓处决离权义务养会认确销废弃审发还讼钱万亿无监护单独报协议调书执强时间劳动资产继续贷买卖损伤过实达规条项内争纠纷补违约债号关记录证据检释场赁车让购价额计华伟丽国东陈刘杨黄张吴赵郑谢许苏吕蒋邓钟罗韩冯卢贺龙凤宁伦荣庆爱涛辉军静凯锦铭鸿骏鹏宾进汉兰纬维红绿莲萧孙马陆顾汤讯赠遗亲抚妇儿财诈窃盗伪吓杀驾驶测验",
                    "駁訴請費負擔應給賠償罰緩處決離權義務養會認確銷廢棄審發還訟錢萬億無監護單獨報協議調書執強時間勞動資產繼續貸買賣損傷過實達規條項內爭糾紛補違約債號關記錄證據檢釋場賃車讓購價額計華偉麗國東陳劉楊黃張吳趙鄭謝許蘇呂蔣鄧鍾羅韓馮盧賀龍鳳寧倫榮慶愛濤輝軍靜凱錦銘鴻駿鵬賓進漢蘭緯維紅綠蓮蕭孫馬陸顧湯訊贈遺親撫婦兒財詐竊盜偽嚇殺駕駛測驗")

# ─────────────────────────────── 數字 ───────────────────────────────
CN_NUM = {"零": 0, "〇": 0, "一": 1, "壹": 1, "二": 2, "貳": 2, "兩": 2, "三": 3, "參": 3, "叁": 3, "四": 4, "肆": 4,
          "五": 5, "伍": 5, "六": 6, "陸": 6, "七": 7, "柒": 7, "八": 8, "捌": 8, "九": 9, "玖": 9}
CN_UNIT = {"十": 10, "拾": 10, "百": 100, "佰": 100, "千": 1000, "仟": 1000}
CN_BIG = {"萬": 10 ** 4, "億": 10 ** 8}
NUM_CH = "0-9,.〇零一二兩三四五六七八九十百千萬億壹貳參叁肆伍陸柒捌玖拾佰仟"
MONEY_RE = re.compile(r"(?:新[臺台]幣)?(?:\(下同\))?([" + NUM_CH + r"]+)元")


def to_int(s):
    """「肆拾萬」「242萬3837」「1,850,000」「壹佰柒拾陸萬壹仟零伍拾伍」→ 整數；看不懂回 None。"""
    s = re.sub(r"(?<=\d)[,](?=\d{3})", "", s or "")
    s = re.sub(r"(?<=\d)\.(?=\d{3}(?!\d))", "", s)
    if not s or "." in s or "," in s:
        return None
    total = section = 0
    num = None
    i = 0
    while i < len(s):
        ch = s[i]
        if ch.isdigit():
            j = i
            while j < len(s) and s[j].isdigit():
                j += 1
            num = int(s[i:j])
            i = j
            continue
        if ch in CN_NUM:
            num = CN_NUM[ch]
        elif ch in CN_UNIT:
            section += (1 if num is None else num) * CN_UNIT[ch]
            num = None
        elif ch in CN_BIG:
            section += num or 0
            total += section * CN_BIG[ch]
            section, num = 0, None
        else:
            return None
        i += 1
    return total + section + (num or 0)


def cn_small(s):
    """刑期、年數用：「壹年拾月」裡的「壹」「拾」、「十八」→ 整數。"""
    v = to_int(s)
    return v


def months_of(s):
    """「有期徒刑壹年拾月」→ 22；「陸月」→ 6；「參年」→ 36。"""
    m = re.match(r"(?:([" + NUM_CH + r"]+)年)?(?:([" + NUM_CH + r"]+)(?:個)?月)?", s)
    if not m or not (m.group(1) or m.group(2)):
        return None
    y = cn_small(m.group(1)) if m.group(1) else 0
    mo = cn_small(m.group(2)) if m.group(2) else 0
    if y is None or mo is None:
        return None
    return y * 12 + mo


# ─────────────────────────────── 文字整理 ───────────────────────────────
def norm(s):
    s = (s or "").translate(FW).translate(S2T).replace("其余", "其餘")
    s = s.replace("〔我方〕", W).replace("〔對造〕", T).replace("〔本所律師〕", L)
    s = re.sub(r"[\s　]+", "", s)
    s = s.replace("台幣", "臺幣").replace("°", "。")
    return s


def page_lines(pages):
    """{頁: [行]} → [(頁, 行)]，行已整理。"""
    out = []
    for p in sorted(pages, key=lambda x: int(x)):
        for l in pages[p]:
            s = norm(l)
            if s:
                out.append((int(p), s))
    return out


DATE_RE = re.compile(r"中華民國(\d{2,3})年(\d{1,2})月(\d{1,2})日")
ROC_DATE_RE = re.compile(r"(?<!\d)(\d{2,3})年(\d{1,2})月(\d{1,2})日")


def roc(y, m, d):
    if not 90 <= int(y) <= 130:          # 民國 90～130 年以外多半是辨識錯（少了一位數）
        return None
    try:
        return date(int(y) + 1911, int(m), int(d)).isoformat()
    except ValueError:
        return None


# ─────────────────────────────── 標題、案號 ───────────────────────────────
COURT_RE = re.compile(r"(最高行政法院|最高法院|高等行政法院|高等法院(?:[^\d\s]{2}分院)?|智慧財產及商業法院|少年及家事法院|地方法院|簡易庭|"
                      r"高等檢察署(?:[^\d\s]{2}檢察分署)?|地方檢察署|檢察署|地方法院檢察署)")
DIV_RE = re.compile(r"(刑事附帶民事訴訟|附帶民事|民事|刑事|家事|行政|少年)")
TYPE_RE = re.compile(r"(確定證明書|緩起訴處分書|不起訴處分書|聲請簡易判決處刑書|聲請簡易判決處刑|起訴書|簡易判決|判決|裁定|處分書)")
CASENO_RE = re.compile(r"(\d{2,3})年度([^\d年度第號]{1,8}?)字?第(\d{1,6})號")


def parse_title(lines):
    head = "".join(l for _, l in lines[:14])
    court = COURT_RE.search(head)
    typ = None
    for _, l in lines[:14]:
        m = TYPE_RE.search(l)
        if m and (COURT_RE.search(l) or DIV_RE.search(l) or "書" in m.group(1)):
            typ = m.group(1)
            break
    if typ is None:
        m = TYPE_RE.search(head)
        typ = m.group(1) if m else None
    div = None
    for _, l in lines[:14]:
        m = re.search(r"(刑事附帶民事訴訟|附帶民事訴訟|附帶民事|民事|刑事|家事|行政|少年)(?:簡易|小額)?(?:判決|裁定|確定證明)", l)
        if m:
            div = m.group(1)
            break
    cno = None
    for _, l in lines[:16]:
        m = CASENO_RE.search(l)
        if m:
            cno = {"year": int(m.group(1)), "word": m.group(2), "no": int(m.group(3))}
            break
    court_name = None
    if court:
        # 法院全名：往前抓到「臺灣」「福建」；「最高法院」前面沒有
        k = court.start()
        st = max(head.rfind("臺灣", 0, k), head.rfind("台灣", 0, k), head.rfind("福建", 0, k))
        pre = head[st:k] if st >= 0 and k - st <= 12 else re.sub(r"[^\u4e00-\u9fff]", "", head[max(0, k - 4):k])[-4:]
        court_name = (pre + court.group(1)).replace("台灣", "臺灣")[-24:]
    kw = court.group(1) if court else None
    if kw:
        kw = re.sub(r"(高等法院|高等檢察署).*", r"\1", kw)
    return kw, court_name, div, typ, cno


def court_level(court, cno):
    if not court:
        return None
    if "檢察署" in court:
        return 0
    if court.startswith("最高"):
        return 3
    if court.startswith("高等") or court == "智慧財產及商業法院":
        return 2
    w = (cno or {}).get("word") or ""
    if "上" in w or "抗" in w:          # 地院合議庭審簡易上訴、抗告
        return 2
    return 1


# ─────────────────────────────── 表頭當事人 ───────────────────────────────
PRINC = ["附帶民事訴訟原告", "附帶民事訴訟被告", "附帶被上訴人", "附帶上訴人", "反請求聲請人", "反請求相對人", "反請求原告", "反請求被告", "反聲請人",
         "反訴原告", "反訴被告", "被上訴人", "上訴人", "再抗告人", "抗告人", "聲請人", "相對人", "原告", "被告", "告訴人",
         "自訴人", "被害人", "參加人", "債權人", "債務人", "受判決人", "公訴人", "聲明異議人", "異議人"]
REPS = ["選任辯護人", "指定辯護人", "辯護人", "告訴代理人", "共同訴訟代理人", "訴訟代理人", "複代理人", "共同代理人",
        "法定代理人", "特別代理人", "送達代收人", "輔佐人", "非訟代理人", "代理人", "代表人"]
ROLE_WORDS = sorted(PRINC + REPS, key=len, reverse=True)
ROLE_RE = re.compile("|".join(ROLE_WORDS))
PRINC_SET, REP_SET = set(PRINC), set(REPS)
PAIRS = [("原告", "被告"), ("上訴人", "被上訴人"), ("附帶上訴人", "附帶被上訴人"), ("聲請人", "相對人"), ("抗告人", "相對人"),
         ("再抗告人", "相對人"), ("反訴原告", "反訴被告"), ("反請求聲請人", "反請求相對人"), ("反聲請人", "相對人"),
         ("附帶民事訴訟原告", "附帶民事訴訟被告"), ("告訴人", "被告"), ("自訴人", "被告"), ("債權人", "債務人")]
NOISE = "•．.・'\"`‘’“”、,，:：;；|｜!！?？()（）[]［］{}「」『』-—_~*＊#＃+＋=＝<>《》〈〉/\\0123456789"


def role_prefix(line):
    """行首的身分詞（可能好幾個用「即」「兼」連起來）→ (身分詞串列, 剩下的字)。"""
    s = line.lstrip(NOISE)
    roles = []
    while True:
        m = ROLE_RE.match(s)
        if not m:
            break
        roles.append(m.group(0))
        s = s[m.end():]
        m2 = re.match(r"(即|兼|暨|共同)", s)
        if m2:
            s = s[m2.end():]
            continue
        break
    return roles, s


HEADER_END_RE = re.compile(r"^(上列|右列|上開|被告因|上訴人因|聲請人因|本院|主文)|上列當事人間|上列被告|上列聲請人|上列上訴人|上列抗告人|業經偵查終結|事件，本院|事件,本院")


def parse_parties(lines):
    """表頭當事人：[{roles, own:{W,T}, rep:{L,W,T}}]，與表頭結束的行號。"""
    # 從第一個案號後開始
    # 從第一個案號（連續好幾行案號就從最後一行）之後開始；表頭敘述裡提到的原審案號不算
    start, tail = 0, None
    for i, (_, l) in enumerate(lines[:20]):
        m = CASENO_RE.search(l)
        if m and (start == 0 or i == start):
            start = i + 1
            t = l[m.end():]
            tail = t if ROLE_RE.match(t.lstrip(NOISE)) else None
        elif start:
            break
    if tail:
        lines = lines[:start] + [(lines[start - 1][0], tail)] + lines[start:]
    # 只有身分詞（或以「即」結尾）的行，與下一行接起來
    block, i, end = [], start, len(lines)
    while i < len(lines):
        l = lines[i][1]
        if HEADER_END_RE.search(l):
            end = i
            break
        roles, rest = role_prefix(l)
        while i + 1 < len(lines) and (l.endswith("即") or (roles and not rest.strip(NOISE)) or re.fullmatch(r"(即|兼)", l)):
            if HEADER_END_RE.search(lines[i + 1][1]):
                break
            i += 1
            l = l + lines[i][1]
            roles, rest = role_prefix(l)
        block.append(l)
        i += 1
        if len(block) > 400:
            break
    parties, cur, last_rep = [], None, False
    for l in block:
        roles, rest = role_prefix(l)
        if not roles:
            # 「即被上訴人〔對造〕」這種：前一個身分詞在上一行（或被讀掉了）、這行以「即」開頭
            m = re.match(r"即(.*)", l.lstrip(NOISE))
            if m:
                roles2, rest2 = role_prefix(m.group(1))
                if roles2 and roles2[0] in PRINC_SET:
                    toks = [c for c in rest2 if c in (W, T, L)]
                    if cur is not None and not cur["own"] and not last_rep:
                        cur["roles"] += [r for r in roles2 if r in PRINC_SET]
                    else:
                        cur = {"roles": [r for r in roles2 if r in PRINC_SET], "own": set(), "rep": set(), "first": None}
                        parties.append(cur)
                    cur["own"] |= set(toks)
                    if cur.get("first") is None:
                        cur["first"] = next((c for c in toks if c in (W, T)), None)
                    last_rep = False
                    continue
        if roles and roles[0] in PRINC_SET:
            cur = {"roles": [r for r in roles if r in PRINC_SET], "own": set(), "rep": set(), "first": None}
            parties.append(cur)
            toks = [c for c in rest if c in (W, T, L)]
            cur["own"] |= set(toks)
            cur["first"] = next((c for c in toks if c in (W, T)), None)
            last_rep = False
        elif roles:
            if cur is not None:
                cur["rep"] |= {c for c in rest if c in (W, T, L)}
            last_rep = True
        elif cur is not None:
            toks = [c for c in l if c in (W, T, L)]
            (cur["rep"] if last_rep else cur["own"]).update(toks)
            if not last_rep and cur.get("first") is None:
                cur["first"] = next((c for c in toks if c in (W, T)), None)
    return parties, end


def decide_sides(parties):
    """每個當事人屬於我方或對造。回傳 (每個當事人的 side 串列, 身分詞→side, 判斷依據)。"""
    sides = []
    for p in parties:
        if W in p["own"] and T not in p["own"]:
            sides.append(W)
        elif T in p["own"] and W not in p["own"]:
            sides.append(T)
        elif p.get("first") in (W, T):
            sides.append(p["first"])
        elif L in p["rep"] or L in p["own"]:
            sides.append(W)
        else:
            sides.append(None)
    basis = "名字" if any(W in p["own"] for p in parties) else ("本所律師" if any(s == W for s in sides) else
                                                            ("對造名字" if any(s == T for s in sides) else None))
    role_side = {}
    bad = set()
    for p, s in zip(parties, sides):
        if s is None:
            continue
        for r in p["roles"]:
            if r in role_side and role_side[r] != s:
                bad.add(r)
            role_side.setdefault(r, s)
    for r in bad:
        role_side.pop(r, None)
    # 對立的身分補上
    for _ in range(2):
        for a, b in PAIRS:
            if a in role_side and b not in role_side and b not in bad:
                role_side[b] = OPP[role_side[a]]
            elif b in role_side and a not in role_side and a not in bad:
                role_side[a] = OPP[role_side[b]]
    # 公訴人（檢察官）一定是被告的對造
    if "被告" in role_side:
        role_side.setdefault("公訴人", OPP[role_side["被告"]])
    # 沒判斷出來的當事人：用身分詞補
    sides = [s if s is not None else next((role_side[r] for r in p["roles"] if r in role_side), None)
             for p, s in zip(parties, sides)]
    return sides, role_side, basis


def sub_roles(text, parties, sides, role_side):
    """主文：身分詞換成 RW／RT，名字記號 W／T 保留；身分詞後面緊接名字記號時以名字為準。"""
    s = text
    # 複合身分（「抗告人即相對人」）先換
    comps = sorted({"即".join(p["roles"]): sd for p, sd in zip(parties, sides) if sd and len(p["roles"]) > 1}.items(),
                   key=lambda x: -len(x[0]))
    for comp, sd in comps:
        s = s.replace(comp, RW if sd == W else RT)
    # 反訴、反請求的身分和本訴相反（反訴原告＝本訴被告…）；表頭只列本訴身分時，主文裡的「反請求原告」不能被當成「原告」換掉
    role_side = dict(role_side)
    for comp, same in (("反訴原告", ("被告", "相對人")), ("反請求原告", ("被告", "相對人")), ("反請求聲請人", ("相對人", "被告")),
                       ("反聲請人", ("相對人", "被告")), ("反訴被告", ("原告", "聲請人")), ("反請求被告", ("原告", "聲請人")),
                       ("反請求相對人", ("聲請人", "原告"))):
        if comp not in role_side:
            sd = next((role_side[x] for x in same if x in role_side), None)
            if sd:
                role_side[comp] = sd
    for r in sorted(role_side, key=len, reverse=True):
        s = s.replace(r, RW if role_side[r] == W else RT)
    s = re.sub("[" + RW + RT + "]+(?=[" + W + T + "])", "", s)     # 身分詞＋名字 → 名字
    # 兩造身分相同（「相對人即聲請人」對「聲請人即相對人」）時身分詞沒換掉；後面緊接名字記號的一樣以名字為準
    s = re.sub("(?:(?:" + "|".join(sorted(PRINC, key=len, reverse=True)) + ")即?)+(?=[" + W + T + "])", "", s)
    s = s.replace(RW, W).replace(RT, T)
    # 「聲請人即反請求相對人」這種一個人兩個身分：一律同一方，第二個身分詞辨識錯了也以第一個為準
    s = re.sub("([" + W + T + "])即[^，。、" + W + T + "]{0,6}?[" + W + T + "]", r"\1", s)
    # 同一方好幾個人（「〔我方〕、〔我方〕連帶負擔」）併成一個，費用比例、給付才讀得到
    # 主文裡的名字和表頭辨識得不一樣時，名字對不上、只剩身分詞的記號，後面跟著那個名字（最多 4 個字）
    NM = "[^，。、,；;：:\\s()（）應之對於由負擔給付為與及和暨即等" + W + T + "]{0,4}"
    s = re.sub("(" + W + ")(?:" + NM + "[、及與和暨](" + W + "))+", W, s)
    s = re.sub("(" + T + ")(?:" + NM + "[、及與和暨](" + T + "))+", T, s)
    s = re.sub("(" + W + ")+", W, s)
    s = re.sub("(" + T + ")+", T, s)
    return s


# ─────────────────────────────── 主文 ───────────────────────────────
MAIN_HEAD_RE = re.compile(r"^主文[:：]?$")
# 宣示判決筆錄（簡易判決常見）的「一、主文」、辨識成「1-主文」：主文到「二、」為止。「一、主文第二項…」這種引用不算（要冒號或整行只有標題）
NUM_MAIN_RE = re.compile(r"^(?:[一壹1][、,.\-—]|\(一\)|（一）)主文(?:[:：](.*))?$")
NEXT_SEC_RE = re.compile(r"^(?:[二貳2][、,.\-—]|\(二\)|（二）)")
# 「主文」前面殘留的行號、雜點（辨識成「0:主文」「20主文」）：比對標題前拿掉
MAIN_DEBRIS_RE = re.compile(r"^[0-9A-Za-z'\"`.,:：;\-_ ]{1,4}(?=主文[:：]?$)")
AFTER_MAIN_RE = re.compile(r"^(事實及理由(要領)?|犯罪事實及理由|理由(要領)?|事實|犯罪事實|事實及證據|理由及事實|事實理由及證據)[:：]?$")
AFTER_MAIN_SOFT = re.compile(r"(事實及理由|犯罪事實及理由|理由要領|事實及證據)")


def extract_main(lines, from_idx=0):
    """回傳 (主文字串, 主文之後的文字, 主文所在頁)。找不到回 (None, 全文, None)。"""
    def head(i):
        # 正本章上的「書記官」常和標題黏在同一行（雲端辨識把「主　文」讀成「主書記官」），比對前先拿掉
        return lines[i][1].replace("書記官", "") if 0 <= i < len(lines) else ""
    idx, numbered = None, None
    for i in range(from_idx, len(lines)):
        h = head(i)
        mn = NUM_MAIN_RE.match(h)
        if mn:
            idx, numbered = i, (mn.group(1) or "")
            break
        if MAIN_HEAD_RE.match(MAIN_DEBRIS_RE.sub("", h)):
            idx = i
            break
        if h == "主" and (head(i + 1) in ("文", "文:", "文：") or re.search(r"如下[:：]?$", head(i - 1))):
            idx = i + 1 if head(i + 1).startswith("文") else i      # 「主」「文」拆成兩行，或「文」字掉了
            break
    if idx is None:
        for i in range(from_idx, len(lines)):
            if lines[i][1].startswith("主文") and len(lines[i][1]) <= 12:
                idx = i
                break
    lead = False
    if idx is None:
        # 標題整個讀不出來：從「判決如下：」「裁定如下：」下一行開始（下一行很短就是讀壞的標題，跳過）
        for i in range(from_idx, min(len(lines), from_idx + 60)):
            if re.search(r"(?:判決|裁定)如下[:：]?$", lines[i][1]):
                if i + 1 < len(lines) and len(head(i + 1)) <= 6:
                    idx = i + 1
                else:
                    idx, lead = i, True
                break
    if idx is None:
        return None, "".join(l for _, l in lines), None
    body = []
    j = idx + 1
    first = "" if lead else (numbered if numbered is not None else re.sub(r"^主?文?", "", MAIN_DEBRIS_RE.sub("", head(idx))).lstrip(":："))
    if first:
        body.append(first)
    while j < len(lines):
        l = lines[j][1]
        if AFTER_MAIN_RE.match(l) or (numbered is not None and NEXT_SEC_RE.match(l)):
            break
        k = AFTER_MAIN_SOFT.search(l)
        if k and k.start() < 3:
            break
        if len(l) <= 8 and re.search(r"理由|事實", l) and not re.search(r"駁回|給付|負擔", l):
            break
        # 「理由」標題被辨識漏掉時，理由第一段（「一、相對人於原審聲請及抗告意旨略以：」）也算主文結束
        if re.match(r"^(?:[一壹]、|\(一\))?[^，。]{0,20}(?:意旨|要旨|略以|起訴主張|主張略以|陳述略以)", l) or \
                re.match(r"^(?:[一壹]、|\(一\))[^，。]{0,12}主張[:：]", l):
            break
        if re.match(r"^(?:[一壹]、|\(一\))(?:本件|按|經查|程序方面|程序部分|程序事項)", l) and not re.search(r"駁回|應給付|負擔|任之", l):
            break
        body.append(l)
        j += 1
        if len(body) > 120:
            break
    rest = "".join(l for _, l in lines[j:])
    return fix_ocr("".join(body)), rest, lines[idx][0]


# 主文裡幾個常見的辨識錯字（2025 年 2,312 份文件實測：「訴訟費用」約 6% 讀成訴診／訴於，「負擔」約 2% 讀錯一字）。
# 只改在費用、駁回這幾個固定詞裡，免得把別的字改掉
OCR_FIX = [
    (re.compile(r"訴[診於妐]費用"), "訴訟費用"),
    (re.compile(r"((?:費用|餘)由[^。，,]{1,10}?)[員質資貢貿貝身](?=擔)"), r"\1負"),
    (re.compile(r"((?:費用|餘)由[^。，,]{1,10}?負)[櫹擣攪撼檐]"), r"\1擔"),
    (re.compile(r"[駿駮]回"), "駁回"),
]


def fix_ocr(s):
    for r, t in OCR_FIX:
        s = r.sub(t, s)
    return s


NUM_LEFT = set("第民國幣同約計共每年月至自前後滿逾達為之率以處刑役金")
NUM_RIGHT = set("元萬億千百仟佰拾十年月日號期個歲分條項款人次週時點樓巷弄段坪成倍之件筆張頁")


def drop_stray_digits(s):
    def f(mm):
        a, b = s[mm.start() - 1], s[mm.end()]
        return mm.group(0) if (a in NUM_LEFT or b in NUM_RIGHT) else ""
    return re.sub(r"(?<=[\u4e00-\u9fff])\d{1,2}(?=[\u4e00-\u9fff])", f, s)


def clauses(m):
    # 句號常被讀掉：編號（一、 (一)）與「訴訟費用」「程序費用」前面也切開
    parts = re.split(r"。|(?<=[^\d第])(?=[一二三四五六七八九十]{1,2}、)|(?=\([一二三四五六七八九十]{1,2}\))|"
                     r"(?<=駁回)(?=[^。，,]{0,3}(?:第[一二三、]+審|抗告程序|再抗告程序|上訴審|追加之訴|反訴)?(?:訴訟|程序)費用)|"
                     r"(?<=[\u4e00-\u9fff])(?=[" + W + T + r"]?其餘(?:追加|反請求|反訴)?之?(?:訴|請求|聲請|部分)[^。]{0,30}駁回)|"
                     r"(?<=任之)(?=[^。]{0,8}?[" + W + T + r"])|"
                     r"(?<=[\u4e00-\u9fff])(?<!聲請)(?<!抗告)(?<!上訴)(?<!審)(?<!之訴)(?<!反訴)(?<!反請求)"
                     r"(?=(?:聲請|抗告|再抗告|上訴|第[一二三、]+審|追加之訴|反訴|反請求)?(?:訴訟|程序)費用[^。]{0,24}負擔)", m)
    out = []
    for p in parts:
        p = re.sub(r"^[\d一二三四五六七八九十]{0,3}[、.)）]?", "", p.strip("，,、:： •.")).strip("，,、:： ")
        if p:
            out.append(p)
    return out


_CN = {c: i + 1 for i, c in enumerate("一二三四五六七八九十")}
_NC = {v: k for k, v in _CN.items()}


def missing_numbers(main):
    """主文編號跳號（一、二、四、）而且缺的號碼連「三,」「三.」都找不到 → 那一行多半沒辨識到。回缺的號碼。"""
    seen = []
    for mm in re.finditer(r"(?<![附表件第之及、])([一二三四五六七八九十])、", main):
        v = _CN[mm.group(1)]
        if not seen or v > seen[-1]:
            seen.append(v)
    if not seen or seen[0] != 1:
        return []
    # 編號出現的次數（含重複、順序顛倒、標點讀錯的「三,」）不比最大號少：缺的那號只是讀成別的號碼
    marks = len(re.findall(r"[一二三四五六七八九十][、,.，．:：;；]", main))
    if marks >= seen[-1]:
        return []
    miss = [v for a, b in zip(seen, seen[1:]) for v in range(a + 1, b)]
    return [v for v in miss if not re.search(_NC[v] + r"[、,.，．:：;；]", main)]


def costs(m):
    """訴訟費用負擔 → 對造負擔的比例（＝我方大致勝的比例）；讀不到回 None。有「第一、二審」的那句優先。"""
    best = None
    for c in clauses(m):
        if "費用" not in c or "負擔" not in c:
            continue
        if "假執行" in c and "費用" not in c[:12]:
            continue
        r = None
        mm = re.search(r"費用([" + NUM_CH + r"]+)元[^。]*?由([" + W + T + r"])(?:連帶|共同)?負擔([" + NUM_CH + r"]+)元", c)
        if mm:
            tot, part = to_int(mm.group(1)), to_int(mm.group(3))
            if tot and part is not None and part <= tot:
                r = part / tot if mm.group(2) == T else 1 - part / tot
        if r is None:
            mm = re.search(r"由([" + W + T + r"])(?:連帶|共同)?負擔(百分之[" + NUM_CH + r"]+|[" + NUM_CH + r"]+分之[" + NUM_CH + r"]+|\d+[%％])", c)
            if mm:
                frac = mm.group(2).rstrip(",.")          # 「百分之19,餘由…」的逗號不是數字
                if frac.startswith("百分之"):
                    v = to_int(frac[3:])
                    f = v / 100 if v is not None else None
                elif frac[-1] in "%％":
                    f = int(frac[:-1]) / 100
                else:
                    a, b = frac.split("分之")
                    a, b = to_int(a), to_int(b)
                    f = b / a if a and b is not None else None
                if f is not None and 0 <= f <= 1:
                    r = f if mm.group(1) == T else 1 - f
        if r is None and re.search(r"由兩造(各自|平均|各)?負擔", c):
            r = 0.5
        if r is None:
            mm = re.search(r"由([" + W + T + r"])(?:連帶|共同)?負擔", c)
            if mm and not re.search(r"其餘|餘由", c):
                r = 1.0 if mm.group(1) == T else 0.0
        if r is None:
            continue
        key = 0 if re.search(r"第一、二審|第一、二、三審|第一審、第二審|各審", c) else 1
        if best is None or key < best[0]:
            best = (key, r)
    return None if best is None else round(best[1], 3)


def money_after(c, k, principal=False):
    """句子 c 從位置 k 之後的金額（排除擔保、利息、折算、罰金）。
    principal：只要本金，「及其中新臺幣…元自…起」「其餘新臺幣…元自…起」這種利息起算的分段不算（不然會重複加）。"""
    out = []
    for mm in MONEY_RE.finditer(c, k):
        pre = c[max(0, mm.start() - 8):mm.start()]
        if re.search(r"擔保|供|折算|罰金|裁判費|以$", pre):
            continue
        if principal and re.search(r"(其中|其餘|內)$", pre):
            continue
        v = to_int(mm.group(1))
        if v:
            out.append(v)
    return out


FAM_RE = re.compile(r"離婚|未成年子女|親權|權利義務之行使|扶養費|會面交往|監護|保護令|剩餘財產|收養|認領|婚姻|家庭暴力")


def parse_civil_main(m, appellant=None, requester=None):
    """民事、家事的主文 → 逐項結果。m 已換成 W／T。
    appellant：上訴人（抗告人）是哪一方；requester：原告（聲請人）是哪一方。"""
    items = []
    pay = {W: [], T: []}           # 一次給付（受款方 → 金額）
    pay_m = {W: [], T: []}         # 按月給付
    dism_full, dism_part = set(), set()
    appeal = {"dismiss": set(), "dismiss_part": set(), "reverse": None}
    flags = []
    m = drop_stray_digits(m)
    cl = clauses(m)
    merged = []
    for c in cl:
        if merged and re.search(r"原(判決|裁定|處分)關於", merged[-1]) and not re.search(r"廢棄|撤銷|駁回", merged[-1]):
            merged[-1] += "，" + c
        else:
            merged.append(c)
    for c in merged:
        if re.search(r"假執行|擔保", c) and not re.search(r"之訴|請求|給付|離婚|權利義務", c):
            continue
        if "費用" in c and "負擔" in c and "給付" not in c:
            pre = c[:c.find("費用")]
            if not re.search(r"駁回|其餘之", pre):
                continue
            # 「…駁回」「其餘之訴…」和後面的費用那句沒切開（「聲請費用」讀成別的字、駁回讀壞）：只看費用以前
            k = pre.find("駁回")
            c = pre[:k + 2] if k >= 0 else pre
        # 上訴、抗告
        if re.search(r"原(判決|裁定|處分)", c) and re.search(r"廢棄|撤銷", c):
            part = bool(re.search(r"關於|部分|主文第", c[:c.find("廢棄") if "廢棄" in c else len(c)]))
            appeal["reverse"] = "part" if part else "full"
            if re.search(r"上開廢棄部分|廢棄部分", c) and "駁回" in c:
                mm = re.search(r"([" + W + T + r"])(?:在第一審|在原審|於第一審)?之(?:訴|聲請|請求)[^，]*?駁回", c)
                if mm:
                    dism_full.add(mm.group(1))
            continue
        if re.search(r"(上訴|抗告)[^，]{0,30}駁回", c) and "給付" not in c[:c.find("駁回")] and not re.search(r"之訴[^，]{0,12}駁回", c):
            subs = list(re.finditer(r"(兩造|[" + W + T + r"])(之|其餘之|其餘)?(?:附帶)?(?:上訴|抗告|再抗告)", c))
            if subs:
                for sm in subs:
                    targets = {W, T} if sm.group(1) == "兩造" else {sm.group(1)}
                    for t in targets:
                        (appeal["dismiss_part"] if sm.group(2) and "其餘" in sm.group(2) else appeal["dismiss"]).add(t)
            elif appellant:
                (appeal["dismiss_part"] if "其餘" in c else appeal["dismiss"]).add(appellant)
                if re.search(r"附帶上訴[^，]{0,6}均?駁回|上訴及附帶上訴", c):
                    appeal["dismiss"].add(OPP[appellant])      # 上訴及附帶上訴均駁回：兩方都沒改到
            continue
        # 訴、聲請駁回
        mm = re.search(r"([" + W + T + r"])?(其餘)?(?:在第一審|於第一審|在原審|於原審|所提|追加|反訴|反請求)?(?:之)?(?:訴|聲請|請求|反訴|追加之訴|反請求|聲明)(?:及[^，" + W + T + r"]{0,24})?(?:均)?(?:應予|予以)?駁回", c)
        if mm and "給付" not in c:
            who = mm.group(1)
            if not who:
                # 「反請求原告〔名字〕○○之訴駁回」：記號和「之訴」中間隔了字時，取這一句裡第一個記號（主文的主詞在前）
                near = re.search("[" + W + T + "]", c[:mm.start()])
                who = near.group(0) if near else requester
            if who:
                (dism_part if mm.group(2) or c.startswith("其餘") else dism_full).add(who)
                m2 = re.search(r"([" + W + T + r"])(?:之|所提)[^。，," + W + T + r"]{0,6}?駁回", c[mm.end():])
                if m2 and m2.group(1) != who:
                    dism_full.add(m2.group(1))
            continue
        # 「其餘□□駁回」中間是辨識錯字（請求→萌水、之訴→之拆、聲請→解請）：照其餘請求駁回算（上訴、抗告前面已處理）
        mm = re.search(r"([" + W + T + r"])?其餘([^。，,]{1,4}?)駁回", c)
        if mm and "給付" not in c and not re.search(r"上訴|抗告|假執行|擔保", mm.group(2)):
            near = re.search("[" + W + T + "]", c[:mm.start()])
            who = mm.group(1) or (near.group(0) if near else requester)
            if who:
                dism_part.add(who)
            continue
        # 「某方其駁回」：「餘之訴」三個字沒讀到
        mm = re.search(r"([" + W + T + r"])其(?!餘)([^。，,]{0,3}?)駁回", c)
        if mm and "給付" not in c and not re.search(r"上訴|抗告|假執行|擔保", mm.group(2)):
            dism_part.add(mm.group(1))
            continue
        # 「其餘之訴」後面的「駁回」整個讀壞了：判決主文裡的「某方其餘之訴」只會接駁回
        mm = re.search(r"([" + W + T + r"])?其餘之(?:訴|請求|聲請)", c)
        if mm and "給付" not in c and "駁回" not in c and not re.search(r"上訴|抗告", c):
            near = re.search("[" + W + T + "]", c[:mm.start()])
            who = mm.group(1) or (near.group(0) if near else requester)
            if who:
                dism_part.add(who)
            continue
        # 「某方之□□駁回」中間的「聲請」「請求」讀成錯字
        mm = re.search(r"([" + W + T + r"])之([^。，," + W + T + r"]{1,3}?)駁回", c)
        if mm and "給付" not in c and not re.search(r"上訴|抗告|假執行|擔保|其餘", c[:mm.end()]):
            dism_full.add(mm.group(1))
            continue
        # 准予變更（子女姓氏…）、准予許可、選任：聲請人要的准了
        if re.search(r"准(?:予)?[^。，,]{0,2}(?:變更|許可|選任|改定)", c) and "假執行" not in c:
            items.append({"item": "非金錢", "by": requester, "out": "准"})
            continue
        # 離婚
        if re.search(r"准[^，]{0,8}離婚", c):
            items.append({"item": "離婚", "by": requester, "out": "准"})
            continue
        # 「准某方…」：准的是那一方的聲請（准予分居、准予收養…後面讀壞了也一樣）
        mm = re.match(r".{0,4}?准(?:予)?([" + W + T + r"])", c)
        if mm and not re.search(r"假執行|權利義務|行使|扶養|會面|交往|給付|保護令|確認|收養|離婚", c):
            items.append({"item": "非金錢", "by": mm.group(1), "out": "准"})
            continue
        # 親權
        # 「單獨」常讀錯（由〔我方〕單濁任之）：記號和「任之」中間容許兩個字；「由甲與乙共同任之」＝共同
        mm = re.search(r"(?:(?:權利義務)?之行使(?:或|及|與|暨)?負擔|權利義務)[^。]{0,40}?由(兩造共同|兩造|[" + W + T + r"]與[" + W + T + r"]共同|[" + W + T + r"])"
                       r"(?:單獨)?[^。，," + W + T + r"]{0,2}?(?:任之|行使|擔任)", c)
        if mm:
            who = mm.group(1)
            v = "共同" if who.startswith("兩造") or who.endswith("共同") else SIDE[who]
            it = {"item": "親權", "who": v}
            pc = re.search(r"由([" + W + T + r"])(?:擔任|為)?[^，。]{0,8}主要照顧", m)
            if v == "共同" and pc:
                it["main"] = SIDE[pc.group(1)]
            items.append(it)
            continue
        if "主要照顧者" in c or "同住" in c and "會面" not in c:
            continue
        if "會面交往" in c or "會面" in c and "交往" in c:
            mm = re.search(r"([" + W + T + r"])", c)
            items.append({"item": "會面交往", "who": SIDE[mm.group(1)] if mm else None})
            continue
        # 認可收養：主文「甲、乙於某日共同收養丙為養子女」（「應予認可」常被書記官章蓋掉）
        if "收養" in c and "駁回" not in c and not re.search(r"終止|撤銷|無效", c):
            items.append({"item": "認可收養", "by": requester, "out": "准"})
            continue
        # 免除、減輕扶養義務（多半是被請求扶養的一方反聲請）
        mm = re.search(r"([" + W + T + r"])[^。]{0,24}?對於?([" + W + T + r"])之扶養義務[^。]{0,6}?(免除|減輕)", c)
        if mm and mm.group(1) != mm.group(2):
            items.append({"item": "扶養義務" + mm.group(3), "by": mm.group(1), "out": "准"})
            continue
        # 保護令
        mm = re.search(r"([" + W + T + r"])不得對", c) or re.search(r"止([" + W + T + r"])對於?[" + W + T + r"]", c)
        if mm and (re.search(r"暴力|騷擾|跟蹤|接觸|通話|通信|不法侵害", c) or "保護令" in m):
            items.append({"item": "保護令", "by": OPP[mm.group(1)], "out": "准"})
            continue
        # 給付
        k = c.find("給付")
        if k >= 0:
            payee = re.match(r"[^" + W + T + r"]{0,6}([" + W + T + r"])", c[k + 2:])
            payer = re.search(r"([" + W + T + r"])[^" + W + T + r"]{0,30}?應", c[:k + 1])
            amts = money_after(c, k, principal=True)
            if payee and amts:
                tgt = payee.group(1)
                if payer and payer.group(1) == tgt:
                    continue
                monthly = bool(re.search(r"按月|每月", c[:c.find(amts and str(amts[0])) if False else len(c)]))
                kind = "扶養費" if "扶養費" in c else ("剩餘財產" if "剩餘財產" in c else "金錢")
                (pay_m if monthly else pay)[tgt].append((kind, sum(amts) if not monthly else amts[0]))
                continue
        # 確認
        if re.match(r".{0,3}確認", c) and re.search(r"存在|不存在|無效|有效|成立|不成立|所有|消滅|所生之?子女|婚生子女", c):
            items.append({"item": "確認", "by": requester, "out": "准"})
            continue
        # 分割
        if re.search(r"分割", c) and re.search(r"共有|遺產|方法|附表|分配", c):
            items.append({"item": "分割", "by": requester, "out": "准"})
            continue
        # 其他命對方做事（返還、移轉、塗銷、遷讓…）
        mm = re.search(r"([" + W + T + r"])[^。]{0,12}?應(?:將|就|於|自|協同|容忍|拆除|遷讓|返還|移轉|塗銷|交付|辦理|回復|騰空|撤回|停止|不得)", c)
        if mm:
            items.append({"item": "非金錢", "by": OPP[mm.group(1)], "out": "准"})
            continue
        mm = re.search(r"([" + W + T + r"])[^。]{0,8}?(?:應|得)", c)
        if mm and re.search(r"更正|變更|登記|撤銷|認可|許可|宣告|准予|准許", c):
            items.append({"item": "非金錢", "by": requester, "out": "准"})
            continue
        if re.search(r"准許|准予|應予|許可|認可|宣告", c):
            items.append({"item": "非金錢", "by": requester, "out": "准"})
            continue
    # 金錢：受款方的請求
    for tgt in (W, T):
        part = tgt in dism_part or tgt in dism_full
        for kind in sorted({k for k, _ in pay[tgt]}):
            amt = sum(v for k, v in pay[tgt] if k == kind)
            items.append({"item": kind, "by": tgt, "out": "一部" if part else "准", "granted": amt})
        for kind in sorted({k for k, _ in pay_m[tgt]}):
            amt = sum(v for k, v in pay_m[tgt] if k == kind)
            items.append({"item": kind + "（每月）", "by": tgt, "out": "一部" if part else "准", "granted": amt})
        if tgt in dism_full and not pay[tgt] and not pay_m[tgt] and not any(it.get("by") == tgt and it.get("out") == "准" for it in items):
            items.append({"item": "請求", "by": tgt, "out": "駁"})
        elif tgt in dism_part and not pay[tgt] and not pay_m[tgt]:
            for it in items:
                if it.get("by") == tgt and it.get("out") == "准" and it.get("item") in ("非金錢", "保護令"):
                    it["out"] = "一部"
                    break
            else:
                only_visit = (any(it.get("item") == "親權" and it.get("who") == SIDE[OPP[tgt]] for it in items)
                              and any(it.get("item") == "會面交往" and it.get("who") == SIDE[tgt] for it in items))
                items.append({"item": "請求", "by": tgt, "out": "駁" if only_visit else "一部"})
    if appeal["dismiss"] or appeal["dismiss_part"] or appeal["reverse"]:
        items.append({"item": "上訴", "dismiss": sorted(SIDE[x] for x in appeal["dismiss"]),
                      "dismiss_part": sorted(SIDE[x] for x in appeal["dismiss_part"]), "reverse": appeal["reverse"],
                      "appellant": SIDE.get(appellant)})
    return items, flags


def claimed_amounts(rest, requester):
    """事實及理由裡請求方的聲明金額（一次給付合計、每月）。讀不到回 (None, None)。"""
    if not requester:
        return None, None
    best = None
    for mm in re.finditer(r"聲明|請求判決|減縮|擴張|變更", rest[:6000]):
        seg = rest[mm.start(): mm.start() + 360]
        cut = re.search(r"(二、|被告則以|被告答辯|相對人則以|相對人答辯|並聲明:原告之訴駁回|答辯聲明)", seg[8:])
        if cut:
            seg = seg[:8 + cut.start()]
        if "給付" + requester not in seg and not re.search("給付[^。]{0,6}" + requester, seg):
            continue
        lump, mon = 0, 0
        for c in re.split(r"[;；。]", seg):
            k = c.find("給付")
            if k < 0:
                continue
            amts = money_after(c, k, principal=True)
            if not amts:
                continue
            if re.search(r"按月|每月", c):
                mon += amts[0]
            else:
                lump += sum(amts)
        if not lump and not mon:
            continue
        pref = 0 if mm.group(0) in ("減縮", "擴張", "變更") else 1
        if best is None or pref < best[0]:
            best = (pref, lump or None, mon or None)
            if pref == 0:
                break
    return (best[1], best[2]) if best else (None, None)


def claimed_by_role(rest, requester, words):
    """claimed_amounts 的身分版（1.2）：聲明多半寫「被告應給付原告」而不寫名字，這裡身分也認。只拿來替主文本來就是
    一部的項目算比例，不拿來改結果（身分讀到的金額比較常讀錯）。告兩位以上被告、聲明寫「其中一人給付，其他人
    就免給付」的，各行是同一筆錢，取最大的一筆，不加總。讀不到回 (None, None)。"""
    if not requester:
        return None, None
    who = "|".join(re.escape(x) for x in [requester, *words] if x)
    best = None
    for mm in re.finditer(r"聲明|請求判決|減縮|擴張|變更", rest[:6000]):
        seg = rest[mm.start(): mm.start() + 420]
        cut = re.search(r"(二、|被告則以|被告答辯|被告抗辯|相對人則以|相對人答辯|相對人抗辯|並聲明:原告之訴駁回|答辯聲明)", seg[8:])
        if cut:
            seg = seg[:8 + cut.start()]
        if not re.search("給付[^。]{0,8}(?:" + who + ")", seg):
            continue
        overlap = bool(re.search(r"免(?:為)?(?:其)?給付|給付範圍內免", seg))
        lumps, mon = [], 0
        for c in re.split(r"[;；。]", seg):
            k = c.find("給付")
            if k < 0:
                continue
            amts = money_after(c, k, principal=True)
            if amts:
                if re.search(r"按月|每月", c):
                    mon = max(mon, amts[0]) if overlap else mon + amts[0]
                else:
                    lumps.append(sum(amts))
        lump = (max(lumps) if overlap else sum(lumps)) if lumps else 0
        if not lump and not mon:
            continue
        pref = 0 if mm.group(0) in ("減縮", "擴張", "變更") else 1
        if best is None or pref < best[0]:
            best = (pref, lump or None, mon or None)
            if pref == 0:
                break
    return (best[1], best[2]) if best else (None, None)


# ─────────────────────────────── 刑事 ───────────────────────────────
CRIME_RE = re.compile(r"犯([^，。；]{1,40}?)罪")


def parse_crim_main(m, default_subject):
    """刑事主文 → {side: {counts:[...], acq:[...], probation:年, overall:{...}}}。"""
    res = {}
    subj = default_subject
    for c in clauses(m):
        mm = re.match(r"[^" + W + T + r"]{0,3}([" + W + T + r"])", c)
        if mm:
            subj = mm.group(1)
        if subj is None:
            continue
        r = res.setdefault(subj, {"counts": [], "acq": [], "probation": None, "overall": None, "exempt": False, "crimes": []})
        if re.search(r"無罪", c):
            r["acq"].append("無罪")
        if re.search(r"免訴", c):
            r["acq"].append("免訴")
        if re.search(r"不受理", c):
            r["acq"].append("不受理")
        if re.search(r"免除其刑|免刑", c):
            r["exempt"] = True
        mp = re.search(r"緩刑([" + NUM_CH + r"]+)年", c)
        if mp:
            r["probation"] = cn_small(mp.group(1))
        ov = re.search(r"應執行(有期徒刑|拘役)([" + NUM_CH + r"年月日個]+)", c)
        if ov:
            r["overall"] = {"type": ov.group(1), "months": months_of(ov.group(2)) if ov.group(1) == "有期徒刑" else 0,
                            "convertible": "易科" in c[ov.end():ov.end() + 30]}
        r["crimes"] += [cm.group(1)[-16:] for cm in CRIME_RE.finditer(c)]
        n0 = len(r["counts"])
        for sm in re.finditer(r"處(無期徒刑|死刑)|[處虛虚]有期徒刑([" + NUM_CH + r"年月個]+)|處拘役([" + NUM_CH + r"]+)日|(?:併科|處|科)罰金", c):
            if ov and ov.start() <= sm.start() < ov.end() + 2:
                continue
            if sm.group(1):
                sent = {"type": sm.group(1), "months": 9999}
            elif sm.group(2):
                sent = {"type": "有期徒刑", "months": months_of(sm.group(2))}
            elif sm.group(3):
                sent = {"type": "拘役", "months": 0}
            else:
                pre = c[max(0, sm.start() - 2):sm.start()][-1:]
                if sm.group(0).startswith("併") or pre == "併":
                    # 併科罰金附在有期徒刑上，不另算一罪；這句前面沒讀到徒刑（辨識錯）就記一筆刑期不明的徒刑
                    if len(r["counts"]) > n0:
                        continue
                    sent = {"type": "徒刑或拘役", "months": 0}
                elif pre == "易":
                    # 易科罰金是換算方式：這句前面讀到刑了就不另算；沒讀到（「處有期徒刑」辨識錯）至少知道是可易科的刑
                    if len(r["counts"]) > n0:
                        continue
                    sent = {"type": "徒刑或拘役", "months": 0, "convertible": True}
                else:
                    sent = {"type": "罰金", "months": 0}
            sent.setdefault("convertible", bool(re.search(r"易科罰金|易服社會勞動", c[sm.end():sm.end() + 60])))
            r["counts"].append(sent)
    return res


CRIM_LEVELS = ["無罪類", "有罪緩刑", "有罪可易科", "有罪入監"]


def crim_level(r):
    """被告這一方的刑度 → (分級, 一部無罪?)。"""
    if not r:
        return None, False
    guilty = [c for c in r["counts"] if c.get("type")]
    if not guilty and r["exempt"]:
        return "有罪緩刑", bool(r["acq"])
    ov = r.get("overall")
    if not guilty and ov and not r["acq"]:
        # 各罪的刑在附表、主文只寫應執行刑：照應執行刑分級
        if r["probation"]:
            return "有罪緩刑", False
        if ov["type"] == "有期徒刑" and (ov["months"] or 0) > 6 and not ov["convertible"]:
            return "有罪入監", False
        return ("有罪可易科" if ov["convertible"] or ov["type"] == "拘役" else "有罪入監"), False
    if not guilty:
        return ("無罪類" if r["acq"] else None), False
    part_acq = bool(r["acq"])
    if r["probation"] or r["exempt"]:
        return "有罪緩刑", part_acq
    if any(c["type"] in ("無期徒刑", "死刑") for c in guilty):
        return "有罪入監", part_acq
    ov = r.get("overall")
    if ov and ov["type"] == "有期徒刑" and ov["months"] and ov["months"] > 6 and not ov["convertible"]:
        return "有罪入監", part_acq
    if all(c["type"] in ("拘役", "罰金") or (c["type"] in ("有期徒刑", "徒刑或拘役") and c.get("convertible")) for c in guilty):
        return "有罪可易科", part_acq
    return "有罪入監", part_acq


# 不起訴的理由是告訴人撤回告訴（多半和解、調解成立）
WITHDRAWN_RE = re.compile(r"(?<![未不])撤回(?:其)?(?:本件)?告訴|告訴人[^。，]{0,8}(?<![未不])撤回|調解成立|和解成立|達成和解")
# 非訟事件：相對人常常本來就同意（監護宣告、確認親子、認領、收養…），主文准了看不出我方輸贏
NONCONT_RE = re.compile(r"監護宣告|輔助宣告|(?:婚生|所生)之?子女|親子關係|認領|收養|特別代理人|財產管理人|遺產管理人")

# 檢察官處分 → 結果（True＝我方是告訴人）
PROS_RESULT = {True: {"起訴": "勝", "簡易處刑": "勝", "緩起訴": "一部", "不起訴": "敗"},
               False: {"起訴": "敗", "簡易處刑": "敗", "緩起訴": "一部", "不起訴": "勝"}}


# 案由 → 我方是告訴人（True）還是被告（False）。文件當事人欄認不出我方時才用（多名被告、起訴書只列被告、名字沒對上）。
# 兩種字眼都有（「傷害辯護及告訴代理」互告）或都沒有 → None
CAUSE_VICTIM_RE = re.compile(r"告訴|告代|自訴|交付審判|附帶民事|刑附民")
CAUSE_DEFENSE_RE = re.compile(r"辯護|易服社會勞動|羈押|具保")


def side_from_cause(cause):
    c = cause or ""
    v, d = bool(CAUSE_VICTIM_RE.search(c)), bool(CAUSE_DEFENSE_RE.search(c))
    if v == d:
        return None
    return v


def level_to_result(level, part_acq, victim):
    if level is None:
        return None
    if victim:
        if level == "無罪類":
            return "敗"
        return "一部" if part_acq else "勝"
    if level == "無罪類":
        return "勝"
    if level == "有罪入監":
        return "一部" if part_acq else "敗"
    return "一部"


# ─────────────────────────────── 一份文件 ───────────────────────────────
# 裁定開頭「上列當事人間…事件，聲請人聲請移轉管轄…」：聲請的是程序事項，主文只寫「聲請駁回」也是程序裁定
PROC_REQUEST_RE = re.compile(r"聲請(?:移送|移轉管轄|指定管轄|停止(?:訴訟|審判|執行)|迴避|訴訟救助|閱卷|閱覽|更正|核定訴訟標的|確定訴訟費用)")


def desc_text(lines, hend):
    """表頭之後到「主文」或「裁定如下」為止的那段（上列當事人間…事件…）。"""
    s = ""
    for _, x in lines[hend:hend + 10]:
        s += x
        if re.search(r"如下|主\s*文", x):
            break
    return s


# 整件被駁回時主文只寫「原告之訴駁回」「聲請駁回」，看不出被駁回的是哪一項（2026-12-12）：讀表頭後那段的事件名稱
# （「上列當事人間請求離婚等事件」「聲請通常保護令事件」），認得出是哪一類就在那一項「請求」記 claim，頁面逐項表歸到那一列
# （不准離婚原本都落在「主文沒寫明的請求」，離婚那列才會全是准）。只加標記、不動勝敗：item 還是「請求」，勝敗與費用的規則照舊。
# 離婚先看（「請求離婚並酌定未成年子女權利義務…」整件駁回就是不准離婚；「離婚損害賠償」「履行離婚協議」「離婚後…」不是）；
# 酌定、改定親權（未成年子女權利義務、監護人）記「親權」，只有會面交往的記「會面交往」——這兩項逐項表不列，頁面寫在表底親權那行；
# 成年人的監護、輔助宣告，履行協議、撤銷、異議這類看不出是哪一項的，以及同時寫了好幾類的不記。
# 沒寫「事件」兩字、只寫「聲請對相對人核發通常保護令，本院裁定如下」的保護令也認
EVENT_RE = re.compile(r"([^，。,；;:：]{1,80}?)事件")
EVENT_LEAD_RE = re.compile(r"^.*?(?:當事人|相對人|被告|上訴人|抗告人|債務人|債權人|關係人)間")
EVENT_LEAD2_RE = re.compile(r"^(?:上列|右列|上開)?(?:聲請人|原告|抗告人|再抗告人|上訴人)?(?:因|為)?")
DIVORCE_RE = re.compile(r"(?<!履行)離婚(?=$|等|並|及|、|暨|與|和|\(|（)")
CUSTODY_RE = re.compile(r"權利義務|親權|(?:酌定|改定|選定)[^，。]{0,14}監護")
VISIT_RE = re.compile(r"會面|探視")
PROTECT_ISSUE_RE = re.compile(r"核發[^，。]{0,6}保護令")
# 返還的是錢（定金、價款、借款、不當得利…）算金錢，其他（房屋、機車、借名登記的房地…）算非金錢；往後看到「並、及、等」就停（「返還房屋並給付租金」）
MONEY_BACK = r"[^，。並及、等暨與]{0,5}(?:款|金|錢|費|資|額|息|不當得利|利益)"
CLAIM_SKIP_RE = re.compile(r"監護|輔助|履行[^，。]{0,4}協議|撤銷|異議|停止執行")
CLAIM_RULES = [
    ("保護令", re.compile(r"保護令")),
    ("扶養義務免除", re.compile(r"免除[^，。]{0,6}扶養義務|扶養義務[^，。]{0,2}免除")),
    ("扶養義務減輕", re.compile(r"減輕[^，。]{0,6}扶養義務|扶養義務[^，。]{0,2}減輕")),
    ("剩餘財產", re.compile(r"[剩賸]餘財產")),
    ("扶養費", re.compile(r"代墊[^，。]{0,4}扶養費")),
    ("扶養費（每月）", re.compile(r"(?<!代墊)扶養費")),
    ("認可收養", re.compile(r"收養")),
    ("分割", re.compile(r"分割")),
    ("確認", re.compile(r"確認|否認")),
    ("非金錢", re.compile(r"遷讓|返還(?!" + MONEY_BACK + r")|拆屋|拆除|塗銷|移轉登記|所有權移轉|交付|履行同居|騰空|排除侵害|姓氏")),
    ("金錢", re.compile(r"給付|損害賠償|借款|清償|票款|工資|價金|租金|報酬|不當得利|返還" + MONEY_BACK + r"|侵權行為|債務")),
]


def event_claim(desc):
    """表頭後那段的事件名稱 → 被整件駁回的是哪一類請求（逐項的項目名稱）；認不出、看不出是哪一項的回 None。"""
    m = EVENT_RE.search(desc or "")
    if not m:
        return "保護令" if PROTECT_ISSUE_RE.search(desc or "") else None
    ev = EVENT_LEAD2_RE.sub("", EVENT_LEAD_RE.sub("", m.group(1), count=1), count=1)
    if not ev:
        return None
    if DIVORCE_RE.search(ev):
        return "離婚"
    if CUSTODY_RE.search(ev):
        return "親權"
    if VISIT_RE.search(ev):
        return "會面交往"
    if CLAIM_SKIP_RE.search(ev):
        return None
    got = []
    for name, rx in CLAIM_RULES:
        if rx.search(ev) and name not in got:
            got.append(name)
            if name in ("扶養費", "扶養費（每月）", "剩餘財產", "確認"):
                break       # 「給付扶養費」「確認債務不存在」：後面的「給付」「債務」是同一件事
    return got[0] if len(got) == 1 else None


FEE_ORDER_RE = re.compile(r"於[^。]{0,24}日內[^。]{0,24}補(?:繳|正|納)|補(?:繳|正|納)[^。]{0,40}逾期")
# 檔名有「保護令」「判決」「裁定」，內容卻不是法院的決定（2026-12-11 抽讀「找不到主文」的 213 份：保護令 157 份裡 110 份是書狀）：
#  - 書狀：我方或對造的聲請狀、答辯狀、陳述意見狀…（有「謹狀」「具狀人」「公鑒」而沒有法官、書記官與正本章；
#    或開頭 20 行內就有「答辯聲明」「聲請事項」這類標題——附件裡的法院文件會帶進法官、書記官，所以這種只要也有「謹狀」或沒有法院記號就算）
#  - 筆錄：審判、準備程序筆錄（標題有「筆錄」，或開頭是「一、時間」與參與人員）；
#    宣示判決筆錄（開頭有「宣示判決」「宣判」）是判決，不算——主文讀不出來就照舊待人工確認
# 不當結果，也不算這件有那種文件
FILING_RE = re.compile(r"謹狀|具狀人|撰狀人|公鑒")
FILING_HEAD_RE = re.compile(r"^[【\[(（〔]?[^，。,:：]{0,6}(?:聲明|聲請事項|請求事項|答辯事項)[】\])）〕]?[:：]?$")
COURT_MARK_RE = re.compile(r"法官|書記官|正本係照原本作成|以上正本證明與原本無異|如不服本(?:裁定|判決)")
# 宣示判決筆錄的標題與開頭（「公開宣示判決，出席職員如下」「法官宣示判決，判決主文…」）；言詞辯論筆錄結尾的「定期宣示判決」不算
DECL_RE = re.compile(r"宣示判決筆錄|宣判筆錄|(?:宣示判決|宣判)[，,、]?(?:出席|職員)|法官宣示判決|判決主文[、,，]")


def nondecision(lines, flat):
    """找不到主文的文件是不是書狀、筆錄（不是法院的決定）：回傳 '書狀'／'筆錄'／None。"""
    head = [x for _, x in lines[:20]]
    if DECL_RE.search("".join(x for _, x in lines[:26])):
        return None             # 宣示判決筆錄＝判決
    court = bool(COURT_MARK_RE.search(flat))
    if FILING_RE.search(flat) and not court:
        return "書狀"
    if any(FILING_HEAD_RE.match(x) for x in head) and (FILING_RE.search(flat) or not court):
        return "書狀"
    if any("筆錄" in x and len(x) <= 24 for x in head[:8]) or \
            (any(re.match(r"^[一1][、,.\-]?時間", x) for x in head) and any(re.search(r"參與|到庭", x) for x in head)):
        return "筆錄"
    return None
PROCEDURAL_RE = re.compile(r"裁判費|補繳|補正|移送|停止(訴訟|審判|執行)|迴避|訴訟救助|更正|閱卷|假扣押|假處分|延長|閱覽|"
                           r"命[^。]{0,8}提出|限[^。]{0,6}日內|核定|訴訟標的價額|聲請人應於|程序監理人[^。]{0,12}報酬|"
                           r"(?:訴訟|程序)費用(?:額)?確定為|鑑定費[^。]{0,12}(?:確定|負擔)|"
                           r"於[^。]{0,16}日內[^。]{0,40}起訴|"      # 命限期起訴（假扣押、假處分之後）
                           r"擔保[^。]{0,30}准予?返還|返還[^。]{0,8}擔保|(?:取回|返還)提存物")   # 返還擔保金（假扣押、假執行之後）


def parse_document(pages, kind, stamp=None, cause_victim=None):
    """一份文件 → dict（只有結果，沒有人名、沒有全文）。kind＝檔名分類（judgment/ruling/protect/noprosecute/…/confirm）。"""
    lines = page_lines(pages)
    out = {"kind": kind, "ok": False}
    if not lines:
        out["note"] = "沒有讀到字"
        return out
    court, court_name, div, typ, cno = parse_title(lines)
    if not div and re.search(r"行政法院|行政訴訟庭", (court_name or "") + (court or "")):
        div = "行政"
    lvl = court_level(court, cno)
    if lvl is None and kind in ("noprosecute", "deferred", "indict"):
        lvl = 0
    if lvl is None and kind in ("judgment", "ruling", "protect") and cno and cno.get("word"):
        # 表頭法院名讀錯（雲端辨識偶爾會）：看案號字別。「台上」「臺抗」最高法院，有「上」「抗」二審，其餘一審
        w = cno["word"]
        lvl = 3 if re.match(r"[台臺](上|抗|聲|簡上)", w) else (2 if ("上" in w or "抗" in w) else 1)
        out["level_from_word"] = True
    out.update({"court": court_name, "div": div, "type": typ, "case_no": cno, "level": lvl})
    flat_all0 = "".join(l for _, l in lines)
    d = None
    for mm in DATE_RE.finditer(flat_all0):
        after = flat_all0[mm.end():mm.end() + 30]
        if re.search(r"庭|法官|檢察官|審判長|司法事務官", after):
            d = roc(*mm.groups())
            if d:
                break
    if d:
        out["date"] = d
    else:
        mm = re.search(r"日期[:]?(\d{2,3})年(\d{1,2})月(\d{1,2})日", flat_all0)
        out["date"] = roc(*mm.groups()) if mm else None
        if out["date"]:
            out["date_from"] = "送達通知"
    if stamp:
        try:
            out["stamp"] = date(*stamp).isoformat()
        except (TypeError, ValueError):
            pass

    if kind == "confirm" or (typ == "確定證明書"):
        flat = "".join(l for _, l in lines)
        ds = [mm for mm in re.finditer(r"(?:於)?(?:中華民國)?(\d{2,3})年(\d{1,2})月(\d{1,2})日(?:即已)?確定", flat)]
        out["confirmed_on"] = roc(*ds[-1].groups()) if ds else None
        out["kind"] = "confirm"
        out["ok"] = bool(out["confirmed_on"])
        return out

    parties, hend = parse_parties(lines)
    sides, role_side, basis = decide_sides(parties)
    out["side_basis"] = basis
    if out.get("level") == 1 and not (cno and cno.get("word")) and \
            any(r in ("上訴人", "被上訴人", "抗告人", "再抗告人") for p in parties for r in p["roles"]):
        out["level"] = 2
    ours = [p["roles"] for p, s in zip(parties, sides) if s == W]
    out["our_roles"] = ours[0] if ours else None
    out["n_parties"] = len(parties)
    flat_all = "".join(l for _, l in lines)

    # 檢察官的處分書、起訴書
    if kind in ("noprosecute", "deferred", "indict") or (typ and ("處分書" in typ or "起訴" in typ or "處刑" in typ)):
        lvl = None
        if typ == "緩起訴處分書" or kind == "deferred" or re.search(r"緩起訴處分", flat_all[:3000]):
            lvl = "緩起訴"
            mp = re.search(r"緩起訴期間(?:為|定為|訂為)?([" + NUM_CH + r"]+)年", flat_all)
            out["deferred_years"] = cn_small(mp.group(1)) if mp else None
        elif typ == "不起訴處分書" or kind == "noprosecute" or re.search(r"應為?不起訴處分|認應不起訴", flat_all[:3000]):
            lvl = "不起訴"
        elif typ and "處刑" in typ or re.search(r"聲請(以)?簡易判決處刑", flat_all[:3000]):
            lvl = "簡易處刑"
        elif typ == "起訴書" or kind == "indict" or "提起公訴" in flat_all[:3000]:
            lvl = "起訴"
        out["stage"] = "偵查"
        out["crim_level"] = lvl
        # 我方是被告還是告訴人
        victim = None
        if role_side.get("被告") == W:
            victim = False
        elif role_side.get("被告") == T or role_side.get("告訴人") == W:
            victim = True
        if victim is None and cause_victim is not None:
            victim = cause_victim
            out["side_basis"] = "案由"
            if not victim:
                out["our_roles"] = ["被告"]
        out["victim"] = victim
        if victim:
            out["our_roles"] = ["告訴人"]
        crimes = re.findall(r"涉犯([^，。]{2,30}?)罪嫌", flat_all[:6000]) or re.findall(r"係犯([^，。]{2,30}?)罪", flat_all[:6000])
        out["crimes"] = sorted({c[-16:] for c in crimes})[:6]
        if lvl and victim is not None:
            out["result"] = PROS_RESULT[victim][lvl]
        if lvl == "不起訴" and WITHDRAWN_RE.search(flat_all[:8000]):
            out["withdrawn"] = True          # 告訴乃論：和解、調解後撤回告訴
            if victim:
                out["result"] = None
        out["ok"] = lvl is not None and victim is not None
        if victim is None:
            out["note"] = "看不出我方是被告還是告訴人"
        return out

    main, rest, main_page = extract_main(lines, hend)
    if (typ == "裁定" or (typ is None and kind == "ruling")) and PROC_REQUEST_RE.search(desc_text(lines, hend)):
        out["area"] = "家事" if div == "家事" or (cno and re.search(r"家|婚|親|養|監|護|繼", cno.get("word") or "")) else ("行政" if div == "行政" else "民事")
        out["procedural"] = True
        out["ok"] = True
        return out
    if main is None:
        # 命補繳裁判費的裁定本來就沒有主文段（「限原告於收受本裁定五日內補繳，逾期不補，即駁回其訴」）：
        # 字別是「補」（家補、補），或內文是限期補繳＋逾期駁回的格式 → 程序裁定，不算結果
        flat_all = "".join(x for _, x in lines)
        if (typ == "裁定" or (typ is None and kind == "ruling")) and (
                (cno and (cno.get("word") or "").endswith("補")) or
                (FEE_ORDER_RE.search(flat_all) and re.search(r"逾期[^。]{0,10}駁回", flat_all) and not re.search(r"迄未|應予駁回", flat_all))):
            out["area"] = "家事" if div == "家事" or (cno and re.search(r"家|婚|親|養|監|護|繼", cno.get("word") or "")) else ("行政" if div == "行政" else "民事")
            out["procedural"] = True
            out["ok"] = True
            return out
        if (typ == "裁定" or (typ is None and kind == "ruling")) and re.search(r"更正如下", flat_all[:800]):
            # 更正裁定（改前一份裁定的錯字、漏字）：沒有主文段，不算結果
            out["area"] = "家事" if div == "家事" or (cno and re.search(r"家|婚|親|養|監|護|繼", cno.get("word") or "")) else ("行政" if div == "行政" else "民事")
            out["procedural"] = True
            out["ok"] = True
            return out
        nd = nondecision(lines, flat_all)
        if nd:
            out["nondecision"] = nd
            out["ok"] = True
            return out
        out["note"] = "找不到主文"
        return out
    main_n = sub_roles(main, parties, sides, role_side)
    out["main_len"] = len(main_n)
    is_crim = div in ("刑事", "少年") or bool(re.search(r"犯[^。]{1,30}罪|無罪|公訴不受理|免訴", main_n[:400])) and div not in ("民事", "家事", "刑事附帶民事訴訟", "附帶民事")
    area = "刑事" if is_crim else ("家事" if div == "家事" or FAM_RE.search(main_n) or (cno and re.search(r"家|婚|親|養|監|護|繼", cno.get("word") or "")) else
                                 ("行政" if div == "行政" else "民事"))
    if div in ("刑事附帶民事訴訟", "附帶民事"):
        area = "刑事附民"
    out["area"] = area
    # 程序裁定（補費、移送…）不算結果
    if typ == "裁定" and PROCEDURAL_RE.search(main_n) and not re.search(r"權利義務|扶養|會面|保護令|監護|給付", main_n):
        out["procedural"] = True
        out["ok"] = True
        return out
    appellant = role_side.get("上訴人") or role_side.get("抗告人") or role_side.get("再抗告人")
    requester = role_side.get("原告") or role_side.get("聲請人") or role_side.get("附帶民事訴訟原告") or role_side.get("自訴人")

    if area == "刑事":
        # 被告是哪一方
        defendant = role_side.get("被告")
        victim = (defendant == T) if defendant else (True if role_side.get("告訴人") == W else None)
        if victim is None and role_side.get("上訴人") == W and not re.search(r"告訴人|自訴人", "".join(l for _, l in lines[:hend])):
            victim, defendant = False, W          # 刑事上訴審：我方是上訴人、表頭沒有告訴人 → 我方是被告
        elif victim is None and role_side.get("上訴人") == T and "檢察官" not in "".join(l for _, l in lines[:hend]):
            victim, defendant = True, T
        if victim is None and cause_victim is not None:
            # 文件認不出我方：照案由（告訴代理／辯護）。我方是被告時主文裡標成我方的那一位就是被告
            victim = cause_victim
            defendant = defendant or (T if victim else W)
            out["side_basis"] = "案由"
            if not victim:
                out["our_roles"] = ["被告"]
        n_def = sum(1 for p in parties if "被告" in p["roles"])
        default_subject = defendant if (defendant and n_def <= 1) else None
        cr = parse_crim_main(main_n, default_subject)
        out["victim"] = victim
        if victim:
            out["our_roles"] = ["告訴人"]
        tgt = cr.get(defendant) if defendant else None
        if tgt is None and len(cr) == 1:
            tgt = next(iter(cr.values()))
        lvl, part_acq = crim_level(tgt)
        if lvl is None and not cr and re.match(r".{0,6}?本件(?:公訴|自訴)?(?:不受理|免訴)", re.sub(r"[　 ]", "", main_n)):
            lvl, part_acq = "無罪類", False      # 「本件公訴不受理」沒寫被告名字（多半撤回告訴）；前面幾個字常是印章「書記官」的辨識殘字
        if lvl is None and tgt and tgt.get("probation") and re.search(r"上訴駁回", main_n):
            lvl = "有罪緩刑"        # 上訴駁回、另外宣告緩刑：原審的刑不變，加上緩刑
        if lvl is None and re.search(r"上訴駁回|抗告駁回", main_n):
            out["appeal_maintain"] = True
            out["appellant"] = SIDE.get(appellant) if appellant else ("檢察官" if "檢察官" in "".join(l for _, l in lines[:12]) else None)
            if out["appellant"] is None and victim is False and out.get("side_basis") == "案由":
                out["appellant"] = "我方"       # 案由是辯護、表頭沒有檢察官上訴：上訴（抗告）的是我方
        out["crim_level"] = lvl
        out["part_acquit"] = part_acq
        out["stage"] = "審判"
        if tgt:
            out["sentence"] = {"counts": tgt["counts"][:8], "acq": tgt["acq"][:6], "probation": tgt["probation"],
                               "overall": tgt["overall"], "exempt": tgt["exempt"]}
            out["crimes"] = sorted(set(tgt["crimes"]))[:6]
        if victim is not None and lvl:
            out["result"] = level_to_result(lvl, part_acq, victim)
        elif out.get("appeal_maintain") and victim is not None:
            out["result"] = None
        out["ok"] = lvl is not None or bool(out.get("appeal_maintain"))
        if victim is None:
            out["note"] = "看不出我方是被告還是告訴人"
            out["ok"] = False
        return out

    # 民事、家事、行政、附帶民事
    items, flags = parse_civil_main(main_n, appellant, requester)
    claim = event_claim(desc_text(lines, hend)) if requester else None
    if claim:
        for it in items:
            if it.get("item") == "請求" and it.get("out") == "駁" and it.get("by") == requester:
                it["claim"] = claim
    cr = costs(drop_stray_digits(main_n))     # 和逐項同一份文字（夾在中文中間的雜訊數字會讓句子切不開）
    out["cost_ratio"] = cr
    # 請求金額 → 一部的比例
    lump_req, mon_req = claimed_amounts(rest, requester)
    if lump_req or mon_req:
        out["claimed"] = {"lump": lump_req, "monthly": mon_req}
    full_cost = cr is not None and ((requester == W and cr >= 0.999) or (requester == T and cr <= 0.001))
    for it in items:
        if it.get("by") == requester and it.get("granted") and it["item"] in ("金錢", "剩餘財產", "扶養費", "扶養費（每月）", "金錢（每月）", "剩餘財產"):
            req = mon_req if "每月" in it["item"] else lump_req
            if req and req >= it["granted"]:
                it["claimed"] = req
                # 訴訟費用全由對方負擔、主文又沒有駁回：請求金額多半是從理由抓錯的（含利息、減縮前的數字）
                if it["granted"] < req * 0.995 and not (full_cost and it.get("out") == "准"):
                    it["out"] = "一部"
    # 1.2：聲明沒寫名字（只寫「原告」「聲請人」）讀不到的，用身分讀；只替主文本來就是一部的項目補請求金額算比例
    lump_r2, mon_r2 = claimed_by_role(rest, requester, [r for r, sd in role_side.items() if sd == requester])
    for it in items:
        if (it.get("by") == requester and it.get("out") == "一部" and it.get("granted") and not it.get("claimed")
                and it["item"] in ("金錢", "剩餘財產", "扶養費", "扶養費（每月）", "金錢（每月）")):
            req = mon_r2 if "每月" in it["item"] else lump_r2
            if not req or it["granted"] >= req * 0.995:
                continue        # 這一項其實全准：一部是別的部分（另一項被駁回）造成的，比例照費用算
            r = it["granted"] / req
            if cr is not None and cr != 0.5 and abs(r - (cr if requester == W else 1 - cr)) >= 0.35:
                continue        # 和法院的訴訟費用分法差太多：多半是請求金額讀錯，比例照費用算（兩造各自負擔＝0.5 看不出比例，不比）
            it["claimed"] = req
            out.setdefault("claimed", {"lump": lump_r2, "monthly": mon_r2})
    if T not in sides:
        # 表頭沒有對造（陳報遺產清冊、拋棄繼承…）：主文裡的〔對造〕是被繼承人這種第三人，不是對方的請求
        items = [it for it in items if not (it.get("by") == T and it.get("item") in ("非金錢", "確認"))]
    out["items"] = [{k: (SIDE.get(v, v) if k == "by" else v) for k, v in it.items()} for it in items]
    # 沒有對造的非訟事件（認可收養、選任監護人…）程序費用本來就由聲請人出，看不出勝敗
    noncont = bool(NONCONT_RE.search(main_n)) and div != "刑事"
    if typ == "裁定" and area == "家事" and not items:
        noncont = True      # 家事非訟的程序費用依法多由聲請人負擔：主文只讀到費用那句，看不出勝敗
    res, ratio = score_items(items, cr if T in sides and not noncont else None, appellant)
    if noncont and res == "敗" and all(it.get("item") in ("確認", "非金錢", "認可收養") and it.get("by") == T for it in items):
        res, ratio = None, None
        out["note"] = "非訟事件，我方是相對人時常是同意的一方，要人看"
    money_like = {"金錢", "金錢（每月）", "扶養費", "扶養費（每月）", "剩餘財產", "請求"}
    if res in ("勝", "敗") and any(it.get("item") in money_like for it in items) and missing_numbers(main_n):
        # 漏掉的那一行可能是「其餘之訴駁回」或部分准許：全勝、全敗都不敢說
        res, ratio = None, None
        out["note"] = "主文編號跳號，可能有一行沒辨識到，要人看"
    out["result"], out["ratio"] = res, ratio
    out["ok"] = res is not None
    if not items and cr is None:
        out["note"] = "主文讀不出項目"
    elif res is None and any(it.get("item") == "分割" for it in items):
        out["note"] = "分割方法在附表，要人看"
    if any(it.get("item") == "上訴" for it in items) and not any(it.get("item") not in ("上訴",) for it in items):
        ap = next(it for it in items if it["item"] == "上訴")
        if not ap["reverse"] and (ap["dismiss"] or ap["dismiss_part"]):
            out["appeal_maintain"] = True
            # 上訴及附帶上訴均駁回：兩方都沒改到，照原審；讀不到原審時這一份自己是一部
            both = {"我方", "對造"} <= set(ap["dismiss"]) | set(ap["dismiss_part"])
            out["appellant"] = "兩造" if both else SIDE.get(appellant)
    return out


def score_items(items, cost_ratio, appellant):
    """逐項 → (勝／一部／敗, 比例)。"""
    res = []
    ratios = []
    sub = [it for it in items if it.get("item") not in ("上訴", "會面交往")]
    for it in sub:
        if it["item"] == "親權":
            v = {"我方": "勝", "對造": "敗"}.get(it.get("who"))
            if it.get("who") == "共同":
                # 共同親權：主要照顧者是我方（或只有對造拿到會面交往＝孩子跟我方住）＝勝，否則一部
                main = it.get("main") or next((("對造" if x["who"] == "我方" else "我方") for x in items
                                              if x.get("item") == "會面交往" and x.get("who") in ("我方", "對造")), None)
                v = "勝" if main == "我方" else "一部"
            if v:
                res.append(v)
            continue
        by = it.get("by")
        if by not in (W, T):
            continue
        out = it.get("out")
        if it["item"] == "分割" and out == "准":
            continue            # 分割方法、各人分多少在附表，主文看不出誰贏
        if out == "准":
            res.append("勝" if by == W else "敗")
        elif out == "駁":
            res.append("敗" if by == W else "勝")
        elif out == "一部":
            res.append("一部")
            if it.get("claimed") and it.get("granted"):
                r = it["granted"] / it["claimed"]
                ratios.append(r if by == W else 1 - r)
    ap = next((it for it in items if it.get("item") == "上訴"), None)
    if ap and sub:
        if ap["dismiss_part"]:
            # 「其餘上訴駁回」：上訴只成功一部分，改判那部分的逐項再好，整體也只是一部
            #（只有「原判決關於…部分廢棄」不算：上訴人本來就只就輸的那部分上訴）
            res.append("一部")
        elif ap["reverse"] == "part" and appellant == T and not any(x.get("by") == W and x.get("out") == "准" for x in sub):
            res.append("一部")      # 對造上訴只改了一部分：原審判給我方的其餘部分還在
            #（改判後主文另外命對造給付我方＝改的是我方附帶上訴的那部分，不算）
    if ap and not sub:
        dis = set(ap["dismiss"]) | set(ap["dismiss_part"])
        if ap["reverse"] in ("full", "part") and not ap["dismiss_part"] and appellant:
            # 上訴人要的都改判了（含發回更審）：我方上訴＝勝；對造上訴全部改判＝敗、只改一部分＝一部
            res.append("勝" if appellant == W else ("敗" if ap["reverse"] == "full" else "一部"))
        elif ap["reverse"] == "part" or ap["dismiss_part"]:
            res.append("一部")
        elif dis == {"我方", "對造"}:
            res.append("一部")
        elif dis:
            # 上訴駁回：維持原審，由整件的規則去抄原審；這裡先給上訴這一層的結果
            res.append("敗" if dis == {"我方"} else "勝")
    if not res:
        if cost_ratio is None:
            return None, None
        if cost_ratio >= 0.999:
            return "勝", 1.0
        if cost_ratio <= 0.001:
            return "敗", 0.0
        return "一部", cost_ratio
    # 對帳：只有金錢請求時，訴訟費用的分法和「全勝／全敗」對不上，多半是「其餘之訴駁回」沒讀到 → 一部
    #（兩造各自負擔＝0.5 不算，家事常這樣分）
    money = {"金錢", "金錢（每月）", "扶養費", "扶養費（每月）", "剩餘財產", "請求"}
    money_only = bool(sub) and all(it.get("item") in money for it in sub)
    if money_only and cost_ratio is not None and cost_ratio != 0.5:
        if all(r == "勝" for r in res) and cost_ratio < 0.999:
            return "一部", round(cost_ratio, 3)
        if all(r == "敗" for r in res) and cost_ratio > 0.001:
            return "一部", round(cost_ratio, 3)
    if all(r == "勝" for r in res):
        return "勝", 1.0
    if all(r == "敗" for r in res):
        return "敗", 0.0
    ratio = None
    if ratios:
        ratio = sum(ratios) / len(ratios)
    elif cost_ratio is not None and 0 < cost_ratio < 1:
        ratio = cost_ratio
    return "一部", (round(ratio, 3) if ratio is not None else None)


# ─────────────────────────────── 整件 ───────────────────────────────
END_LABEL = {
    "judgment": "判決", "fam_ruling": "裁定", "noprosecute": "不起訴", "deferred": "緩起訴", "indict": "起訴",
    "settle": "和解／調解成立", "title": "取得執行名義", "other_ruling": "其他裁定", "withdraw": "撤回",
    "agreement": "自行和解", "none": "沒有結果文件",
}


def decide_case(parsed, crm_docs):
    """parsed：每份讀過的文件（parse_document 的輸出，另加 created_at）；crm_docs：全部文件（kind、created_at）。
    回傳整件的結果欄位。"""
    filed = {p["doc_id"] for p in parsed if p.get("nondecision") and p.get("doc_id")}      # 其實是書狀、筆錄的：不算這件有那種文件
    kinds = [d["kind"] for d in crm_docs if d.get("kind") and d.get("id") not in filed]
    has = lambda *ks: any(k in kinds for k in ks)  # noqa: E731
    subst = [p for p in parsed if p.get("kind") != "confirm" and not p.get("procedural") and not p.get("nondecision") and p.get("level") is not None]
    court = [p for p in subst if (p.get("level") or 0) >= 1]
    pros = [p for p in subst if p.get("level") == 0]
    # 同一案號只留一份（資訊多的）
    seen = {}
    for p in court:
        cno = p.get("case_no")
        key = (p.get("court"), cno and (cno["year"], cno["word"], cno["no"])) if cno else ("?", id(p))
        if key not in seen or (p.get("ok") and not seen[key].get("ok")):
            seen[key] = p
    court = list(seen.values())
    confirms = [p for p in parsed if p.get("kind") == "confirm" and p.get("confirmed_on")]
    row = {"has_confirm": has("confirm"), "confirmed_on": max((p["confirmed_on"] for p in confirms), default=None)}

    def last_created(ks):
        xs = [d["created_at"] for d in crm_docs if d.get("kind") in ks and d.get("created_at")]
        return max(xs) if xs else None

    final = None
    if court:
        top = max(p.get("level") or 1 for p in court)
        tops = [p for p in court if (p.get("level") or 1) == top]
        tops.sort(key=lambda p: (bool(p.get("result") or p.get("crim_level") or p.get("appeal_maintain")),
                                 "判決" in (p.get("type") or ""), p.get("date") or p.get("stamp") or p.get("created_at") or ""))
        final = tops[-1]
        # 刑事判決＋附帶民事判決一起算；只有一邊是刑事、兩邊領域都讀得出才併（保護令這類讀錯成民事的不能混進來）
        group = [p for p in tops if p is final or (p.get("area") and final.get("area") and p["area"] != final["area"]
                                                     and "刑事" in (p["area"], final["area"]))]
        res_list = []
        is_judg = "判決" in (final.get("type") or ("判決" if final.get("kind") == "judgment" else ""))   # 標題讀不到就看檔名分類
        basis = "判決" if is_judg else "裁定"
        for p in group:
            r = p.get("result")
            if p.get("appeal_maintain"):
                lower = [q for q in court if (q.get("level") or 1) < top and q.get("area") == p.get("area")]
                lower.sort(key=lambda q: (q.get("level") or 1, q.get("date") or q.get("stamp") or q.get("created_at") or ""))
                if lower and lower[-1].get("result"):
                    r = lower[-1]["result"]
                    basis = "上訴後維持原判"
                    if p is final:
                        row["claims_from"] = "原審"
                        row["_lower"] = lower[-1]
                elif p.get("appellant") in ("我方", "對造"):
                    r = "敗" if p["appellant"] == "我方" else "勝"
                    basis = "上訴駁回（維持原判）"
                elif p.get("appellant") == "兩造":
                    basis = "上訴駁回（維持原判）"       # 兩方的上訴都駁回、讀不到原審：照這一份（一部）
                elif p.get("appellant") == "檢察官" and p.get("victim") is False:
                    r = None
                    basis = "檢察官上訴駁回（維持原判）"
            if r:
                res_list.append(r)
        result = None
        if res_list:
            result = "勝" if all(r == "勝" for r in res_list) else ("敗" if all(r == "敗" for r in res_list) else "一部")
        row.update({"result": result, "result_basis": basis})
        src = row.get("_lower") if row.get("claims_from") == "原審" else final
        row["ratio"] = src.get("ratio") if src else None
        crim_src = next((p for p in group if p.get("area") == "刑事" and p.get("crim_level")), None)
        if crim_src is None and row.get("claims_from") == "原審" and row["_lower"].get("crim_level"):
            crim_src = row["_lower"]
        if crim_src:
            row["crim_level"] = crim_src["crim_level"]
            row["part_acquit"] = crim_src.get("part_acquit")
        row["victim"] = next((p.get("victim") for p in group + sorted(court, key=lambda q: -(q.get("level") or 1)) if p.get("victim") is not None), None)
        end = "judgment" if is_judg else "fam_ruling"
        # 判決（裁定）之後又和解、調解、撤回：結案方式記後者，判決結果照算
        fin_up = final.get("created_at") or ""
        later_settle = last_created(("settle_court", "mediate"))
        later_wd = last_created(("withdraw",))
        if later_settle and later_settle > fin_up:
            end, row["after_decision"] = "settle", "和解／調解"
        elif later_wd and later_wd > fin_up:
            end, row["after_decision"] = "withdraw", "撤回"
    elif pros:
        pros.sort(key=lambda p: (p.get("date") or p.get("stamp") or p.get("created_at") or ""))
        # 起訴書常常只列被告：我方是告訴人時那份讀不出立場。同一件別份讀得出（而且沒有互相矛盾）就套用
        vics = {p.get("victim") for p in pros if p.get("victim") is not None}
        if len(vics) == 1:
            vic = vics.pop()
            src = next(p for p in reversed(pros) if p.get("victim") is not None)
            for p in pros:
                if p.get("result") is None and not (p.get("withdrawn") and vic) and p.get("crim_level") in PROS_RESULT[vic]:
                    p["result"], p["victim"] = PROS_RESULT[vic][p["crim_level"]], vic
                    p["our_roles"] = ["告訴人"] if vic else ["被告"]
                    p["side_basis"] = src.get("side_basis")
        numbered = [p for p in pros if p.get("case_no") and (p.get("result") or p.get("withdrawn"))]
        final = numbered[-1] if numbered else pros[-1]      # 送達證書這類讀不到案號的頁不當最後一份
        res, basis = final.get("result"), "檢察官" + (final.get("crim_level") or "")
        # 同一個偵查案號同時有起訴與不起訴（不同罪名分開處分）：一部（再議發回後重新偵查會換新案號，不會混進來）
        same = [p for p in numbered if p["case_no"] == final.get("case_no") and p.get("result")]
        split = len({p["result"] for p in same}) > 1
        if split:
            res = "一部"
            basis = "檢察官" + "＋".join(sorted({p.get("crim_level") or "" for p in same}))
        row.update({"result": res, "result_basis": basis,
                    "crim_level": final.get("crim_level"), "victim": final.get("victim")})
        end = {"不起訴": "noprosecute", "緩起訴": "deferred"}.get(final.get("crim_level"), "indict")
        if split and any(p.get("crim_level") in ("起訴", "簡易處刑") for p in same):
            end = "indict"
        if final.get("withdrawn") and final.get("victim") and not split:
            # 我方是告訴人、和解或調解後撤回告訴才不起訴：等於和解，不算勝敗
            end = "settle"
            row.update({"result": None, "result_basis": "告訴人撤回告訴"})
    else:
        row.update({"result": None, "result_basis": None})
        if has("judgment"):
            end = "judgment"
        elif has("protect"):
            end = "fam_ruling"
        elif has("noprosecute"):
            end = "noprosecute"
        elif has("deferred"):
            end = "deferred"
        elif has("indict"):
            end = "indict"
        elif has("settle_court", "mediate"):
            end = "settle"
        elif has("payorder", "note", "enforce"):
            end = "title"
        elif any(p.get("kind") == "ruling" and not p.get("procedural") and not p.get("nondecision") for p in parsed):
            end = "fam_ruling" if any(p.get("area") == "家事" and not p.get("procedural") and not p.get("nondecision") for p in parsed) else "other_ruling"
        elif has("withdraw"):
            end = "withdraw"
        elif has("agreement"):
            end = "agreement"
        elif has("ruling"):
            end = "other_ruling"          # 只讀到補費、移送這類程序裁定（家事也一樣）
        else:
            end = "none"
    row["end_way"] = END_LABEL[end]
    row["final"] = None
    if final:
        row["final"] = {k: final.get(k) for k in ("kind", "type", "div", "court", "case_no", "level", "date", "area", "stage") if final.get(k) is not None}
        row["our_roles"] = final.get("our_roles")
        row["side_basis"] = final.get("side_basis")
        src = row.get("_lower") if row.get("claims_from") == "原審" else final
        row["items"] = (src or {}).get("items") or []
        if src and src.get("sentence"):
            row["sentence"] = src["sentence"]
        if final.get("crimes"):
            row["crimes"] = final["crimes"]
        if final.get("deferred_years"):
            row["deferred_years"] = final["deferred_years"]
        row["area"] = final.get("area") or ("刑事" if final.get("level") == 0 else None)
    row.pop("_lower", None)
    # 狀態
    need_read = [p for p in parsed if p.get("kind") != "confirm" and not p.get("nondecision")]
    if final is None and not need_read:
        row["parse_status"] = "不需辨識"
    elif final is None and (row["end_way"] in ("和解／調解成立", "自行和解", "撤回", "取得執行名義")
                            or all(p.get("procedural") for p in need_read)):
        row["parse_status"] = "不需辨識"       # 讀到的只有補費、移送這類程序裁定，結案方式本身就是結果
    elif final is None:
        row["parse_status"] = "待人工確認"
    elif row.get("result") is None and not (row.get("crim_level") and row.get("victim") is not None):
        row["parse_status"] = "待人工確認"
    else:
        row["parse_status"] = "已讀出"
    notes = sorted({p["note"] for p in parsed if p.get("note")})
    if not notes and row["parse_status"] == "待人工確認":
        # 給點選的主管一句話：卡在哪裡
        if final is None:
            notes = ["文件讀不出是哪一種（判決、裁定、處分書）"]
        elif not row.get("our_roles"):
            notes = ["分不出我方是哪一方"]
        elif row.get("area") == "刑事":
            notes = ["主文讀不出刑度"]
        else:
            notes = ["主文讀不出勝敗"]
    if notes:
        row["parse_note"] = "；".join(notes)[:200]
    return row
