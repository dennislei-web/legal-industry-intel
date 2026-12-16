-- 299: 廣告分析——素材明細表（每一則廣告一列）
-- 用途：喆律戰情→廣告分析的「素材與主打字」區塊。記每家每一則廣告的標題、內文、導到哪、案型、訴求，
--       以及從標題與顯示網址推回去的關鍵字（對手實際買哪些字沒有公開來源，這一欄是推測）。
-- 更新方式：每週流程只「新增沒看過的素材」並更新舊素材的 last_shown／running／last_seen，
--           標題與分類寫入後不再改（素材編號不變內容就不變）。
-- 資料不進 git（repo 是 public）：這個檔只有表結構，內容由本機的 ad_watch_update_* SQL 寫入。

CREATE TABLE IF NOT EXISTS public.ad_watch_creatives (
  id            bigserial PRIMARY KEY,
  firm          text NOT NULL REFERENCES public.ad_watch_firms(firm) ON UPDATE CASCADE ON DELETE CASCADE,
  channel       text NOT NULL CHECK (channel IN ('google', 'meta')),
  creative_id   text NOT NULL,                 -- Google：CR…；Meta：檔案庫編號
  account       text,                          -- Google：廣告主編號 AR…；Meta：粉專名
  format        text CHECK (format IN ('text', 'image', 'video')),
  first_shown   date,                          -- 來源寫的首次放送日
  last_shown    date,                          -- 來源寫的最後放送日（Meta 投放中＝查的那天）
  days_shown    integer,                       -- 來源寫的放送天數
  running       boolean NOT NULL DEFAULT false,-- 最近一次查的時候還在跑（Google：近 7 天有放送）
  headline      text,                          -- NULL＝內容沒讀到
  body          text,
  landing       text,                          -- 顯示網址或導向（官網路徑、LINE、Messenger、報名表）
  topic_group   text,                          -- 刑事／家事／民事／企業與移民／講座／品牌與免費諮詢
  topic         text,                          -- 細項案型
  angle         text,                          -- 訴求（免費、24 小時、前法官、補助…），頓號分隔
  keywords      text,                          -- 推測在買的字（只有 Google 文字廣告有），頓號分隔
  first_seen    date NOT NULL DEFAULT CURRENT_DATE,  -- 我們第一次看到的日期
  last_seen     date NOT NULL DEFAULT CURRENT_DATE,  -- 我們最後一次看到的日期
  UNIQUE (channel, creative_id)
);

CREATE INDEX IF NOT EXISTS ad_watch_creatives_firm_idx ON public.ad_watch_creatives (firm);

ALTER TABLE public.ad_watch_creatives ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS ad_watch_creatives_select ON public.ad_watch_creatives;
CREATE POLICY ad_watch_creatives_select ON public.ad_watch_creatives
  FOR SELECT TO authenticated USING ((SELECT public.is_intel_viewer()));

REVOKE ALL ON public.ad_watch_creatives FROM anon;
GRANT SELECT ON public.ad_watch_creatives TO authenticated;
