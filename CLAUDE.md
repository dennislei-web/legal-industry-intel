# Legal Industry Intel

台灣法律產業情報網站 — 律師、事務所、法官、法院的資料查詢與分析。

## 架構

- **前端**：`public/index.html` — 單檔 SPA（純 HTML/JS/CSS + Supabase JS SDK）
- **後端**：Supabase（Auth + PostgreSQL + RLS）
- **部署**：GitHub Pages（前端）+ Supabase（後端）+ GitHub Actions（爬蟲定時任務）
- **Production URL**：https://dennislei-web.github.io/legal-industry-intel/

## 關鍵檔案

- `public/index.html` — 整個前端 SPA（登入 + 儀表板 + 所有頁面）
- `supabase/migrations/*.sql` — DB schema / RLS policy / materialized view
- `scripts/moj_*.py` — 法務部律師爬蟲
- `scripts/scrape_lawsnote*.py` — Lawsnote 律師/法官/案件爬蟲
- `scripts/twba_lawyer_scraper.py` — 全聯會律師爬蟲
- `scripts/scrape_firm_websites.py` — 事務所官網爬蟲
- `.github/workflows/*.yml` — 爬蟲排程（多數 workflow_dispatch 手動觸發）

## 資料表（主要）

- `moj_lawyers` — 法務部律師主表（lic_no 為主鍵）
- `moj_firm_stats_cache` — 事務所統計快取表（普通 table，非 MV），由 `refresh_firm_stats_cache` RPC 以 UPSERT 更新（migration 020）
- `firm_profiles` — 事務所補充資料（官網、備註等手動編輯）
- `firm_websites` — 爬蟲找到的官網；**官網成立條件 = 該網域首頁含所名**（`verified=true`，
  migration 065）。`moj_firm_statistics()` 只出 verified 官網，另疊 blocklist/共用URL/外國TLD 過濾。
  ⚠️ **重寫 moj_firm_statistics() 時務必保留 clean_web 官網清洗段**——048 重寫時弄丟過一次，
  雜訊官網 428→1073 全數回歸（065 修復）。共用驗證邏輯在 `scripts/website_verify.py`；
  既有資料重驗跑 `scripts/verify_firm_websites.py`（直打 PostgREST：本機 .env 是新版
  sb_secret key，舊版 supabase-py 會報 Invalid API key）
- `judges` / `courts` / `judges_combined` — 法官/法院
- `prosecutor_month_stats` / `prosecutor_stats` — 檢察官統計（migration 029），`judgment_stats.py` 從刑事裁判書萃取「檢察官○○○提起公訴/到庭執行職務」＋所屬檢察署，`refresh_prosecutor_stats` RPC 彙總；約半數刑事判決不具名檢察官，案件數為下限估計
- `prosecutor_offices` — 檢察署基本資料 30 署（migration 033 種子）；**現職檢察官數用 `prosecutor_active_summary()` / `prosecutor_active_by_office()` RPC**（最新資料月具名數＋跨署主要歸屬去重，實測與法務統計官方 114 年底 1,460 誤差 <1%）。`prosecutor_stats` 的列數是五年累計（人×署）組合，**不是現職人數**，別直接當檢察官總數用
- **檢察官姓名雜訊（migration 066，2026-07）**：舊版抽取 regex 允許 `\s` 跨換行，「…檢察署檢察官\n被　告　○○」會把被告名抓成檢察官，359 月累積 ~1 萬個假名（「累計具名人數」曾膨脹到 17,752）。已刪歷史假名列＋`prosecutor_active_summary().names_total` 改「跨 ≥12 個資料月」門檻（=2,646）；`judgment_stats.py` 的 `RE_PROS_*` 改僅容許水平空白＋擴充 `RE_PROS_BAD`（**停用字與 066 清洗 pattern 同步，改一邊要同步另一邊**）。殘餘零星假名（像真人名的誤抓被告）仍在 month_stats，靠門檻擋在 KPI 外
- `moj_lawyer_changes` — 律師異動紀錄（事務所變更/新進/執業狀態/懲戒記錄），由 `moj_lawyers` 上的 trigger `moj_lawyers_log_change` 自動寫入（migration 024；懲戒 `discipline_change` 是 mig 254 加的，舊／新內容原樣存 old/new_discipline，判定比「案號集合」——舊 HTML 換新站純文字不記。統計函數讀這張表一律要篩 change_type），前端「異動追蹤」tab 讀取；律師 modal 另有「登錄單位異動歷程」卡（`renderLawyerFirmHistoryCard`，按證號列 firm_change/state_change 時間軸，new_lawyer 事件因補掃入庫噪音不列）
- `lawyer_members` — 律師公會會員（按地區公會）
- `user_profiles` — 使用者角色 (admin/viewer/user)。**viewer＝檢視者（mig 295，2026-11-23）**：看得到 adminOnly 的分頁與區塊，
  但看不到「010 合作律師」「帳號管理」、不能寫入。DB：讀取 policy 用 `is_intel_viewer()`（admin＋viewer），寫入／帳號／010 仍用
  `is_intel_admin()` 或 `role='admin'`；前端：`isAdmin`＝看得到（admin＋viewer）、`canManage`＝真正的管理員（寫入按鈕、`managerOnly` 分頁）。
  **新增 admin-only 的表**：給檢視者看就用 `is_intel_viewer()`，不給就用 `is_intel_admin()`；新的寫入按鈕一律看 `canManage`。
  不要為了「多看幾頁」把人設成 admin——admin 能重設共用 auth 池裡任何人的密碼，也是霸凌戰情室的管理員

- `firm_headcount_snapshots` — 事務所規模月快照（migration 195，2026-09-13）：snapshot_month('YYYY-MM'＝該月月底) × firm_key（口徑同 `moj_firm_statistics()`：現職、排除名/「律師未顯示」、分所歸戶；含公司法人，`is_firm`=名稱含「事務所」）。`take_firm_size_snapshot(p_month, p_asof, p_note)` 冪等整月覆寫，`firm-size-snapshot-monthly.yml` 每月 1 日台北 00:30 拍上月；`firm_headcount_as_of(p_asof)` 用 moj_lawyer_changes 倒推歷史（只能回到追蹤起點 2026-07-03，2026-06~08 為倒推回填、note 有標）；前端「事務所總覽＞事務所規模分布」卡下方 `loadFirmSizeTrend()` 讀 `firm_size_trend()`。
- `field_note_dimensions` / `firm_field_notes` / `firm_field_facts` / `field_note_overviews` / `interview_market_bands` — 合夥人訪談筆記（migration 196–208，**全部 admin-only**）：雷拜訪各所律師的口述（面談＝拜訪，`channel` 只允許 拜訪／面試筆記彙整）＋北所面試筆記彙整→依 `docs/field-notes/README.md` 拆成維度×對象所×數值×信心的原子觀察。`db_crosscheck` 只放本站佐證（`crosscheck_kind` evidence／pointer），跨訪談互證放 `corroboration`，面試筆記查核狀態放 `verification_status`（mig 202）；受訪者姓名只在 `firm_field_notes.interviewee`，顯示欄位不放人名（mig 204 遮名 lint）。前端：喆律戰情＞合夥人訪談筆記三層（總覽面向磚→面向頁概述／關鍵數字／市場帶／各所陳述→行內展開），事務所 modal「田野筆記」tab（本所自述／他人談本所）；概述存 `field_note_overviews`（Claude 撰寫、雷核定、只走 migration，`field_note_overview_status` view 查落後）。寫入走新 migration，不做前端表單；內容不得進 `ai_analysis` 公開文。**本 repo 公開：含拜訪或面試筆記內容的 migration 只存本機（`.git/info/exclude`），不得 commit。**

- `ad_watch_firms` / `ad_watch_assets` / `ad_watch_obs` / `ad_watch_estimates` / `ad_watch_benchmarks` — 廣告分析（migration 297，2026-12-16；
  喆律戰情＞廣告分析，`loadAdWatchOnce()`）。前四張 `is_intel_viewer()` 可讀，`ad_watch_benchmarks`（喆律自家廣告單價）只有 `is_intel_admin()`。
  `ad_watch_obs` **只增不改**：每次更新插入新日期的列，頁面自己比對前一次；指標用語（source／metric／scope）寫在 297 檔頭，
  scope 沒有就存空字串。頁面文字與數字全部來自表，前端不寫死。**資料一律不進 git**：種子與之後每次更新的 SQL 只存本機
  （`.git/info/exclude`），用 `supabase db query --linked -f` 套用。
  `ad_watch_creatives`（migration 299）＝每一則廣告一列（標題、內文、導向、案型、訴求、推測關鍵字；`is_intel_viewer()` 可讀），
  頁面「投什麼素材、主打哪些字」區塊用它；`keywords` 欄是從 Google 文字廣告標題推回去的**推測**。
  免登入來源由本機排程 `ad-watch-weekly`（每週一 10:00）照 `~/.claude/skills/ad-watch-weekly/SKILL.md` 更新。
  `ad_watch_plays` / `ad_watch_topics` / `ad_watch_own_groups` / `ad_watch_landing`（migration 301）＝頁面最上方「喆律可以試什麼：候選與參考資料」
  那張卡（`awRenderRefs()`）。前三張含喆律自家成交與廣告數字，只有 `is_intel_admin()`；`ad_watch_landing`（對手落地頁怎麼接客）`is_intel_viewer()`。
  Google 地圖評論數、評分、贊助版位存在 `ad_watch_obs`（source=`google_maps`，scope＝分所），商家全名存在 `ad_watch_assets`（kind=`gmaps`）。
  `ad_watch_topics` 的喆律欄位（場次、委任比例、每場已收、打平線）用 `~/.claude/tools/ad-watch/topics_refresh.sql` 重算（滾動 365 天、每場都滿 120 天）；
  Search Console 欄與 `ad_watch_plays` 的文字是人工整理，不會自動更新。「對手在跑的素材」欄由前端拿 `creative_topics` 對 `ad_watch_creatives` 現算。
  **名單（2026-12-28 起）**＝全市場查得到在投廣告的前 20 家＋原本線上行銷前 15 家。「各所廣告投放對照」的名次由前端用最新一次 `ad_watch_obs` 現算
  （`awRenderTable()` 的 `runNow`：Google `creatives_running_7d`＋Meta `active_ads`，超過 21 天沒更新的不算），`ad_watch_firms.sort` 只在同分時當順序。
  Meta `active_ads` 的值＝廣告庫標示的投放中則數（同一素材多個版本各算一則）。每週更新流程在 `~/.claude/skills/ad-watch-weekly/`。
  `ad_watch_serp`（migration 314，2026-12-28）＝每月一次的 Google 搜尋結果快照：主要找律師關鍵字的自然排序、廣告、地圖區塊（`is_intel_viewer()` 可讀），
  頁面「搜尋結果第一頁是誰」（`awRenderSerp()`）用它；有兩份以上快照時自動標出名次變化。查法與寫入規則在 `~/.claude/skills/ad-watch-weekly/discover.md` G 節。

- `lawyer_books` — 律師著作（migration 303，2026-12-18）：一列＝一本書 × 一位律師，**綁律師證號、前端不以姓名比對**；只顯示
  `verify_status='confirmed'`，律師 modal「著作」卡（`renderLawyerBooksCard`）＋標頭徽章。來源是 2026-12-16 出書研究的逐本清單
  （2019 年以後、考試用書以外），匯入前用書店作者簡介對過姓名、事務所與經歷，依據寫在 `match_basis`／`match_note`。
  查不到公開本名的筆名（P律師、無糖律師、雷丘律師）不收、不推測；事務所具名的書不收。沒有資料＝沒查到，**畫面不得寫「沒有著作」**。
  異體字：呂秋遠＝名冊「呂秋𧽚」、呂錦峯＝名冊「呂錦峰」。只存書目事實與連結，不存書籍簡介與封面（著作權）。
- `lawyer_books` 每月補新書（migration 304，2026-12-18）：本機排程 `lawyer-books-monthly`（每日 13:45 觸發、自判）跑 `scripts/lawyer_books_ncl.py`，
  讀國家圖書館新書書目（政府資料開放平臺 6730，約次月 26 日上架、只列最近 12 個月），比對名冊後寫成 `origin='ncl'`、`verify_status='pending'`、
  `match_basis='name_only'`。書目只有姓名，**不可自動轉 confirmed**（CHECK 也擋 confirmed＋name_only）。管理員在「系統 → 著作待確認」按「是本人」
  （RPC `review_lawyer_book`，同一本書的其他同名候選自動改 rejected）才會顯示；pending／rejected 只有管理員讀得到。
  處理到哪個月記在 `lawyer_book_batches`。篩選規則（法律類、機關出版與論文集不收、作者超過 6 人不收）在腳本 `rows_of()`，
  改規則先 `--dry-run --csv-dir` 試算。出版時改書名很常見，靠 ISBN 與「同出版社、前後 2 個月」提示。核對身分時同名教授最容易誤中（已排除：林鈺雄、吳志光）。要重跑某月：刪掉 `lawyer_book_batches` 那一列，已有的書不會重複寫入。

## 律師異動追蹤（工作流動）

- **2026-10-29 法務部官網改版、舊 API 下架**，名冊改由兩段維持（細節見 `docs/moj-site-redesign-2026-10.md`）：
  ①同仁在官網自己打驗證碼查詢、書籤助手收結果進 `moj_search_harvest` → `moj_harvest_ingest.py` 寫 `page_hash`（新律師核對詳細頁才插入）；
  ②`moj_detail_sweep.py` 逐頁讀公開詳細頁（≤1 req/s）比對事務所／執業狀態／懲戒，只 PATCH 有變動的欄位，trigger 自動記到 `moj_lawyer_changes`。
  兩段＋校友去向同步（`moj_alumni_refresh.py`，只讀名冊回寫 `zhelu_alumni`）＋4 支 refresh RPC 由本機 Windows 排程
  `moj-detail-sweep-weekly`（每週五 09:30，launcher `scripts/moj_detail_sweep_weekly.py`，全量約 4 小時）串起來；
  GitHub runner 連官網約 1/3 失敗，所以不排 Actions（`moj-detail-sweep.yml` 只供手動）。
- 舊的 `moj-office-refresh.yml`（每日分片問舊 API）／`moj-licno-scan.yml`（掃新證號）／`alumni-refresh.yml`（校友重爬＋前端 🔄 按鈕）
  **2026-11 已刪除**；`moj_office_refresh.py`／`moj_licno_scan.py` 留著是因為 ingest 共用其中的寫入函數，直接執行會打已下架的 API。
  新進律師只會從同仁收成進來（沒有自動掃新證號）；**沒有雜湊的律師每週掃描看不到**，要靠同仁補查
- **改名**：官網姓名欄寫「現名 (舊名 : 甲、乙)」（`moj_detail_page.page_name()` 拆開）。ingest 遇到證號相同、姓名不同時讀詳細頁，
  舊名裡有名冊姓名＝改名；sweep 每週同規則同步。兩者都把 `name` 換成現名、舊名存 `old_name`，不進異動追蹤（sweep 摘要列【改名】）。
  異體字／官網少一字／族名並列（官網寫「漢名＋拉丁字母族名」）不改名冊姓名。官網沒寫舊名的改名只能人工核（證號、性別、出生年、事務所）。
  ⚠️ 判決統計按姓名歸戶：改名後舊名發表的判決不會自動算到同一人（`old_name` 可用來補，尚未做）
