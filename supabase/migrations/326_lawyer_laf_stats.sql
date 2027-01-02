-- ============================================================
-- 326: 法扶標註件數（律師／事務所的案件有多少比例是法扶案）
-- ============================================================
-- 由來（2027-01-02）：想知道「哪些律師、事務所的案件有多少比例是法扶案」。裁判書當事人欄會在
--   律師姓名後面用括號標「法扶律師」（例：選任辯護人 張三律師（法扶律師）），但解析時這個片語
--   只被 RE_BAD_NAME 當假人名濾掉、沒留旗標。
--
-- 口徑（前端註腳照這段）：
--   * 單位＝律師×裁判書的署名（名目署名口徑，同 lawyer_month_stats.case_count）；一份裁判書上
--     兩位同所律師都標法扶＝2 件，分母也是名目署名，兩邊同一把尺。
--   * 標註是逐位律師掛的：姓名後緊接的括號內含「扶助」或「法扶」即算（法扶律師／法律扶助律師／
--     法律扶助／法扶／扶助律師／法律扶助基金會指派；全形半形括號）。指定、公設、義務辯護不算。
--   * 是下限：書記官不一定標。用只辦法扶案的法扶基金會專職律師當樣本（16 位、2026 年 370 筆），
--     標註覆蓋率整體 70%；刑事 78%、民事 74%、家事 60%、行政 27%；最高法院一律不標。
--   * 依姓名彙總，同名律師是合併值（前端沿用 name_ambiguous 標 *）；事務所層同名律師不計
--     （lawyer_firm_lookup 只收名冊姓名唯一者，歸戶同 047／266 事務所版圖）。
--   * 素材自 2021-01 起；「近 5 年」視窗錨在 lawyer_month_stats 最新月（與 lawyer_judgment_stats
--     同一個錨），分母直接讀 lawyer_judgment_stats。
--
-- 為什麼開窄表而不是在 lawyer_month_stats 加欄：lawyer_month_stats 是寬表（causes／doctypes jsonb），
--   被十幾支 rollup 讀；加欄的話回填得把每個月整表刪後重插（連 causes 一起重灌），窄表回填只動
--   自己這一張，做法與 319 法院選任（lawyer_appoint_month_stats）相同。
--
-- 資料流：judgment_stats.py extract_lawyers_laf() → parse() 的 lawyer_laf → lawyer_laf_month_stats
--        → refresh_lawyer_laf_stats()（掛在 REFRESH_CHAIN，排在 refresh_lawyer_judgment_stats 之後）
--        → lawyer_laf_stats／firm_laf_stats。
-- 回填：`python judgment_stats.py laffill <起> <迄>`（judgment-laffill.yml 分 shard 跑）。
-- 事務所歸戶讀 lawyer_firm_lookup（由 refresh_firm_map_cache 維護：月更 refresh 鏈尾端＋每週名冊週掃），
--   所以名冊剛變動時事務所層最多落後一週。之後 firm_map_key()（mig 325）合併進來，可改用它歸戶。

BEGIN;

CREATE TABLE IF NOT EXISTS lawyer_laf_month_stats (
  name       text NOT NULL,
  court_name text NOT NULL,
  yyyymm     text NOT NULL,
  cat        text NOT NULL,
  case_count int  NOT NULL DEFAULT 0,
  PRIMARY KEY (yyyymm, name, court_name, cat)
);
CREATE INDEX IF NOT EXISTS idx_llms_name ON lawyer_laf_month_stats (name);

