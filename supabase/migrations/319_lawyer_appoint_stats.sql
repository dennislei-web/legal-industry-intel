-- ============================================================
-- 319: 律師的「法院選任職務」件數（特別代理人／遺產管理人／破產管理人…）
-- ============================================================
-- 由來（2026-12-29）：雷皓明律師拿臺北律師公會「114 年願任法院指定相關職務」名單（11 種職務、
--   149 位律師）問「誰真的有在做」。站上的裁判書統計只認「訴訟代理人／辯護人」標籤，律師被法院
--   選任為遺產管理人、特別代理人的裁判完全沒算到——名單上遺產管理人件數前四名，近 5 年訴訟代理
--   件數都只是中小量（例：某位訴訟代理 158 件、遺產管理人相關裁判 900 件以上）。
--
-- 口徑（寫在這裡，前端說明文字照這段）：
--   * 單位＝裁判書，不是被選任次數。選任裁定、之後以該身分當當事人的訴訟、報酬裁定各算一件。
--   * 只收裁判書上帶「律師」稱謂的人（國有財產署、親屬擔任的不收），所以是下限。
--   * 依姓名彙總，同名律師是合併值（前端沿用 name_ambiguous 標 *）。
--   * 職務鍵由 scripts/judgment_stats.py 的 APPOINT_LABELS 決定；光桿「監督人／管理人」只在
--     消債事件才算。
--
-- 資料流：judgment_stats.py parse() → lawyer_appoint_month_stats（月表，_upload_rows 逐月刪後插）
--        → refresh_lawyer_appoint_stats()（整表重建，掛進 REFRESH_CHAIN）→ lawyer_appoint_stats
--        → lawyers_with_stats 尾端多兩欄（名錄排序用）。
-- 回填：`python judgment_stats.py appointfill <起> <迄>`（judgment-appointfill.yml 分 shard 跑）。

BEGIN;

CREATE TABLE IF NOT EXISTS lawyer_appoint_month_stats (
  name       text NOT NULL,
  court_name text NOT NULL,
  yyyymm     text NOT NULL,
  role       text NOT NULL,
  case_count int  NOT NULL DEFAULT 0,
  PRIMARY KEY (yyyymm, name, court_name, role)
);
CREATE INDEX IF NOT EXISTS idx_lapms_name ON lawyer_appoint_month_stats (name);

