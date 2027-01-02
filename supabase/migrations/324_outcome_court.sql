-- 324: 勝敗統計加「法院」維度，彙總區間由近 24 個月改為近 70 個月
--
-- 322／323 的勝敗只有案類、案由種類兩個維度，事務所版圖選了法院就沒有勝敗可看。這裡：
--   1. outcome_group_month_stats 加 court（裁判法院，口徑同 lawyer_month_stats.court_name：38 個機關層級）。
--      舊列 court=''，要有值得用新程式重跑 outcomefill --force（2021-01 起 70 個月已重跑）。
--   2. 新表 firm_outcome_court_stats（事務所×案類×立場×案由種類×法院）＋ outcome_court_baseline（同法院基準）。
--      既有的 firm_outcome_stats／outcome_baseline 不動（全國口徑），已上線的前端不受影響。
--   3. refresh_outcome_stats() 預設區間 24 → 70 個月（2021-01 起的素材全用；仍以最新資料月為終點往回滾）。
--   4. RPC firm_outcome_court_ranking(p_court, p_cat, p_group, p_min)：回傳欄位同 firm_outcome_ranking，
--      「與同類相比」的基準＝同法院×案類×立場×案由種類。
--
-- ⚠️ 套用順序：先套本檔、再更新程式。upload 是「先刪該月再插入」，欄位不存在時插入失敗會把該月清空。

BEGIN;

ALTER TABLE outcome_group_month_stats ADD COLUMN IF NOT EXISTS court text NOT NULL DEFAULT '';
ALTER TABLE outcome_group_month_stats DROP CONSTRAINT IF EXISTS outcome_group_month_stats_pkey;
ALTER TABLE outcome_group_month_stats ADD PRIMARY KEY (ym, lawyers, cat, side, ck, court);

CREATE TABLE IF NOT EXISTS firm_outcome_court_stats (
  firm_name   text NOT NULL,
  cat         text NOT NULL,
  side        text NOT NULL,
  cause_group text NOT NULL,
  court       text NOT NULL,
  n           int  NOT NULL DEFAULT 0,
  win         int  NOT NULL DEFAULT 0,
  part        int  NOT NULL DEFAULT 0,
  lose        int  NOT NULL DEFAULT 0,
  part_hi     int  NOT NULL DEFAULT 0,
  part_mid    int  NOT NULL DEFAULT 0,
  part_lo     int  NOT NULL DEFAULT 0,
  PRIMARY KEY (court, firm_name, cat, side, cause_group)
);

CREATE TABLE IF NOT EXISTS outcome_court_baseline (
  court       text NOT NULL,
  cat         text NOT NULL,
  side        text NOT NULL,
  cause_group text NOT NULL,
  n           int  NOT NULL DEFAULT 0,
  win         int  NOT NULL DEFAULT 0,
  part        int  NOT NULL DEFAULT 0,
  lose        int  NOT NULL DEFAULT 0,
  PRIMARY KEY (court, cat, side, cause_group)
);

ALTER TABLE firm_outcome_court_stats ENABLE ROW LEVEL SECURITY;
ALTER TABLE outcome_court_baseline   ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "auth_read_focs" ON firm_outcome_court_stats;
DROP POLICY IF EXISTS "auth_read_ocb"  ON outcome_court_baseline;
CREATE POLICY "auth_read_focs" ON firm_outcome_court_stats FOR SELECT USING (auth.uid() IS NOT NULL);
CREATE POLICY "auth_read_ocb"  ON outcome_court_baseline   FOR SELECT USING (auth.uid() IS NOT NULL);
REVOKE ALL ON firm_outcome_court_stats, outcome_court_baseline FROM anon;
GRANT SELECT ON firm_outcome_court_stats, outcome_court_baseline TO authenticated, service_role;