CREATE TABLE IF NOT EXISTS lawyer_laf_stats (
  name          text PRIMARY KEY,
  laf_5yr       int  NOT NULL DEFAULT 0,   -- 近 5 年帶法扶標註的署名件數
  cases_5yr     int  NOT NULL DEFAULT 0,   -- 分母：lawyer_judgment_stats.cases_5yr（同一視窗）
  laf_total     int  NOT NULL DEFAULT 0,   -- 2021-01 起累計
  laf_cats_5yr  jsonb,                     -- {案類: 法扶件數}
  cats_5yr      jsonb,                     -- {案類: 全部件數}（分母，抄自 lawyer_judgment_stats）
  by_year       jsonb,                     -- {年: 法扶件數}
  first_yyyymm  text,
  last_yyyymm   text,
  refreshed_at  timestamptz DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_lls_laf5 ON lawyer_laf_stats (laf_5yr DESC);

CREATE TABLE IF NOT EXISTS firm_laf_stats (
  firm_name      text PRIMARY KEY,         -- 同 lawyer_firm_lookup.firm_name（截到第一個「事務所」）
  lawyers_n      int  NOT NULL DEFAULT 0,  -- 歸戶到本所、近 5 年有出庭的律師數
  laf_lawyers_n  int  NOT NULL DEFAULT 0,  -- 其中有法扶標註的律師數
  cases_5yr      int  NOT NULL DEFAULT 0,  -- 名目署名件數（各律師 cases_5yr 加總，未去重）
  laf_5yr        int  NOT NULL DEFAULT 0,
  laf_cats_5yr   jsonb,
  cats_5yr       jsonb,
  refreshed_at   timestamptz DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_fls_laf5 ON firm_laf_stats (laf_5yr DESC);

COMMENT ON TABLE lawyer_laf_month_stats IS
  '律師×法院×月×案類 帶「法扶律師」括號註記的裁判書署名件數（judgment_stats.py extract_lawyers_laf；下限）';
COMMENT ON TABLE lawyer_laf_stats IS
  '律師的法扶標註彙總（依姓名；近 5 年＝lawyer_month_stats 最新月往前 60 個月）；refresh_lawyer_laf_stats() 整表重建';
COMMENT ON TABLE firm_laf_stats IS
  '事務所的法扶標註彙總（lawyer_firm_lookup 歸戶、同名律師不計、名目署名口徑）；refresh_lawyer_laf_stats() 整表重建';

ALTER TABLE lawyer_laf_month_stats ENABLE ROW LEVEL SECURITY;
ALTER TABLE lawyer_laf_stats       ENABLE ROW LEVEL SECURITY;
ALTER TABLE firm_laf_stats         ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "auth_read_llms" ON lawyer_laf_month_stats;
DROP POLICY IF EXISTS "auth_read_lls"  ON lawyer_laf_stats;
DROP POLICY IF EXISTS "auth_read_fls"  ON firm_laf_stats;
CREATE POLICY "auth_read_llms" ON lawyer_laf_month_stats FOR SELECT USING (auth.uid() IS NOT NULL);
CREATE POLICY "auth_read_lls"  ON lawyer_laf_stats       FOR SELECT USING (auth.uid() IS NOT NULL);
CREATE POLICY "auth_read_fls"  ON firm_laf_stats         FOR SELECT USING (auth.uid() IS NOT NULL);
REVOKE ALL ON lawyer_laf_month_stats, lawyer_laf_stats, firm_laf_stats FROM anon;

-- 整表重建（兩張彙總表同一個交易）。月表還沒有任何列時清空後返回。
CREATE OR REPLACE FUNCTION refresh_lawyer_laf_stats() RETURNS void
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = public
SET statement_timeout = '300s'
AS $$
DECLARE cutoff text;
BEGIN
  SELECT to_char(to_date(max(yyyymm) || '01', 'YYYYMMDD') - interval '59 months', 'YYYYMM')
    INTO cutoff FROM lawyer_month_stats;

  TRUNCATE lawyer_laf_stats, firm_laf_stats;

  WITH tot AS (
    SELECT name, sum(case_count)::int AS laf_total,
           min(yyyymm) AS first_ym, max(yyyymm) AS last_ym
    FROM lawyer_laf_month_stats GROUP BY name
  ), c5 AS (
    SELECT name, sum(c)::int AS c, jsonb_object_agg(cat, c) AS cats FROM (
      SELECT name, cat, sum(case_count)::int AS c
      FROM lawyer_laf_month_stats WHERE yyyymm >= cutoff GROUP BY 1, 2
    ) s GROUP BY name
  ), yr AS (
    SELECT name, jsonb_object_agg(y, c) AS by_year FROM (
      SELECT name, left(yyyymm, 4) AS y, sum(case_count)::int AS c
      FROM lawyer_laf_month_stats GROUP BY 1, 2
    ) s GROUP BY name
  )
  INSERT INTO lawyer_laf_stats
    (name, laf_5yr, cases_5yr, laf_total, laf_cats_5yr, cats_5yr, by_year,
     first_yyyymm, last_yyyymm, refreshed_at)
  SELECT t.name, coalesce(c5.c, 0), coalesce(s.cases_5yr, 0), t.laf_total, c5.cats, s.cats_5yr,
         yr.by_year, t.first_ym, t.last_ym, now()
  FROM tot t
  LEFT JOIN c5 USING (name)
  LEFT JOIN yr USING (name)
  LEFT JOIN lawyer_judgment_stats s ON s.name = t.name;

  -- 事務所層：每位歸戶律師（名冊姓名唯一）的近 5 年件數與法扶件數加總。
  -- 裁判書用字與名冊不同的律師走 lawyer_name_alias（同 lawyers_with_stats）。
  WITH mem AS (
    SELECT f.firm_name, coalesce(a.judgment_name, f.name) AS jname
    FROM lawyer_firm_lookup f
    LEFT JOIN lawyer_name_alias a ON a.roster_name = f.name
  ), per AS (
    SELECT m.firm_name, m.jname, s.cases_5yr, s.cats_5yr,
           coalesce(l.laf_5yr, 0) AS laf_5yr, l.laf_cats_5yr
    FROM mem m
    JOIN lawyer_judgment_stats s ON s.name = m.jname AND s.cases_5yr > 0
    LEFT JOIN lawyer_laf_stats l ON l.name = m.jname
  ), head AS (
    SELECT firm_name, count(*)::int AS lawyers_n,
           count(*) FILTER (WHERE laf_5yr > 0)::int AS laf_lawyers_n,
           sum(cases_5yr)::int AS cases_5yr, sum(laf_5yr)::int AS laf_5yr
    FROM per GROUP BY firm_name
  ), cat_all AS (
    SELECT firm_name, jsonb_object_agg(cat, c) AS cats FROM (
      SELECT p.firm_name, e.key AS cat, sum(e.value::int)::int AS c
      FROM per p CROSS JOIN LATERAL jsonb_each_text(p.cats_5yr) e
      WHERE jsonb_typeof(p.cats_5yr) = 'object'
      GROUP BY 1, 2
    ) x GROUP BY firm_name
  ), cat_laf AS (
    SELECT firm_name, jsonb_object_agg(cat, c) AS cats FROM (
      SELECT p.firm_name, e.key AS cat, sum(e.value::int)::int AS c
      FROM per p CROSS JOIN LATERAL jsonb_each_text(p.laf_cats_5yr) e
      WHERE jsonb_typeof(p.laf_cats_5yr) = 'object'
      GROUP BY 1, 2
    ) x GROUP BY firm_name
  )
  INSERT INTO firm_laf_stats
    (firm_name, lawyers_n, laf_lawyers_n, cases_5yr, laf_5yr, laf_cats_5yr, cats_5yr, refreshed_at)
  SELECT h.firm_name, h.lawyers_n, h.laf_lawyers_n, h.cases_5yr, h.laf_5yr, cl.cats, ca.cats, now()
  FROM head h
  LEFT JOIN cat_all ca USING (firm_name)
  LEFT JOIN cat_laf cl USING (firm_name);
END $$;

REVOKE EXECUTE ON FUNCTION refresh_lawyer_laf_stats() FROM PUBLIC, anon, authenticated;
GRANT  EXECUTE ON FUNCTION refresh_lawyer_laf_stats() TO service_role;

COMMIT;
