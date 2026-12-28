-- 廣告分析——每月記一次 Google 搜尋結果第一頁是誰（喆律戰情＞廣告分析；2026-12-28）
-- 需求：Search Console 只看得到自己排第幾，看不到排在前面的是誰、上面壓了幾則廣告。
--       每月實際搜尋一次主要的找律師關鍵字，把自然排序、廣告、地圖區塊記下來，才比得出名次變化。
--
-- 一列＝某一天、某個關鍵字、某個區塊裡的第幾個結果。
--   block：organic＝自然排序、ad＝廣告、map＝地圖區塊、ai＝有 AI 總覽（pos 固定 1）
--   site ：顯示用的名稱（事務所或網站名）；domain：網域（地圖區塊沒有）
--   is_own：喆律自己的站
-- 只放結構；資料由只存本機的 SQL 寫入（本 repo 公開）。可重複套用。
BEGIN;
SET LOCAL lock_timeout = '5s';

CREATE TABLE IF NOT EXISTS public.ad_watch_serp (
  id         bigserial PRIMARY KEY,
  snap_date  date        NOT NULL,
  keyword    text        NOT NULL,
  block      text        NOT NULL CHECK (block IN ('organic', 'ad', 'map', 'ai')),
  pos        integer     NOT NULL,
  site       text        NOT NULL,
  domain     text,
  title      text,
  is_own     boolean     NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (snap_date, keyword, block, pos)
);

COMMENT ON TABLE public.ad_watch_serp IS
  '每月一次的 Google 搜尋結果快照：主要找律師關鍵字的自然排序、廣告、地圖區塊（mig 本檔；資料只存本機）';

ALTER TABLE public.ad_watch_serp ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS ad_watch_serp_viewer_read ON public.ad_watch_serp;
CREATE POLICY ad_watch_serp_viewer_read ON public.ad_watch_serp
  FOR SELECT TO authenticated USING ((SELECT public.is_intel_viewer()));

REVOKE ALL ON public.ad_watch_serp FROM anon;
GRANT SELECT ON public.ad_watch_serp TO authenticated;

COMMIT;