- **事務所熄燈/新設（mig 117）**：RPC `firm_open_close()` 回 json `{closed, opened}`，前端「異動追蹤」兩張收合卡。
  關閉=追蹤期間有流失（轉所/停業/除名）且現「正常未除名」數歸零；新設=所有成員都是追蹤期間才轉入
  （現職無人缺轉入紀錄、離開者離開前也有轉入紀錄）。firm_key 同 083 flow_firm_key 分所歸戶；
  **整所改名會一關一開同時出現在兩表**（footnote 已標注）。
  **所名更正（mig 292，2026-11-23）**：歸零所的最大去向雖是既有所，但新舊所名幾乎相同（`flow_same_name()`：去掉通用字後相同，或等長只差一字；
  個人所加入別人的所除外）→ kind='rename'、`name_fix=true`，不算併入也不算熄燈；錯字所名若是追蹤期間才出現，新設側同樣標 rename。
  只比對「同一批律師真的從 A 轉到 B」的配對——人名所彼此只差一字的有上百組，不可做全名冊所名相似比對。
  套用當天手動修正 6 份舊報告的熄燈數與明細（`raw._fixes` 有紀錄；AI 解讀只在 data_cautions 加註、未重寫）。
  **拆夥重組／重組新設（mig 293，2026-11-23，以 292 為底，套用順序 292 → 293；重套 292 後必須接著重套 293）**：
  熄燈側 kind='breakup'＝最大去向未達 6 成，但該去向是追蹤期內新設所、仍有在職律師、收了 >= 2 人且 >= 50% 離開者（帶 dest_firm／dest_moved）；
  去向是既有所的 50%～60% 仍是 shutdown。新設側 kind='regroup'＝最大單一來源搬來 >= 2 人且佔新所 >= 50%、來源所已歸零、且不在 from_firms
  （沿用 split_from／split_moved，split_src_left=0；來源所仍留人才是 spinoff）。起因：235 的分家判定在來源所事後歸零時失效，主體來源被 1 人歸零所搶走。
  下游多出 closed_breakup／opened_regroup 兩個 status（前端 OV_STATUS、IW_KIND、報告腳本 kind_o／kind_c 已加）；離職率 `firm_turnover_stats()` 自 mig 294 起把 breakup 比照 rename／merge 當內部轉換，整所離開者不計（含沒跟去新所的少數人）；已凍結的報告數字不回改（月報 2026-10 的 13.8% 是舊口徑）。
  套用當天改列 5 份舊報告的型態標籤（家數不變；`raw._fixes` 的 breakup_relabel／regroup_relabel）。前端對 RPC error 容錯顯示「尚未啟用」
- **除名偵測（mig 079）**：舊 API「確定查無」兩段確認——首輪記 `dereg_candidate_at`、下輪仍查無才標 `deregistered_at` +
  state_desc=「名冊查無（推定除名）」（trigger 自動入異動追蹤）。已除名者不計入 `moj_firm_statistics()` 人數與
  `moj_solo_firm_lawyers`；firm modal 清單沉底標「已除名」。**新站沒有「確定查無」訊號**：詳細頁查得到會清除候選／解除除名（自癒），
  404 只記 `page_hash_missing_at` 進人工複查、不推定除名——目前沒有任何管線會新標除名

## 裁判書開放資料管線（法官統計）

- `scripts/judgment_stats.py`：opendata.judicial.gov.tw 每月裁判書 RAR → 解析全文抽承審法官 → `judge_month_stats`（月聚合）→ RPC `refresh_judge_judgment_stats()` → `judge_judgment_stats` → `judges_combined` view（官方統計優先、Lawsnote fallback）
- **裁判書資料集是「會員限定」**：下載需先 POST `/api/MemberTokens` 登入（帳密在 `scripts/.env` 的 `JUDICIAL_OPENDATA_USER/PWD`，不需 Turnstile）；資料集查詢用 `/api/Datasets?Keyword=YYYYMM裁判書`，下載 `/api/FilesetLists/{fileSetId}/file` 帶 Bearer token；**會員約每 3 個月要重新啟用**（見下方「裁判書管線」節）
- 月包晚兩個月發布，但上架日不固定（平臺 publishedDate 標 9/16 的 202607 包，9/17 清晨排程仍查不到）；`judgment-stats-monthly.yml` 同月試 4 次，見下方「裁判書管線」節「每月增量」
- 已回填 2020-01 ~ 2025-04；`avg_processing_days` 是估算值（裁判日 − 案號年 1/1），僅供法官間相對比較
- **多 session 注意**：backfill 不要兩個 session 同時跑（會撞 `.judgment_work` 檔案鎖與 upload 重複鍵）
- **月包解壓一律走 `judgment_stats.extract_month()`**（2026-10-02）：先解到 `<月份>.extracting`、7z 回 rc=0 才改名成
  `<月份>/`；解壓途中行程被砍或 7z 中途報錯，半套檔只會留在暫存名（下次解同一月時自動清掉重解）。吃裁判書月包的
  8 個呼叫點（`parse`、`jy_copanel`、`corp_party_stats`、`client_concentration`、`appeal_stats`、`jcasefill`、
  `jcase_probe`、`phase2_sample_pairs`）共用 `scripts/.judgment_work/`，任何一支留下半套 `<月份>/` 都會被其他腳本
  當成完整月包拿去算（數字偏低、不報錯）——**新腳本不要自己寫 7z 解壓**。⚠️ `<月份>/` 已存在就直接沿用、不驗
  完整性（沒有完成標記，靠的是進出都改名：解壓見上、刪除見下一條）：不走這兩個函數留下的半套目錄分辨不出來，
  懷疑時手動刪掉該目錄再重跑。
  ⚠️ **還有兩支沒改**（不在本 repo 的 git 裡，2026-10-02 盤點）：主 checkout 未入 git 的 `scripts/achievement_stats.py`
  （`achievement_monthly.bat` 排程，見下方「appeal／achievement 月更」）、bullying-intel 的 `scripts/bullying_mine.py`（`judgment_derivs_monthly.py`
  月更呼叫）——同一個工作目錄、仍是「`<月份>/` 存在就跳過解壓、直接解到 `<月份>/`」的舊寫法，它們留下的半套目錄
  已改的 8 支照樣會沿用。終結案件月包三支（`closed_case_stats`／`lawyer_case_amount`／`big_amount_cases`）各用各的
  工作目錄、每次都重新下載並先刪舊目錄再解，沒有這個問題
- **月包解壓目錄的刪除一律走 `judgment_stats.remove_extract_dir()`**（2026-10-02；`cleanup()` 與 `jy_copanel`／
  `corp_party_stats`／`client_concentration`／`appeal_stats`／`jcasefill` 的收尾都呼叫它）：先把 `<月份>/` 改名成
  `<月份>.deleting` 再 `rmtree`。月包約 10 萬個小檔、Windows 上刪完要數十秒；以前直接
  `rmtree(<月份>/, ignore_errors=True)`，刪到一半行程被砍、或個別檔被防毒／索引器鎖住而被靜默略過，都會留下只剩
  部分檔的 `<月份>/`，下一支處理同一個月的腳本直接沿用（假月包實測：被砍後剩 3/12 份、被鎖時剩 1/12 份，
  下一支照算不報錯）。**新腳本收尾不要自己 `shutil.rmtree(<月份>/)`**。
  - 改名被拒（目錄裡有檔案被開著）→ 每 3 秒重試、共試 5 次，仍不行就**整個目錄原封不動留著**並印「改名被拒、這次
    沒有刪」：完整的目錄被沿用沒有問題、只是佔磁碟，之後處理同一個月的腳本收尾時會再刪。不退回就地刪除（那就是
    會留下半套的做法），也不丟例外（月表／快取這時都已落地，不讓暫存目錄清不掉中止後面的步驟）。
  - `<月份>.deleting`／`<月份>.extracting` 都是沒清完的暫存，不會被當成月包，可以直接手動刪。`.deleting` 會在下次
    清理同一個月時先刪掉；那個月之後沒有腳本再處理的話就一直留著（佔磁碟、不影響數字）。
  - 沒有做「完成標記」（評估過）：進出都改名之後「`<月份>/` 存在」本身就代表完整；標記多防到的只有不走共用函數
    留下的目錄，代價是 `extract_month()` 得主動砍掉沒有標記的既有目錄（可能是別的行程、舊版程式正在用的）。
  - ⚠️ 另兩支（主 checkout 未入 git 的 `achievement_stats.py`、bullying-intel 的 `bullying_mine.py`）的收尾還是直接
    `shutil.rmtree(<月份>/, ignore_errors=True)`（2026-10-02）；它們刪到一半留下的殘骸，其他腳本照樣會沿用。

## 法官/檢察官懲戒紀錄（migration 121）

- `scripts/judge_disciplines.py`：FJUD（judgment.judicial.gov.tw）進階查詢 `jud_court=TPJ`
  （懲戒法院職務法庭＋改制前司法院職務法庭，101 年起全量 164 篇）→ 解析被付懲戒人/
  機關/主文/結果分類 → `judge_disciplines`（(case_no,name) upsert 冪等）
- FJUD 流程：Default_AD.aspx POST → 中繼頁 hidden 轉 qryresult.aspx → iframe
  qryresultlst.aspx?q={hash}&page=N（20 筆/頁）；**須 http1.1 + 瀏覽器 UA**，節流 1.2s
- **版式陷阱**：新制當事人列「label＋2+半形空白＋姓名」；舊制（司法院職務法庭）是
  「label＋單一全形空白＋姓名」，101-102 年還有姓名後帶「（機關職稱）」或全形空白＋機關；
  105 年前檢察署舊名「地方法院檢察署」（COURT_RE 長詞優先）
- 「訴/聲/停」字案＝職務案件（法官告司法院）無被付懲戒人，解析為 0 列屬正常
- 手動執行（職務法庭案量 ~2-3 篇/月，久久跑一次即可）；前端＝法官 modal 紅框「懲戒與彈劾」卡
  ＋徽章＋法官名錄 ⚠（兩表聯集 `ensureJudgeDiscSet`）
- **TPP 模式**（`python judge_disciplines.py tpp`）：改制前公懲會＋現制懲戒法庭，
  全文關鍵字「法院法官」（222 筆完整）＋「檢察署檢察官」（**撞 FJUD 500 筆上限，檢察官
  歷史懲戒不全量**，補全需按 jud_year 年度切片）；require_role 過濾非司法人員；
  FJUD 對公懲會收錄約 2006 起，更早年代（含「推事」時代）不在內
- **監察院彈劾**（mig 125）：`scripts/judge_impeachments.py`→`judge_impeachments`；
  CyBsBox GET 分頁（PageSize=200 全量 ~536 件），案由錨定「機關＋職稱＋姓名」＋
  已知司法官名單交叉驗證；**prosecutor_stats 名單含 mig 066 前殘留假名**
  （「提起公」「依通常」「期間」等），靠停用字＋人工覆核清單擋
- **法官評鑑委員會決議書＝死路**：lp-1700 可爬（1,817 筆，案號/主文/PDF 在列表），但
  決議書 PDF 一律遮名（受評鑑法官 呂○○），無法歸戶個別法官；成立案終會進職務法庭（具名）
  已被上面涵蓋，勿再嘗試

## 司法統計（前端「司法統計」區塊 + 官方案件統計管線）

- **前端**：第一層導覽「司法統計」4 分頁（總覽/各法院比較/案由細分/案件專題），從獨立站 judicial-stats 移植進 `public/index.html`。所有 id 加 `jstat_` / `tab-jstat-` 前綴、CSS scope 在 `.jstat` 下、深度分析文章固定白底紙張樣式。資料源是**靜態** `public/data/judicial_stats.json`（統計月報聚合，離婚原因/罪名/家事細項等專題表，年更、半自動——產生 script 不在 repo）
  - **2026-07 Phase 1 整併（8→4 tab）**：原「法院效率」3 圖併入「各法院比較」（`tabBuilders.organs` 同時呼叫 `buildOrganCharts`+`buildEfficiencyCharts`）；原「民事/家事/刑事/強制執行」4 個頂層 tab 收攏成單一「案件專題」（`tab-jstat-topics`），內部為 4 個 `jstat-subpanel`（`tab-jstat-civil/family/criminal/enforcement`，class 由 `tab-content` 改 `jstat-subpanel`，改由 `switchJstatTopic()` 控制顯示、首次啟用才建圖）。內容（含 4 篇 AI 深度文章＋離婚原因/罪名/家非等專題表）**完整保留、未刪任何圖表**。⚠️ **尚未做的**：(a) 總覽動態化（改讀 court_case_stats，待核官方口徑數字）；(b) 圖表層去重——案件專題內的 `*_by_year` 件數趨勢圖與「產業分析>訴訟市場趨勢」(market_year_trend 動態)、「案由細分」(closed_case_cause 動態) 仍重複，待人工核可後移除