CREATE TABLE IF NOT EXISTS lawyer_appoint_stats (
  name          text PRIMARY KEY,
  cases_5yr     int  NOT NULL DEFAULT 0,
  cases_total   int  NOT NULL DEFAULT 0,
  roles_5yr     jsonb,          -- {職務: 件數}
  by_year       jsonb,          -- {年: {職務: 件數}}
  courts_5yr    jsonb,          -- {法院: 件數}，近 5 年前 5 名
  first_yyyymm  text,
  last_yyyymm   text,
  refreshed_at  timestamptz DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_las_cases5 ON lawyer_appoint_stats (cases_5yr DESC);

COMMENT ON TABLE lawyer_appoint_month_stats IS
  '律師×法院×月×法院選任職務 的裁判書件數（judgment_stats.py extract_appointed；只收帶「律師」稱謂者）';
COMMENT ON TABLE lawyer_appoint_stats IS
  '律師的法院選任職務彙總（依姓名；近 5 年＝月表最新月往前 60 個月）；refresh_lawyer_appoint_stats() 整表重建';

ALTER TABLE lawyer_appoint_month_stats ENABLE ROW LEVEL SECURITY;
ALTER TABLE lawyer_appoint_stats       ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "auth_read_lapms" ON lawyer_appoint_month_stats;
DROP POLICY IF EXISTS "auth_read_las"   ON lawyer_appoint_stats;
CREATE POLICY "auth_read_lapms" ON lawyer_appoint_month_stats FOR SELECT USING (auth.uid() IS NOT NULL);
CREATE POLICY "auth_read_las"   ON lawyer_appoint_stats       FOR SELECT USING (auth.uid() IS NOT NULL);
REVOKE ALL ON lawyer_appoint_month_stats, lawyer_appoint_stats FROM anon;

-- 整表重建。近 5 年視窗錨在 lawyer_month_stats 的最新月（與 lawyer_judgment_stats 同一個錨，
-- 兩個「近 5 年」才對得起來）；月表還沒有任何列時直接清空返回。
CREATE OR REPLACE FUNCTION refresh_lawyer_appoint_stats() RETURNS void
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = public
SET statement_timeout = '300s'
AS $$
DECLARE cutoff text;
BEGIN
  SELECT to_char(to_date(max(yyyymm) || '01', 'YYYYMMDD') - interval '59 months', 'YYYYMM')
    INTO cutoff FROM lawyer_month_stats;

  TRUNCATE lawyer_appoint_stats;

  WITH tot AS (
    SELECT name, sum(case_count)::int AS cases_total,
           min(yyyymm) AS first_ym, max(yyyymm) AS last_ym
    FROM lawyer_appoint_month_stats GROUP BY name
  ), r5 AS (
    SELECT name, sum(c)::int AS c, jsonb_object_agg(role, c) AS roles FROM (
      SELECT name, role, sum(case_count)::int AS c
      FROM lawyer_appoint_month_stats WHERE yyyymm >= cutoff GROUP BY 1, 2
    ) s GROUP BY name
  ), yr AS (
    SELECT name, jsonb_object_agg(y, roles) AS by_year FROM (
      SELECT name, y, jsonb_object_agg(role, c) AS roles FROM (
        SELECT name, left(yyyymm, 4) AS y, role, sum(case_count)::int AS c
        FROM lawyer_appoint_month_stats GROUP BY 1, 2, 3
      ) s GROUP BY name, y
    ) t GROUP BY name
  ), ct AS (
    SELECT name, jsonb_object_agg(court_name, c) AS courts FROM (
      SELECT name, court_name, c,
             row_number() OVER (PARTITION BY name ORDER BY c DESC, court_name) AS rn
      FROM (
        SELECT name, court_name, sum(case_count)::int AS c
        FROM lawyer_appoint_month_stats WHERE yyyymm >= cutoff GROUP BY 1, 2
      ) s
    ) t WHERE rn <= 5 GROUP BY name
  )
  INSERT INTO lawyer_appoint_stats
    (name, cases_5yr, cases_total, roles_5yr, by_year, courts_5yr,
     first_yyyymm, last_yyyymm, refreshed_at)
  SELECT t.name, coalesce(r5.c, 0), t.cases_total, r5.roles, yr.by_year, ct.courts,
         t.first_ym, t.last_ym, now()
  FROM tot t
  LEFT JOIN r5 USING (name)
  LEFT JOIN yr USING (name)
  LEFT JOIN ct USING (name);
END $$;

REVOKE EXECUTE ON FUNCTION refresh_lawyer_appoint_stats() FROM PUBLIC, anon, authenticated;
GRANT  EXECUTE ON FUNCTION refresh_lawyer_appoint_stats() TO service_role;

-- 律師名錄 view：尾端加兩欄（CREATE OR REPLACE 只能在最後面加欄；前面欄位照線上現行定義原樣抄）
CREATE OR REPLACE VIEW lawyers_with_stats AS
SELECT c.name,
    c.bar_association,
    c.region,
    c.practice_start_date,
    c.practice_end_date,
    c.is_active,
    c.case_count_5yr,
    c.expertise_areas,
    c.lawsnote_id,
    c.lawsnote_url,
    c.education,
    c.firm_name,
    c.cert_number,
    c.has_twba,
    c.has_lawsnote,
    c.has_moj,
    c.data_source,
    c.member_id,
    c.lawsnote_id_pk,
    c.moj_id,
    c.moj_lic_no,
    c.moj_office,
    c.moj_guild_names,
    c.moj_sex,
    c.lic_year,
    s.cases_5yr AS official_cases_5yr,
    s.cases_total AS official_cases_total,
    s.cats_5yr AS official_cats_5yr,
    s.top_court_5yr AS official_top_court,
    s.n_courts_5yr AS official_n_courts,
    s.last_yyyymm AS official_last_ym,
    count(*) OVER (PARTITION BY c.name) > 1 AS name_ambiguous,
    c.data_source = '僅Lawsnote'::text AND COALESCE(s.cases_5yr, 0) = 0 AS is_historical,
    p.cases_5yr AS appoint_cases_5yr,
    p.roles_5yr AS appoint_roles_5yr
   FROM lawyers_combined c
     LEFT JOIN lawyer_name_alias a ON a.roster_name = c.name
     LEFT JOIN lawyer_judgment_stats s ON s.name = COALESCE(a.judgment_name, c.name)
     LEFT JOIN lawyer_appoint_stats p ON p.name = COALESCE(a.judgment_name, c.name);

ALTER VIEW lawyers_with_stats SET (security_invoker = true);
REVOKE SELECT ON lawyers_with_stats FROM anon;

COMMIT;
