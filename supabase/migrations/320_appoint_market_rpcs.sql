-- ============================================================
-- 320: 法院選任市場——各法院的選任職務集中在哪幾位律師
-- ============================================================
-- 由來（2026-12-30）：mig 319 把律師被法院選任的裁判件數收進 lawyer_appoint_month_stats 之後，
--   雷皓明律師要看「各法院選任市場集中在誰」。全國前十名多半各自守著一兩個法院（第一名主要在
--   臺中地院），看全國排名看不出這件事，要按法院攤開。
--
-- 三支讀取用 RPC，前端「產業分析＞法院選任市場」分頁用：
--   appoint_market_roles()                      職務下拉（含件數、律師數）
--   appoint_market_courts(p_role)               每個法院一列：件數、律師數、前三名與占比
--   appoint_market_lawyers(p_role, p_court, n)  點開某法院：前 n 名律師
--
-- 口徑（與 mig 319 相同，前端說明照這段）：
--   * 視窗＝月表最新月往前 60 個月；單位是裁判書不是被選任次數；只計帶「律師」稱謂者；依姓名彙總。
--   * p_role 為 NULL＝全部職務合計。
--   * 事務所只在名冊上該姓名唯一時才帶出（同名不猜）。
-- 月表只有兩萬多列，直接即時算，不另建彙總表。
-- 權限：比照 mig 271，只給登入者；函式是 SECURITY INVOKER，讀表仍受 RLS（auth.uid() IS NOT NULL）管。

BEGIN;

CREATE OR REPLACE FUNCTION appoint_market_cutoff() RETURNS text
LANGUAGE sql STABLE
SET search_path = public
AS $$
  SELECT to_char(to_date(max(yyyymm) || '01', 'YYYYMMDD') - interval '59 months', 'YYYYMM')
  FROM lawyer_appoint_month_stats
$$;

CREATE OR REPLACE FUNCTION appoint_market_roles()
RETURNS TABLE (role text, cases int, lawyers int, courts int, from_ym text, to_ym text)
LANGUAGE sql STABLE
SET search_path = public
AS $$
  SELECT m.role, sum(m.case_count)::int, count(DISTINCT m.name)::int, count(DISTINCT m.court_name)::int,
         min(m.yyyymm), max(m.yyyymm)
  FROM lawyer_appoint_month_stats m
  WHERE m.yyyymm >= appoint_market_cutoff()
  GROUP BY m.role
  ORDER BY 2 DESC
$$;

CREATE OR REPLACE FUNCTION appoint_market_courts(p_role text DEFAULT NULL)
RETURNS TABLE (court_name text, cases int, lawyers int,
               top1_name text, top1_cases int, top3_cases int, top3 jsonb, lawyers_for_half int)
LANGUAGE sql STABLE
SET search_path = public
AS $$
  WITH per AS (
    SELECT m.court_name, m.name, sum(m.case_count)::int AS c
    FROM lawyer_appoint_month_stats m
    WHERE m.yyyymm >= appoint_market_cutoff()
      AND (p_role IS NULL OR m.role = p_role)
    GROUP BY 1, 2
  ), ranked AS (
    SELECT p.*,
           row_number() OVER w AS rn,
           sum(p.c) OVER (PARTITION BY p.court_name) AS tot,
           sum(p.c) OVER (w ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS cum
    FROM per p
    WINDOW w AS (PARTITION BY p.court_name ORDER BY p.c DESC, p.name)
  )
  SELECT r.court_name,
         max(r.tot)::int,
         count(*)::int,
         max(r.name) FILTER (WHERE r.rn = 1),
         max(r.c)    FILTER (WHERE r.rn = 1),
         (sum(r.c)   FILTER (WHERE r.rn <= 3))::int,
         jsonb_agg(jsonb_build_object('name', r.name, 'cases', r.c) ORDER BY r.rn) FILTER (WHERE r.rn <= 3),
         -- 由大到小累計，第幾位律師時超過該法院件數的一半
         (min(r.rn) FILTER (WHERE r.cum * 2 >= r.tot))::int
  FROM ranked r
  GROUP BY r.court_name
  ORDER BY 2 DESC
$$;

CREATE OR REPLACE FUNCTION appoint_market_lawyers(p_role text DEFAULT NULL, p_court text DEFAULT NULL,
                                                 p_limit int DEFAULT 20)
RETURNS TABLE (name text, cases int, court_total int, roles jsonb, firm_name text, name_ambiguous boolean,
               last_ym text, n_courts int)
LANGUAGE sql STABLE
SET search_path = public
AS $$
  WITH base AS (
    SELECT m.name, m.role, m.yyyymm, m.court_name, m.case_count
    FROM lawyer_appoint_month_stats m
    WHERE m.yyyymm >= appoint_market_cutoff()
      AND (p_role IS NULL OR m.role = p_role)
      AND (p_court IS NULL OR m.court_name = p_court)
  ), per AS (
    SELECT b.name, sum(b.case_count)::int AS c, max(b.yyyymm) AS last_ym
    FROM base b GROUP BY b.name
  ), rl AS (
    SELECT s.name, jsonb_object_agg(s.role, s.c) AS roles FROM (
      SELECT b.name, b.role, sum(b.case_count)::int AS c FROM base b GROUP BY 1, 2
    ) s GROUP BY s.name
  ), top AS (
    SELECT p.*, (SELECT sum(c) FROM per)::int AS tot
    FROM per p ORDER BY p.c DESC, p.name LIMIT greatest(1, least(coalesce(p_limit, 20), 200))
  ), spread AS (
    -- 這位律師在幾個法院有件數：不套 p_court，才看得出他是只守一個法院還是跨院
    SELECT m.name, count(DISTINCT m.court_name)::int AS n_courts
    FROM lawyer_appoint_month_stats m
    WHERE m.yyyymm >= appoint_market_cutoff()
      AND (p_role IS NULL OR m.role = p_role)
      AND m.name IN (SELECT t.name FROM top t)
    GROUP BY m.name
  ), roster AS (
    SELECT lc.name, min(lc.firm_name) AS firm_name, count(*) AS n
    FROM lawyers_combined lc
    WHERE lc.name IN (SELECT t.name FROM top t)
    GROUP BY lc.name
  )
  SELECT t.name, t.c, t.tot, rl.roles,
         CASE WHEN ro.n = 1 THEN ro.firm_name END,
         coalesce(ro.n, 0) > 1,
         t.last_ym, sp.n_courts
  FROM top t
  JOIN rl USING (name)
  JOIN spread sp USING (name)
  LEFT JOIN roster ro USING (name)
  ORDER BY t.c DESC, t.name
$$;

REVOKE EXECUTE ON FUNCTION appoint_market_cutoff()                  FROM PUBLIC, anon;
REVOKE EXECUTE ON FUNCTION appoint_market_roles()                   FROM PUBLIC, anon;
REVOKE EXECUTE ON FUNCTION appoint_market_courts(text)              FROM PUBLIC, anon;
REVOKE EXECUTE ON FUNCTION appoint_market_lawyers(text, text, int)  FROM PUBLIC, anon;
GRANT  EXECUTE ON FUNCTION appoint_market_cutoff()                  TO authenticated, service_role;
GRANT  EXECUTE ON FUNCTION appoint_market_roles()                   TO authenticated, service_role;
GRANT  EXECUTE ON FUNCTION appoint_market_courts(text)              TO authenticated, service_role;
GRANT  EXECUTE ON FUNCTION appoint_market_lawyers(text, text, int)  TO authenticated, service_role;

COMMIT;
