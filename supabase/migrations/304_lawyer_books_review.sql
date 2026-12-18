-- 304: 律師著作每月自動補新書（scripts/lawyer_books_ncl.py）＋管理員確認
-- 國圖書目只有作者姓名，所以自動抓到的一律 pending；管理員按過才 confirmed、才出現在律師個人頁。
-- pending／rejected 只有管理員讀得到（是「可能是某某律師」的猜測，不該給一般帳號看）。

ALTER TABLE public.lawyer_books
  ADD COLUMN IF NOT EXISTS isbn        text,
  ADD COLUMN IF NOT EXISTS origin      text NOT NULL DEFAULT 'research',  -- research＝303 逐本清單；ncl＝國圖書目
  ADD COLUMN IF NOT EXISTS origin_ym   text,                              -- 國圖哪一個月的檔（YYYY-MM）
  ADD COLUMN IF NOT EXISTS reviewed_by uuid,
  ADD COLUMN IF NOT EXISTS reviewed_at timestamptz;

-- name_only：只比對到姓名，還沒有人看過；確認後改成 manual
ALTER TABLE public.lawyer_books DROP CONSTRAINT IF EXISTS lawyer_books_match_basis_check;
ALTER TABLE public.lawyer_books ADD CONSTRAINT lawyer_books_match_basis_check
  CHECK (match_basis IN ('firm_match', 'bio_lawyer', 'same_author', 'manual', 'name_only'));
ALTER TABLE public.lawyer_books DROP CONSTRAINT IF EXISTS lawyer_books_confirmed_basis_check;
ALTER TABLE public.lawyer_books ADD CONSTRAINT lawyer_books_confirmed_basis_check
  CHECK (verify_status <> 'confirmed' OR match_basis <> 'name_only');

DROP POLICY IF EXISTS lawyer_books_read ON public.lawyer_books;
CREATE POLICY lawyer_books_read ON public.lawyer_books
  FOR SELECT TO authenticated
  USING ((SELECT auth.uid()) IS NOT NULL
         AND (verify_status = 'confirmed' OR (SELECT public.is_intel_admin())));

-- 處理到哪個月（腳本靠這張判斷要不要跑）
CREATE TABLE IF NOT EXISTS public.lawyer_book_batches (
  ym           text PRIMARY KEY CHECK (ym ~ '^\d{6}$'),
  rows_read    int  NOT NULL,
  rows_added   int  NOT NULL,
  processed_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE public.lawyer_book_batches ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS lawyer_book_batches_read ON public.lawyer_book_batches;
CREATE POLICY lawyer_book_batches_read ON public.lawyer_book_batches
  FOR SELECT TO authenticated USING ((SELECT public.is_intel_admin()));
REVOKE ALL ON public.lawyer_book_batches FROM anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.lawyer_book_batches FROM authenticated;

-- 確認／不是本人／還原。確認其中一位時，同一本書的其他同名候選一起改成 rejected；
-- 還原時靠相同的 reviewed_at（同一個交易的 now()）把那一組一起還原。
CREATE OR REPLACE FUNCTION public.review_lawyer_book(p_id bigint, p_decision text)
RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE b public.lawyer_books; n int;
BEGIN
  IF NOT public.is_intel_admin() THEN
    RAISE EXCEPTION '只有管理員可以確認著作' USING ERRCODE = '42501';
  END IF;
  IF p_decision NOT IN ('confirmed', 'rejected', 'pending') THEN
    RAISE EXCEPTION '不認得的動作：%', p_decision USING ERRCODE = '22023';
  END IF;
  SELECT * INTO b FROM public.lawyer_books WHERE id = p_id AND origin = 'ncl' FOR UPDATE;
  IF NOT FOUND THEN
    RAISE EXCEPTION '找不到這筆，或不是自動抓取的資料' USING ERRCODE = 'P0002';
  END IF;

  IF p_decision = 'pending' THEN
    UPDATE public.lawyer_books
       SET verify_status = 'pending', match_basis = 'name_only', reviewed_by = NULL, reviewed_at = NULL
     WHERE origin = 'ncl' AND title = b.title AND pub_ym = b.pub_ym AND lawyer_name = b.lawyer_name
       AND (id = p_id OR reviewed_at = b.reviewed_at);
  ELSE
    UPDATE public.lawyer_books
       SET verify_status = CASE WHEN id = p_id THEN p_decision ELSE 'rejected' END,
           match_basis   = CASE WHEN id = p_id AND p_decision = 'confirmed' THEN 'manual' ELSE match_basis END,
           reviewed_by = auth.uid(), reviewed_at = now()
     WHERE id = p_id
        OR (p_decision = 'confirmed' AND origin = 'ncl' AND verify_status = 'pending'
            AND title = b.title AND pub_ym = b.pub_ym AND lawyer_name = b.lawyer_name);
  END IF;
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END $$;
REVOKE ALL ON FUNCTION public.review_lawyer_book(bigint, text) FROM public, anon;
GRANT EXECUTE ON FUNCTION public.review_lawyer_book(bigint, text) TO authenticated, service_role;

INSERT INTO public.data_sources (name, url, description, data_type, scraper_name, update_frequency, is_active, notes)
SELECT '國家圖書館新書書目', 'https://data.gov.tw/dataset/6730', '各出版者申請 ISBN 的新書書目，用來找律師的新書',
       'books', 'lawyer_books_ncl', 'monthly', true,
       '每月約 26 日上架前一個月的檔，本機排程自動比對名冊；抓到的先列在「系統 → 著作待確認」，管理員確認後才顯示'
WHERE NOT EXISTS (SELECT 1 FROM public.data_sources WHERE scraper_name = 'lawyer_books_ncl');