- **官方案件統計管線**：`scripts/judicial_official_stats.py`（download/parse/upload/run）→ `court_case_stats` 表（migration 034/037）。來源：opendata datasetId 43994「各級法院各案類新收及終結件數統計」，**公開免會員**，單一 ODS（~18MB，content.xml ~600MB 要串流解析），民國 90 年起 月×法院×案類×程序別（保留至第 2 層），50 萬列聚合成 ~43 萬列。`judicial-official-stats.yml` 每月 5 日全量 upsert（冪等）
- **來源怪癖（查詢必讀）**：最高法院新收件數恆 0（只填終結）；**地院「民事」的 proc_l1 只分 民事/民執**，「民事訴訟 vs 民事非訟（支付命令等）」要看 **proc_l2**（114 年地院：民事訴訟 18.9 萬、民事非訟 83.7 萬、民執執行 204.6 萬=月報強制執行）；刑事訴訟在 l1='訴訟'；114 地院家事新收 183,028 可當解析驗證基準
- **終結案件微資料管線**：`scripts/closed_case_stats.py`（run/auto/backfill/backfill-criminal）→ `closed_case_month_stats`（migration 035/045）。月包每月 ~1MB 7z（搜「終結案件資料」，晚 1.5 個月），`!` 分隔 txt 每案一筆。解析**民事訴訟+家事訴訟**檔（每案一列）＋**地院刑事訴訟**檔（階層式：0!案件 1!被告 1.1!罪名。刑事列：defendant_rep=任一被告「選任律師辯護」含法扶的案件數、plaintiff_rep=自訴人有律師、defense jsonb=被告層辯護分布含公設/義務細分；高院/最高/智財刑事被告層辯護欄位置不同，不解析）→（月×法院×檔型）律師委任率/終結情形分布/標的金額，已回填 2021-01 起。`closed-case-stats-monthly.yml` 每月 20 日 auto 模式。**版式防呆**：民事欄 15-17／刑事欄 13-15 須為合理民國日期，不符跳過（最高法院民訴版式不同未納入）。**標的金額欄位置版式不同**：地院=欄28/29、高院系民訴檔=欄27/28，`parse_line()` 掃整列 exact match「新台幣」取下一欄通吃（2026-08 修復前高院金額全漏，已 backfill-amount 回補 202101 起 ~5.2 萬筆；官方 202307 月包不含高院民訴檔屬源頭缺，backfill-amount 已列例外）。**court_name 正規化**：202101~202506 月包資料夾名帶「民事/刑事」後綴，script 的 `norm_court()` 去後綴+去空格（migration 045 已清理歷史資料）。**202511 月包曾被官方重傳成殘缺版**（僅離島+簡易庭），2026-07-08 官方已修復、DB 已用完整包重跑補齊（月包可能事後重傳，回填異常月前先抽查檔數，正常 ~300 檔/22 地院）。法官名有值但尚未做 per-judge 聚合（合議庭歸屬待定義）
- **案由細分（migration 064）**：同一管線加聚合 `closed_case_cause_stats`（月×法院×檔型×種類）＋`closed_case_cause_national`（月×檔型×正規化原始案由，供鑽取/mapping 稽核）。mapping 在 `scripts/cause_map.py`（民訴對齊官方 13 類標籤、家非對齊官方細項標籤、刑事用罪名層(法名,條,條之N)→罪章幾乎零歧義；民非/家訴為本站務實分組）。已回填 2021-01~2026-05 全 65 月（202511 曾殘缺，官方 2026-07-08 修復後已補齊）。RPC：`cause_group_yearly`/`cause_raw_top`/`cause_court_matrix`/`closed_case_cause_months`。前端「司法統計＞案由細分」tab（`loadCausesOnce`，不走 jstat 靜態 JSON）。**案由×委任（mig 099）**：`closed_case_cause_rep_stats`（月×檔型×種類×委任四格：雙方/僅原告/僅被告/皆無；種類用 `map_judgment()` 對齊供給面、與 cagg 的 map_cause 家事分桶不同），僅民事訴訟＋家事訴訟檔（刑事辯護口徑不同未做），已回填 202101~202605 全 65 月（`backfill-rep` 模式）；RPC `cause_rep_yearly(p_file_type)` 供前端案由供需「委任率」欄＋modal 委任分布。**刑事案由×委任（mig 264，2026-11-05）**：同一表加 `file_type='刑事訴訟'` 列，口徑雷拍板＝分母地院終結**被告人次**、主欄只算選任律師（含法扶）、公設／義務另列（欄位重用：n_p_only=選任自費、n_d_only=選任-法扶、n_both=0、新欄 n_public／n_duty）；種類用 `cause_map.map_criminal_supply()`（罪章／特別法名再套 CRIME_TITLE_RULES 關鍵字＝供給面 41 組同尺；條號覆寫 §276→過失致死、§344/344-1→重利），每月順帶 upsert `crime_supply_map`（罪名條號→供給面種類），市場欄走 RPC `cause_group_yearly_crim()`（national 表 join 對照表，未入表落「其他刑事」）；`closed_case_rep_months(p_file_type)` 簽名變更；回填模式 `backfill-rep-crim`、估時模式 `dry YYYYMM`（單月 3 秒）。家暴傷害（供給面標題→家庭暴力、需求面主罪名 §277→傷害）天生對不上不硬修。run_month 另加殘缺月包防呆（民訴 <15 法院即中止上傳）。**覆蓋率實測（官方113 vs 本表2024）**：民訴 82%（主要類別佔比差±1.5pp）、刑事科刑 92%（傷害類 63%）、民非 39%、家非僅 16%（保護令等不在檔內）——家非/民非佔比僅供結構參考，footnote 已標注。案由字串偶含 \x00，`norm_cause()` 已清（Postgres text 不收）。**家事市場欄（2026-11-05）**：案由供需家事頁的市場兩欄不用微資料（家事訴訟／非訟檔只覆蓋官方量兩成上下且逐年膨脹，件數與 3 年變化都不能當市場看），改讀 `public/data/judicial_stats.json`：非訟＝`family_non_lit_yearly` 年報表 38 新收按事件別（與 FAMNONLIT 種類同名直接對，已補 114 年）、訴訟＝`family_lit_yearly` 年報表 23 終結（地院一審＋二審，只分婚姻／親子／其他三類；前端 `CS_FAM_LIT_MAP` 掛到離婚／親子關係／繼承訴訟列、格子帶 ※，`CS_FAM_MERGED` 列留「-」不重複計）；年報每年 5 月出版後手動補一年（來源 URL 在 JSON 的 note 欄）
- **整合呈現**：法院 tab 法院名可點 → `courtModal`（RPC `court_detail_stats`，migration 036/037：官方年度趨勢＋訴訟終結vs公開裁判書＋委任率＋終結情形）；司法統計>各法院比較有「律師供需比」圖（民事訴訟新收÷公會地區律師數，新北律師少時併台北），可切換「所有案件/有委任律師的案件」——後者=官方新收×地區委任率（closed_case_month_stats：民事任一造有律師、刑事任一被告選任律師含法扶），缺資料地區 fallback 全國率

## 爬蟲模式（moj-deep-backfill.yml）

- `licno-scan` — 證號遍歷（全年份）
- `licno-108-115` / `licno-recent` — 限定年份
- `deep-all` / `deep-targeted` / `deep-surnames` / `deep-triple` — 不同策略補掃
- `full` — 全量掃描

## 裁判書管線（judgment_stats.py）

- 產出三張月統計表：`judge_month_stats` / `lawyer_month_stats` / `prosecutor_month_stats`
  （法官署名、訴訟代理人/辯護人、檢察官，均含 cats 案類 jsonb）
- **律師抽取地雷**：一個「訴訟代理人/辯護人」標籤常帶多位律師（同行或續行縮排），
  舊 regex 只抓標籤後第一個 → 受僱律師全漏（喆律版圖只剩掛首位的主持律師）；
  現版 `extract_lawyers()` 用 block parser 抓續行＋`RE_BAD_NAME` 濾「法扶/義務辯護」等
  假名。**判別是否已用新邏輯跑過**：查 `lawyer_month_stats` 有無「法扶」等假名（有=舊）
- **全區重跑狀態（2026-07 完成）**：1996-01 ~ 2025-04 全 352 月律師抽取已用最新邏輯
  重跑，全區「法扶」假名 = 0、律師 mention 431 萬；早年（~2001）法院名 OCR 雜質由
  `normalize_court()` 正規化（與 migration 038 `fix_court_name()` 同構，改一邊要同步）
- **分類地雷**：家事裁判全文開頭一律寫「民事判決/裁定」（含少家法院），案類必須靠
  字別 JCASE 辨識（婚/家/繼/親/監宣…見 `FAM_JCASE_KEYS`）；改分類邏輯後要用
  `python judgment_stats.py reclassify <起> <迄>` 強制重跑（會刪 agg 快取、覆蓋上傳）
- 家事分析 RPC：`family_judge_stats()`、`family_cases_by_year()`（含 ok_months 回填偵測，
  月家事 >= 300 視為新分類已回填），法官年度趨勢：`judge_days_by_year()`
- **家事律師版圖已泛化為「領域律師版圖」（2026-09-01 IA P3-3，mig 182）**：
  訴訟市場第 4 subpanel `tab-domain-lawyers`，任選案由種類看法院常勝軍＋TOP250 名單。
  法院維度資料源 `lawyer_cause_court_stats`（律師×法院×種類，近 60 月滾動 47.6 萬列，
  firm 唯一名歸戶；`refresh_lawyer_cause_stats()` 尾端月更）＋RPC `cause_court_list` /
  `cause_court_top_lawyers`；名單走 `cause_top_lawyers(p_year)` 單發。
  **前端一律 server-side 篩選、嚴禁拉全量**（PostgREST 對 RPC 的 `.range()` 是每頁重跑
  整個函數，049 時代曾造成 tab 載入 30s+）。專業法庭 famLawyersBlock 僅剩導向卡
  （`_dlPresetCat` 預選家事）。**family_lawyer_* cache 家族已全數退役（mig 183，2026-09-01 核可）**：
  4 張表＋6 個 RPC（refresh_family_lawyer_stats／family_lawyer_stats／by_court／by_year 系列）DROP，
  refresh 鏈（judgment_stats.py refresh_stats、judgment-causefill.yml）同步拔除；
  `family_judge_stats()`/`family_cases_by_year()` 屬法官統計、保留
- 前端「家事分析」頁的回填橫幅依 ok_months 自動顯示/消失
- 每月增量：`judgment-stats-monthly.yml` 抓兩個月前月包，**同月試 4 次**（台灣 17／20／23／27 日 04:00，
  cron `0 20 16,19,22,26 * *`）——官方上架常比 17 日晚幾天，單一排程曾連三個月撲空（202605～07）。
  - 已上傳就跳過：check 步驟看 `month_uploaded(ym, full=True)`（judge／lawyer／lawyer_group_court
    三表都有該月；upload() 逐表依序刪後插，末表有列⇒前面都跑完）＋`jy_copanel.month_uploaded()`，
    兩者都已上傳時整個 run 約 1 分鐘、不寫 DB。**抓不到的半殘**：剛好在最後一張表（或共署 pair
    單表）插到一半失敗、force 重跑中途失敗——該次 run 會紅燈，要人工 force 補
  - 尚未上架（`NotPublishedYet`→`run` exit 75）＝綠燈＋notice；只有最後一次排程（UTC 日 ≥
    `env.LAST_ATTEMPT_DAY`，改 cron 要同步）或手動指定月份才紅燈
  - 手動：`gh workflow run judgment-stats-monthly.yml -f yyyymm=<ym>` 預設也是已上傳就跳過，
    **強制重跑（整月刪後重插）加 `-f force=true`**；本機 `python judgment_stats.py run <ym>` 仍無條件重跑
  - 月表已落地但 refresh 鏈有項目沒完成（`run` exit 76）＝紅燈：月表步驟先放行，共署 pair／遷調邊／
    last_scraped_at 照跑，最後一步才把 run 標成失敗。**之後的排程不會自動補**（月表已上傳會被跳過）
    ——看月表步驟 log 的「refresh 摘要」，排除原因後本機跑 `python judgment_stats.py refresh`
- **refresh 鏈（2026-10-02 補強，mig 238）**：月表落地後 `refresh_and_report()` 依序跑 `REFRESH_CHAIN`
  （清洗 → 法官／檢察官 rollup → 律師三支 rollup → judge_changes 四支）→ 逐月去重 cache →（月更／`refresh`
  模式）`prune_pairs()`，最後印「refresh 摘要」；有任何項目失敗或被略過就以 **exit 76**
  （`EXIT_REFRESH_FAILED`）結束。`upload`／`backfill`／`reclassify` 的收尾同一套（不含 prune）。
  - 補跑：`python judgment_stats.py refresh`（只跑 refresh 鏈＋prune，不下載不上傳；全部都是整表重建
    或冪等重算，可重複跑）
  - **重 rollup 回 504 不等於失敗**：三支律師 rollup 各要一兩分鐘，閘道先回 504、函數在伺服器端照樣
    跑完。腳本不重打，改輪詢該表的「完成標記」（`refreshed_at`；judge_changes 用 `detected_at`——
    TRUNCATE＋INSERT 同一個交易寫入，讀得到新值＝已 commit）到換新才打下一支，不然幾支重的會在
    伺服器端疊著跑；等超過該函數的 statement_timeout＋60 秒還沒換新才記失敗。明確回錯（交易已
    rollback）的重 rollup 最多重打一次。**新增重 rollup 時**：表上放
    `refreshed_at timestamptz DEFAULT now()`、INSERT 帶欄位清單，並登記進 `REFRESH_CHAIN`
  - 清洗（`clean_judge_name_truncations`）沒成功 → 讀 judge_month_stats 的法官端 5 支（
    `REFRESH_NEEDS_CLEAN`）直接略過、不拿沒清的資料算，其餘照跑；法官端彙總停在上一次的結果，補跑即回
  - 逐月去重 RPC 與沒有完成標記的短函數：連線錯誤／5xx／409 退避重試（5→15→45 秒）；去重單月
    最終失敗只記錄、繼續下一個月，摘要點名失敗月份（以前一次連線重置就整支腳本結束、prune 也沒跑）
  - `REFRESH_CHAIN` 第三欄＝該函數在 DB 端的 statement_timeout，**要與 migration 的 SET 同步**。
    mig 238 起鏈上 10 支都有 SET（原本清洗＋5 支是空的、只靠 8 秒內跑完）；`CREATE OR REPLACE` 不帶
    SET 會把它清掉，重寫時把 SET 寫在 CREATE 裡
  - 清洗函數兩個地雷（mig 238 EXPLAIN 實測）：①函數內的暫存表沒有統計，planner 當它有數百列，
    `UPDATE lawyer_judge_pairs … FROM _trunc_map` 會選全表掃——建完要 `ANALYZE`；②候選名查詢靠部分
    索引 `idx_jms_trunc_candidates`（兩字名＋「法」結尾，104 kB），**改函數的候選條件要同步改索引
    謂詞**，否則退回兩次全表掃 judge_month_stats（各 3 秒＋，原本平常路徑就貼著 8 秒上限）
- **開放平臺會員約每 3 個月要到註冊信箱點確認連結重新啟用**：未啟用時登入回 400「請您先啟動會員帳號
  完成認證，謝謝。」（密碼錯是「帳號或密碼錯誤!」），`get_od_token()` 會把這句帶進例外訊息——月更紅燈先看 log
- **Phase B 案由層（migration 069/070）**：parse 帶 JTITLE → `lawyer_month_stats.causes` /
  `judge_month_stats.causes` jsonb（鍵=「案類|正規化案由」複合鍵，存**原始案由**；
  mapping 改版只需重跑 `sync_cause_map` 相關 remap + `refresh_lawyer_cause_stats()`，
  不必重解析月包）。`cause_group_map`（ck→種類）由 upload 時自動同步，mapping 單一真實源
  = `cause_map.py` 的 `map_judgment()`。彙總表 `lawyer_cause_stats`（滾動 60 月，
  refresh 已掛進 `refresh_stats()`）；RPC：`firm_cause_ranking`（事務所×案由排名，全國口徑）、
  `cause_supply_stats`（案由×供給/集中度）、`cause_group_list`（下拉）。
  前端：律師 modal「案由組成」卡、事務所版圖「案由種類」下拉（選了會停用法院篩選）、
  產業分析「案由供需」tab（三案類都有委任率＋市場對照欄：民事＝微資料民訴檔、刑事＝mig 264 罪名條號對照（被告人次）、家事＝年報表 38／23，見「家事市場欄」；
  點列開 modal 看桶內原始案由明細——`cause_group_causes` 表，migration 080，同掛 refresh 月更）。
  回填：`python judgment_stats.py causefill 202105 202604`（冪等跳過已帶 causes 的月）。
  **年度下鑽（mig 098）**：`lawyer_cause_year_stats`（律師×年×種類，仿地區供需 mig 054 模式，
  `refresh_lawyer_cause_stats()` 尾端自動重建）；`cause_top_lawyers`/`firm_cause_ranking` 加
  `p_year` 參數（NULL=近5年滾動，簽名已變、舊 2 參數版已 DROP）＋`cause_year_list()`。
  案由供需 modal「領域下鑽」用（TOP 律師/事務所可切年度）。**子類（mig 255/257/259）**：`cause_group_map.sub_group` 是 generated column（規則寫在 DDL 的 CASE，依 cat→cause_group→案由 regex），下鑽明細讀 `cause_group_causes.sub_groups`、事務所版圖子類下拉讀 `lawyer_cause_sub_stats`／`firm_map_sub_list`（mig 268 預彙總）。新增種類（如 mig 267 把 §284 拆成「過失傷害」）要同步開 migration 重建 generated column 補分支（Postgres 不能 ALTER expression；mig 272 範例：DROP 再 ADD 整條 CASE＋重跑 259 第 3 步 UPDATE＋`refresh_lawyer_cause_sub_stats()`＋`refresh_firm_map_preagg()`），否則該種類子類全空。`supabase db query` 走 Management API 會在 100 秒 524，但 DB 端會跑完，事後查 `firm_map_meta.refreshed_at` 與子類分布確認即可。
