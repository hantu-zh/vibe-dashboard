# -*- coding: utf-8 -*-
"""价格跳空检测：识别除权除息 / 新股上市首日等导致的不复权价格断层。

背景：缓存日K 为**不复权**口径，遇 10转10 等送转除权日，收盘价会机械性腰斩
（如 −49.7%），新股上市首日则可能出现 +257%。这些都不是真实可交易收益。
创业板(300/301) 与科创板(688) 的日内涨跌幅限制为 ±20%，因此
**|日涨跌幅| > 22% 必然是除权/新股/数据异常**，需从收益统计中剔除。
"""
import os

import numpy as np
import pandas as pd

import config as C

# 阈值：涨跌幅限制 20% + 2% 容差（覆盖四舍五入与特殊情形）
MAX_DAILY = 0.22


def load_jump_dates(codes, threshold=MAX_DAILY):
    """返回 {code: set(跳空发生日)}，跳空日定义为 |close_t/close_{t-1} - 1| > threshold。"""
    out = {}
    for code in codes:
        p = os.path.join(C.DATA_KLINES, f"{code}.csv")
        if not os.path.exists(p):
            continue
        try:
            df = pd.read_csv(p)
        except Exception:
            continue
        if len(df) < 2:
            continue
        cl = df["close"].to_numpy(dtype=float)
        dates = df["date"].astype(str).tolist()
        r = cl[1:] / cl[:-1] - 1.0
        hit = np.where(np.abs(r) > threshold)[0]
        if len(hit):
            out[code] = {dates[i + 1] for i in hit}
    return out
