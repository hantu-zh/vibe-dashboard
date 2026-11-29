# -*- coding: utf-8 -*-
"""指标计算：MA / 涨停判定。全部只用当日及之前数据（无未来函数）。"""
import numpy as np
import pandas as pd


def add_indicators(df):
    """在个股日K（标准列，按日期升序）上加 ma10 / ma25 / limit_up。"""
    df = df.copy()
    df["ma10"] = df["close"].rolling(10, min_periods=10).mean()
    df["ma25"] = df["close"].rolling(25, min_periods=25).mean()
    df["limit_up"] = df["pct"] >= 19.8          # 创业板/科创板 20% 板（留缓冲）
    return df


def ma10_at(df, i):
    return df["ma10"].iloc[i]


def ma25_at(df, i):
    return df["ma25"].iloc[i]