- **律師官方統計（migration 046）**：`lawyer_judgment_stats`（按律師名彙總：cases_5yr
  滾動 60 月錨定資料最新月、cases_total、cats_5yr/cats_all、by_year、top_court_5yr），
  `refresh_lawyer_judgment_stats()` 全量重建（TRUNCATE+INSERT，`refresh_stats()` 月更一併呼叫）；
  前端律師列表/詳情 modal 改讀 `lawyers_with_stats` view（= lawyers_combined LEFT JOIN
  彙總表，含 `name_ambiguous` 同名旗標，同名官方數字是合併值、前端以 * 標註）。
  **Lawsnote `case_count_5yr` 已從 UI 下架**（欄位仍在 DB/view；expertise_areas 等照用）
- **事務所版圖（migration 047）**：`firm_court_ranking(p_cat, p_court)`（案類×法院→事務所
  近 5 年出庭排名，firm_name 截到第一個「事務所」合併分所、排除「未提供」、同名律師不計）＋
  `lms_court_list()` 法院下拉；前端「產業分析＞事務所版圖」tab（喆律綠色 highlight）；
  事務所 modal 另有「官方訴訟戰力」區塊（案類覆蓋/明星依賴度/法院版圖，client-side 讀
  lawyers_with_stats）。加了 `idx_lms_court` 索引。
  戰力區塊可切年份（migration 053 `firm_lawyer_year_stats(p_names)`，每年一列 jsonb 避開
  PostgREST max-rows），並顯示近期人員異動影響（moj_lawyer_changes，2026-07 起追蹤）；
  **口徑注意**：全部按「現任名冊」回溯——轉入律師帶入過往案量、已離所者不計，年份越早失真越大
  （裁判書不署事務所名，無法回溯當年在籍，此為資料天花板）
- **事務所 avg_cases 也已換官方口徑（migration 048）**：`moj_firm_statistics()` 分子改
  lawyer_judgment_stats.cases_5yr（MOJ 名冊姓名唯一者歸戶）÷ MOJ 人數，Lawsnote 案件數
  自此完全退出 UI 與統計鏈

- **法院選任職務（mig 319，2026-12-29）**：律師被法院選任為特別代理人／遺產管理人／遺囑執行人／破產管理人／
  破產監查人／財產管理人／清算人／臨時管理人／檢查人／重整人／信託受託人／消債監督人或管理人／程序監理人的裁判書件數。
  `extract_appointed()`（職務鍵＝`APPOINT_LABELS`）→ parse 的 `lawyer_appoint` → `lawyer_appoint_month_stats`
  （律師×法院×月×職務）→ `refresh_lawyer_appoint_stats()`（在 `REFRESH_CHAIN`）→ `lawyer_appoint_stats` →
  `lawyers_with_stats.appoint_cases_5yr／appoint_roles_5yr`。前端：律師名錄「法院選任(5年)」欄、律師 modal「法院選任職務」卡。
  - 口徑：單位是裁判書不是被選任次數（選任裁定、之後以該身分當當事人的訴訟、報酬裁定、公示催告各算一件）；只收帶
    「律師」稱謂的人（國有財產署、親屬擔任的不收），是下限；依姓名彙總，同名是合併值
  - 與 `extract_lawyers()` 的重疊：「特別代理人」含「代理人」三字，本來就被光桿代理人規則算進 `lawyer_month_stats`；
    其餘職務原本沒算。兩邊各算各的、不互相扣
  - 回填：`python judgment_stats.py appointfill <起> <迄> [--force] [--no-refresh]`（強制重解、只傳這張月表）；
    雲端 `gh workflow run judgment-appointfill.yml`（預設近 60 月、10 個 shard）。已有列的月份會跳過，改了抽取規則要帶 `--force`
  - **法院選任市場分頁（mig 320，2026-12-30）**：產業分析＞法院選任市場（`tab-appointmkt`）。選職務 → 每個法院一列
    （件數、律師人數、前三名、前三名占比、過半只要幾位），點列展開該法院前 20 名；下方全國前 20 名。三支讀取 RPC
    `appoint_market_roles／_courts(p_role)／_lawyers(p_role,p_court,p_limit)` 直接即時算月表（1.6 萬列，不另建彙總）；
    只給登入者、SECURITY INVOKER。事務所只在名冊姓名唯一時帶出
  - **報酬金額（mig 321，2026-12-30）**：`extract_appoint_fee()` 從報酬裁定主文抓金額（含國字）→ `lawyer_appoint_fees`
    （一列＝一份裁定；`kind` fixed／advance 選任時暫定預納／monthly 按月計；`incl_cost`＝含代墊費用）。統計只用 fixed。
    顯示在律師個人頁選任卡與選任市場分頁（RPC `appoint_fee_roles／_courts／_lawyers`）。不是每案都有報酬裁定，
    **不能拿中位數乘選任件數**。`appointfill` 兩張表都有該月才跳過
  - 光桿「監督人／管理人」只在消債事件算；姓名前綴誤吃（「被告張九」）與假名字（「名冊律師」「公益律師」）的過濾在函式內

- **法扶標註（mig 326，2027-01-02）**：裁判書當事人欄在律師姓名旁用括號標「法扶律師」的署名件數，用來看律師、事務所的法扶案占比。
  `extract_lawyers_laf()`（回傳名單＋帶標註者；`extract_lawyers()` 是它的名單那一半）→ parse 的 `lawyer_laf` →
  `lawyer_laf_month_stats`（律師×法院×月×案類，窄表）→ `refresh_lawyer_laf_stats()`（在 `REFRESH_CHAIN`，排在 `refresh_lawyer_judgment_stats` 之後）→
  `lawyer_laf_stats`（依姓名、近 5 年，分母抄自 `lawyer_judgment_stats`）／`firm_laf_stats`（`lawyer_firm_lookup` 歸戶、同名不計、名目署名）。
  前端：律師 modal「法扶標註」卡（`renderLafCard`）、事務所 modal 訴訟戰力卡內一段（`loadFirmLaf`），共用註腳 `LAF_NOTE`。
  - 判定：姓名後緊接的括號（全形半形）內含「扶助」或「法扶」；括號獨佔下一行、或寫在姓名前面佔掉標籤欄（臺南、鳳山簡易庭）也收。
    指定辯護、公設辯護、義務辯護不算。`RE_BAD_NAME` 照舊擋「法扶」假名
  - **是下限**：法扶基金會專職律師抽樣的標註覆蓋率約七成（刑事 78%、民事 74%、家事 60%、行政 27%），最高法院不標。
    對照：202506 月包地院刑事有選任辯護人的裁判書 25.7% 帶標註，官方 2025 年終結被告人次口徑 24.8%
  - **姓名和「律師」之間夾了法扶字樣的寫法**（2027-01 收進來；高雄、臺南、桃園、橋頭地院常見）：`李○○法扶律師`／`法律扶助律師`／
    `扶助律師`、`何○○（法扶律師）`（括號前沒有「律師」）、`彭○○（法扶）律師`、`（財團法人）法律扶助基金會（指派）龍○○律師`、
    `法律扶助張○○律師`、`法扶律師王○○律師`。`RE_NAME_LAWYER` 沒改：`_norm_laf_line()` 在抽姓名前把這些寫法改寫成
    「姓名律師（法扶）」，姓名規則、`RE_BAD_NAME`、括號判定照舊；只改寫律師標籤行「標籤之後那一段」與續行，
    `extract_lawyers_laf`／`extract_lawyers_sided`／`extract_lawyer_blocks` 三個迴圈都呼叫它（`extract_lawyers` 是第一支的名單）。
    逐份比對：202506 多 131 件署名（+0.49%）、法扶標註 2,755→2,890；202106 多 118 件（+1.05%）、1,192→1,310；兩個月都沒有少人、假名 0
  - **舊月份還沒重傳**：改寫規則合併後的月更才有這些署名；`lawyer_month_stats` 與跟著律師名單走的月表（配對三表、
    `lawyer_pair_month_stats`、`lawyer_amount_month_stats`、去重素材兩表、勝敗、法扶）要用
    `python judgment_stats.py namefill <起> <迄> [--no-refresh]` 重傳（雲端 `gh workflow run judgment-namefill.yml`，一次一條 shard、
    約 10～16 小時）。配對三表只傳近 60 月視窗內的月份、202101 以前只傳 `lawyer_month_stats`；沒有「已重傳」標記，指定區間一律重跑。
    法扶回填（`laffill`）還沒跑過的話，直接跑 `namefill` 就一併帶上，不必兩支都跑
  - **還抽不到的**：`法扶律師　蘇○○律師`／`扶助律師　吳○○律師`（把「法扶律師」當標籤、整行沒有代理人或辯護人字樣；臺南高分院、宜蘭地院）、
    `劉○○律師  法律扶助基金會花蓮分會`（註記沒括號寫在後面，姓名有、旗標沒有）、姓名含造字的。202506「當事人欄有法扶字樣但沒標到」
    剩 44 份（原 170），其中約 30 份是基金會自己當聲請人或代理人、與律師無關
  - 另有三支腳本自己抄了一份姓名抽取、沒有跟著改：`client_concentration.py`、`corp_party_stats.py`、`phase2_sample_pairs.py`
    （`lawyer_case_amount.py` 吃 `client_concentration` 的快取）——它們少掉的就是這 0.5%～1% 的署名
  - 回填：`python judgment_stats.py laffill <起> <迄> [--force] [--no-refresh]`（強制重解、只傳這張月表；已有列的月份跳過）；
    雲端 `gh workflow run judgment-laffill.yml`（預設 202101–202610、7 個 shard）。月更自動帶上；表不存在時月更只警告略過這一張
  - 驗證：`python scripts/test_laf_extract.py`（版式小測試，不連資料庫）；`python scripts/laf_validate.py <月> --staff`
    （讀月包：與不做夾字改寫的舊名單逐份比對、假名檢查、各案類占比、地院刑事對照、專職律師覆蓋率；`--added N` 列新增的名字；不寫資料庫）
  - 事務所層的歸戶表 `lawyer_firm_lookup` 由 `refresh_firm_map_cache` 維護（月更尾端＋每週名冊週掃），名冊剛變動時最多落後一週

## 所級案件量去重（migration 186，2026-09-01）

- **問題**：所級案量 = SUM(lawyer_month_stats.case_count) 會把同判決多位同所律師各計 1 件；
  全口徑實測（202504 單月）主要所灌水率 30~65%（謙聖 41%／喆律 39%／理律 57%），
  且**協作型大所與掛名所都中招**——「掛名制度/真集中」標記量的是集中度不是重複率
- **pair 表（mig 170）估不準**：只收「同一個代理人 label 帶多人」格式，掛名主流的
  「同方各掛一個 label」（跨 block）全漏——喆律 pair 估 12% vs 判決層實測 37%；
  謙聖 87.7% 案量在刑事共同辯護，民家 lidx 快取也蓋不到，去重必須回判決層全口徑
- **兩表**：`lawyer_group_month_stats`（ym×同判決律師集合 text[]，>=2 人、全案類＋
  判決裁定、跨當事人方合併、永久保存；parse() 產 agg.json 的 lawyer_group key）＋
  `firm_dedup_month_stats`（ym×firm_key：nominal/dup/dedup/lawyer_n；
  dedup = nominal − Σ(同判決同所 k 人 − 1)）
- **refresh_firm_dedup_stats(p_ym)**：歸戶同 moj_firm_statistics 142 口徑（現職唯一名、
  分所合併、按現任名冊回溯）。⚠️ **p_ym=NULL 全量 ~10s 會撞 PostgREST authenticator 的
  8s statement_timeout（函數層 SET 蓋不掉已武裝的頂層計時器），只能走
  `supabase db query`**；單月增量 ~5s 可走 RPC——refresh_stats() 的
  `refresh_firm_dedup()` 與 groupfill CI 都逐月打單月版。
  **（2026-10-01 更正）「函數層 SET 蓋不掉」不成立**，當時被砍應是剛 `ALTER FUNCTION` 完
  就測（schema cache 還是舊值），機制見「已知 Gotchas」的 statement_timeout 條；
  本函數全量走 RPC 尚未重測，逐月版照常可用（逐月迴圈的重試與失敗處理見「裁判書管線」節的 refresh 鏈）
- 回填：`judgment-groupfill.yml`（202101–202504 分 5 shard＋202505–202605 補 2 shard，
  月更 run 自動增量）。`python judgment_stats.py groupfill <起> <迄>` 冪等（已上傳月跳過）。
  ⚠️ **名目端是從 lawyer_month_stats 全期灌的**：firm_dedup_month_stats 的 ym 涵蓋
  ＝lawyer_month_stats 全月份（202101 起），group 素材沒到的月 dup=0、dedup=名目——
  驗收要看 lawyer_group_month_stats 的 distinct ym 數（=名目資料月數），不是 dedup cache 表
- **下游已接（2026-09-01，mig 188）**：
  - `firm_dedup_totals` view（所級跨月合計，security_invoker）——facts_extract 與前端 AI tab 都讀它
  - `firm_analysis_facts`：cases_5y 語意改「202101 起去重合計」（無歸戶時退回 AI 文名目值）、
    avg_cases 改年化去重人均；新欄 cases_nominal/dup_rate/dedup_months（全窗月數，年化分母）。
    源頭 scripts/_batch408/v2/facts_extract.py＋upload_facts.py 已同步改（重灌不會蓋回舊口徑）
  - concentration 重分桶：dup_rate≥40% 時按 top1 署名占比（lawyers_with_stats 名目）分
    掛名制度（top1≥40%）vs 協作型大所（分散），<40% 沿用 AI 文字啟發式
  - 前端：產業結構區/deepreport 案量改讀去重＋年化分母用 dedup_months；事務所 modal
    訴訟戰力卡合計改去重（名目留 footnote）、近 10 年趨勢 2021 起 dedup 序列（2021 前名目藍灰柱）；
    firm_cause_shares 利基卡加名目口徑 footnote（案由層無去重素材，勿做案由層去重）；
    AI 分析 tab 頂部加去重 banner（重複率 ≥30% 加強警示）
  - **未做**：ai_analysis 文字批次重寫（擇機，dup_rate>30% 的所優先——前端 banner 已先擋）
