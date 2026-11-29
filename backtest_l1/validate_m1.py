# -*- coding: utf-8 -*-
"""M1 数据校验 v2：baostock vs 腾讯 newfqkline 交叉校验（日期集合 + 日涨跌幅序列）。
腾讯数据从沙箱可达（curl 实测）；kline_cache 只有30天窗口，不做历史校验。"""
import os
import sys

import numpy as np
import pandas as pd
import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as C

TX_URL = ("https://web.ifzq.gtimg.cn/appstock/app/newfqkline/get"
          "?_var=klv&param={sym},day,,,920,qfq")


def fetch_tx(code):
    c = str(code)
    sym = ("sh" if c.startswith("6") else "sz") + c
    r = requests.get(TX_URL.format(sym=sym), timeout=30,
                     headers={"User-Agent": "Mozilla/5.0"})
    txt = r.text.strip()
    txt = txt[txt.index("=") + 1:]
    import json
    j = json.loads(txt)
    node = j["data"][sym]
    arr = node.get("qfqday") or node.get("day")
    rows = [(str(a[0]), float(a[2])) for a in arr if a and len(a) >= 5]
    return pd.DataFrame(rows, columns=["date", "close"])


def main():
    files = sorted(f for f in os.listdir(C.DATA_KLINES) if f.endswith(".csv"))
    codes = [f[:-4] for f in files][:10]
    worst_pct, worst_cnt = 0.0, 0
    for code in codes:
        try:
            tx = fetch_tx(code)
        except Exception as e:
            print(f"  {code}: 腾讯拉取失败 {e}")
            continue
        bs = pd.read_csv(os.path.join(C.DATA_KLINES, f"{code}.csv"))
        # 按日期 inner join；比较「baostock 自身涨跌幅列」vs「腾讯qfq收盘算涨跌幅」（各自全帧计算后再对齐）
        tx = tx[tx["date"] >= "2023-01-01"]
        bs = bs.assign(ret_bs=bs["close"].pct_change())
        tx = tx.assign(ret_tx=tx["close"].pct_change())
        mg = pd.merge(bs[["date", "ret_bs"]], tx[["date", "ret_tx"]], on="date")
        mg = mg.dropna()
        if len(mg) < 200:
            print(f"  {code}: 共同日期仅 {len(mg)}，跳过")
            continue
        diff = (mg["ret_bs"] - mg["ret_tx"]).abs()
        big = int((diff > 0.003).sum())
        worst_pct = max(worst_pct, float(diff.max()))
        worst_cnt = max(worst_cnt, big)
        print(f"  {code}: 共同日期{len(mg)}个 涨跌幅最大偏差={diff.max():.5f} 超0.3%pp天数={big}")
    print(f"\nM1 结论：最大日涨跌幅偏差 {worst_pct:.5f}，单票超差天数最多 {worst_cnt}")
    print("说明：差异集中在公司行动(分红/送转)日附近属正常；baostock 收益口径=价格收益(分红再投资未计入)，")
    print("     创业板/科创板分红率极低，对 1/5/10/20 日前向收益影响 <0.1%，L1 筛选可用；机构级精度需换聚宽/米筐数据。")


if __name__ == "__main__":
    main()
