-- 297：廣告分析（喆律戰情＞廣告分析；2026-12-16）
-- 需求：追蹤「線上行銷」類事務所怎麼投廣告、投多少，並且能一直往下累積（每週／每月補新的觀察值）。
--
-- 五張表，全部只放結構；資料一律用另一支「只存本機」的 migration 或更新時的 SQL 寫入
-- （本 repo 公開：對手的估算與喆律自己的廣告數字不進 git）。
--   ad_watch_firms       追蹤名單，一家一列（現況：有沒有在投、導流終點、主打）
--   ad_watch_assets      各家的分身：網域、Google 廣告主名稱、臉書粉專、LINE 官方帳號（用所名查不到的都記在這）
--   ad_watch_obs         觀察值，只增不改：哪一天、哪個來源、哪個指標、多少。同一指標累積多天就是時間序列
--   ad_watch_estimates   花費估算（每月低值–高值、涵蓋範圍、算法、可信度）
--   ad_watch_benchmarks  估算用的喆律自家單價（每次曝光成本、每個名單成本…）——只有管理員讀得到
--
-- 權限：前四張給管理員與檢視者讀（is_intel_viewer，mig 295）；benchmarks 是喆律自己的廣告數字，只給管理員（is_intel_admin）。
--       都沒有寫入 policy：寫入只走 service role／supabase db query。
--
-- ad_watch_obs 的指標用語（source／metric）：
--   google_transparency／creatives_total       透明度中心列得出的素材數（scope＝廣告主或網域；空字串＝整家合計）
--   google_transparency／creatives_running_7d  近 7 天還在放送的素材數
--   meta_library／active_ads                   Meta 廣告庫當天投放中的則數（scope＝粉專名）
--   line_page／friends                         LINE 官方帳號好友數（scope＝帳號）
--   auction_insights／impression_share         喆律 Google Ads 競價分析的每月曝光比重 %（obs_date＝該月 1 日；
--                                              scope＝「帳戶｜網域」；低於 10% 時 value 留空、value_text 寫 '<10'）
--   auction_insights／impression_share_period  同上，但是一整段期間的數字（期間寫在 note）
-- scope 沒有就存空字串，不存 NULL（複合唯一鍵含 NULL 擋不住重複）。
--
-- 套用：supabase db query --linked -f；只建新表，不動既有表。可重複套用。
BEGIN;
SET LOCAL lock_timeout = '5s';

CREATE TABLE IF NOT EXISTS public.ad_watch_firms (
  firm        text PRIMARY KEY,                 -- 對齊 firm_analysis_facts.firm（名冊所名）
  sort        int  NOT NULL DEFAULT 0,
  is_self     boolean NOT NULL DEFAULT false,   -- 喆律自己（對照列）
  status      text NOT NULL DEFAULT 'unchecked'
              CHECK (status IN ('active', 'code_only', 'none', 'unchecked')),
              -- active＝查得到在投；code_only＝官網有廣告碼但查不到在投；none＝沒查到付費廣告；unchecked＝還沒查
  brand_alias text,                             -- 另立的品牌名（例：LawPanda 法律熊貓）
  google_note text,                             -- Google 廣告的文字說明（從哪時開始、幾個帳戶…）
  meta_note   text,                             -- Meta 廣告的文字說明
  funnel_end  text,                             -- 導流終點（LINE、電話、表單…）
  pitch       text,                             -- 主打什麼
  note        text,
  checked_on  date
);

CREATE TABLE IF NOT EXISTS public.ad_watch_assets (
  id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  firm     text NOT NULL REFERENCES public.ad_watch_firms(firm) ON UPDATE CASCADE ON DELETE CASCADE,
  kind     text NOT NULL CHECK (kind IN ('domain', 'google_advertiser', 'fb_page', 'line_oa')),
  ident    text NOT NULL,                       -- 網域／廣告主名稱／粉專編號（沒有編號就寫粉專名）／LINE 帳號
  label    text,                                -- 顯示名稱
  note     text,
  found_on date,
  UNIQUE (firm, kind, ident)
);