- **facts 快照月更（2026-10-02）**：`firm_analysis_facts`（「產業結構分析」「產業深度報告」直讀，PK=firm）是
  `facts_extract.py` 產 `facts.tsv`、`upload_facts.py` 寫入的快照，資料窗＝`dedup_months`。原本沒有排程
  （9/01 產完就停在 65 個月、月表進新月份也不會動），現在是本機排程 `judgment-derivs-monthly`
  （每日 11:00 觸發 `scripts/judgment_derivs_daily.py` 自判：月表最新月前進了、或 28 日起本月還沒跑過，才真的跑
  `judgment_derivs_monthly.py`；2026-11-06 由「每月最後一天 10:00」改成每日——雷晚上關機，月更型觸發開機後
  不一定補跑，10/31 首跑就漏了。與 law010 判決比對共用 `.judgment_work/pipeline.lock` 互斥；`--check` 看判定、
  `--force-next` 讓下一次排程強制跑）的步驟 9，排在管線尾端。
  - 只能本機跑：要讀 `scripts/_batch408/leaders/*.json`（不在版控——`_batch408` 只有 v2 這兩支腳本進 git，
    其餘是本機工作檔；repo 是公開的，別把整個目錄加進去）。
  - 不看目標月，每次照 `firm_dedup_totals` 當下的全窗重產，所以月表比排程日晚到的月份下一次執行就補上；
    不想等就 `python judgment_derivs_monthly.py facts`（只跑步驟 9，寫同一份 log）。步驟 1–8 中途丟例外
    不會連累這一步。
  - launcher 寫完會核對 `firm_dedup_totals` 的最新月有沒有跟上 `lawyer_month_stats`；落後記 ❌
    （＝雲端月更的 refresh 鏈沒把新月份刷進去重 cache，facts 只能停在舊窗）→ 先
    `python judgment_stats.py refresh`，再重跑 facts。
- **appeal／achievement 月更改每日自判（2026-11-06）**：本機排程 `appeal-stats-monthly`（每日 11:45）、
  `achievement-stats-monthly`（每日 12:00）改跑 `scripts/stats_monthly_daily.py appeal|achievement`：20 日起看各自 log
  （`appeal_monthly.log` 段內有 `月增量完成：`／`無新月份可補`；`achievement_monthly.log` 有 `===== done`）本月沒成功才
  `cmd /c` 原 .bat，否則秒退不留痕；achievement 先等 appeal 今天跑完（照舊 appeal 先）；本月失敗 3 次後停；
  `--check`／`--force`／`--force-next` 同 derivs launcher。兩支 .bat 與 `achievement_stats.py`／`highvalue_stats.py`／
  `corp_reps.py` 仍是主 checkout 未入 git 的本機檔（repo 公開，.bat 含 Cloudflare account id）。原「每月 20 日 04:00／04:40」
  的月更型觸發，雷晚上關機後開機補跑不穩定（10/20 有補、10/31 與 11/5 沒補）。
  **2026-12-22 更新**：`achievement_monthly.bat` 在 12-21 09:04 被 Avast 判 `IDP.Generic` 隔離，排程一起被刪、檔名被鎖
  （查 `C:\ProgramData\Avast Software\Avast\chest\index.xml`）。achievement 那條鏈已改成 `scripts/achievement_monthly_chain.py`
  （步驟與「失敗即中止」語意同原 .bat；wrangler 部署多加 15 分鐘逾時＋重試一次），launcher 用 `python.exe` 直接跑、
  不經 cmd。**不要再用 .bat 重建**；這支同樣未入 git（含 Cloudflare account id）。appeal 同一天也改成
  `scripts/appeal_monthly_chain.py`（排程實跑驗過）；舊的 `appeal_monthly.bat` 還留在原地但已沒有人呼叫，不要手動去跑它。
- **月包快取互斥鎖 `scripts/pipeline_lock.py`**：`.judgment_work/pipeline.lock`（JSON pid/owner/started_at；O_EXCL 建立；
  pid 不在或超過 12 小時當殘留自動清；等不到回 False）。四支會動月包的排程都 import 它：本 repo 的
  `judgment_derivs_daily.py`、`stats_monthly_daily.py`；lawyer-dashboard-clean 的 `sync_judgment_match_daily.py`、
  `jmatch_refresh_poller.py`（那邊有一份同內容副本，只差預設路徑那行；改協定要兩邊一起改）。
  - `upload_facts.py` 是一次 upsert（`on_conflict=firm`、單一請求＝單一交易、每列帶同一個 `refreshed_at`），
    **不再先 DELETE 全表**（舊版中途失敗時兩個頁面會讀到空表）；DB 有而 TSV 沒有的欄位保留原值。
    寫入前防呆，任一成立就不寫、exit 1：列數比現行少超過 5%／要刪的舊列超過現行 5%／任一欄由有值變空的所
    超過 max(10 家, 該欄原有值家數的 5%)（抽取或來源讀取壞了）／`firm_dedup_totals` 讀不到、TSV 的資料窗月數
    與它不同（TSV 是舊的）或比 DB 現行值小。事務所集合不同時新增的照寫，多出來的舊列等 upsert 驗證通過
    才刪（點名＋`refreshed_at` 早於本次），差異都印在 log。連線錯誤／5xx／429 退避重試（5→15→45 秒），
    寫完重讀全表逐欄核對。`--dry-run` 只比對不寫；`--force` 略過防呆（人工看過差異才用）。
  - `facts_extract.py`：任何來源重試後仍讀不到、或讀回 0 列就中止、不產 TSV；TSV 先寫暫存檔再換上。
    數值欄的 null 在 TSV 裡是字面 `None`，`upload_facts.py` 轉成 NULL（比對兩邊時也要當空值）。
  - 加新欄位的順序：先套 migration（TSV 有、DB 沒有的欄位會被擋下）→ `facts_extract.py` 的 out dict →
    數值欄加進 `upload_facts.py` 的 `INT_COLS`／`NUM_COLS`（沒加會以字串送出，遇到字面 `None` 會寫入失敗）。
- **事務所版圖去重（mig 189/190，2026-09-01）**：`lawyer_group_court_month_stats`
  （ym×court×cat×律師集合；判決只屬一法院一案類，聚掉維度＝mig 186 舊表，parse 同趟產兩表）
  ＋`firm_court_dup_month_stats`（dup cache，⚠️ 歸戶用 047 排行口徑 lawyers_combined
  截「事務所」，**不是** mig 186 moj fk——排行名目/去重必須同套歸戶才能相減）。
  `firm_court_ranking` v3 加 dup/dedup 欄、rank 按 dedup；`firm_map_default_cache`
  （mig 178 預設快取）同步補欄；快取由本機每週排程 `moj-detail-sweep-weekly`（2026-11 前是 `moj-office-refresh.yml` 每日）以 PostgREST RPC
  `refresh_firm_map_cache` 刷新——⚠️ 函數內的 `DELETE … WHERE true` 不可拿掉（pg-safeupdate，
  見「已知 Gotchas」；原版無 WHERE，排程自 2026-08-31 起天天 400、快取停更一個月，mig 237 修）。
  前端 dup cache 有值才切去重呈現、案由種類路徑維持名目。
  groupfill 冪等改看新表（重跑會重灌兩表）；workflow refresh 步驟改動態月份範圍
  （原寫死 (2025,4) 曾漏刷 202505+）＋雙 RPC 逐月刷

## 公開裁判書勝敗（migration 322）

- 判讀＝喆律內部儀表板的 `case_outcome_parse.py`（lawyer-dashboard repo）。`judgment_stats.py` 的
  `extract_outcomes()` 把每個律師 block（一方當事人的代理團）輪流換成〔本所律師〕記號各跑一次，
  從那一方的角度讀主文 → 勝／一部／敗。找判讀程式的順序：`OUTCOME_PARSER_DIR` → `scripts/`；
  載不到時月更照常跑、只是不產勝敗列（agg.json 不放 `outcomes` key，upload 不會清舊列）
- **`scripts/case_outcome_parse.py` 是從 lawyer-dashboard 原樣複製的**（2026-12-31 雷皓明同意公開；
  當時 lawyer-dashboard commit 2242278、PARSER_VERSION 1.3；純標準函式庫、不含當事人資料）。
  **不要在這邊改它**——規則的單一真實源在 lawyer-dashboard，那邊改版後整檔覆蓋過來，
  再 `outcomefill --force` 重跑受影響的月份
- 素材表 `outcome_group_month_stats`（月×律師集合×案類×side×案由鍵 ck）→ `refresh_outcome_stats()`
  （掛在 REFRESH_CHAIN，近 24 個月）→ `lawyer_outcome_stats`（含掛名）／`firm_outcome_stats`
  （同所共同列名去重，歸戶同 047/189）／`outcome_baseline`（全體基準）→ RPC `firm_outcome_ranking(p_cat, p_min)`
  （實際比例＋同案件組合下的期望比例；預設讀出滿 30 份才列）
- 回填：`python judgment_stats.py outcomefill <起> <迄>`（`--force` 重跑已上傳月、`--no-refresh` 不刷彙總）
- **本機明細檔**：`parse()` 另寫 `.judgment_work/{月}_outcome_events.jsonl.gz`（一份裁判的一方一列：
  jid／裁判日／法院／字別／案類／案由鍵／文書類型／審級／法官／立場／結果／律師／對造有無律師／金額），
  供研究法官、法院、對造有無律師等因子用。**只留本機、不上傳**（個案層＋法官姓名，不進資料庫）；
  `cleanup()` 不會刪它。補產舊月份：`python judgment_stats.py outcomeevents <起> <迄>`（不上傳、不 refresh）。
  解 RAR 要官方 7-Zip（Homebrew 的 sevenzip 沒有 RAR 解碼，會報 Unsupported Method）：Mac 用
  `SEVENZ_PATH=~/.local/7zip/7zz`（ip7z/7zip release 的 mac 版）
- **口徑地雷**：只有公開裁判（和解、調解、撤回、不起訴都不在內），一、二審各算一份不串審級。
  2026-12-31 用喆律驗證（`scripts/outcome_validate.py`，FJUD 以律師姓名抓 879 份對內部 `case_outcomes`）：
  逐份一致率 民事 95%／家事 97%／刑事 97%；但喆律以判決、裁定結案的案件只有約 56% 查得到公開裁判，
  查不到的敗訴比例明顯較低（民事 8% 對 25%）→ **會高估敗訴，不要叫「勝訴率」、不要和內部儀表板並排**
- 律師個人層級主持律師掛名失真大（喆律 10 個月 879 份裡過半有主持律師列名），只當參考、不排名
- `outcome_validate.py` 的 FJUD 查詢筆數要讀結果頁「查詢結果 N」——0 筆時清單頁不是空的，
  頁面上固定的「500 筆」說明會被誤讀成筆數

- **一部再拆三桶（mig 323）**：`part_hi`／`part_mid`／`part_lo`＝一部勝訴中該方勝的程度 ≥2/3／各半／≤1/3
  （判讀程式的 `ratio`：金錢請求看訴訟費用負擔比例、多項請求看各項准駁；`part_bucket()`）。
  `part` 減三桶合計＝算不出程度（刑事的一部一律算不出；民事約七成、家事約五成算得出）。
  舊程式上傳的月份三欄是 0，要有值得 `outcomefill <起> <迄> --force` 重跑（2024-11 起已重跑）。
  ⚠️ upload 是先刪該月再插入：**欄位沒加就跑新程式，插入失敗會把該月清空**——新環境先套 323。
- **前端**：勝敗併在事務所總覽「事務所版圖」表的「勝／一部／敗・近 24 月」欄（`fmOutcomeFor`／`fmOutCell`，
  2027-01 自獨立卡併入）：只查畫面上列出的所——沒選案由種類走 `firm_outcome_ranking`（`.in(firm_name)` 過濾），
  選了種類直讀 `firm_outcome_stats`＋`outcome_baseline` 現算與同類的差（色條的滑鼠提示列出該所比例與同類基準）。**勝敗只有案類、案由種類兩個維度**，
  選法院／年度／子類或切「依業務領域」時不顯示這一欄。表依案量排序、不依勝敗排名；律師個人頁另有
  「公開裁判勝敗」卡（`renderLawyerOutcomeCard`，不排名）。差距多半反映案件組成與選案而非能力（註腳已標注）。

## 訴訟客戶集中度（migration 071）

- `scripts/client_concentration.py` → `lawyer_client_concentration` 表（律師 modal「訴訟客戶集中度」卡）
- 口徑：近 12 個月裁判書當事人欄、法人（公司/組織/機關）per 案去重、top1_share 分母含個人當事人案件；
  分級 A（≥5 件且 Top1≥60%）/ B（≥3 件且 Top1≥50%）/ C 分散 / D（<3 件）
- **2026-07-17 起涵蓋全體有出庭律師**（首發僅人名事務所 1,609 位）；`collect` 逐月產 `{ym}_clients.jsonl.gz`
  快取（RAR 處理完即刪），`aggregate` 讀快取全量重建上傳——調法人判定/分級門檻只需重跑 aggregate
- 視窗滾動更新：手動跑 `python client_concentration.py run <START> <END>`（新月份 collect 快取即可，
  舊月快取還在就不會重下載）；無排程，資料月更後想更新再跑

## 律師×訴訟標的金額（migration 171，join 口徑）

- `scripts/lawyer_case_amount.py` → `lawyer_case_amount_stats`（ym×律師×金額桶案件數）：
  終結案件微資料月包（民訴＋家訴檔，**每列倒數第二欄自帶完整 JID**、官方登錄標的金額）
  × `{ym}_clients.jsonl.gz`（client_concentration collect 產物）按 JID 前 4 段
  （法院代碼,年,字別,號）join；clients 側**全 cat 收**（民訴檔含高院家事二審）。
  202503 試跑：有委任民訴案 join 率 97.8%（含家事 cat 99.1%）。已回填 202111~202606
  （clients 快取起點=202111，硬邊界）。上傳前 DELETE 該月再 INSERT，重跑冪等。
  ⚠️ **快取要按該案 JID 的裁判月查、不是終結月**——2025-08 起約 1/3 案件裁判月早於
  終結月（宣示後隔月才報結），只查終結月快取 join 率會從 ~99% 掉到 ~60%；
  join 邏輯改版後用 `refill` 模式全區重跑
- **金額欄版式陷阱**：高院系民訴檔金額在欄 27/28、地院在 28/29（差一欄）——本管線掃整列
  找「新台幣」欄通吃；**closed_case_stats.py 的 parse_line 仍是寫死 c[28]/c[29]，
  高院金額全漏**（closed_case_amount_rep/amount_sum 無高院，待修）。最高法院民訴版式
  仍不相容（date 檢查自然擋掉，appeal3 恆 0）
