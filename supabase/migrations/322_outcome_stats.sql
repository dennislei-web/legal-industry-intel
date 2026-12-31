-- ============================================================
-- 322: 公開裁判書的勝／一部／敗（律師、事務所、全體基準）
-- ============================================================
-- 由來（2026-12-31）：雷皓明律師問「喆律內部儀表板分析勝敗的邏輯，能不能拿來分析所有事務所」。
--   判讀程式（lawyer-dashboard 的 case_outcome_parse.py）認不出當事人姓名時，本來就會退而看
--   「本所律師是哪一方的代理人」；把每個代理團輪流當成「本所律師」，就能從任何一方的角度讀主文。
--   先拿喆律驗證（scripts/outcome_validate.py，2026-01~10 公開裁判 879 份對內部 case_outcomes）：
--     兩邊都讀出的 167 份結果相同 民事 95%／家事 97%／刑事 97%，勝敗相反 1 份。
--
-- 口徑（寫在這裡，前端說明文字照這段；不要叫「勝訴率」）：
--   * 單位＝一份裁判書上的一方當事人（代理團）。一、二審各算一份，不串審級；
--     上訴（抗告）駁回算上訴那方敗、對方勝。
--   * 只有公開裁判書。和解、調解、撤回、檢察官不起訴都不在內——同一份驗證裡，喆律以判決、裁定
--     結案的案件約 56% 查得到公開裁判，查不到的那些敗訴比例明顯較低（民事 8% 對 25%）。
--     所以這是「走到公開裁判的結果」，會高估敗訴，不能和內部儀表板的數字並排。
--   * 刑事裁定不讀；程序裁定、非結果文件不算。n＝讀到的份數，win+part+lose＝其中讀出結果的。
--   * side：P 攻方（原告、上訴人、聲請人、告訴人）／D 守方（被告、被上訴人、相對人；刑事＝辯護）／X 認不出。
--   * 事務所：一份裁判同所幾位律師共同列名只算一次（素材列存的是律師集合，歸戶後去重）；
--     歸戶沿用 047/189 的口徑（lawyers_combined、截到第一個「事務所」、同名律師不計、現任名冊回溯）。
--   * 律師個人：含掛名。主持律師掛名在全所案件上時，他的數字接近全所的數字，不宜拿來排名。
--   * 直接比比例會被案件組成帶著走，所以事務所排行同時給「期望值」：
--     把該所每一格（案類×立場×案由種類）的份數乘上全體在那一格的比例，加總起來——
--     實際 − 期望才是「同樣的案件組合下，比全體好或差多少」。
--
-- 資料流：judgment_stats.py parse()（extract_outcomes）→ outcome_group_month_stats（月表，逐月刪後插）
--        → refresh_outcome_stats()（三張彙總整表重建，掛進 REFRESH_CHAIN）
--        → lawyer_outcome_stats／firm_outcome_stats／outcome_baseline → firm_outcome_ranking()。
-- 回填：`python judgment_stats.py outcomefill <起> <迄>`（需 case_outcome_parse.py）。

BEGIN;

-- 素材：月 × 律師集合（一方的代理團）× 案類 × 立場 × 案由鍵
CREATE TABLE IF NOT EXISTS outcome_group_month_stats (
  ym      text   NOT NULL,
  lawyers text[] NOT NULL,          -- sorted；一份裁判上同一方的律師
  cat     text   NOT NULL,          -- 民事／家事／刑事／行政
  side    text   NOT NULL,          -- P／D／X
  ck      text   NOT NULL,          -- 「案類|正規化案由」，同 cause_group_map.ck
  n       int    NOT NULL DEFAULT 0,
  win     int    NOT NULL DEFAULT 0,
  part    int    NOT NULL DEFAULT 0,
  lose    int    NOT NULL DEFAULT 0,
  PRIMARY KEY (ym, lawyers, cat, side, ck)
);

