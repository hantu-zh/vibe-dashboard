# -*- coding: utf-8 -*-
"""抓取东方财富「业绩报表」历史财报（按报告期），落盘 data/fin/raw_{period}.json。

关键：保留 NOTICE_DATE（公告日期）作为信号日，避免用报告期当信号日造成前视偏差。
"""
import json
import os
import subprocess
import sys
import time
import datetime as _dt

BASE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BASE, "data", "fin")
os.makedirs(OUT, exist_ok=True)
# 代理可选：本机用 127.0.0.1:10912；GitHub Actions 无本机代理，直连即可。
PROXY = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy") or ""

# 报告期动态生成：从 2021Q4 起（2023Q1 环比要追溯到 2022Q4），
# 到「最近一个已充分披露」的报告期为止。各报告期法定披露截止不同，滞后天数各异：
#   Q1(03-31)→4月底、Q2(06-30)→8月底、Q3(09-30)→10月底、年报(12-31)→次年4月底
# 用保守滞后天数确保抓到的是完整数据，避免披露期未结束抓到残缺。
_LAG = {"03-31": 60, "06-30": 75, "09-30": 60, "12-31": 150}
PERIODS = []
_today = _dt.date.today()
for _y in range(2021, _today.year + 2):
    for _md, _lag in _LAG.items():
        _p = f"{_y}-{_md}"
        if _p < "2021-12-31":
            continue
        _pd = _dt.date.fromisoformat(_p)
        if (_today - _pd).days < _lag:   # 尚未充分披露，跳过
            continue
        PERIODS.append(_p)
PERIODS = sorted(PERIODS)

API = ("https://datacenter-web.eastmoney.com/api/data/v1/get"
       "?sortColumns=SECURITY_CODE&sortTypes=1&pageSize=500&pageNumber={page}"
       "&reportName=RPT_LICO_FN_CPD&columns=ALL&filter=(REPORTDATE%3D%27{period}%27)")

KEEP = ["SECURITY_CODE", "SECURITY_NAME_ABBR", "REPORTDATE", "NOTICE_DATE",
        "TOTAL_OPERATE_INCOME", "PARENT_NETPROFIT", "WEIGHTAVG_ROE", "XSMLL",
        "YSTZ", "SJLTZ", "UPDATE_DATE"]


def fetch(period, page, tries=3):
    for t in range(tries):
        try:
            cmd = ["curl", "-sS", "--http1.1", "--max-time", "30"]
            if PROXY:                      # 仅在配置了代理时才加 --proxy（Actions 直连）
                cmd += ["--proxy", PROXY]
            cmd += ["-H", "Referer: https://data.eastmoney.com/",
                    "-H", "User-Agent: Mozilla/5.0",
                    API.format(page=page, period=period)]
            out = subprocess.run(cmd, capture_output=True, text=True,
                                 encoding="utf-8", timeout=60).stdout
            d = json.loads(out)
            if d.get("success") and d.get("result"):
                return d["result"]
        except Exception as e:
            print(f"    重试 {t+1}: {e}", flush=True)
        time.sleep(1.0 + t)
    return None


def main():
    for period in PERIODS:
        dst = os.path.join(OUT, f"raw_{period}.json")
        if os.path.exists(dst) and os.path.getsize(dst) > 5000:
            print(f"[skip] {period} 已存在", flush=True)
            continue
        rows, page = [], 1
        while True:
            r = fetch(period, page)
            if not r or not r.get("data"):
                break
            for x in r["data"]:
                rows.append({k: x.get(k) for k in KEEP})
            pages = r.get("pages") or 1
            if page >= pages:
                break
            page += 1
            time.sleep(0.25)
        # 完整性护栏：财报全市场每期应有数百~上千条；残缺（<200）不落盘，
        # 否则 5KB 门槛下残缺文件被永久 skip，再也不会补抓。
        if len(rows) < 200:
            print(f"[warn] {period}: 仅 {len(rows)} 条，疑似披露未完整或抓取失败，本次不落盘", flush=True)
            continue
        with open(dst, "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False)
        print(f"[ok] {period}: {len(rows)} 条", flush=True)


if __name__ == "__main__":
    main()