- 同趟另出 `lawyer_case_fee_stats`（mig 172/173，收費模型 v2 供 firm_dossier 批次分析）：
  律師×月的 cases_200plus／surcharge_base_sum=Σmax(0,金額−200萬)／appeal2_cases
  （JID 代碼 TPH/TCH/TNH/KSH/HLH/KMH 開頭）／appeal3_cases（TPS，恆 0）／
  **surcharge_capped_sum**（mig 173：單案標的 cap 1 億後再算超額，逐案套 cap 才正確，
  聚合後無法回推；未 cap 版在極端大案失真——李杰峰 15 件超額 95.5 億→加費 1.4 億）
- **前端**：律師 modal「💰 訴訟標的金額分布」卡（`renderCaseAmountCard`，六桶橫條＋
  200萬+件數＋審級），資料直讀兩表按 name（無 RPC）。同名律師是合併值（沿用
  `name_ambiguous` 標 *）
- 取代 mig 170 `lawyer_amount_month_stats`（裁判書全文 regex 抽取：1-10萬桶高估 ~6 倍、
  月樣本量僅 join 口徑 1/5.6）的分析口徑；舊表暫留、**前端兩者皆未接**
- 無排程：新資料月的 clients collect 跑完後手動 `python lawyer_case_amount.py run <ym>`

## 司法人力：書記官（migration 104）

- 三表：`clerk_staff_stats`（審級×年 104–114）/ `clerk_court_snapshot`（114 年各法院 29 個）/
  `clerk_exam_stats`（司法特考四等書記官 104–115）；前端＝**第一層「書記官」區**（檢察官後）
  單一總覽 tab（KPI＋特考／審級趨勢／各法院三卡；2026-07-17 自供給預測尾端升級，無個人名冊）
- `scripts/clerk_staff_stats.py` 解析司法統計年報各機關「員工實有人數」ODS（年更：年報
  6–7 月出，換 `CLERK_STATS_LP`（114 年報=2475）重跑，輸出 INSERT 貼進新 migration）
- **解析陷阱**：欄位靠英文表頭分類（中文表頭跨列合併不可靠）——`Assist-ant Clerk`（錄事，
  印刷斷字）與 `Clerk of the Accounting Office`（會計課員）都不是書記官；寬表會橫向分頁成
  多張 sheet（地院機關別 4 張）；法院名藏在 `<text:s/>` 的 tail，要用 `itertext()`；
  個別地院只有男/女列（無計列）、高院表法院名在第 1–2 欄巢狀
- 特考數字＝公職王/高點彙整（108–114 兩源交叉一致；104–107 需用名額無公開資料留 NULL）；
  **115 年（mig 246，2026-10-11）**：錄取 970＝正額 557＋增額 413 取自考試院公報第 45 卷 49 期
  （gazette.exam.gov.tw「國家考試錄取(及格)人員榜(名)單」PDF，PyMuPDF 抽文字 grep「法院書記官類科」
  「正額錄取」「增額錄取」，數字中文大寫）；報考 3,835／到考 2,552＝公職王＋三民兩源。欄位口徑：
  `quota_regular`＝考前需用正額（含增列）、`quota_extra`＝榜示前擬增額、`pass_regular/pass_extra`
  ＝公報正額／增額錄取（113–115 已填），`pass_rate`＝錄取÷**到考**。三等書記官 115 首度開缺
  （第一試 30 名、口試後定案）不入表。**年更 SOP**：10 月上旬放榜→抓公報 PDF→新 migration upsert；
  **缺額率代理卡（2026-10-11）**：司法院無公開歷年缺額表（年報只有實有、主管預算書員額彙計表只到
  「職員」大類、法院子站預算書本機連不到），前端 `ckProxyChart` 用 `quota_regular`÷前一年底法院實有
  （courtOrgs 排除司法院/法官學院）當代理（108–115：7.6%→18.1%），唯一官方點 2026-03 353 人／10.02%
  寫死在 `KNOWN_GAP`，司法院再揭露就改那個常數；
  書記官異動不經人審會，**無**法官 `judge_transfers` 式結構資料；缺額（2026-03 全國 353 人）
  僅新聞/司法院說明，前端靜態引用

## B2B 霸凌線 → 已搬到獨立專案（2026-08-04）

職場霸凌業務線的網站與人才庫同步**不在本 repo**，見 `C:\projects\bullying-intel`
（private repo，Cloudflare Pages → https://bullying-intel.pages.dev）。

留在本 repo 的只有**已套用的 migration 檔**（`138_wbie_experts.sql`／
`139_b2b_competitor_rpc.sql`，套用歷史紀錄）。相關資料表 `wbie_experts` /
`wbie_sync_log` / `wbie_watchlist` / `b2b_kpi_entries` 仍在同一個 Supabase project，
後兩張是 admin-only。**migration 編號是跨兩個 repo 的單一序列——開新號前要同時看
兩邊的最大編號**。

## 國際法律評鑑資料線（migration 175/176，2026-08-29 四源全開）

- `firm_awards` 表：source（chambers/legal500/iflr1000/asialaw）× year × practice_area × firm，
  band＋`ranked_lawyers` jsonb（name_en＋歸戶中文 name）。四源共 450 列、事務所歸戶 90%+、
  上榜律師中文歸戶 71.8%（188/262）
- 爬蟲：`scripts/chambers_awards.py`（Chambers，Angular ng-state）＋`scripts/rating_awards.py`
  （L500/IFLR/asialaw，SSR HTML）；所名對照＋人工律師名單在 `scripts/chambers_firm_map.py`
  （**Lexcel=惇安不是常在；常在英文名是 Tsar & Tsai**——查證陷阱都記在該檔註解）；
  律師歸戶 `scripts/award_lawyer_match.py`（官網雙語對照快取 `.chambers_cache/lawyer_pairs.json`
  不入 git，重建需重爬）。無排程，年更手動跑 `run`
- 前端：事務所 modal 概覽「國際評鑑排名」卡＋律師 modal「國際評鑑上榜」卡（RPC
  `lawyer_awards(p_name)`，只回已歸戶中文名）
- **深層內容（mig 177）**：`firm_award_highlights` = L500 firm×領域頁的 key_clients（380 條、
  理律去重 86 家）／work highlights（101 件、22 件含交易金額，musd 換算粗略僅供量級）／
  practice_heads，`scripts/l500_highlights.py` 年更。AI 分析非訟側用法見 REVENUE_RULES.md
  「非訟側 v1」：客戶基本盤下限＋deal 量級佐證，**highlights 是 submission 每領域 ~3 件精選、
  金額是標的非律師費，禁止 Σ標的×費率當年營收**
- **口徑**：質性聲譽排名（submission＋客戶訪談），無金額、一年一更、submission 偏差
  （未上榜≠不強）、台灣覆蓋僅涉外大所 ~40 家；AI 分析用法見
  `docs/firm-analysis-spec/FORMAT.md` 第三節（企業非訟型判定佐證）
- 年度注意：asialaw 站上不標年度，2026 版約每年 9 月發布，發布後把 `scrape_asialaw` 的
  year 改掉重跑；IFLR 年度自頁面「YYYY Edition」自動抓

## 標案計畫主持人（GRB 比對，無 migration）

- 採購網公告**沒有**主持人欄位；`scripts/grb_tender_hosts.py` 拿事務所得標、案名含「研究」的標案去比對
  政府研究資訊系統 GRB → 靜態檔 `public/data/gov_tender_hosts.json`（tender_key → 得標所 → 主持人＋GRB id）
- 前端 `ensureGovHosts()`／`govHostOf()`：事務所與律師 modal 的標案表加「計畫主持人」欄（整張表都查無就不出欄）、
  政府標案頁寫在得標廠商下方。**只作明細參考，不拿來做個人歸戶或排名**（一件常列多位、可能是所外學者）
- 2026-12-25 首次比對：案名含「研究」288 列，其中 95 列只是機關名稱（核能研究所、醫學研究部…）、實際研究案 193 列，
  查到主持人 112 列。能源署「強化我國能源法律事務推動計畫」GRB 只有 107 年度（衍義），眾博得標的 5 件查無
- 認定要三項都成立：案名相符＋GRB 執行單位＝得標所＋年度相差 ≤1 年；`--review` 會列出未採用的近似結果供人工看
- GRB 端點 `POST grbdef.stpi.niar.org.tw/searcher`（單筆 `/searcher/{id}`）；`rowsPerPage` 只能 10／50，20 會回 500
- 無排程：標案月更後想補新案，手動重跑腳本再 commit JSON

## 010 合作律師 tab（migration 073）

- 律師區子頁 `law010`（喆律校友會旁）：法律010 平台合作律師 × MOJ 現職所 × 官方案量
- 資料源 `fact_010_monthly_lawyer`（lawyer-dashboard `sync_010.py` 每日重建，2023-11 起）→
  view `law010_lawyer_summary` 即時聚合（歸戶分所條目、排除喆律所內列、months jsonb 逐月明細），
  **無需另外 refresh**；只 grant authenticated（010 業績是內部資料，已 revoke anon）
- 前端 client-side JOIN `lawyers_with_stats`（同名者以 010 案件地區推定，推定不了標「同名 N 筆」）＋
  `moj_firm_stats_cache`（事務所規模）；「理湛」（理湛聯合）「安承」（Anherit 品牌）為非個人條目，
  走前端 `LAW010_FIRM_ALIAS` 對照
- **admin 限定（mig 075）**：本頁＋喆律校友會僅 admin 可見。資料鎖在 DB（zhelu_alumni
  admin-only SELECT policy；law010_lawyer_summary 的 admin gate 寫在 **view 內**——view owner
  繞底表 RLS、grant 分不出 admin；副作用：service key 查該 view 回空，測試要 set request.jwt.claims
  模擬）。UI 用 SECTIONS `adminOnly` 旗標＋profile 載入後重繪子頁列

## 前端導覽結構

- 兩層導覽：第一層 `showSection()`，第二層子頁定義在 `SECTIONS` 常數（index.html），
  新增子頁要同時加 tab-content div 和 `showTab()` 的 lazy load 分支
- **重要：tab-content div 全是同層 siblings，`showTab()` 只依 id 顯示對應 div、與所屬 section 無關**
  → 把子頁在 section 間搬移只需改 `SECTIONS`（div 不必實體移動）
- **2026-09-01 IA 重整（P0 去重＋P1 搬移）**：第一層 8 區 → 6 區＝
  律師與事務所（5 tab）／司法人員（8 tab：法官總覽/法官名錄/法院/專業法庭/檢察官/檢察署/書記官/異動與懲戒，
  原「檢察官」「書記官」第一層併入）／司法統計（4 tab）／產業分析（11 tab，分兩組）／
  喆律戰情（admin-only：校友會/010/深度報告/併購觀察名單）／系統（資料來源＋帳號管理）。
  - `SECTIONS` 項可帶 `group` 屬性，showSection render 時 group 變化插入分組標籤
    （產業分析＝「市場與需求端」「鄰接市場與人力」兩組——2026-09-01 使用者反饋後調整：
    「產值與市場」移組首（總體錢的視角在前）、原組名「訴訟與需求端」改「市場與需求端」；
    「企業客戶版圖」＋「企業法務雷達」合併為單一 tab「**企業版圖**」＝`tab-corpmap` 內兩個
    `corp-subpanel`（clients=外部委任裁判書口徑／inhouse=內部法務名冊口徑，`switchCorpTab`
    各自 lazy load、navState.corp 記憶；`tab-inhouse` div 已刪，12→11 tab）
  - `gotoTab(sec, tab, sub)` 第三參數直達三層子分頁（domain 子分頁／jstat-topics 專題／corpmap 雙視角）
  - **內容合併**：檢察官總覽（ovPros* KPI＋4 圖卡）併入「檢察官」tab 頁頂（原 kpiPros* 四卡與
    loadProsecutorKpis 已刪）；懲戒彈劾整段併入「異動與懲戒」（tab-judge-discipline div 已刪，
    loadJudgeDiscipline 隨 changes 觸發）；「委任門檻」單圖併入 司法統計＞案由細分 尾端
    （tab-jstat-repcurve 已刪，loadRepCurveOnce 隨 causes 觸發）；「家事律師」子分頁併入
    專業法庭 `famLawyersBlock`（僅 famCat==='family' 顯示，switchFamCat 內 toggle；
    「家事 TOP10 律師」「事務所家事版圖」兩卡已刪＝與律師總覽領域卡/事務所版圖重複，
    名單表排序即 TOP N）；併購觀察卡自商標專利頁抽出成 tab-nlwatch（喆律戰情）
  - **P0 已刪重複**：司法統計＞各法院比較的「各地區律師供需比」圖（buildSupplyDemandChart 整段，
    唯一供需比呈現＝訴訟市場＞地區供需，原位留連結卡）；律師總覽「律師擅長領域 TOP 10」
    （Lawsnote expertise_top10，官方案由的「訴訟領域律師 TOP 10」上移補位）
  - 案由供需表：聚合剩餘桶（「其他*」「特別法」）沉到表尾＋降灰標「剩餘桶」
  - localStorage navState 舊值（prosecutor/clerk section、已刪 tab 名）都有 fallback，不需遷移
- **2026-09-01 IA 重整 P2/P3（commits e5c8356→7b7f60e）**：
  - P2-1 異動追蹤頁內 sub-tab：`tab-changes` 拆 detail（異動明細）/flow（人才流動與版圖變遷）
    兩個 `chg-subpanel`（`switchChgTab`、navState.chg；KPI/時間窗/搜尋共用置頂；
    總表「明細」鈕 ovDrill 自動切分頁；明細卡不再收合、chgType 移入明細分頁）
  - P2-2 司法統計總覽動態化：mig 181 `jstat_overview_stats()`（court_case_stats 年×分類，
    民國 90 年起；月報 vs 開放資料口徑差異見 migration 註解）。**靜態月報三圖已於 2026-09-01
    經使用者核可差異表後移除**（buildKPIs/buildOverviewCharts 已刪、總覽不再 fetch 靜態 JSON、
    一審訴訟口徑改連結卡導向訴訟市場；judicial_stats.json 仍供 各法院比較/案件專題）
  - P3-1 header 全站搜尋：`gsSearch` debounce 300ms 並行查 lawyers_with_stats/judges_combined/
    prosecutor_stats/moj_firm_stats_cache，點擊開對應 modal（檢察官無 modal→跳名錄帶搜尋）；
    未登入時 table 類（檢察官/事務所）RLS 回空、view 類可查，屬預期
  - P3-2 總覽深度文章卡 4 張三層直達；順修 topics builder 首建硬蓋 civil 的 race
    （改讀當前 active 按鈕）
  - P3-3 領域律師版圖（見上方裁判書管線節）
