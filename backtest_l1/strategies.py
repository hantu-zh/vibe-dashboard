# -*- coding: utf-8 -*-
"""策略注册表：每个策略的元信息 + 分档单调性轴定义（供 report / gen_page 统一渲染）。"""
import numpy as np
import pandas as pd


# 每个策略：
#   key, tab_label, title, rule_text, rule_src
#   rule_module: import 名（需有 run_universe(codes, names, exclude_st, progress_every)）
STRATEGIES = {
    "weizhentian": {
        "tab_label": "📈 威震天 L1",
        "rule_module": "rule_weizhentian",
        "title": "威震天选股规则 · L1 历史回测",
        "tag": "规则严格复刻生产源码 gen_weizhentian.py",
        "rule_text": "20% 涨停且收盘封板 → 距涨停日 T+3~T+8 → 收盘价在 10 日线上方且跌破涨停价 → "
                     "MA10/MA25 日环比多头且 MA10≥MA25 → C &lt; MA25×1.08 → 量比 V/V涨停量 ∈ [0.45,0.80] "
                     "且换手率 1.5~12% 且 V &lt; MA(V,20)×1.5。",
        "rule_src": "gen_weizhentian.py",
    },
    "daohuoxian": {
        "tab_label": "🔥 盗火线 L1",
        "rule_module": "rule_daohuoxian",
        "title": "盗火线选股策略 · L1 历史回测",
        "tag": "规则复刻生产源码 screen_similar.py（截面相似度打分）",
        "rule_text": "初筛池：市值 20~120 亿、价≤30、换手&gt;0.8%、非 ST/退市、非涨停；对池中每票按「连板启动前画像」"
                     "7 维特征（小市值 / 前期弱势 / 低位蓄势 / 量能回升 / 振幅相当 / 已有回撤 / 波动温和）做相似度打分，"
                     "取当日截面 top25 作为信号。",
        "rule_src": "screen_similar.py",
        "notes_extra": "本策略为<b>逐日截面 top25</b>，同一只票可连续多日入选（存在信号重叠）。"
                       "因此「有效信号条数」≠ 独立交易次数；组合净值按信号日等权、逐日平均，"
                       "对连续入选不做去重惩罚，真实换手下收益会低于本表。",
    },
    "fourweek": {
        "tab_label": "📐 四周新高 L1",
        "rule_module": "rule_fourweek",
        "title": "四周新高选股策略 · L1 历史回测",
        "tag": "规则严格复刻生产源码 gen_fourweek_newhigh.py",
        "rule_text": "近 52 周高 ×0.95（一年高位） → 当日收盘创 4 周新高且突破幅度 ≤3.5%（温和不透支） → "
                     "收盘贴近 25 日线（偏离 ±区间） → 近 5 日日均成交额 ≥1 亿（流动性）。趋势 MA25&gt;MA60 仅展示不硬过滤。",
        "rule_src": "gen_fourweek_newhigh.py",
        "notes_extra": "「当日创 4 周新高」条件会<b>重复触发</b>：一只票在持续上行时可能连续多日入选，"
                       "信号条数含重复计数。回溯跨度仅 2.8 年（52 周高需要 250 根日K预热），样本少于另两个策略。",
    },
    "gaoxin": {
        "tab_label": "📊 高欣季度环比 L1",
        "rule_module": "rule_gaoxin",
        "title": "高欣-季度环比增长选股 · L1 历史回测",
        "tag": "规则复刻生产源码 _gx_quarter_rank.py（财报基本面 + 技术确认）",
        "rule_text": "初筛：季度归母净利环比 10%~5000%、非 ST/退市、非北交所；"
                     "财务分（90）= 净利同比(30) + 营收同比(20) + 季度环比(15) + ROE(15) + 毛利率(10)；"
                     "技术分（封顶 10）= 均线多头(最高30) + 近20日趋势(最高20)；"
                     "每个公告日按财务分取前 30 → 算技术分 → 按总分取前 10。"
                     "信号日＝公告日后第一个交易日。",
        "rule_src": "_gx_quarter_rank.py",
        "notes_extra": "本策略与前三个不同，是<b>基本面（财报）驱动</b>："
                       "① 财务数据为东方财富「业绩报表」口径，累计营收/归母净利由差分还原单季值，"
                       "接口返回的是<b>最新修订值</b>（UPDATE_DATE 常晚于首次公告），历史值可能已被追溯调整，存在轻微前视偏差；"
                       "② 信号日严格取<b>公告日期（NOTICE_DATE）</b>后的第一个交易日，不用报告期，避免主要的日历型前视偏差；"
                       "③ 每季度仅随财报公告产生一次信号，信号数远少于技术类策略，样本更稀疏。",
    },
    "lst": {
        "tab_label": "🎯 LST 周线突破 L1",
        "rule_module": "rule_lst",
        "title": "LST 周线刚突破选股 · L1 历史回测",
        "tag": "规则严格复刻生产源码 gen_lst.py（通达信周线公式）",
        "rule_text": "周线口径（日K 按周一起、周五止聚合）：周HH=HHV(H#WEEK,55)、周LL=LLV(L#WEEK,55)、"
                     "周LST=(周HH+周LL)/2（55 周高低中点＝长期成本中枢）→ "
                     "周突破：本周收盘&gt;周LST 且 上周收盘≤上周周LST（首次站上）→ "
                     "周溢价：收盘≤周LST×1.03 → 股价&lt;20 元、非 ST/退市、不停牌。",
        "rule_src": "gen_lst.py",
        "notes_extra": "① 本周为<b>部分周</b>（C#WEEK 用当日收盘、H#WEEK/L#WEEK 用本周一至当日极值），"
                       "与生产每日运行时的口径一致；上周为完整周，其 LST 固定。"
                       "② 同一周内可能连续多日满足（生产每日快照会重复列出），回测按<b>每只票每周只取首次触发日</b>去重，"
                       "避免同一突破事件被重复计数。"
                       "③ 生产口径为<b>全 A 股</b>（剔除北交所），本回测沿用 300/301/688 池以便与其他策略横向对比，"
                       "为生产的子集；且 55 周预热使有效区间晚于数据起点约 1 年。",
    },
}


