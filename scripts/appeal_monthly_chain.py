# -*- coding: utf-8 -*-
"""司法院上訴審統計月更（原 appeal_monthly.bat 的 Python 版）

為什麼不是 .bat：同目錄的 achievement_monthly.bat 在 2026-12-21 被 Avast 判 IDP.Generic 隔離、排程一起被刪、
檔名被鎖（見 achievement_monthly_chain.py）。這支是同類型的檔，2026-12-22 先一起改掉。內容與原 .bat 相同：

  echo ===== <日期時間> ===== >> appeal_monthly.log
  python appeal_stats.py auto >> appeal_monthly.log 2>&1

由 stats_monthly_daily.py appeal 呼叫（它管「本月該不該跑」、月包鎖、2 小時逾時、失敗計數）；它認的完成標記是
這一段裡出現 `月增量完成：` 或 `無新月份可補`（appeal_stats.py auto 自己印的）。也可以手動：python appeal_monthly_chain.py
"""
import datetime as dt
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
LOGF = os.path.join(HERE, 'appeal_monthly.log')
PY = os.path.join(os.path.dirname(sys.executable), 'python.exe')   # 排程用 pythonw 起跑，子行程要有 stdout 的 python.exe
NO_WIN = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def main():
    env = dict(os.environ)
    env.setdefault('PYTHONIOENCODING', 'utf-8')
    env.pop('SSLKEYLOGFILE', None)          # Avast 會把它指到開不了的裝置，Python HTTPS 會斷
    with open(LOGF, 'a', encoding='utf-8') as f:
        f.write(f'===== {dt.datetime.now():%Y/%m/%d %H:%M:%S} =====\n')
    with open(LOGF, 'ab') as out:
        return subprocess.call([PY, 'appeal_stats.py', 'auto'], cwd=HERE, env=env, stdin=subprocess.DEVNULL,
                               stdout=out, stderr=subprocess.STDOUT, creationflags=NO_WIN)


if __name__ == '__main__':
    sys.exit(main())