- **2026-07 Phase 1 產業分析整併**：家事法官（`family`）從產業分析移到**法官區**（純 SECTIONS 改）；
  「家事律師/事務所版圖/案由供需」收攏成「**領域版圖**」（`tab-domain`，內部 3 個 `domain-subpanel`：
  `tab-fam-lawyers/firm-map/cause-supply`，class 由 `tab-content` 改 `domain-subpanel`，
  `switchDomainTab()` 控制顯示、各 builder lazy-load 一次不變）。產業分析 6→3 tab
  （訴訟市場趨勢/領域版圖/人才流動）。
- **2026-07-15 總覽拆分（律師區 6→7 子頁）**：`overview`=律師總覽（母體結構＋六張排行卡：
  近5年出庭TOP10=lawyer_judgment_stats 直查、訴訟領域律師TOP10=`cause_top_lawyers` RPC
  （mig 093，案類 chips＋案由種類下拉，種類清單借 cause_supply_stats 按件數排序、預設跳過
  「其他」剩餘桶）、活動量成長榜（lawyer_growth，自訴訟市場移入，`renderMarketGrowth` 沿用）、
  TIPO 代理人 TOP10、獨董席次榜=firm_indep_directorships client-side 聚合、政府標案榜=
  `gov_top_lawyers` RPC（mig 093））；新增 `firm-overview`=事務所總覽（KPI 群自名錄頁移入、
  規模分布+人數TOP10 自舊總覽移入、**事務所版圖整包自產業分析移入**（fm* ids/loader 不變，
  `loadFirmMapOnce` 改由本頁觸發）、人才流動快照=firm_flow_ranking 前5、TIPO 事務所、
  獨董/標案事務所榜）；`lawyers`/`offices` 改純名錄。訴訟市場剩 4 子分頁（市場趨勢已無
  律師活動量卡）。共用 helper：`rankListHtml()`／`initTipoCard()`／`gotoTab(sec,tab)`。
- **2026-12-25 律師總覽年度篩選＋資料期間標籤**（純前端、無 migration）：頁頂 `ovYearBar` 選年度 → `_ovYear`
  → `setOvYear()` 重載可切年度的卡；每張卡標題旁 `.yr-badge`（id=`yb-*`）寫明資料期間：藍＝可切年度（`ovBadge`）、
  灰＝名冊現況快照、不隨年度變動（`ovSnapBadge`）、橘＝該年度無資料。**新增總覽卡片時必須帶標籤**。
  - 裁判書類（平均出庭數／出庭 TOP10／訴訟領域）選年度走 `cause_lawyer_list(p_year)`（mig 263，已核對年度加總＝
    `lawyer_judgment_stats.by_year`），同參數共用一次請求；活動量走 `lawyer_growth(p_anchor)`，預設錨點＝最近完整年
  - 商標專利＝申請年（民國 112 起）；標案＝`award_year`；獨董只有現任席次，選年度＝該年就任者（興櫃無就任日）；
    人數異動自 2026-07-03、法務部統計自 2026-03 起才有資料
  - 性別／年齡／年資／規模／地區／前司法官沒有歷年快照，**不要拿現況名冊回推過去年度**（已退場者不在名冊，會有倖存者偏誤）；
    地區分布母體＝公會名單 `lawyer_members`，與現役 KPI（法務部名冊）不同
- **2026-07-15 人才流動併入異動追蹤**：原產業分析「人才流動」（`tab-firm-flow`，mig 083
  firm_flow_* RPC）4 區塊（累積 KPI／團隊出走矩陣／累積淨流排行／新血招募）整段搬進
  律師區「異動追蹤」（`tab-changes`）異動明細之後，內容完整保留、獨立 tab 已刪。
  `loadFirmFlowOnce()` 改由 `showTab('changes')` 觸發；累積口徑（分所歸戶、不受時間窗
  篩選）已在 UI 標注與頁尾說明。`buildSectionIndex()` 不再跳過含 `.ff-toggle` 的分頁，
  點索引 chip 會自動展開收合卡片。⚠️ **未做**：「地區市場」（公會 tab＋總覽地區分布圖＋
  訴訟市場趨勢內嵌 region_top 合併）——DB 驅動需登入才能驗渲染，待人工核；領域版圖內三面板的
  重複件數圖也待內容層去重

## Migration 注意

- **新增 migration 前先看目錄最大編號**（曾發生兩個 session 同時開 029 撞號）
- 套用方式：`supabase db query --linked -f supabase/migrations/xxx.sql`（CLI 已 link）
- **新增會寫資料的函式（refresh_*、重建、快照）要在同一個 migration 收權限**：
  `REVOKE EXECUTE ON FUNCTION f(...) FROM PUBLIC, anon, authenticated; GRANT EXECUTE ... TO service_role;`。
  Supabase 對新函式預設明確 GRANT anon／authenticated，只寫 GRANT service_role 或只 REVOKE public 都收不掉；
  前端公開金鑰在公開 repo 裡，任何人都能呼叫（mig 256 已一次收回全部 refresh_*）。讀取用 RPC 照舊 GRANT anon, authenticated

## 使用者偏好

- 溝通語言：中文
- 技術偏好：盡量簡單，不要過度工程化
- 爬蟲完成後記得 call `refresh_firm_stats_cache` 更新前端顯示

## 已知 Gotchas

- Supabase 是 **Micro compute (1GB RAM)**，爬蟲若一次載入太多資料會讓 DB 不穩
  - `fetch_existing_lics()` 已優化為按年份分批讀取
  - 上傳 batch size 50、每次上傳後 sleep 2s
- `moj_firm_stats_cache` 需手動 refresh（爬蟲 workflow 收尾會呼叫 refresh RPC，規則見下方 `refresh-rpcs.sh` 條）
- 前端登入後若無資料可能是 RLS 設定問題（需 auth.uid() IS NOT NULL）
- **PostgREST 路徑載入 pg-safeupdate**（`authenticator` role 帶 `session_preload_libraries=safeupdate`）：
  函數內無 WHERE 的 `DELETE`／`UPDATE` 經 RPC 呼叫一律 HTTP 400 `21000 DELETE requires a WHERE clause`
  （session 層 hook，`SECURITY DEFINER` 也擋；`TRUNCATE` 不擋）。`supabase db query --linked` 走 postgres role
  不載 safeupdate，所以**直連跑過不代表 RPC 會過**——refresh 函數要用 `TRUNCATE` 或 `DELETE … WHERE true`，
  新函數上線要實打一次 `/rest/v1/rpc/…` 驗證。實例：`refresh_firm_map_cache`（mig 178/190）無 WHERE，
  當時日更 workflow 又把 4xx 當 non-fatal warning（job 照樣綠燈），`firm_map_default_cache` 停更一個月才被發現
  （函數 mig 237 修；workflow 2026-10-02 起 refresh 沒成功就紅燈，見下一條；2026-10-01 掃過線上 174 個 public 函數
  僅此一支，scripts 的 REST DELETE 也都帶 filter）
- **爬蟲 workflow 收尾的 refresh RPC 一律走 `.github/scripts/refresh-rpcs.sh <rpc> …`**（2026-10-02；
  scrape-moj-lawyers／scrape-firm-websites／moj-detail-sweep 共用，只支援無參數函數；本機每週排程的 launcher 照同一套規則寫在 Python 裡）：
  2xx OK；5xx／連線錯誤／408／409／429 隔 60 秒重試、最多 3 次；其餘 4xx（函數壞了、PGRST202 找不到函數、
  權限不足）是確定性錯誤、不重試。只要有 RPC 沒成功（4xx，或重試 3 次仍失敗）就印 `::error::`，清單照樣跑完，
  最後 exit 1 讓 job 紅燈。**別改回 warning**（2026-10-02 使用者決定）：4xx 不會「下次重刷就好」；5xx 也一樣——
  PostgREST 把 statement timeout（57014）回成 500，函數變慢到超時不會自己好。要多刷一支 RPC＝在該 workflow 的呼叫列加名字。
  refresh 後面還有步驟的 workflow（licno-scan 的 detail fetch、firm-websites 的 last_scraped_at 回寫）用
  `continue-on-error`＋最後一個 gate 步驟紅燈，refresh 失敗不擋後面的步驟。
  curl 小地雷：`-w "%{http_code}"` 在 curl 自己失敗（逾時、連不上）時仍會印 `000`，舊寫法接 `|| echo "ERR"`
  得到 `000ERR`、比不中 `ERR`，連線錯誤其實從沒重試過——判斷連線錯誤要看 curl 的 exit code
- **PostgREST RPC 的 statement_timeout**：`authenticator`／`authenticated` 預設 8s、`anon` 3s。函數自帶
  `SET statement_timeout`（proconfig）時，PostgREST（v14.4）會把它提升成交易層設定、以函數值為準——
  2026-10-01 實測：有 SET 的函數跑 15s 回 200，沒 SET 的在 8s 被砍（57014）。所以各 refresh 函數的
  `SET statement_timeout` **不是裝飾，重寫函數時要保留**（`refresh_firm_map_cache` 通常 6～7s、DB 忙時到 19s，靠它才不被砍）。
  ⚠️ 設定讀自 schema cache：剛 `CREATE`／`ALTER FUNCTION` 完數十秒內仍沿用舊值（實測 ALTER 後立刻打
  仍 8s 被砍、30 秒後正常），要立刻生效就 `NOTIFY pgrst, 'reload schema'`。
  漏掉的實例：`refresh_ex_judicial_lawyers`（mig 151 定義無 SET，licno-scan 收尾的 refresh 2026-08-15～09-12
  連 6 週第一次都在 8 秒被砍、靠 60 秒後重試才過）→ mig 240（2026-10-03）以 `ALTER FUNCTION … SET` 補 600s，
  純 metadata 不動本體；之後 `CREATE OR REPLACE` 重寫時要把 SET 寫進 CREATE，不然 proconfig 又被清掉
- **PostgREST 每回應上限 1000 列**：大表要逐頁 `.range()`，但**別「抓一頁、等回來、再抓下一頁」串行**——
  異動與懲戒頁 judge_changes 6,000+ 列曾因 7 趟串行 round-trip 載入 3～8 秒（2026-09-22 修，commit b3edaf4）。
  一律改用 index.html 的 `fetchAllPagesParallel(buildQuery, { pageSize, prefetchPages })`（定義在 JUDGE-CHANGES 區段）：
  第 1 波平行發 prefetchPages 頁、第 0 頁帶 `{ count: 'exact' }` 取總數、不夠再補第 2 波，不論幾千列最多 2 趟；
  `.order()` 必帶唯一鍵 tiebreaker（如 `.order('id')`），否則同值多列跨頁會重複/漏列。
  2026-09-22 已把所有 >1000 列的抓取點換完（律師總覽人口圖、事務所總覽與規模圖、律師旗標三表、一人所對照、
  律師異動頁、法官總覽、律師/法官 modal 月統計、法人客戶清單 RPC）；`grep "\.range(from"` 剩下的都是 <1000 列的
  單頁查詢（前司法官圖 587、所長標註 19、每所律師 ≤532、田野筆記 ≤474 列），刻意不改。helper 另有 `maxPages`
  選項給有載入上限的頁面用（律師異動頁 CHG_MAX_ROWS）；互不相依的查詢先建 Promise 再一起 await，別串行等。

## DB Schema 關鍵欄位（避免查詢時踩坑）

### `lawyers_combined` view（三源合併：MOJ + 全聯會 + Lawsnote）
- 律師證號欄位叫 **`moj_lic_no`**（不是 `lic_no`）
- 年資用 **`lic_year`**（民國年，如 74 = 1985 取證）
- 性別欄位 **`moj_sex`**（值為「男」「女」）
- 事務所名 `firm_name`、地區 `region`、案件數 `case_count_5yr`
- 專長 `expertise_areas`（text[] array，來自 Lawsnote）

### `firm_profiles` 欄位型別
- **`practice_focus` 是 `text[]`**（array，不是 TEXT）— PATCH 時必須傳 JSON array
- `founded_year` INT、`ai_analysis` TEXT、`news_links` text[]
- upsert 用 `Prefer: resolution=merge-duplicates` header

## 分析事務所的標準流程（依序做，避免來回查詢）

1. 查 `moj_firm_stats_cache`（人數、地區、平均案件數、官網）
2. 查 `lawyers_combined` 完整律師清單（按 `lic_year` 排序，找資深 + 案件量大的 = 所長候選）
3. 查 `firm_profiles` 既有資料（避免蓋掉使用者筆記）
4. WebFetch 官網確認所長身分 + 事務所特色
5. **分析必查「前司法官」因子**（重要差異化指標）— 從官網、新聞、團隊介紹中找：
   - 前法官（地方法院／高等法院／最高法院）
   - 前檢察官（地檢署／高檢署／最高檢／特偵組）
   - 前司法官訓練所結業律師
   - 前大法官本人（不含助理）
   - **不算前司法官**：法官助理、檢察事務官、書記官、司法事務官、司法官考試及格但未任職
   - **驗證規則**：
     - WebSearch 結果必須與 DB 中該所實際律師**姓名核對**（同音字可能是不同人！我曾把「孫少輔（喆律）」誤認為「孫紹輔（昊鼎）」）
     - 用 `curl .../lawyers_combined?name=eq.{人名}&firm_name=eq.{所}` 驗證身份存在
     - ai_analysis 文字掃描+WebSearch 雙重驗證（原分析可能遺漏、WebSearch 可能張冠李戴）
6. 寫分析到本機暫存檔（避免 bash heredoc 踩 encoding）
7. Python PATCH `firm_profiles`：
   - `ai_analysis`, `ai_analyzed_at='now()'`
   - `practice_focus`(array), `founded_year`
   - **`ex_judicial_officers`(array)** — 格式：`['姓名｜職稱｜附註', ...]`，例如 `['陳樹村｜前高雄地方法院法官｜23 年法官資歷']`
8. 更新 `public/index.html` 的 `FIRM_LEADERS` + `FIRM_TAGLINES`
9. commit + push（GitHub Pages 自動部署）

## ⚠️ 所長判斷規則（嚴格防止 LLM hallucination）

寫入 `FIRM_LEADERS` 前**必須驗證**：
1. **所長姓名必須是該所 `lawyers_combined` 或 `moj_lawyers` 中真實存在的人**
2. **官網只有英文品牌名（如「Daniel Park Law Office」、「H&W LAW」、「WTW」）時不得自行音譯推測中文名**
   - ❌ 錯誤案例：看到「Daniel Park Law Office」就寫「朴大同」
   - ✅ 正確做法：英文品牌名就當作事務所名稱，不強行對應人名
3. **若真實所長不在 MOJ 名冊中**（已退休、外籍、轉職等），仍可加入 FIRM_LEADERS，但必須同時加入 `FIRM_LEADERS_NOT_IN_MOJ` Set，前端會顯示 ⚠️ 而非 👑
4. **分析寫入後應跑驗證 script**：
   ```python
   # 驗證所長存在於該所 DB 律師名單
   q(f'/rest/v1/lawyers_combined?firm_name=eq.{firm}&name=eq.{leader}&select=name&limit=1')
   ```
   若回傳空陣列 → 要麼刪除該所長，要麼加入 `FIRM_LEADERS_NOT_IN_MOJ`

