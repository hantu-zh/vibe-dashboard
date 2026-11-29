# -*- coding: utf-8 -*-
"""L1 回测全局配置 —— 全部参数集中一处，改行为只动这个文件。"""

import os
import datetime as _dt

BASE = os.path.dirname(os.path.abspath(__file__))
DATA_KLINES = os.path.join(BASE, "data", "klines")      # 个股日K CSV 缓存
DATA_BENCH = os.path.join(BASE, "data", "bench")        # 指数基准 CSV
OUT_DIR = os.path.join(BASE, "out")
UNIVERSE_RAW = os.path.join(BASE, "universe_raw.json")  # 300/301 + 688 代码池（来自 trend_features_index）
NAME_MAP_JSON = os.path.join(BASE, "code_name_map.json")

# ── 数据区间 ──
START_DATE = "20230101"
# END_DATE 动态取当天（拉取/展示都用最新交易日）；可用环境变量 L1_END_DATE 覆盖做历史回放。
# 自动化前写死 20261021 导致每周跑数据停滞——改为动态，是每周更新生效的前提之一。
END_DATE = os.environ.get("L1_END_DATE") or _dt.date.today().strftime("%Y%m%d")

# ── 威震天规则参数（严格对齐生产 gen_weizhentian.py） ──
LIMIT_UP_RATIO = 1.195      # 涨停：20%板(300/301/688) 且 C=H 封板
ZT_LOOKBACK = 40            # BARSLAST 回溯天数上限
N_MIN, N_MAX = 3, 8         # 距涨停日天数窗
UNDER_MA25_MULT = 1.08      # C < MA25 × 1.08
VOL_RATIO_LO, VOL_RATIO_HI = 0.45, 0.80   # 量比 V/VZT
HS_LO, HS_HI = 1.5, 12      # 信号日换手率带 %
VOL_MA20_MULT = 1.5         # V < MA(V,20) × 1.5
ADJUST_FLAG = "3"           # 不复权（与生产同花顺01同口径）
EXCLUDE_ST = True

# ── 前向收益 ──
HOLDING_N = [1, 5, 10, 20]   # 持有期（交易日）
BENCHMARKS = {"399006": "sz399006", "000688": "sh000688"}  # 创业板指 / 科创50

# ── 拉数行为 ──
SLEEP_BETWEEN = 0.1          # akshare 限流
RETRY_PER_STOCK = 2          # 单票失败重试次数
STOCK_TIMEOUT = 45           # 单票看门狗硬超时（秒）：baostock 限流时 rs.next() 会永久挂起
HTTP_TIMEOUT = 25            # 单次请求超时（秒）
