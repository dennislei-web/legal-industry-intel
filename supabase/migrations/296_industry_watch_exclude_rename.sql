-- 296：產業觀察的「跨所移動」排除事務所改名（2026-12-05）
-- 問題：整所換招牌（律師跟著所名一起變）在名冊上是一筆筆 firm_change，被算進跨所移動、整團轉所與各所淨流，
--   週報把「同一批人換所名」讀成人才流動。
-- 判定（改名類 rn）：firm_open_close() 熄燈側 kind='rename'（舊所歸零、六成以上轉到同一家），而且
--   ① 所名更正（name_fix，mig 292），或 ② 去向所在新設側也判 'rename'（新所只有這一個整批來源）。
--   兩家以上合組新所（新設側 merger）、拆夥重組（regroup／breakup）、併入既有的所（merge）照算跨所移動。
-- 影響：flow.firm_to_firm、net_top／net_bottom、team_moves、moves_list 都不含改名類；
--   改名另列 flow.firm_renamed（筆數）與 rename_moves（路線）。明細函式同口徑，多一個 firm_renamed 名單。
--   entering／leaving／firm_change_all 不變（firm_change_all 仍含改名，moj_week_flag 用它判斷名冊有沒有更新）。
-- 注意：firm_open_close() 是即時函式，某所要到歸零後才會被判成改名；歸零前產的報告仍會把先走的人算成跨所移動。
-- 以 mig 273／291 的函式為底，只動上述部分。

CREATE OR REPLACE FUNCTION industry_watch_metrics(p_start date, p_end date)
RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = public
SET statement_timeout = '120s'
AS $$
DECLARE
  v_cs   date := greatest(p_start, date '2026-07-27');   -- 異動乾淨起點
  v_res  jsonb;
  v_yms  text[];
  v_snap_end text;
  v_snap_beg text;