CREATE TABLE IF NOT EXISTS lawyer_outcome_stats (
  name text NOT NULL,
  cat  text NOT NULL,
  side text NOT NULL,
  n    int  NOT NULL DEFAULT 0,
  win  int  NOT NULL DEFAULT 0,
  part int  NOT NULL DEFAULT 0,
  lose int  NOT NULL DEFAULT 0,
  PRIMARY KEY (name, cat, side)
);

CREATE TABLE IF NOT EXISTS firm_outcome_stats (
  firm_name   text NOT NULL,        -- 047/189 排行口徑歸戶名
  cat         text NOT NULL,
  side        text NOT NULL,
  cause_group text NOT NULL,
  n    int NOT NULL DEFAULT 0,
  win  int NOT NULL DEFAULT 0,
  part int NOT NULL DEFAULT 0,
  lose int NOT NULL DEFAULT 0,
  PRIMARY KEY (firm_name, cat, side, cause_group)
);

CREATE TABLE IF NOT EXISTS outcome_baseline (
  cat         text NOT NULL,
  side        text NOT NULL,
  cause_group text NOT NULL,
  n    int NOT NULL DEFAULT 0,
  win  int NOT NULL DEFAULT 0,
  part int NOT NULL DEFAULT 0,
  lose int NOT NULL DEFAULT 0,
  from_ym      text,
  to_ym        text,
  refreshed_at timestamptz DEFAULT now(),
  PRIMARY KEY (cat, side, cause_group)
);

COMMENT ON TABLE outcome_group_month_stats IS
  '公開裁判書勝敗素材：月×同一方律師集合×案類×立場×案由鍵（judgment_stats.py extract_outcomes）';
COMMENT ON TABLE lawyer_outcome_stats IS '律師個人近 N 月勝敗（依姓名、含掛名）；refresh_outcome_stats() 整表重建';
COMMENT ON TABLE firm_outcome_stats   IS '事務所近 N 月勝敗（同所共同列名去重）；refresh_outcome_stats() 整表重建';
COMMENT ON TABLE outcome_baseline     IS '全體有律師代理的一方近 N 月勝敗（期望值的基準）；refresh_outcome_stats() 整表重建';

ALTER TABLE outcome_group_month_stats ENABLE ROW LEVEL SECURITY;
ALTER TABLE lawyer_outcome_stats      ENABLE ROW LEVEL SECURITY;
ALTER TABLE firm_outcome_stats        ENABLE ROW LEVEL SECURITY;
ALTER TABLE outcome_baseline          ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "auth_read_ogms" ON outcome_group_month_stats;
DROP POLICY IF EXISTS "auth_read_los"  ON lawyer_outcome_stats;
DROP POLICY IF EXISTS "auth_read_fos"  ON firm_outcome_stats;
DROP POLICY IF EXISTS "auth_read_ob"   ON outcome_baseline;
CREATE POLICY "auth_read_ogms" ON outcome_group_month_stats FOR SELECT USING (auth.uid() IS NOT NULL);
CREATE POLICY "auth_read_los"  ON lawyer_outcome_stats      FOR SELECT USING (auth.uid() IS NOT NULL);
CREATE POLICY "auth_read_fos"  ON firm_outcome_stats        FOR SELECT USING (auth.uid() IS NOT NULL);
CREATE POLICY "auth_read_ob"   ON outcome_baseline          FOR SELECT USING (auth.uid() IS NOT NULL);
REVOKE ALL ON outcome_group_month_stats, lawyer_outcome_stats, firm_outcome_stats, outcome_baseline FROM anon;

