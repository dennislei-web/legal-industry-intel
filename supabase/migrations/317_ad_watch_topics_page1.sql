-- 317：廣告分析「各案型對照」加「每 100 次搜尋點到我們幾次」需要的三欄（2026-12-28）
-- 只算我們排在搜尋結果第一頁的字：那些字當月的曝光數大約就是總搜尋次數，點擊 ÷ 搜尋次數 ≈ 點到我們的比例。
-- 計算程式在本機 ~/.claude/tools/ad-watch/gsc_page1.py（口徑同 gsc_intent_impr 那一欄，只多一步只留第一頁的字）。
-- 只有結構，資料另以本機 SQL 寫入（repo 公開，喆律自家搜尋數字不進 git）。
BEGIN;
SET LOCAL lock_timeout = '5s';
ALTER TABLE public.ad_watch_topics
  ADD COLUMN IF NOT EXISTS gsc_p1_searches integer,
  ADD COLUMN IF NOT EXISTS gsc_p1_clicks integer,
  ADD COLUMN IF NOT EXISTS gsc_p1_queries integer;
COMMENT ON COLUMN public.ad_watch_topics.gsc_p1_searches IS '想找律師的字裡，我們排在第一頁的那些：每月搜尋次數（同一個字取第一頁各站曝光最多的）';
COMMENT ON COLUMN public.ad_watch_topics.gsc_p1_clicks IS '同上那些字：每月點到我們任何一個站的次數（七站加總）';
COMMENT ON COLUMN public.ad_watch_topics.gsc_p1_queries IS '同上：計入的查詢字數（期間內）';
COMMIT;