-- 與 323 相同，多彙總法院層兩張表；預設區間改 70 個月。
-- 事務所歸戶的素材（hit）先落暫存表，全國與法院層共用，免得 unnest 兩次。
CREATE OR REPLACE FUNCTION refresh_outcome_stats(p_months int DEFAULT 70) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = public
SET statement_timeout = '900s'
AS $$
DECLARE last_ym text; cutoff text;
BEGIN
  SELECT max(ym) INTO last_ym FROM outcome_group_month_stats;
  TRUNCATE lawyer_outcome_stats, firm_outcome_stats, outcome_baseline,
           firm_outcome_court_stats, outcome_court_baseline;
  IF last_ym IS NULL THEN
    RETURN;
  END IF;
  cutoff := to_char(to_date(last_ym || '01', 'YYYYMMDD') - make_interval(months => p_months - 1), 'YYYYMM');

  INSERT INTO lawyer_outcome_stats (name, cat, side, n, win, part, lose, part_hi, part_mid, part_lo)
  SELECT ln.name, g.cat, g.side, sum(g.n)::int, sum(g.win)::int, sum(g.part)::int, sum(g.lose)::int,
         sum(g.part_hi)::int, sum(g.part_mid)::int, sum(g.part_lo)::int
  FROM outcome_group_month_stats g
  CROSS JOIN LATERAL unnest(g.lawyers) AS ln(name)
  WHERE g.ym >= cutoff
  GROUP BY 1, 2, 3;

  DROP TABLE IF EXISTS _outcome_hit;
  CREATE TEMP TABLE _outcome_hit ON COMMIT DROP AS
  WITH firm AS (  -- 歸戶口徑＝047 firm_court_ranking／189 的 firm CTE
    SELECT name, min(coalesce(substring(firm_name from '^(.*?事務所)'), firm_name)) AS firm_name,
           count(*) AS k
    FROM lawyers_combined
    WHERE firm_name IS NOT NULL AND firm_name NOT LIKE '%未提供%'
    GROUP BY name
  ),
  hit AS (        -- 一列素材（一方代理團）對到的事務所，同所多人只留一列
    SELECT DISTINCT g.ym, g.lawyers, g.cat, g.side, g.ck, g.court, g.n, g.win, g.part, g.lose,
                    g.part_hi, g.part_mid, g.part_lo, f.firm_name
    FROM outcome_group_month_stats g
    CROSS JOIN LATERAL unnest(g.lawyers) AS ln(name)
    JOIN firm f ON f.name = ln.name AND f.k = 1
    WHERE g.ym >= cutoff
  )
  SELECT h.firm_name, h.cat, h.side, coalesce(m.cause_group, '其他') AS cause_group, h.court,
         sum(h.n)::int AS n, sum(h.win)::int AS win, sum(h.part)::int AS part, sum(h.lose)::int AS lose,
         sum(h.part_hi)::int AS part_hi, sum(h.part_mid)::int AS part_mid, sum(h.part_lo)::int AS part_lo
  FROM hit h LEFT JOIN cause_group_map m ON m.ck = h.ck
  GROUP BY 1, 2, 3, 4, 5;

  INSERT INTO firm_outcome_stats (firm_name, cat, side, cause_group, n, win, part, lose, part_hi, part_mid, part_lo)
  SELECT firm_name, cat, side, cause_group, sum(n)::int, sum(win)::int, sum(part)::int, sum(lose)::int,
         sum(part_hi)::int, sum(part_mid)::int, sum(part_lo)::int
  FROM _outcome_hit
  GROUP BY 1, 2, 3, 4;

  INSERT INTO firm_outcome_court_stats (firm_name, cat, side, cause_group, court, n, win, part, lose, part_hi, part_mid, part_lo)
  SELECT firm_name, cat, side, cause_group, court, n, win, part, lose, part_hi, part_mid, part_lo
  FROM _outcome_hit
  WHERE court <> '';

  INSERT INTO outcome_baseline (cat, side, cause_group, n, win, part, lose, part_hi, part_mid, part_lo, from_ym, to_ym)
  SELECT g.cat, g.side, coalesce(m.cause_group, '其他'),
         sum(g.n)::int, sum(g.win)::int, sum(g.part)::int, sum(g.lose)::int,
         sum(g.part_hi)::int, sum(g.part_mid)::int, sum(g.part_lo)::int, cutoff, last_ym
  FROM outcome_group_month_stats g LEFT JOIN cause_group_map m ON m.ck = g.ck
  WHERE g.ym >= cutoff
  GROUP BY 1, 2, 3;

  INSERT INTO outcome_court_baseline (court, cat, side, cause_group, n, win, part, lose)
  SELECT g.court, g.cat, g.side, coalesce(m.cause_group, '其他'),
         sum(g.n)::int, sum(g.win)::int, sum(g.part)::int, sum(g.lose)::int
  FROM outcome_group_month_stats g LEFT JOIN cause_group_map m ON m.ck = g.ck
  WHERE g.ym >= cutoff AND g.court <> ''
  GROUP BY 1, 2, 3, 4;

  DROP TABLE IF EXISTS _outcome_hit;
