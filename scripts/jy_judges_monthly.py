# -*- coding: utf-8 -*-
"""司法院法官名冊 月更 launcher（本機 Windows 排程用：每日觸發、腳本自判）

為什麼跑本機、不跑 GitHub Actions：
  2026-11-07、11-08、12-08 三次 GitHub 執行都跑滿 90 分鐘上限被砍、0 筆入庫；
  同一支程式在本機 2026-11-08 用 19 分鐘抓完 18/19 院。.github/workflows/scrape-jy-judges.yml 留作手動備援。

判斷：
  - 今天 < 8 日                                                   → 略過
  - 本月（台灣時間）已有一次 success 且 records_found >= 1000     → 略過
    （看 scrape_logs，不看 data_sources.last_scraped_at：後者在「開始」時就寫入，失敗也會更新；
      門檻 1000 是為了不把單一法院的手動測試當成整批完成）
  - 否則跑 scrape_jy_judges.py（約 20 分鐘）；失敗隔天再試

log：scripts/jy_judges_monthly.log（UTF-8 追加）
最後一行固定 `[launcher] action=skip reason=…` 或 `[launcher] action=run run_rc=…`；run_rc 非 0 才是異常。

用法：python jy_judges_monthly.py [--check | --force]
"""
import datetime as dt
import json
import os
import subprocess
import sys
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(HERE, 'jy_judges_monthly.log')
PY = sys.executable.replace('pythonw.exe', 'python.exe')
NO_WIN = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
RUN_FROM_DAY = 8
MIN_FOUND = 1000
RUN_TIMEOUT = 90 * 60   # 爬蟲自己 60 分鐘就會收工，這是最後一道
TPE = dt.timezone(dt.timedelta(hours=8))
if hasattr(sys.stdout, 'reconfigure'):  # pythonw 沒有 stdout
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')


def log(msg):
    line = f'[{dt.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}'
    try:
        print(line, flush=True)
    except (AttributeError, OSError):
        pass
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(line + '\n')


def load_env():
    env = {k: os.environ[k] for k in ('SUPABASE_URL', 'SUPABASE_SERVICE_KEY') if k in os.environ}
    path = os.path.join(HERE, '.env')
    if os.path.exists(path):
        with open(path, encoding='utf-8-sig') as f:
            for ln in f:
                if '=' in ln and not ln.strip().startswith('#'):
                    k, v = ln.strip().split('=', 1)
                    env[k.strip()] = v.strip().strip('"')
    return env


def done_this_month(env, now):
    """本月整批成功的那筆 scrape_logs；開機後網路可能還沒好，重試 5 次"""
    since = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    q = urllib.parse.urlencode({
        'scraper_name': 'eq.jy_judges', 'status': 'eq.success',
        'records_found': f'gte.{MIN_FOUND}', 'started_at': f'gte.{since.isoformat()}',
        'select': 'started_at,records_found', 'order': 'started_at.desc', 'limit': '1'})
    key = env['SUPABASE_SERVICE_KEY'].strip()
    req = urllib.request.Request(
        env['SUPABASE_URL'].strip().rstrip('/') + '/rest/v1/scrape_logs?' + q,
        headers={'apikey': key, 'Authorization': f'Bearer {key}'})
    for attempt in range(1, 6):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                rows = json.loads(r.read())
            return rows[0] if rows else None
        except OSError as e:
            if attempt == 5:
                raise
            log(f'  讀 scrape_logs 失敗（{type(e).__name__}），30 秒後重試 {attempt}/4')
            time.sleep(30)


def main():
    force, check = '--force' in sys.argv, '--check' in sys.argv
    log('=' * 60)
    log('司法院法官名冊月更 launcher 開始')
    now = dt.datetime.now(TPE)
    reason = None
    if now.day < RUN_FROM_DAY:
        reason = f'今天 {now:%m/%d} 還沒到每月 {RUN_FROM_DAY} 日'
    else:
        try:
            row = done_this_month(load_env(), now)
        except Exception as e:  # noqa: BLE001 — 不知道跑過沒，記紅燈、明天再試
            log(f'❌ 讀 scrape_logs 失敗：{type(e).__name__}')
            log('[launcher] action=run run_rc=-1')
            sys.exit(1)
        if row:
            reason = f'本月已跑（{row["started_at"][:16]} UTC，{row["records_found"]} 位）'
    if check:
        log(f'[launcher] action=check should_run={int(reason is None)} reason={reason}')
        return
    if reason and not force:
        log(f'[launcher] action=skip reason={reason}')
        return

    env = {**os.environ, 'PYTHONIOENCODING': 'utf-8', 'PYTHONUTF8': '1'}
    log('▶ scrape_jy_judges.py')
    with open(LOG, 'a', encoding='utf-8') as f:
        try:
            rc = subprocess.run([PY, 'scrape_jy_judges.py'], cwd=HERE, env=env, stdout=f,
                                stderr=subprocess.STDOUT, timeout=RUN_TIMEOUT,
                                creationflags=NO_WIN).returncode
        except subprocess.TimeoutExpired:
            rc = 124
    log(f'[launcher] action=run run_rc={rc}')
    sys.exit(0 if rc == 0 else 1)


if __name__ == '__main__':
    main()
