-- 308：廣告分析——各案型對照加「搜尋曝光的拆解」（喆律戰情＞廣告分析；2026-12-28）
-- 需求：「不分案型」那列的「想找律師的搜尋」原本把查詢字含律師、諮詢、事務所的全部算進去，
--       其中近半不是要委任律師（查法務部律師查詢系統、法扶、只打「律師」兩個字）。
--       改成只算真的在找律師或諮詢的搜尋，其餘各類另外列出，免得把曝光當成需求。
--
-- gsc_breakdown：jsonb 陣列，每個元素 {kind, label, impr, clicks, note}
--   kind='in'  算進 gsc_intent_impr 的細類
--   kind='out' 沒算進去、另外列出的類別
--   impr／clicks 都是每月平均；note 放代表的查詢字
-- 只放結構；資料由只存本機的 SQL 寫入（本 repo 公開）。可重複套用。
BEGIN;
SET LOCAL lock_timeout = '5s';

ALTER TABLE public.ad_watch_topics ADD COLUMN IF NOT EXISTS gsc_breakdown jsonb;

COMMENT ON COLUMN public.ad_watch_topics.gsc_breakdown IS
  '搜尋曝光依搜尋目的拆開：[{kind:in|out, label, impr, clicks, note}]；in＝算進 gsc_intent_impr，out＝沒算進去（mig 308）';

COMMIT;