END;
$$;
REVOKE EXECUTE ON FUNCTION refresh_outcome_stats(int) FROM PUBLIC, anon, authenticated;
GRANT  EXECUTE ON FUNCTION refresh_outcome_stats(int) TO service_role;

-- 單一法院的事務所勝敗：欄位同 firm_outcome_ranking；p_cat NULL＝民事＋家事＋行政，p_group NULL＝全部案由種類
CREATE OR REPLACE FUNCTION firm_outcome_court_ranking(p_court text, p_cat text DEFAULT NULL,
                                                      p_group text DEFAULT NULL, p_min int DEFAULT 1)
RETURNS TABLE (firm_name text, n bigint, decided bigint, win bigint, part bigint, lose bigint,
               win_rate numeric, lose_rate numeric, exp_win_rate numeric, exp_lose_rate numeric,
               win_diff numeric, lose_diff numeric,
               part_hi bigint, part_mid bigint, part_lo bigint)
LANGUAGE sql STABLE
SET search_path = public
AS $$
  WITH f AS (
    SELECT * FROM firm_outcome_court_stats
    WHERE court = p_court
      AND CASE WHEN p_cat IS NULL THEN cat IN ('民事', '家事', '行政') ELSE cat = p_cat END
      AND (p_group IS NULL OR cause_group = p_group)
  ),
  b AS (
    SELECT cat, side, cause_group,
           win::numeric  / nullif(win + part + lose, 0) AS w,
           lose::numeric / nullif(win + part + lose, 0) AS l
    FROM outcome_court_baseline
    WHERE court = p_court
  ),
  a AS (
    SELECT f.firm_name, sum(f.n) AS n, sum(f.win + f.part + f.lose) AS decided,
           sum(f.win) AS win, sum(f.part) AS part, sum(f.lose) AS lose,
           sum((f.win + f.part + f.lose) * b.w) AS ew,
           sum((f.win + f.part + f.lose) * b.l) AS el,
           sum(f.part_hi) AS part_hi, sum(f.part_mid) AS part_mid, sum(f.part_lo) AS part_lo
    FROM f LEFT JOIN b USING (cat, side, cause_group)
    GROUP BY f.firm_name
    HAVING sum(f.win + f.part + f.lose) >= p_min
  )
  SELECT firm_name, n, decided, win, part, lose,
         round(win  / decided::numeric, 3), round(lose / decided::numeric, 3),
         round(ew / decided, 3), round(el / decided, 3),
         round(win  / decided::numeric - ew / decided, 3),
         round(lose / decided::numeric - el / decided, 3),
         part_hi, part_mid, part_lo
  FROM a
  ORDER BY decided DESC;
$$;
REVOKE EXECUTE ON FUNCTION firm_outcome_court_ranking(text, text, text, int) FROM PUBLIC, anon;
GRANT  EXECUTE ON FUNCTION firm_outcome_court_ranking(text, text, text, int) TO authenticated, service_role;

NOTIFY pgrst, 'reload schema';

COMMIT;