BEGIN
  -- 裁判書月份：期間整段往前推 2 個月（司法院公開滯後約 2 個月，月報 10 月看 8 月、季報 Q3 看 5–7 月），
  -- 每期固定錯開才能前後期比較；推完仍沒有資料就取最新一個月
  SELECT array_agg(DISTINCT ym ORDER BY ym) INTO v_yms
    FROM firm_dedup_month_stats
   WHERE ym BETWEEN to_char(p_start - interval '2 months','YYYYMM')
                AND to_char(date_trunc('month', p_end) - interval '2 months','YYYYMM');
  IF v_yms IS NULL THEN
    SELECT ARRAY[max(ym)] INTO v_yms FROM firm_dedup_month_stats;
  END IF;

  SELECT max(snapshot_month) INTO v_snap_end FROM firm_headcount_snapshots WHERE snapshot_month <= to_char(p_end,'YYYY-MM');
  SELECT max(snapshot_month) INTO v_snap_beg FROM firm_headcount_snapshots WHERE snapshot_month <  to_char(p_start,'YYYY-MM');

  WITH ch AS (
    SELECT c.*, (c.changed_at AT TIME ZONE 'Asia/Taipei')::date AS d
      FROM moj_lawyer_changes c
     WHERE c.changed_at >= (v_cs::timestamp AT TIME ZONE 'Asia/Taipei')
       AND c.changed_at <  ((p_end + 1)::timestamp AT TIME ZONE 'Asia/Taipei')
  ), oc AS (
    SELECT to_jsonb(t) AS j FROM firm_open_close() t
  ), rn AS (
    -- 改名類（296）：舊所歸零且整批轉到同一家，而且是「所名更正」或新所只有這一個來源（新設側也判 rename）
    SELECT c->>'firm_key' AS src, c->>'dest_firm' AS dst
      FROM oc, jsonb_array_elements(oc.j->'closed') c
     WHERE c->>'kind' = 'rename' AND c->>'dest_firm' IS NOT NULL
       AND ((c->>'name_fix')::boolean IS TRUE
            OR EXISTS (SELECT 1 FROM jsonb_array_elements(oc.j->'opened') o
                        WHERE o->>'firm_key' = c->>'dest_firm' AND o->>'kind' = 'rename'))
  ), mv_all AS (
    SELECT name, flow_firm_key(old_office) AS from_k, flow_firm_key(new_office) AS to_k
      FROM ch
     WHERE change_type='firm_change' AND flow_is_firm(old_office) AND flow_is_firm(new_office)
       AND flow_firm_key(old_office) IS DISTINCT FROM flow_firm_key(new_office)
  ), mv AS (
    SELECT * FROM mv_all m WHERE NOT EXISTS (SELECT 1 FROM rn WHERE rn.src = m.from_k AND rn.dst = m.to_k)
  ), mv_rn AS (
    SELECT * FROM mv_all m WHERE EXISTS (SELECT 1 FROM rn WHERE rn.src = m.from_k AND rn.dst = m.to_k)
  ), net AS (
    SELECT fk, sum(i)::int AS moved_in, sum(o)::int AS moved_out, (sum(i)-sum(o))::int AS net FROM (
      SELECT to_k AS fk, 1 AS i, 0 AS o FROM mv UNION ALL SELECT from_k, 0, 1 FROM mv) z
     GROUP BY fk
  ), opened AS (
    SELECT e FROM oc, jsonb_array_elements(oc.j->'opened') e
     WHERE (e->>'opened_at')::date BETWEEN v_cs AND p_end
  ), closed AS (
    SELECT e FROM oc, jsonb_array_elements(oc.j->'closed') e
     WHERE (e->>'closed_at')::date BETWEEN v_cs AND p_end
  ), snap AS (
    SELECT snapshot_month,
           count(*) FILTER (WHERE is_firm) AS firms,
           sum(lawyer_n) FILTER (WHERE is_firm) AS lawyers,
           count(*) FILTER (WHERE is_firm AND lawyer_n = 1) AS s1,
           count(*) FILTER (WHERE is_firm AND lawyer_n BETWEEN 2 AND 4) AS s2_4,
           count(*) FILTER (WHERE is_firm AND lawyer_n BETWEEN 5 AND 9) AS s5_9,
           count(*) FILTER (WHERE is_firm AND lawyer_n BETWEEN 10 AND 29) AS s10_29,
           count(*) FILTER (WHERE is_firm AND lawyer_n >= 30) AS s30
      FROM firm_headcount_snapshots
     WHERE snapshot_month IN (v_snap_end, v_snap_beg)
     GROUP BY snapshot_month
  ), jd AS (
    SELECT firm_key, sum(dedup_cases)::int AS cases
      FROM firm_dedup_month_stats
     WHERE ym = ANY(v_yms) AND firm_key LIKE '%事務所%'
     GROUP BY firm_key
  ), jr AS (
    SELECT firm_key, cases, rank() OVER (ORDER BY cases DESC) AS rk FROM jd
  ), rep AS (
    SELECT file_type, sum(n)::int AS n, sum(repped_n)::int AS repped
      FROM closed_case_amount_rep
     WHERE yyyymm = ANY(v_yms)
     GROUP BY file_type
  )
  SELECT jsonb_build_object(
    'period', jsonb_build_object('start', p_start, 'end', p_end, 'changes_from', v_cs),
    'lawyer_count', jsonb_build_object(
        'begin', (SELECT value FROM industry_stats WHERE stat_type='lawyer_count' AND created_at < (p_start::timestamp AT TIME ZONE 'Asia/Taipei') ORDER BY created_at DESC LIMIT 1),
        'begin_first', (SELECT value FROM industry_stats WHERE stat_type='lawyer_count' AND created_at >= (p_start::timestamp AT TIME ZONE 'Asia/Taipei') ORDER BY created_at LIMIT 1),
        'end', (SELECT value FROM industry_stats WHERE stat_type='lawyer_count' AND created_at < ((p_end+1)::timestamp AT TIME ZONE 'Asia/Taipei') ORDER BY created_at DESC LIMIT 1)),
    'guild_gain', (SELECT coalesce(jsonb_agg(jsonb_build_object('region', region, 'gain', gain, 'end', v_end) ORDER BY gain DESC), '[]'::jsonb) FROM (
        SELECT region,
               (array_agg(value ORDER BY created_at DESC))[1] AS v_end,
               (array_agg(value ORDER BY created_at DESC))[1] - (array_agg(value ORDER BY created_at))[1] AS gain
          FROM industry_stats
         WHERE stat_type='guild_lawyer_count'
           AND created_at >= ((p_start - 7)::timestamp AT TIME ZONE 'Asia/Taipei')
           AND created_at <  ((p_end + 1)::timestamp AT TIME ZONE 'Asia/Taipei')
         GROUP BY region) g),
    'flow', jsonb_build_object(
        'firm_to_firm', (SELECT count(*) FROM mv),
        'firm_renamed', (SELECT count(*) FROM mv_rn),
        'entering', (SELECT count(*) FROM ch WHERE change_type='firm_change' AND NOT flow_is_firm(old_office) AND flow_is_firm(new_office) AND coalesce(old_office,'') <> ''),
        'leaving',  (SELECT count(*) FROM ch WHERE change_type='firm_change' AND flow_is_firm(old_office) AND NOT flow_is_firm(new_office)),
        'new_lawyers', (SELECT count(*) FROM ch WHERE change_type='new_lawyer'),
        'firm_change_all', (SELECT count(*) FROM ch WHERE change_type='firm_change' AND (flow_is_firm(old_office) OR flow_is_firm(new_office))),
        'state_removed', (SELECT count(*) FROM ch WHERE change_type='state_change' AND coalesce(old_state,'')='正常' AND coalesce(new_state,'')<>'正常'),
        'state_restored', (SELECT count(*) FROM ch WHERE change_type='state_change' AND coalesce(new_state,'')='正常' AND coalesce(old_state,'')<>'正常'),
        'discipline', (SELECT count(*) FROM ch WHERE change_type='discipline_change')),
    'net_top', (SELECT coalesce(jsonb_agg(to_jsonb(n) ORDER BY n.net DESC, n.moved_in DESC), '[]'::jsonb) FROM (SELECT * FROM net WHERE net > 0 ORDER BY net DESC, moved_in DESC LIMIT 10) n),
    'net_bottom', (SELECT coalesce(jsonb_agg(to_jsonb(n) ORDER BY n.net, n.moved_out DESC), '[]'::jsonb) FROM (SELECT * FROM net WHERE net < 0 ORDER BY net, moved_out DESC LIMIT 10) n),
    'team_moves', (SELECT coalesce(jsonb_agg(jsonb_build_object('from', from_k, 'to', to_k, 'n', n, 'names', names) ORDER BY n DESC), '[]'::jsonb) FROM (
        SELECT from_k, to_k, count(*)::int AS n, jsonb_agg(name ORDER BY name) AS names FROM mv GROUP BY 1,2 HAVING count(*) >= 3) t),
    'moves_list', (SELECT coalesce(jsonb_agg(jsonb_build_object('name', name, 'from', from_k, 'to', to_k) ORDER BY from_k, name), '[]'::jsonb) FROM (
        SELECT * FROM mv ORDER BY from_k, name LIMIT 80) t),
    'rename_moves', (SELECT coalesce(jsonb_agg(jsonb_build_object('from', from_k, 'to', to_k, 'n', n, 'names', names) ORDER BY n DESC, from_k), '[]'::jsonb) FROM (
        SELECT from_k, to_k, count(*)::int AS n, jsonb_agg(name ORDER BY name) AS names FROM mv_rn GROUP BY 1,2) t),
    'intake_top', (SELECT coalesce(jsonb_agg(jsonb_build_object('firm', fk, 'n', n) ORDER BY n DESC, fk), '[]'::jsonb) FROM (
        SELECT flow_firm_key(new_office) AS fk, count(*)::int AS n FROM ch
         WHERE change_type='new_lawyer' AND flow_is_firm(new_office) GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 10) t),
    'opened', jsonb_build_object(
        'n', (SELECT count(*) FROM opened),
        'by_kind', (SELECT coalesce(jsonb_object_agg(k, c), '{}'::jsonb) FROM (SELECT e->>'kind' k, count(*) c FROM opened GROUP BY 1) z),
        'top', (SELECT coalesce(jsonb_agg(jsonb_build_object('firm', e->>'firm_key', 'kind', e->>'kind', 'n', (e->>'active_n')::int, 'from', e->'from_firms', 'split_from', e->>'split_from') ORDER BY (e->>'active_n')::int DESC), '[]'::jsonb)
                  FROM (SELECT e FROM opened WHERE e->>'kind' <> 'rename' ORDER BY (e->>'active_n')::int DESC LIMIT 15) z)),
    'closed', jsonb_build_object(
        'n', (SELECT count(*) FROM closed),
        'by_kind', (SELECT coalesce(jsonb_object_agg(k, c), '{}'::jsonb) FROM (SELECT e->>'kind' k, count(*) c FROM closed GROUP BY 1) z),
        'top', (SELECT coalesce(jsonb_agg(jsonb_build_object('firm', e->>'firm_key', 'kind', e->>'kind', 'n', (e->>'departed')::int, 'dest', e->>'dest_firm') ORDER BY (e->>'departed')::int DESC), '[]'::jsonb)
                  FROM (SELECT e FROM closed WHERE e->>'kind' <> 'rename' ORDER BY (e->>'departed')::int DESC LIMIT 15) z)),
    'zhelu_moves', (SELECT coalesce(jsonb_agg(jsonb_build_object('name', name, 'type', change_type, 'from', old_office, 'to', new_office, 'd', d) ORDER BY d), '[]'::jsonb)
        FROM ch WHERE change_type IN ('firm_change','new_lawyer') AND (coalesce(old_office,'') LIKE '%喆律%' OR coalesce(new_office,'') LIKE '%喆律%')),
    'discipline_list', (SELECT coalesce(jsonb_agg(jsonb_build_object('name', name, 'office', coalesce(new_office, old_office), 'd', d) ORDER BY d), '[]'::jsonb)
        FROM ch WHERE change_type='discipline_change'),
    'snapshot', jsonb_build_object(
        'end_month', v_snap_end, 'begin_month', v_snap_beg,
        'end', (SELECT to_jsonb(s) - 'snapshot_month' FROM snap s WHERE snapshot_month = v_snap_end),
        'begin', (SELECT to_jsonb(s) - 'snapshot_month' FROM snap s WHERE snapshot_month = v_snap_beg)),
    'judgment', jsonb_build_object(
        'yms', to_jsonb(v_yms),
        'firms_total', (SELECT sum(cases) FROM jd),
        'zhelu_cases', (SELECT cases FROM jr WHERE firm_key = '喆律法律事務所'),
        'zhelu_rank', (SELECT rk FROM jr WHERE firm_key = '喆律法律事務所'),
        'top10', (SELECT coalesce(jsonb_agg(jsonb_build_object('firm', firm_key, 'cases', cases, 'rank', rk) ORDER BY rk, firm_key), '[]'::jsonb) FROM (SELECT * FROM jr ORDER BY rk, firm_key LIMIT 10) t)),
    'rep_rate', (SELECT coalesce(jsonb_object_agg(file_type, jsonb_build_object('n', n, 'repped', repped)), '{}'::jsonb) FROM rep)
  ) INTO v_res;
  RETURN v_res;