### 一人所自動認定所長（mig 060，2026-07-08 雷皓明拍板）

- 名稱含「事務所」、分所合併（`firmKeyRe`）後全所僅 1 位、狀態「正常」的律師，**系統自動視同所長**（約 3,700 家）。這是 DB 事實推定，不經人工查證，屬使用者明確決策。
- 資料源：view `moj_solo_firm_lawyers`（firm_key/name/firm_name）；前端 `ensureSoloFirms()` 載一份 Map，`leaderInfo(name, firmName)` 是所有 👑 顯示點的統一入口（白名單優先）。
- 顯示上與人工查證的 `FIRM_LEADERS` **不做區別**（同樣 👑＋「所長」，僅 tooltip 註明一人所），涵蓋：律師列表、事務所列表、事務所 modal 律師清單、律師 modal、地區排行。
- 多人所仍走 `FIRM_LEADERS` 白名單＋上述驗證規則，不受此規則影響。

## Windows console encoding 注意

- Python print 中文到 stdout 會顯示亂碼（CP950），**不代表 DB 寫入失敗**
- 驗證時用 `PYTHONIOENCODING=utf-8 python -c ...` 才能看到正確中文
- 或用 HTTP status code（200/204）判斷成功即可，不要依賴 console 輸出

## Claude Code 相關

- Skill `/legal-research` — 法律產業深度研究助手（查 DB、分析事務所、討論產業趨勢）
- `ANTHROPIC_API_KEY` 僅用於 `generate-insights.yml` workflow（AI 市場分析，已改為前端 Edge Function 觸發）

## 產業觀察定期報告（喆律戰情第一個 tab，admin-only，mig 273，2026-11-10）

- 表 `industry_watch_reports`（cadence weekly/monthly/quarterly/yearly × period_key 唯一；RLS＝`is_intel_admin()`）：
  `highlights`（重點句）／`sections`（`{heading, note?, bullets?, table?:{cols,rows}}`）／`metrics`（`{key:{label,value,unit,group}}`，前端比較與趨勢只讀這裡）／`raw`（原始數字）。
- `industry_watch_metrics(p_start, p_end)`：一個期間的原始數字（service_role 限定）。異動截到 2026-07-27 起；跨所移動沿用 mig 083 `flow_firm_key`／`flow_is_firm`；
  裁判書與委任率月份＝**期間整段往前推 2 個月**（月報 10 月看 8 月），每期固定錯開才能比較。
- 產生器 `scripts/industry_watch_report.py`（純標準庫、內文由數字規則產生不呼叫 LLM、比較基準＝同頻率前一期）：`auto`（只補最近三期缺的）／`backfill`／`weekly|monthly|quarterly|yearly [--period] [--force]`。
  產出日：週報週六起（週六～週五，period_key＝週五）、月報次月 20 日、季報季後次月 20 日、年報次年 1/20。離職率只在期間結束 31 天內記錄（`firm_turnover_stats()` 是 7/27 起累積值）。
  **log 公開**：腳本只印期別與段數，不印人名所名。排程 `.github/workflows/industry-watch-report.yml` 每日 UTC 02:00 跑 auto。
- 前端 `tab-watch`（`loadWatchOnce`／`_iw`／`iwRender*`）：頻率切換＋閱讀／比較（任兩期指標逐項 A−B）／趨勢（單一指標 Chart.js）。測試殼可用 `window.__iwOverride` 餵列。
- **指標明細名單（mig 291，2026-11-22）**：`details` jsonb＝`{指標 key: [物件…], _meta}`，產報告當下由 `industry_watch_details(p_start, p_end)`（service_role 限定，口徑逐項對齊
  `industry_watch_metrics`）取得並**凍結**——`firm_open_close()` 是即時函式，事後回查新設／熄燈家數會飄。有明細的指標：新設、熄燈、跨所移動、進入／離開事務所、整團轉所、
  喆律轉入／轉出、新進律師、名冊轉非正常、懲戒紀錄異動、10–29 人所、30 人以上所。前端比較頁點指標並排展開 A／B 兩期名單、趨勢頁點期間展開該期名單
  （`IW_DET` 欄位定義／`iwDetBlock`／`iwEnsureDet`；列表查詢**不載** `details`，點開才 `select('id,details').in('id', …)`，測試殼列上自帶 `details` 就直接用）。
  加新指標要有明細＝函式加一個 key＋`IW_DET` 加欄位定義。舊報告用 `details [--cadence] [--force]` 回補（只寫 `details` 欄）；2026-11-22 回補 21 份，
  只有 8 月初三份的「新設」各差 1 家（前端會註明是事後回補）。
- 週報在法務部掃描沒跑的週（電腦關機）數字會偏少；2026-10-23～10-31 改版停擺與首輪補登已寫進報告口徑段。
- **名冊沒更新自動加註（2026-11-23）**：`moj_week_flag()` 只在週報、而且整週 `firm_change_all` 為 0 時判定——期間內沒有 `industry_stats` lawyer_count 紀錄＝週五掃描沒跑（`no_scan`）；
  有紀錄且全國公會人數與期初相同＝官網當週批次沒帶進變更（`no_update`）。加註句（`MOJ_STALE_TEXT`）放在 highlights 最前面與資料口徑段第一條，旗標存 `raw._flags.moj_stale`；
  下一期讀到上一期有旗標就加註「本期含上一期累積」。AI 解讀的系統提示也寫了遇到 ⚠️ 加註不可解讀成真實變化。
  起因：2026-11-14～11-20 掃描 13,559 頁全讀到、連線失敗 0，但轉所 0、公會合計與前週同為 13,626、首頁截止日照常跳到 115/11/19（8 月以來每週至少 20 筆，從沒 0 過）；
  推測法務部那次週四批次沒帶進公會送的變更（無法證實）。同一週「轉非正常 12、熄燈 6」是 11-16 新增的 404 待複查自動收尾一次清掉 11-06 起累積的佇列。
- **跨所移動排除事務所改名（mig 296，2026-12-05）**：`industry_watch_metrics`／`industry_watch_details` 的 `mv` 先扣掉改名類——`firm_open_close()` 熄燈側
  `kind='rename'` 而且（`name_fix` 或去向所在新設側也判 `rename`）。跨所移動、整團轉所、各所淨流、轉所名單都不含；改名另列指標 `firm_renamed`、路線 `rename_moves`。
  兩家以上合組新所（merger）、拆夥重組、併入既有的所照算。`firm_change_all` 仍含改名（`moj_week_flag` 用）。舊所歸零後才判得出改名，歸零前先走的人當期仍算跨所移動。
  口徑改版後重算舊報告用 `recalc-flow [--cadence] [--no-ai]`：只換跨所移動相關數字／名單／明細，其餘沿用當時凍結的 `raw`（整份 `--force` 重產會讓舊期新設／熄燈跟著現在名冊飄、
  月報的離職率段也會消失）；解讀只重寫數字有變的那期與下一期。
- **AI 解讀（mig 274，2026-11-10）**：`interpretation` jsonb（headline／insights[{title,body}]／zhelu／actions／watch／data_cautions）＋`interp_model`＋`interpreted_at`。
  產一期時若有 `ANTHROPIC_API_KEY`（環境變數 → scripts/.env → `ANTHROPIC_KEY_FILE` 指的 .env）就呼叫 Claude（effort high、structured outputs、串流、`fallbacks: "default"`，新模型不收 fallbacks 就退回不帶）。
  **模型（2026-11-10 使用者指定）**：週報固定 `claude-opus-5-5`；月報／季報／年報用**執行當下最新的 Fable**（`interp_model_for()` 以 Models API 取 created_at 最新的 `claude-fable-*`，查不到用 `claude-fable-5-2`）。
  輸入＝本期 highlights／sections／metrics＋同頻率前 8 期 metrics；系統提示寫死產業背景與口徑陷阱（`INTERP_SYSTEM`，改背景數字要同步）。失敗只印警告、規則報告照寫；
  `auto` 會順手補最近 3 期缺的解讀；`interpret [--cadence] [--force]` 手動補／重寫。每份約輸入 5k／輸出 3k tokens。
  **金鑰不放 GitHub（2026-11-10 使用者決定）**：GitHub 排程只產規則報告；解讀由本機 Windows 排程 `industry-watch-daily`（每日 11:15，pythonw 跑
  `scripts/industry_watch_local.py` → `industry_watch_report.py auto`，網路探測＋失敗重試一次，log `scripts/industry_watch_local.log` 末行 `[launcher] rc=…`）寫入；
  本機金鑰路徑放 scripts/.env 的 `ANTHROPIC_KEY_FILE`（指到 lawyer-dashboard-clean 的 .env）。關機那天解讀延後到下次開機的排程補。

## 法律產業薪資分析（喆律戰情最後一個 tab，admin-only，mig 247，2026-10-11）

- 口徑並列不混算：站內名冊年資（即時）／已發布調查（長表種子）／面試筆記市場帶（admin）；官方統計、法定俸給、喆律人資池級**尚未接入**（頁尾有待辦）。
- `labor_comp_series`：薪酬／年資長表，source×role×metric×category 一列一數字（UNIQUE NULLS NOT DISTINCT 六鍵），
  `visibility='public'` 列由 `labor_comp_series_get(p_source)` RPC 供前端（anon 可呼叫）；admin 專用列走 RLS、另開 RPC。
  **數字一律進長表，前端不寫死**。目前種子：`lawsnote_jobboard_2023`（113 列；年薪×年資折線是讀圖估值）＋`mol_occupation_survey_quoted`（報告引述的勞動部區間）。
- `labor_seniority_dist()`：律師（`moj_lawyers.practice_start_date`、正常未除名）／法官（`judges_combined.seniority_years`，全是首判年推估，司法院名冊無到職日）／檢察官（裁判書首現年，現職＝近 12 個月具名且累計 ≥12 資料月）七段年資帶（`labor_band()`／`labor_band_sort()`）。
- `lawyer_cohort_retention()`：「檢證字」證號流水號跨年連續，當年發證＝該年最大號－前一年最大號；對名冊現職＝仍在執業登錄比例（下限；補證字／外檢證字排除；最近兩年新科未入會，比例偏低屬正常）。
- 前端 `tab-salary`（`loadSalaryOnce`、`_salCharts`、`salRender*`）；面試筆記市場帶用 `fnFetchPaged('interview_market_bands')`，測試殼可用 `window.__salBandsOverride` 餵資料。
  本機測試殼：複製 index.html 注入 `isAdmin=true`、`#loginPage` 隱藏、`#dashboard` **display:block**（不能給空字串，CSS 預設是 none）、`showSection('zhelu'); showTab('salary')`。
- 下一步候選：勞動部職類別薪資「律師」職類年序列（pswst.mol.gov.tw）、主計總處 M69 行業月薪、法官法 §71 俸表 24 級＋專業加給做法定階梯、法律學門畢業生薪資、104 薪資情報年資帶、喆律人資池級（lawyer-dashboard 側先彙總）。
- **第二版（mig 248，同日）**：(a) `lawyer_cohort_retention()` 改離群剔除＋「次年第一號減本年第一號」（原最大號差法讓 93 年留存 126%）；
  (b) 律師薪資只呈現**一個整合估計**：`salLawyerPayIntegrated()`＝Lawsnote 2023 年薪分布級距內插的中位／四分位，與面試筆記
  「底薪中位 ×（12＋年終三節中位月數）」取平均，年資曲線用問卷折線按整合中位校正；來源明細（Lawsnote 分布、三來源對照、
  市場帶表、律所端）全部收進 `.ff-toggle` 可展開卡（展開時 `salToggleDetails` 會 resize 圖）；
  (c) 新增「公部門法定薪給階梯」：法官俸表 24 級本俸圖（種子 `moj_judge_scale`：俸點＋115 年俸額＋起敘級）、各職務月薪表
  （`tpi_trainee_rule` 學員津貼、`court_assistant_notice` 助理薪點、`ly_doc_2015` 加給例示與推算、`public_com_tw_2026` 民間整理）；
  加給現行官方全表仍未取得，710 俸點例的加給是 2015 例示 × 通案調幅推算（職務加給推算值 33,730 對得上現行簡任 13 主管加給表）；
  (d) 年資結構加銓敘部「司法行政機關」官方對照行（`mocs_judicial_admin`）。
- **第三版（mig 249，2026-10-12）**：接入勞動部職類別薪資調查官方序列（`labor_comp_series` source `mol_occupation_survey`，115 列）：法律服務業×律師
  2003–2025 人數／7 月經常性薪資／7 月總薪資（–2021）／全年薪資所得（2021–2024），另法務人員、專利工程師及公證人、土地代書、專業秘書、法律服務業全體。
  取數方式：2003–2019 自政大論文《台灣受僱律師勞動條件之研究》表 3-26（勞動部動態查詢整理，2007 缺）；2020 起自各年年報
  `statdb.mol.gov.tw/html/s3/svyNN/NN35all.pdf`（109–111 在 `html/svyNN/`，113 起要帶 Referer）表 15「專業、科學及技術服務業」法律服務業欄——
  **年報文字層無中文**，用 Windows 內建 OCR（`Windows.Data.Pdf`＋`Windows.Media.Ocr`）找出同時含「法律服務業」「律師」「專業、科學」的頁再渲染讀圖
  （年報多在 p136／138）。**勿用程式驅動 pswst.mol.gov.tw 動態查詢表單**（本機 session 走這條被安全分類器攔下）。年更＝每年 5–6 月年報出後手動加一列。
  前端：明細區「一、勞動部官方序列」圖＋法律服務業各職務表；三來源對照改真實序列；整合估計說明標明代表中小所年資 5 年內、官方申報（偏中大所）列上限；
  `salRpc()` 對 statement timeout（57014）重試一次；`salToggleDetails` 展開時 resize＋draw（隱藏容器建的圖要等 draw 才套用尺寸）。
- **第四版（mig 250，2026-10-12）**：「年資對年薪：律師／法官／檢察官（整合評估）」三線圖取代單線。律師＝兩層整合：中小所層（Lawsnote＋面試筆記取平均）
  與官方申報層（勞動部最新全年薪資所得 × Lawsnote 分布的中位／平均比），權重＝官方調查受僱律師數 ÷ 名冊推估受僱律師數
  （`lawyer_firm_size_dist()` 多人所律師數減所數，RPC 已開放 anon），整合中位校正問卷九段折線後內插成年資 1–25 年（`salLawyerPayIntegrated`）。
  法官／檢察官＝法定推算（`salJudgeCurve`）：年資→俸級 max(1, 25−n)，本俸依 `moj_judge_scale`，加給在候補第 1 年（`judge_pay_model.junior_monthly_total_est`
  107,000 總額，民間整理）與 710 俸點例示推算（`ly_doc_2015.allowance_est`）兩錨點線性內插，年薪＝月薪 × `months_per_year` 14.5；
  官方加給表到手後只換 `labor_comp_series` 種子即可。卡內另有 1／3／5／10／15／20／25 年對照表；KPI 第 5 卡＝法官第 10 年年薪。