-- 三張彙總整表重建。視窗＝素材表最新月往前 p_months 個月（預設 24：事務所歸戶是拿現任名冊回溯，
-- 拉得越長轉所律師帶進來的舊案越多）。素材表沒有任何列時清空返回。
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

  INSERT INTO lawyer_outcome_stats (name, cat, side, n, win, part, lose)
  SELECT ln.name, g.cat, g.side, sum(g.n)::int, sum(g.win)::int, sum(g.part)::int, sum(g.lose)::int
  FROM outcome_group_month_stats g
  CROSS JOIN LATERAL unnest(g.lawyers) AS ln(name)
  WHERE g.ym >= cutoff
  GROUP BY 1, 2, 3;

  INSERT INTO firm_outcome_stats (firm_name, cat, side, cause_group, n, win, part, lose)
  WITH firm AS (  -- 歸戶口徑＝047 firm_court_ranking／189 的 firm CTE
    SELECT name, min(coalesce(substring(firm_name from '^(.*?事務所)'), firm_name)) AS firm_name,
           count(*) AS k
    FROM lawyers_combined
    WHERE firm_name IS NOT NULL AND firm_name NOT LIKE '%未提供%'
    GROUP BY name
  ),
  hit AS (        -- 一列素材（一方代理團）對到的事務所，同所多人只留一列
    SELECT DISTINCT g.ym, g.lawyers, g.cat, g.side, g.ck, g.n, g.win, g.part, g.lose, f.firm_name
    FROM outcome_group_month_stats g
    CROSS JOIN LATERAL unnest(g.lawyers) AS ln(name)
    JOIN firm f ON f.name = ln.name AND f.k = 1
    WHERE g.ym >= cutoff
  )
  SELECT h.firm_name, h.cat, h.side, coalesce(m.cause_group, '其他'),
         sum(h.n)::int, sum(h.win)::int, sum(h.part)::int, sum(h.lose)::int
  FROM hit h LEFT JOIN cause_group_map m ON m.ck = h.ck
  GROUP BY 1, 2, 3, 4;

  INSERT INTO outcome_baseline (cat, side, cause_group, n, win, part, lose, from_ym, to_ym)
  SELECT g.cat, g.side, coalesce(m.cause_group, '其他'),
         sum(g.n)::int, sum(g.win)::int, sum(g.part)::int, sum(g.lose)::int, cutoff, last_ym
  FROM outcome_group_month_stats g LEFT JOIN cause_group_map m ON m.ck = g.ck
  WHERE g.ym >= cutoff
  GROUP BY 1, 2, 3;
END;
$$;
REVOKE EXECUTE ON FUNCTION refresh_outcome_stats(int) FROM PUBLIC, anon, authenticated;
GRANT  EXECUTE ON FUNCTION refresh_outcome_stats(int) TO service_role;

-- 事務所排行。p_cat NULL＝民事＋家事＋行政（刑事另看：辯護的「勝」只有無罪類，不宜混進來）。
-- 只列讀出結果滿 p_min 份的事務所。exp_*＝同樣的案類×立場×案由種類組合下，全體的比例。
CREATE OR REPLACE FUNCTION firm_outcome_ranking(p_cat text DEFAULT NULL, p_min int DEFAULT 30)
RETURNS TABLE (firm_name text, n bigint, decided bigint, win bigint, part bigint, lose bigint,
               win_rate numeric, lose_rate numeric, exp_win_rate numeric, exp_lose_rate numeric,
               win_diff numeric, lose_diff numeric)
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
           sum((f.win + f.part + f.lose) * b.l) AS el
    FROM f LEFT JOIN b USING (cat, side, cause_group)
    GROUP BY f.firm_name
    HAVING sum(f.win + f.part + f.lose) >= p_min
  )
  SELECT firm_name, n, decided, win, part, lose,
         round(win  / decided::numeric, 3), round(lose / decided::numeric, 3),
         round(ew / decided, 3), round(el / decided, 3),
         round(win  / decided::numeric - ew / decided, 3),
         round(lose / decided::numeric - el / decided, 3)
  FROM a
  ORDER BY decided DESC;
$$;
REVOKE EXECUTE ON FUNCTION firm_outcome_ranking(text, int) FROM PUBLIC, anon;
GRANT  EXECUTE ON FUNCTION firm_outcome_ranking(text, int) TO authenticated, service_role;

COMMIT;
