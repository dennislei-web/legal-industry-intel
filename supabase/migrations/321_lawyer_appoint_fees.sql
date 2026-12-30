-- ============================================================
-- 321: 法院選任職務的報酬金額（報酬裁定逐筆）
-- ============================================================
-- 由來（2026-12-30）：雷皓明律師看了選任件數之後問「一件收費多少、能不能記到律師個人資料」。
--   法院酌定／核定報酬的裁定主文會寫金額（「遺產管理人之報酬酌定為新臺幣陸萬元」），
--   月更解析 judgment_stats.py 的 extract_appoint_fee() 逐筆抓出來存這張表。
--
-- 口徑（前端說明照這段）：
--   * 一列＝一份報酬裁定。不是每個案子都有：遺產裡沒錢、或律師沒聲請就不會有裁定，
--     所以「有報酬裁定的件數」遠少於選任件數，不能拿來乘。
--   * kind：fixed＝法院核定的一次性金額（統計只用這種）；advance＝選任時命預納的暫定金額；
--     monthly＝按月計（破產管理人、臨時管理人常見）。
--   * incl_cost＝主文寫的是「報酬及墊付費用合計」，金額含代墊費用，分不開。
--   * 依姓名記錄，同名律師分不開（與 mig 319 相同）。
-- 權限：只給登入者；資料來源是公開裁判書。

BEGIN;

CREATE TABLE IF NOT EXISTS lawyer_appoint_fees (
  jid        text    NOT NULL,
  name       text    NOT NULL,
  court_name text    NOT NULL,
  yyyymm     text    NOT NULL,
  role       text    NOT NULL,
  amount     bigint  NOT NULL,
  kind       text    NOT NULL DEFAULT 'fixed',
  incl_cost  boolean NOT NULL DEFAULT false,
  PRIMARY KEY (jid, name, role)
);
CREATE INDEX IF NOT EXISTS lawyer_appoint_fees_name_idx ON lawyer_appoint_fees (name);
CREATE INDEX IF NOT EXISTS lawyer_appoint_fees_ym_idx   ON lawyer_appoint_fees (yyyymm);

ALTER TABLE lawyer_appoint_fees ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS lawyer_appoint_fees_read ON lawyer_appoint_fees;
CREATE POLICY lawyer_appoint_fees_read ON lawyer_appoint_fees
  FOR SELECT USING ((select auth.uid()) IS NOT NULL);
REVOKE ALL ON lawyer_appoint_fees FROM anon;
GRANT SELECT ON lawyer_appoint_fees TO authenticated;

-- 各職務的報酬水準（近 60 個月、只算 fixed）
CREATE OR REPLACE FUNCTION appoint_fee_roles()
RETURNS TABLE (role text, n int, median numeric, p25 numeric, p75 numeric, n_monthly int, n_advance int)
LANGUAGE sql STABLE
SET search_path = public
AS $$
  SELECT f.role,
         (count(*) FILTER (WHERE f.kind = 'fixed'))::int,
         percentile_cont(0.5)  WITHIN GROUP (ORDER BY f.amount) FILTER (WHERE f.kind = 'fixed'),
         percentile_cont(0.25) WITHIN GROUP (ORDER BY f.amount) FILTER (WHERE f.kind = 'fixed'),
         percentile_cont(0.75) WITHIN GROUP (ORDER BY f.amount) FILTER (WHERE f.kind = 'fixed'),
         (count(*) FILTER (WHERE f.kind = 'monthly'))::int,
         (count(*) FILTER (WHERE f.kind = 'advance'))::int
  FROM lawyer_appoint_fees f
  WHERE f.yyyymm >= appoint_market_cutoff()
  GROUP BY f.role
$$;

-- 各法院的報酬水準（p_role NULL＝全部職務）
CREATE OR REPLACE FUNCTION appoint_fee_courts(p_role text DEFAULT NULL)
RETURNS TABLE (court_name text, n int, median numeric)
LANGUAGE sql STABLE
SET search_path = public
AS $$
  SELECT f.court_name, count(*)::int, percentile_cont(0.5) WITHIN GROUP (ORDER BY f.amount)
  FROM lawyer_appoint_fees f
  WHERE f.yyyymm >= appoint_market_cutoff() AND f.kind = 'fixed'
    AND (p_role IS NULL OR f.role = p_role)
  GROUP BY f.court_name
$$;

-- 指定幾位律師的報酬水準（選任市場分頁的律師列用）
CREATE OR REPLACE FUNCTION appoint_fee_lawyers(p_names text[], p_role text DEFAULT NULL, p_court text DEFAULT NULL)
RETURNS TABLE (name text, n int, median numeric)
LANGUAGE sql STABLE
SET search_path = public
AS $$
  SELECT f.name, count(*)::int, percentile_cont(0.5) WITHIN GROUP (ORDER BY f.amount)
  FROM lawyer_appoint_fees f
  WHERE f.name = ANY (p_names)
    AND f.yyyymm >= appoint_market_cutoff() AND f.kind = 'fixed'
    AND (p_role IS NULL OR f.role = p_role)
    AND (p_court IS NULL OR f.court_name = p_court)
  GROUP BY f.name
$$;

REVOKE EXECUTE ON FUNCTION appoint_fee_roles()                    FROM PUBLIC, anon;
REVOKE EXECUTE ON FUNCTION appoint_fee_courts(text)               FROM PUBLIC, anon;
REVOKE EXECUTE ON FUNCTION appoint_fee_lawyers(text[], text, text) FROM PUBLIC, anon;
GRANT  EXECUTE ON FUNCTION appoint_fee_roles()                    TO authenticated, service_role;
GRANT  EXECUTE ON FUNCTION appoint_fee_courts(text)               TO authenticated, service_role;
GRANT  EXECUTE ON FUNCTION appoint_fee_lawyers(text[], text, text) TO authenticated, service_role;

COMMIT;
