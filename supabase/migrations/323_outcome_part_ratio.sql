-- 323: 一部勝訴再拆「偏勝／各半／偏敗」
--
-- 「一部」很寬（幾乎全勝到幾乎全敗都算）。判讀程式 case_outcome_parse.py 本來就會替一部勝訴算
-- 「勝的程度」ratio（0～1：金錢請求看訴訟費用負擔比例，多項請求看各項准駁），322 沒存。
-- 這裡把它分三桶存進來：part_hi＝偏勝（ratio ≥ 2/3）、part_mid＝各半、part_lo＝偏敗（ratio ≤ 1/3）。
-- part − (part_hi + part_mid + part_lo)＝算不出程度的一部（刑事的一部一律算不出：那是「有罪但不必入監」，
-- 另一種意思；家事非金錢請求多半也算不出）。
--
-- 舊程式上傳的列三欄都是 0（＝全部算不出），與新列相容；要有值得用新程式重跑 outcomefill --force。
-- ⚠️ 套用順序：先套本檔、再更新程式。upload 是「先刪該月再插入」，欄位不存在時插入失敗會把該月清空。

BEGIN;

ALTER TABLE outcome_group_month_stats
  ADD COLUMN IF NOT EXISTS part_hi  int NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS part_mid int NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS part_lo  int NOT NULL DEFAULT 0;
ALTER TABLE lawyer_outcome_stats
  ADD COLUMN IF NOT EXISTS part_hi  int NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS part_mid int NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS part_lo  int NOT NULL DEFAULT 0;
ALTER TABLE firm_outcome_stats
  ADD COLUMN IF NOT EXISTS part_hi  int NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS part_mid int NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS part_lo  int NOT NULL DEFAULT 0;
ALTER TABLE outcome_baseline
  ADD COLUMN IF NOT EXISTS part_hi  int NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS part_mid int NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS part_lo  int NOT NULL DEFAULT 0;

-- 與 322 相同，只多彙總三欄
CREATE OR REPLACE FUNCTION refresh_outcome_stats(p_months int DEFAULT 24) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = public
SET statement_timeout = '600s'
AS $$
DECLARE last_ym text; cutoff text;
BEGIN
  SELECT max(ym) INTO last_ym FROM outcome_group_month_stats;
  TRUNCATE lawyer_outcome_stats, firm_outcome_stats, outcome_baseline;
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

  INSERT INTO firm_outcome_stats (firm_name, cat, side, cause_group, n, win, part, lose, part_hi, part_mid, part_lo)
  WITH firm AS (  -- 歸戶口徑＝047 firm_court_ranking／189 的 firm CTE
    SELECT name, min(coalesce(substring(firm_name from '^(.*?事務所)'), firm_name)) AS firm_name,
           count(*) AS k
    FROM lawyers_combined
    WHERE firm_name IS NOT NULL AND firm_name NOT LIKE '%未提供%'
    GROUP BY name
  ),
  hit AS (        -- 一列素材（一方代理團）對到的事務所，同所多人只留一列
    SELECT DISTINCT g.ym, g.lawyers, g.cat, g.side, g.ck, g.n, g.win, g.part, g.lose,
                    g.part_hi, g.part_mid, g.part_lo, f.firm_name
    FROM outcome_group_month_stats g
    CROSS JOIN LATERAL unnest(g.lawyers) AS ln(name)
    JOIN firm f ON f.name = ln.name AND f.k = 1
    WHERE g.ym >= cutoff
  )
  SELECT h.firm_name, h.cat, h.side, coalesce(m.cause_group, '其他'),
         sum(h.n)::int, sum(h.win)::int, sum(h.part)::int, sum(h.lose)::int,
         sum(h.part_hi)::int, sum(h.part_mid)::int, sum(h.part_lo)::int
  FROM hit h LEFT JOIN cause_group_map m ON m.ck = h.ck
  GROUP BY 1, 2, 3, 4;

  INSERT INTO outcome_baseline (cat, side, cause_group, n, win, part, lose, part_hi, part_mid, part_lo, from_ym, to_ym)
  SELECT g.cat, g.side, coalesce(m.cause_group, '其他'),
         sum(g.n)::int, sum(g.win)::int, sum(g.part)::int, sum(g.lose)::int,
         sum(g.part_hi)::int, sum(g.part_mid)::int, sum(g.part_lo)::int, cutoff, last_ym
  FROM outcome_group_month_stats g LEFT JOIN cause_group_map m ON m.ck = g.ck
  WHERE g.ym >= cutoff
  GROUP BY 1, 2, 3;
END;
$$;
REVOKE EXECUTE ON FUNCTION refresh_outcome_stats(int) FROM PUBLIC, anon, authenticated;
GRANT  EXECUTE ON FUNCTION refresh_outcome_stats(int) TO service_role;

-- 事務所排行：多回一部三桶（回傳欄位變了，要先 DROP）。其餘同 322。
DROP FUNCTION IF EXISTS firm_outcome_ranking(text, int);
CREATE FUNCTION firm_outcome_ranking(p_cat text DEFAULT NULL, p_min int DEFAULT 30)
RETURNS TABLE (firm_name text, n bigint, decided bigint, win bigint, part bigint, lose bigint,
               win_rate numeric, lose_rate numeric, exp_win_rate numeric, exp_lose_rate numeric,
               win_diff numeric, lose_diff numeric,
               part_hi bigint, part_mid bigint, part_lo bigint)
LANGUAGE sql STABLE
SET search_path = public
AS $$
  WITH f AS (
    SELECT * FROM firm_outcome_stats
    WHERE CASE WHEN p_cat IS NULL THEN cat IN ('民事', '家事', '行政') ELSE cat = p_cat END
  ),
  b AS (
    SELECT cat, side, cause_group,
           win::numeric  / nullif(win + part + lose, 0) AS w,
           lose::numeric / nullif(win + part + lose, 0) AS l
    FROM outcome_baseline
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
REVOKE EXECUTE ON FUNCTION firm_outcome_ranking(text, int) FROM PUBLIC, anon;
GRANT  EXECUTE ON FUNCTION firm_outcome_ranking(text, int) TO authenticated, service_role;

NOTIFY pgrst, 'reload schema';

COMMIT;