def _qbuckets(s, n=4, fmt="{:.1f}"):
    """按分位数切 n 段；边界并列时自动合并，避免出现空档/重复档。"""
    qs = sorted(set(round(float(s.quantile(i / n)), 4) for i in range(n + 1)))
    out = []
    for k in range(len(qs) - 1):
        lo, hi = qs[k], qs[k + 1]
        mask = (s >= lo) & (s < hi) if k < len(qs) - 2 else (s >= lo) & (s <= hi)
        if mask.any():
            out.append((f"{fmt.format(lo)}~{fmt.format(hi)}", mask))
    return out


def seg_axes(strat, sig):
    """返回该策略的分档单调性轴列表：[(小标题, [(标签, mask), ...]), ...]。

    mask 为布尔 Series（作用于 sig DataFrame，字段为 fwdA_10）。
    """
    if strat == "weizhentian":
        axes = [("按回踩距涨停日天数 D-T",
                 [(f"T+{int(d)}", sig["d_minus_T"] == d) for d in sorted(sig["d_minus_T"].dropna().unique())]),
                ("按量比收缩 V/V涨停量",
                 [(f"{lo:.2f}~{hi:.2f}", (sig["turnover_ratio"] >= lo) & (sig["turnover_ratio"] < hi))
                  for lo, hi in [(0.45, 0.55), (0.55, 0.65), (0.65, 0.75), (0.75, 0.801)]])]
    elif strat == "fourweek":
        axes = [("按距 52 周高分档（dist_52w）",
                 [(lbl, mask) for lbl, mask in
                  [("≤ -2%", sig["dist_52w_pct"] <= -2),
                   ("-2% ~ -1%", (sig["dist_52w_pct"] > -2) & (sig["dist_52w_pct"] <= -1)),
                   ("-1% ~ 0%", (sig["dist_52w_pct"] > -1) & (sig["dist_52w_pct"] <= 0))] if mask.any() or True]),
                ("按突破幅度分档（break%）",
                 [(lbl, mask) for lbl, mask in
                  [("0% ~ 1%", (sig["break_pct"] > 0) & (sig["break_pct"] <= 1)),
                   ("1% ~ 2%", (sig["break_pct"] > 1) & (sig["break_pct"] <= 2)),
                   ("2% ~ 3.5%", (sig["break_pct"] > 2) & (sig["break_pct"] <= 3.5))] if mask.any() or True])]
    elif strat == "daohuoxian":
        # score 高度饱和（九成信号恰为 100 分），四分位会塌成单档；对满分单独成档，其余按尾部切分
        s = sig["score"]
        mx = float(s.max())
        if (s == mx).mean() > 0.5:
            cand = [("< 90", s < 90),
                    ("90 ~ 95", (s >= 90) & (s < 95)),
                    (f"95 ~ {mx:g}", (s >= 95) & (s < mx)),
                    (f"= {mx:g}（满分）", s == mx)]
            buckets = [(l, m) for l, m in cand if m.any()]
            score_title = "按相似度分档（score；满分饱和，单独成档）"
        else:
            buckets = _qbuckets(s, 4)
            score_title = "按相似度分档（score，四分位）"
        axes = [(score_title, buckets),
                ("按流通市值分档（亿，四分位）", _qbuckets(sig["mcap_yi"], 4, "{:.1f}"))]
    elif strat == "gaoxin":
        # 财务分 / 季度环比 / 技术分 三条轴，用于判断「基本面是否真的有效」
        q = sig["qoq"]
        axes = [("按财务分档（fin_score，四分位）", _qbuckets(sig["fin_score"], 4, "{:.0f}")),
                ("按季度环比增幅分档（qoq %）",
                 [(l, m) for l, m in
                  [("10 ~ 50", (q >= 10) & (q < 50)),
                   ("50 ~ 100", (q >= 50) & (q < 100)),
                   ("100 ~ 300", (q >= 100) & (q < 300)),
                   ("≥ 300", q >= 300)] if m.any()]),
                ("按技术分档（tech_score）",
                 [(l, m) for l, m in
                  [("0（无技术确认）", sig["tech_score"] == 0),
                   ("1 ~ 9", (sig["tech_score"] >= 1) & (sig["tech_score"] <= 9)),
                   ("10（满分）", sig["tech_score"] == 10)] if m.any()])]
    elif strat == "lst":
        p = sig["premium_pct"]
        pc = sig["close_D"]
        axes = [("按周溢价幅度分档（premium %，0 = 恰好刚站上 LST）",
                 [(l, m) for l, m in
                  [("0 ~ 1", (p >= 0) & (p < 1)),
                   ("1 ~ 2", (p >= 1) & (p < 2)),
                   ("2 ~ 3", (p >= 2) & (p <= 3))] if m.any()]),
                ("按信号日股价分档（元）",
                 [(l, m) for l, m in
                  [("< 5", pc < 5),
                   ("5 ~ 10", (pc >= 5) & (pc < 10)),
                   ("10 ~ 15", (pc >= 10) & (pc < 15)),
                   ("15 ~ 20", (pc >= 15) & (pc < 20))] if m.any()])]
    else:
        axes = []
    # 各策略统一追加「指数环境」分档（与 report.py 2.3 同口径：信号日 399006 相对 MA250）
    if "env" in sig.columns:
        axes.append(("按信号日指数环境（399006 相对 MA250）",
                     [("指数在 MA250 上方", sig["env"] == "上方"),
                      ("指数在 MA250 下方", sig["env"] == "下方")]))
    return axes