CREATE TABLE IF NOT EXISTS public.ad_watch_obs (
  id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  firm       text NOT NULL REFERENCES public.ad_watch_firms(firm) ON UPDATE CASCADE ON DELETE CASCADE,
  obs_date   date NOT NULL,
  source     text NOT NULL CHECK (source IN ('google_transparency', 'meta_library', 'line_page', 'auction_insights', 'other')),
  metric     text NOT NULL,
  scope      text NOT NULL DEFAULT '',
  value      numeric,
  value_text text,
  note       text,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (firm, obs_date, source, metric, scope)
);
CREATE INDEX IF NOT EXISTS idx_ad_watch_obs_firm ON public.ad_watch_obs (firm, source, metric, obs_date);

CREATE TABLE IF NOT EXISTS public.ad_watch_estimates (
  id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  firm             text NOT NULL REFERENCES public.ad_watch_firms(firm) ON UPDATE CASCADE ON DELETE CASCADE,
  channel          text NOT NULL CHECK (channel IN ('google_search', 'meta', 'line', 'other')),
  as_of            date NOT NULL,
  scope            text NOT NULL DEFAULT '',     -- 這個數字涵蓋什麼（哪些字、哪些網域、哪些粉專）
  monthly_low_wan  numeric,                      -- 每月低值（萬元）
  monthly_high_wan numeric,                      -- 每月高值（萬元）
  method           text,                         -- 怎麼算的（白話）
  confidence       text NOT NULL DEFAULT 'low' CHECK (confidence IN ('mid', 'low')),
  UNIQUE (firm, channel, as_of, scope)
);

CREATE TABLE IF NOT EXISTS public.ad_watch_benchmarks (
  key    text NOT NULL,
  as_of  date NOT NULL,
  sort   int  NOT NULL DEFAULT 0,
  label  text NOT NULL,
  value  numeric,
  unit   text,
  period text,                                   -- 這個數字是哪段期間的
  source text,                                   -- 從哪個帳戶讀的
  note   text,
  PRIMARY KEY (key, as_of)
);

ALTER TABLE public.ad_watch_firms      ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ad_watch_assets     ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ad_watch_obs        ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ad_watch_estimates  ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ad_watch_benchmarks ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS ad_watch_firms_viewer_read ON public.ad_watch_firms;
CREATE POLICY ad_watch_firms_viewer_read ON public.ad_watch_firms
  FOR SELECT TO authenticated USING ((SELECT public.is_intel_viewer()));
DROP POLICY IF EXISTS ad_watch_assets_viewer_read ON public.ad_watch_assets;
CREATE POLICY ad_watch_assets_viewer_read ON public.ad_watch_assets
  FOR SELECT TO authenticated USING ((SELECT public.is_intel_viewer()));
DROP POLICY IF EXISTS ad_watch_obs_viewer_read ON public.ad_watch_obs;
CREATE POLICY ad_watch_obs_viewer_read ON public.ad_watch_obs
  FOR SELECT TO authenticated USING ((SELECT public.is_intel_viewer()));
DROP POLICY IF EXISTS ad_watch_estimates_viewer_read ON public.ad_watch_estimates;
CREATE POLICY ad_watch_estimates_viewer_read ON public.ad_watch_estimates
  FOR SELECT TO authenticated USING ((SELECT public.is_intel_viewer()));
-- 喆律自己的廣告單價：只有管理員
DROP POLICY IF EXISTS ad_watch_benchmarks_admin_read ON public.ad_watch_benchmarks;
CREATE POLICY ad_watch_benchmarks_admin_read ON public.ad_watch_benchmarks
  FOR SELECT TO authenticated USING ((SELECT public.is_intel_admin()));

-- 匿名金鑰不給任何權限（RLS 之外再收一層）
REVOKE ALL ON public.ad_watch_firms, public.ad_watch_assets, public.ad_watch_obs,
              public.ad_watch_estimates, public.ad_watch_benchmarks FROM anon;

COMMENT ON TABLE public.ad_watch_firms      IS '廣告分析：追蹤名單（mig 297；管理員與檢視者可讀）';
COMMENT ON TABLE public.ad_watch_assets     IS '廣告分析：各家的網域、廣告主名稱、粉專、LINE 帳號（mig 297）';
COMMENT ON TABLE public.ad_watch_obs        IS '廣告分析：觀察值，只增不改，累積成時間序列（mig 297；指標用語見 migration 檔頭）';
COMMENT ON TABLE public.ad_watch_estimates  IS '廣告分析：對手每月花費估算，萬元（mig 297）';
COMMENT ON TABLE public.ad_watch_benchmarks IS '廣告分析：估算用的喆律自家廣告單價（mig 297；只有管理員可讀）';

COMMIT;
