-- 301：廣告分析——「喆律可以試什麼」的候選清單與參考資料（喆律戰情＞廣告分析；2026-12-16）
-- 需求：把「哪些廣告方式值得試」的判斷依據放上頁面，之後能跟著資料更新。
--
-- 四張新表，全部只放結構；資料由只存本機的 SQL 寫入（本 repo 公開）。
--   ad_watch_plays       候選清單：建議試／先不要，各自的依據、門檻、還不知道的事          ——只有管理員
--   ad_watch_topics      各案型對照：喆律新客的成交、搜尋需求、對應到哪些素材案型          ——只有管理員
--   ad_watch_own_groups  喆律自己各廣告組的花費、好友、約成（每個好友多少錢、好友有多少約成）——只有管理員
--   ad_watch_landing     對手的落地頁怎麼接客（第一步要客人做什麼、免費還是收費、把什麼當成效）——管理員與檢視者
-- 前三張含喆律自己的成交與廣告數字，比照 ad_watch_benchmarks 只給 is_intel_admin()。
--
-- 另放寬兩個既有的檢查條件：
--   ad_watch_obs.source   加 'google_maps'（metric：reviews 評論數、rating 評分、sponsored 買了地圖贊助版位；scope＝分所，沒有分所存空字串）
--   ad_watch_assets.kind  加 'gmaps'（ident＝Google 地圖上的商家全名，label＝分所簡稱，對應 obs 的 scope）
--
-- 套用：supabase db query --linked -f；可重複套用。
BEGIN;
SET LOCAL lock_timeout = '5s';

ALTER TABLE public.ad_watch_obs DROP CONSTRAINT IF EXISTS ad_watch_obs_source_check;
ALTER TABLE public.ad_watch_obs ADD CONSTRAINT ad_watch_obs_source_check
  CHECK (source IN ('google_transparency', 'meta_library', 'line_page', 'auction_insights', 'google_maps', 'other'));

ALTER TABLE public.ad_watch_assets DROP CONSTRAINT IF EXISTS ad_watch_assets_kind_check;
ALTER TABLE public.ad_watch_assets ADD CONSTRAINT ad_watch_assets_kind_check
  CHECK (kind IN ('domain', 'google_advertiser', 'fb_page', 'line_oa', 'gmaps'));

CREATE TABLE IF NOT EXISTS public.ad_watch_plays (
  key      text PRIMARY KEY,
  sort     int  NOT NULL DEFAULT 0,
  verdict  text NOT NULL CHECK (verdict IN ('try', 'hold')),   -- try＝建議試；hold＝先不要
  title    text NOT NULL,                 -- 試什麼
  how      text,                          -- 怎麼做
  why      text,                          -- 依據
  bar      text,                          -- 門檻：花到多少算打平、看什麼數字決定停或加碼
  unknown  text,                          -- 還不知道的事、這個判斷的限制
  refs     text,                          -- 看哪幾張參考表，逗號分隔：topics、maps、landing、own、creatives
  status   text NOT NULL DEFAULT '還沒決定',
  as_of    date NOT NULL DEFAULT CURRENT_DATE
);

CREATE TABLE IF NOT EXISTS public.ad_watch_topics (
  topic             text PRIMARY KEY,
  sort              int  NOT NULL DEFAULT 0,
  parent            text,                 -- 細類掛在哪個案型底下（刑事的罪名細類）
  -- 喆律新客第一場諮詢（consult_case_windows × consult_case_type；期間寫在 zl_period）
  zl_sessions       int,                  -- 場次（細類沒有：沒委任的案件沒登記罪名）
  zl_sign_pct       numeric,              -- 90 天內委任比例 %
  zl_rev_per_session numeric,             -- 每場已收（諮詢後 120 天內、含諮詢費）
  zl_signed         int,                  -- 已委任件數（細類用）
  zl_rev_per_signed numeric,              -- 每件已委任案件的已收（細類用）
  zl_period         text,
  breakeven         numeric,              -- 約成一場最多花多少（粗估，算法寫在 note 或頁面）
  -- 搜尋需求（七個品牌站的 Search Console，只看得到我們有排名的字）
  gsc_intent_impr   numeric,              -- 想找律師的搜尋：每月曝光（查詢字含 律師／諮詢／事務所／推薦／委任）
  gsc_intent_clicks numeric,              -- 上面那些搜尋裡我們每月拿到的點擊
  gsc_all_impr      numeric,              -- 這個案型全部相關搜尋的每月曝光（含只想查資料的）
  gsc_pos           numeric,              -- 全部相關搜尋的平均排名
  gsc_top           text,                 -- 代表性的查詢字
  gsc_period        text,
  creative_topics   text[] NOT NULL DEFAULT '{}',   -- 對應到 ad_watch_creatives.topic 的哪些細項
  note              text,
  as_of             date NOT NULL DEFAULT CURRENT_DATE
);