END;
$$;

REVOKE EXECUTE ON FUNCTION industry_watch_metrics(date, date) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION industry_watch_metrics(date, date) TO service_role;

CREATE OR REPLACE FUNCTION industry_watch_details(p_start date, p_end date)
RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = public
SET statement_timeout = '120s'
AS $$
DECLARE
  v_cs   date := greatest(p_start, date '2026-07-27');   -- 異動乾淨起點（同 mig 273）
  v_res  jsonb;
  v_snap_end text;
  v_snap_beg text;
BEGIN
  SELECT max(snapshot_month) INTO v_snap_end FROM firm_headcount_snapshots WHERE snapshot_month <= to_char(p_end,'YYYY-MM');
  SELECT max(snapshot_month) INTO v_snap_beg FROM firm_headcount_snapshots WHERE snapshot_month <  to_char(p_start,'YYYY-MM');

  WITH ch AS (
    SELECT c.*, (c.changed_at AT TIME ZONE 'Asia/Taipei')::date AS d
      FROM moj_lawyer_changes c
     WHERE c.changed_at >= (v_cs::timestamp AT TIME ZONE 'Asia/Taipei')
       AND c.changed_at <  ((p_end + 1)::timestamp AT TIME ZONE 'Asia/Taipei')
  ), oc AS (
    SELECT to_jsonb(t) AS j FROM firm_open_close() t
  ), rn AS (
    -- 改名類（296）：舊所歸零且整批轉到同一家，而且是「所名更正」或新所只有這一個來源（新設側也判 rename）
    SELECT c->>'firm_key' AS src, c->>'dest_firm' AS dst
      FROM oc, jsonb_array_elements(oc.j->'closed') c
     WHERE c->>'kind' = 'rename' AND c->>'dest_firm' IS NOT NULL
       AND ((c->>'name_fix')::boolean IS TRUE
            OR EXISTS (SELECT 1 FROM jsonb_array_elements(oc.j->'opened') o
                        WHERE o->>'firm_key' = c->>'dest_firm' AND o->>'kind' = 'rename'))
  ), mv_all AS (
    SELECT d, name, flow_firm_key(old_office) AS from_k, flow_firm_key(new_office) AS to_k
      FROM ch
     WHERE change_type='firm_change' AND flow_is_firm(old_office) AND flow_is_firm(new_office)
       AND flow_firm_key(old_office) IS DISTINCT FROM flow_firm_key(new_office)
  ), mv AS (
    SELECT * FROM mv_all m WHERE NOT EXISTS (SELECT 1 FROM rn WHERE rn.src = m.from_k AND rn.dst = m.to_k)
  ), mv_rn AS (
    SELECT * FROM mv_all m WHERE EXISTS (SELECT 1 FROM rn WHERE rn.src = m.from_k AND rn.dst = m.to_k)
  ), opened AS (
    SELECT e FROM oc, jsonb_array_elements(oc.j->'opened') e
     WHERE (e->>'opened_at')::date BETWEEN v_cs AND p_end AND e->>'kind' <> 'rename'
  ), closed AS (
    SELECT e FROM oc, jsonb_array_elements(oc.j->'closed') e
     WHERE (e->>'closed_at')::date BETWEEN v_cs AND p_end AND e->>'kind' <> 'rename'
  )
  SELECT jsonb_build_object(
    '_meta', jsonb_build_object('start', p_start, 'end', p_end, 'changes_from', v_cs,
                                'snap_end', v_snap_end, 'snap_begin', v_snap_beg, 'built_at', now()),
    -- 事務所
    'closed', (SELECT coalesce(jsonb_agg(jsonb_build_object(
                  'firm', e->>'firm_key', 'kind', e->>'kind', 'd', e->>'closed_at', 'n', (e->>'departed')::int,
                  'dest', e->>'dest_firm', 'names', e->'names')
                ORDER BY (e->>'departed')::int DESC, e->>'firm_key'), '[]'::jsonb) FROM closed),
    'opened', (SELECT coalesce(jsonb_agg(jsonb_build_object(
                  'firm', e->>'firm_key', 'kind', e->>'kind', 'd', e->>'opened_at', 'n', (e->>'active_n')::int,
                  'split_from', e->>'split_from', 'from_firms', e->'from_firms', 'names', e->'names')
                ORDER BY (e->>'active_n')::int DESC, e->>'firm_key'), '[]'::jsonb) FROM opened),
    -- 人才流動
    'firm_to_firm', (SELECT coalesce(jsonb_agg(jsonb_build_object('d', d, 'name', name, 'from', from_k, 'to', to_k)
                ORDER BY d, from_k, name), '[]'::jsonb) FROM mv),
    'firm_renamed', (SELECT coalesce(jsonb_agg(jsonb_build_object('d', d, 'name', name, 'from', from_k, 'to', to_k)
                ORDER BY d, from_k, name), '[]'::jsonb) FROM mv_rn),
    'entering', (SELECT coalesce(jsonb_agg(jsonb_build_object('d', d, 'name', name, 'from', old_office, 'to', flow_firm_key(new_office))
                ORDER BY d, name), '[]'::jsonb)
                FROM ch WHERE change_type='firm_change' AND NOT flow_is_firm(old_office) AND flow_is_firm(new_office) AND coalesce(old_office,'') <> ''),
    'leaving', (SELECT coalesce(jsonb_agg(jsonb_build_object('d', d, 'name', name, 'from', flow_firm_key(old_office), 'to', nullif(btrim(new_office), ''))
                ORDER BY d, name), '[]'::jsonb)
                FROM ch WHERE change_type='firm_change' AND flow_is_firm(old_office) AND NOT flow_is_firm(new_office)),
    'team_moves', (SELECT coalesce(jsonb_agg(jsonb_build_object('from', from_k, 'to', to_k, 'n', n, 'names', names) ORDER BY n DESC, from_k), '[]'::jsonb) FROM (
                SELECT from_k, to_k, count(*)::int AS n, jsonb_agg(name ORDER BY name) AS names FROM mv GROUP BY 1,2 HAVING count(*) >= 3) t),
    -- 喆律（與腳本 build_metrics 的判定一致：新單位含喆律且原單位不含＝轉入／新進；反之＝轉出）
    'zhelu_in', (SELECT coalesce(jsonb_agg(jsonb_build_object('d', d, 'name', name, 'type', change_type, 'from', old_office, 'to', new_office) ORDER BY d, name), '[]'::jsonb)
                FROM ch WHERE change_type IN ('firm_change','new_lawyer')
                 AND coalesce(new_office,'') LIKE '%喆律%' AND coalesce(old_office,'') NOT LIKE '%喆律%'),
    'zhelu_out', (SELECT coalesce(jsonb_agg(jsonb_build_object('d', d, 'name', name, 'type', change_type, 'from', old_office, 'to', new_office) ORDER BY d, name), '[]'::jsonb)
                FROM ch WHERE change_type IN ('firm_change','new_lawyer')
                 AND coalesce(old_office,'') LIKE '%喆律%' AND coalesce(new_office,'') NOT LIKE '%喆律%'),
    -- 供給
    'new_lawyers', (SELECT coalesce(jsonb_agg(jsonb_build_object('d', d, 'name', name, 'office', nullif(btrim(new_office), '')) ORDER BY d, new_office, name), '[]'::jsonb)
                FROM ch WHERE change_type='new_lawyer'),
    'state_removed', (SELECT coalesce(jsonb_agg(jsonb_build_object('d', ch.d, 'name', ch.name, 'office', nullif(btrim(l.office_normalized), ''),
                                                                   'old_state', ch.old_state, 'new_state', ch.new_state) ORDER BY ch.d, ch.name), '[]'::jsonb)
                FROM ch LEFT JOIN moj_lawyers l ON l.lic_no = ch.lic_no
               WHERE ch.change_type='state_change' AND coalesce(ch.old_state,'')='正常' AND coalesce(ch.new_state,'')<>'正常'),
    'discipline', (SELECT coalesce(jsonb_agg(jsonb_build_object('d', ch.d, 'name', ch.name, 'office', nullif(btrim(l.office_normalized), ''),
                                                                'before', moj_disc_text(ch.old_discipline), 'after', moj_disc_text(ch.new_discipline)) ORDER BY ch.d, ch.name), '[]'::jsonb)
                FROM ch LEFT JOIN moj_lawyers l ON l.lic_no = ch.lic_no
               WHERE ch.change_type='discipline_change'),
    -- 規模級距（月快照；prev_n＝期初快照同一家的人數，沒有＝期初不在快照）
    'firms_30plus', (SELECT coalesce(jsonb_agg(jsonb_build_object('firm', e.firm_key, 'n', e.lawyer_n, 'prev_n', b.lawyer_n) ORDER BY e.lawyer_n DESC, e.firm_key), '[]'::jsonb)
                FROM firm_headcount_snapshots e
                LEFT JOIN firm_headcount_snapshots b ON b.snapshot_month = v_snap_beg AND b.firm_key = e.firm_key
               WHERE e.snapshot_month = v_snap_end AND e.is_firm AND e.lawyer_n >= 30),
    'firms_10_29', (SELECT coalesce(jsonb_agg(jsonb_build_object('firm', e.firm_key, 'n', e.lawyer_n, 'prev_n', b.lawyer_n) ORDER BY e.lawyer_n DESC, e.firm_key), '[]'::jsonb)
                FROM firm_headcount_snapshots e
                LEFT JOIN firm_headcount_snapshots b ON b.snapshot_month = v_snap_beg AND b.firm_key = e.firm_key
               WHERE e.snapshot_month = v_snap_end AND e.is_firm AND e.lawyer_n BETWEEN 10 AND 29)
  ) INTO v_res;
  RETURN v_res;
END;
$$;

REVOKE EXECUTE ON FUNCTION industry_watch_details(date, date) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION industry_watch_details(date, date) TO service_role;