CREATE TABLE IF NOT EXISTS public.ad_watch_own_groups (
  id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  block     text NOT NULL,                -- 哪一組對照（例：recent12、y2024）
  sort      int  NOT NULL DEFAULT 0,
  label     text NOT NULL,                -- 廣告組
  period    text,
  spend     numeric,                      -- 花費（元）
  friends   numeric,                      -- 帶進的 LINE 好友
  sessions  numeric,                      -- 約成場次
  signed    numeric,                      -- 成案件數
  collected numeric,                      -- 已收（元）
  note      text,
  as_of     date NOT NULL DEFAULT CURRENT_DATE,
  UNIQUE (block, label)
);

CREATE TABLE IF NOT EXISTS public.ad_watch_landing (
  id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  firm       text NOT NULL REFERENCES public.ad_watch_firms(firm) ON UPDATE CASCADE ON DELETE CASCADE,
  domain     text NOT NULL,
  sort       int  NOT NULL DEFAULT 0,
  role       text,                        -- 這個站是什麼：官網／廣告落地站／內容站
  entry      text,                        -- 第一步要客人做什麼
  fee_claim  text,                        -- 免費還是收費，怎麼寫
  line_account text,                      -- 導到哪個 LINE 帳號
  tracking   text,                        -- 把什麼當成效（轉換事件、廣告帳戶）
  standout   text,                        -- 特別的地方
  checked_on date,
  UNIQUE (firm, domain)
);

ALTER TABLE public.ad_watch_plays      ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ad_watch_topics     ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ad_watch_own_groups ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ad_watch_landing    ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS ad_watch_plays_admin_read ON public.ad_watch_plays;
CREATE POLICY ad_watch_plays_admin_read ON public.ad_watch_plays
  FOR SELECT TO authenticated USING ((SELECT public.is_intel_admin()));
DROP POLICY IF EXISTS ad_watch_topics_admin_read ON public.ad_watch_topics;
CREATE POLICY ad_watch_topics_admin_read ON public.ad_watch_topics
  FOR SELECT TO authenticated USING ((SELECT public.is_intel_admin()));
DROP POLICY IF EXISTS ad_watch_own_groups_admin_read ON public.ad_watch_own_groups;
CREATE POLICY ad_watch_own_groups_admin_read ON public.ad_watch_own_groups
  FOR SELECT TO authenticated USING ((SELECT public.is_intel_admin()));
DROP POLICY IF EXISTS ad_watch_landing_viewer_read ON public.ad_watch_landing;
CREATE POLICY ad_watch_landing_viewer_read ON public.ad_watch_landing
  FOR SELECT TO authenticated USING ((SELECT public.is_intel_viewer()));

REVOKE ALL ON public.ad_watch_plays, public.ad_watch_topics, public.ad_watch_own_groups, public.ad_watch_landing FROM anon;
GRANT SELECT ON public.ad_watch_plays, public.ad_watch_topics, public.ad_watch_own_groups, public.ad_watch_landing TO authenticated;

COMMENT ON TABLE public.ad_watch_plays      IS '廣告分析：喆律可以試什麼的候選清單（mig 301；只有管理員可讀）';
COMMENT ON TABLE public.ad_watch_topics     IS '廣告分析：各案型對照——喆律成交、搜尋需求、對應素材案型（mig 301；只有管理員可讀）';
COMMENT ON TABLE public.ad_watch_own_groups IS '廣告分析：喆律自己各廣告組的花費、好友、約成（mig 301；只有管理員可讀）';
COMMENT ON TABLE public.ad_watch_landing    IS '廣告分析：對手落地頁怎麼接客（mig 301；管理員與檢視者可讀）';

COMMIT;
