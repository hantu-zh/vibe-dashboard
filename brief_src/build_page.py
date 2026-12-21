#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""读 brief.json + timeline.json，渲染单页网页 index.html

v4 版式（2026-12-01 第三轮评审落地）：
  1. 播放条升级：按句时长比例的"波形"进度条（点波形跳播、当前句高亮）
  2. 播放器可收起：▾ 收成右下角悬浮球（播放不中断），▴ 展开
  3. 名词解释：正文术语虚线下划线，悬停/点按弹出通俗解释（GLOSS 术语表，仅显示层）
  （v3：结论卡彩色标签/判断词高亮、四证徽章、市场速览消歧、数据卡层级、免责背景框）
  （v2：结论卡/四证表/锚点/播此段/进度条/数字加粗/免责加大）
"""
import json
import re
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
SITE = HERE / "brief_site"
B = json.loads((HERE / "brief.json").read_text(encoding="utf-8"))
T = json.loads((SITE / "timeline.json").read_text(encoding="utf-8"))
D = json.loads((HERE / "digest.json").read_text(encoding="utf-8"))

line_by_sec = {}
for ln in T["lines"]:
    line_by_sec.setdefault(ln["sec"], []).append(ln)
for v in line_by_sec.values():
    v.sort(key=lambda x: x["i"])


def fmt(s):
    m = int(s // 60)
    return f"{m}:{int(s % 60):02d}"


def update_time():
    """统一口径：数据交易日 T 的数据，交易次日 T+1 上午 09:00 生成。
    不再显示抓取时刻——Actions 调度常延迟数小时（曾出现 21:31 生成），
    抓取时刻会漂移，与「次日 09:00 出报」的约定自相矛盾。"""
    d = T.get("data_date") or ""
    return f"数据截至 {d} · 交易次日 09:00 生成" if d else "交易次日 09:00 生成"


# 短标签：结论卡与锚点导航共用
SEC_TAG = {"etf": "资金", "veto": "纪律", "breadth": "情绪", "chan": "位置",
           "gjd": "托底", "regime": "共振", "confirm": "综合", "macro": "外围",
           "activity": "活跃度", "review": "点评"}

# 正文关键数字加粗（仅显示层）：涨幅%、资金亿、bp、倍数、家数等
NUM_RE = re.compile(r"([-+−]?\d[\d,]*(?:\.\d+)?\s?(?:%|亿|bp|倍|家|只|周|天|次))")


def bold_nums(t):
    return NUM_RE.sub(r"<b>\1</b>", t)


# 结论卡分类标签配色（与页面语义对应：资金=金、纪律=蓝、情绪=橙红、位置=紫、托底=青、共振=橙）
TAG_COLOR = {"资金": "#b45309", "纪律": "#3b5bdb", "情绪": "#c2410c", "位置": "#7c3aed",
             "托底": "#0f9d8a", "共振": "#ea580c", "综合": "#334155", "外围": "#6b7280",
             "活跃度": "#a16207", "点评": "#b91c1c"}

# 结论卡判断词高亮：用户扫一眼能抓住"态度"（仅结论卡，正文不动）
KW_RE = re.compile(r"(不是买点|还差三周|只讲位置不预测|别急着抄底|两码事|"
                   r"按纪律处理|价涨钱撤|钱在跌里进场|逢涨兑现)")


def hl_kw(t):
    return KW_RE.sub(r'<em class="kw">\1</em>', t)


# 名词解释术语表（仅显示层）：正文命中词加虚线下划线，悬停/点按弹出通俗解释。
# 词条只收正文真实出现的词；"bp"刻意不收——它总在加粗数字里，包 span 会破坏数字加粗。
GLOSS = [
    ("资金底", "简报的资金信号灯：ETF 处在阶段低位、同时出现资金净流入迹象时点亮。只标状态，不是买点。"),
    ("净申购", "申购金额减赎回金额。为正＝净流入（钱进来），为负＝净流出（钱离开）。"),
    ("资金比率", "核心池20只ETF近20个交易日累计净申购占总市值的百分比。不是单日流入，是滚动存量温度；越高说明这段时间资金越集中地进来。需配合历史分位和指数位置一起看，分位极高属极端承接区，不等于买点。", "fig"),
    ("双确认", "融资余额周环比与指数周环比在同一周一起向下，记一次双确认；连续走满 4 周才触发否决纪律。"),
    ("融资", "两融中的融资余额：借钱买股票的资金量，代表杠杆资金的风险偏好。"),
    ("中枢", "缠论概念：股价反复成交形成的密集成本区间。价格在中枢上沿偏强、下沿偏弱。"),
    ("存量托底", "国家队持有 ETF 的存量规模，衡量托底资金的厚度，逐日变化较慢。"),
    ("国家队", "对中央汇金等官方资金的俗称，行情走弱时买入 ETF 托底。"),
    ("否决", "双确认纪律走满后触发的风控状态：按规则切入防御档，不预测涨跌。"),
    ("共振", "海外波动与国内趋势同向加强的状态，共振抬升时波动会互相放大。"),
    ("连板", "个股连续涨停的天数，如 3 连板＝连收 3 个涨停。越多说明短线情绪越热。"),
    ("防御档", "风控档位之一：触发否决纪律后，仓位策略切到防守（降仓、少动）。"),
    ("分位", "当前数值在历史区间里的百分位置，「中枢高分位」即处于历史偏高位置。"),
    ("宽基", "覆盖全行业的宽口径指数基金，如沪深300、科创50；与行业主题基金相对。"),
    ("缺口", "全市场当日净申购里，落在核心池20只名单之外的钱；覆盖率＝核心池正申购÷全市场正申购，缺口＝1−覆盖率。缺口越大，说明资金越是往监控视野外走。"),
]
def gloss_figure():
    """资金比率词条的富文本图（纯 HTML/CSS，无外链）：口径公式 + 当期读数 + 读法 + 口径提醒。
    数字取 digest 的 weekly（周五期）；非周五退到 etf.signal 的当期 ratio，不显示周变化。
    图随每期 digest 自动更新，不写死任何数值。"""
    wk = D.get("weekly") or {}
    sig = ((D.get("etf") or {}).get("signal") or {})
    prev, last, delta = wk.get("ratio_prev"), wk.get("ratio_last"), wk.get("ratio_delta")
    rdate = wk.get("ratio_date") or ""
    if last is None:
        last = sig.get("ratio")
        rdate = sig.get("date") or ""
    pct = lambda v: ("%.1f%%" % v) if isinstance(v, (int, float)) else "—"
    if isinstance(delta, (int, float)) and isinstance(last, (int, float)):
        dcolor = "#d92b2b" if delta >= 0 else "#1a9c62"  # A股习惯：涨红跌绿
        head = (f'本周读数 <b style="color:{dcolor}">{delta:+.1f}</b>'
                f'　{pct(prev)} → <b>{pct(last)}</b>')
        body = (f'{pct(last)} 的意思是：过去20个交易日，核心ETF净申购额相当于池子总市值的 {pct(last)}。'
                f'本周{"抬升" if delta >= 0 else "回落"}{abs(delta):.1f}，说明这一周新进的钱'
                f'{"明显多于" if delta >= 0 else "少于"}滚出窗口的旧数据。')
        dtail = f'（截至 {rdate[5:7]}月{rdate[8:10]}日，比指数晚一个交易日）' if len(rdate) >= 10 else ""
    else:
        head = f'当期读数 <b>{pct(last)}</b>'
        dtail = f'（截至 {rdate[5:7]}月{rdate[8:10]}日）' if len(rdate) >= 10 else ""
        body = (f'{pct(last)} 的意思是：过去20个交易日，核心ETF净申购额相当于池子总市值的 {pct(last)}；'
                f'不是单日流入，是滚动存量温度。')
    return (
        '<div class="gfig">'
        '<div class="gf-eq">资金比率 = 近20日净申购 ÷ 总市值</div>'
        '<div class="gf-row">'
        '<div class="gf-box num"><b>分子 · 近20日净申购</b><span>20只核心ETF 真实净流入</span></div>'
        '<div class="gf-op">÷</div>'
        '<div class="gf-box den"><b>分母 · 核心池总市值</b><span>这20只ETF的最新规模</span></div>'
        '<div class="gf-op">=</div>'
        '<div class="gf-box res"><b>资金比率 %</b><span>越高＝流入越猛</span></div>'
        '</div>'
        f'<div class="gf-sub">{head}{dtail}</div>'
        '<div class="gf-line"></div>'
        '<div class="gf-h">怎么读这个数</div>'
        f'<div class="gf-p">{body}</div>'
        '<div class="gf-p">配合历史分位和指数位置一起看：资金分位越高＝流入越极端；指数越低＝越像底部承接。极端承接区不等于买点。</div>'
        '<div class="gf-note">口径提醒：ETF份额是 T+1 口径，当天的申赎次日才计入，所以资金比率天然比指数晚一个交易日。</div>'
        '</div>'
    )


def gloss_gap_figure():
    """缺口词条的富文本图：覆盖率口径 + 当期分解 + 读法 + 口径提醒。
    数字取 digest 的 etf.today.core_dual，随每期自动更新，不写死。"""
    cd = (((D.get("etf") or {}).get("today") or {}).get("core_dual") or {})
    cov = cd.get("coverage")
    allp, corep, gapv = cd.get("all_pos_yi"), cd.get("core_pos_yi"), cd.get("gap_yi")
    g = cd.get("gap") or {}
    covt = ("%.1f%%" % cov) if isinstance(cov, (int, float)) else "—"
    gaprate = ("%.1f%%" % (100 - cov)) if isinstance(cov, (int, float)) else "—"
    yit = lambda v: ("%.1f亿" % v) if isinstance(v, (int, float)) else "—"
    rownum = (
        '<div class="gf-row">'
        '<div class="gf-box num"><b>分子 · 核心池正申购</b><span>20只核心ETF 接住的钱 ' + yit(corep) + '</span></div>'
        '<div class="gf-op">÷</div>'
        '<div class="gf-box den"><b>分母 · 全市场正申购</b><span>211只ETF 正申购合计 ' + yit(allp) + '</span></div>'
        '<div class="gf-op">=</div>'
        '<div class="gf-box res"><b>覆盖率</b><span>' + covt + '，缺口 ' + gaprate + '</span></div>'
        '</div>')
    if isinstance(gapv, (int, float)) and g.get("name"):
        head = (f'本期读数：缺口 <b>{yit(gapv)}</b>（{gaprate}）· 主要标的 {g["name"]} <b>{yit(g.get("yi"))}</b>')
        body = (f'{covt} 的意思是：全市场当日正申购里，核心池20只接住了{covt}，'
                f'剩下{gaprate}（约{yit(gapv)}）流向池外191只。缺口越大，钱越往监控视野外走。')
    else:
        head = f'本期读数：覆盖率 <b>{covt}</b> · 缺口 <b>{gaprate}</b>'
        body = f'覆盖率{covt}，即核心池接住全市场当日正申购的比例；其余为缺口。'
    return (
        '<div class="gfig">'
        '<div class="gf-eq">缺口 = 全市场正申购 − 核心池正申购　·　覆盖率 = 核心池 ÷ 全市场</div>'
        + rownum +
        f'<div class="gf-sub">{head}</div>'
        '<div class="gf-line"></div>'
        '<div class="gf-h">怎么读这个数</div>'
        f'<div class="gf-p">{body}</div>'
        '<div class="gf-p">注意「缺口主要在某标的」的坑：核心池里可能也有同指数ETF，若它在净赎回、池外同类却在净申购，这是同类基金之间挪窝，不等于新钱进场。</div>'
        '<div class="gf-note">口径提醒：缺口只统计池外的正向净申购，不含净赎回；ETF份额是 T+1 口径，当天申赎次日才计入。</div>'
        '</div>')


# 其余术语的图文化要素：术语 -> (三要素标题, 三要素副文, 读法, 口径提醒)
FIG_PARTS = {
    "资金底": (("状态", "ETF处阶段低位", "＋", "资金现净流入", "⇒", "信号灯点亮"),
             "资金底是「位置低＋钱在进」两个条件同时满足的信号灯，只标状态、不预测反弹。",
             "极端承接也可能是兑现前的最后一波；要与指数位置、分位一起看，不等于买点。"),
    "净申购": (("申购", "钱进来", "−", "赎回", "=", "净申购"),
             "净申购＝申购金额减赎回金额，看的是方向：正＝钱进来，负＝钱离开。",
             "净申购是流量，资金比率是它的20日滚动存量；两者别混用。"),
    "双确认": (("融资余额", "周环比向下", "＋", "指数周环比向下", "⇒", "记一次"),
             "两个指标同一周一起向下记一次双确认，连续走满4周才触发否决纪律。",
             "关键在「同一周一起向下」和「连续4周」，缺一次都不算；触发后切防御档是纪律、不是预测。"),
    "融资": (("融资余额", "借钱买股票", "↑", "加杠杆", "↓", "降杠杆"),
             "融资余额是借钱买股票的资金量，代表杠杆资金的风险偏好：上升＝加仓，下降＝降杠杆。",
             "它和指数周环比的配合决定双确认是否成立，单看一个方向意义有限。"),
    "中枢": (("下沿", "偏弱", "—", "密集成本区", "—", "上沿偏强"),
             "中枢是价格反复成交形成的成本密集区：价格在上沿偏强、下沿偏弱。",
             "简报只讲当前处于上沿还是下沿，不预测突破方向。"),
    "存量托底": (("存量", "国家队持仓", "≠", "当日动作", "≈", "厚度"),
              "存量托底看的是国家队持有ETF的存量规模，衡量托底资金的厚度，逐日变化很小。",
              "短期波动别用它解释；它衡量长期承接力量，不预测入场时点。"),
    "国家队": (("汇金等", "官方资金", "→", "走弱时", "→", "买ETF托底"),
             "国家队是对中央汇金等官方资金的俗称，行情走弱时买入ETF托底。",
             "持仓披露滞后，只能看存量规模，不能预测入场时点。"),
    "否决": (("双确认", "走满4周", "⇒", "否决触发", "→", "切防御档"),
             "否决是双确认纪律走满后触发的风控状态：按规则切入防御档，不预测涨跌。",
             "它是纪律触发，不是对后市方向的判断。"),
    "共振": (("海外波动", "＋", "国内趋势", "同向加强", "⇒", "波动放大"),
             "共振是海外波动与国内趋势同向加强的状态，档位抬升时波动会互相放大。",
             "共振抬升时更要按纪律控节奏，不追涨杀跌。"),
    "连板": (("连续涨停", "1板", "→", "3板", "→", "情绪升温"),
             "连板是个股连续涨停的天数，如3连板＝连收3个涨停；越多说明短线情绪越热。",
             "它是情绪温度计，不是买入依据；连板越多，分歧也越大。"),
    "防御档": (("触发否决", "→", "降仓", "＋", "少动", "等信号"),
              "防御档是风控档位之一：触发否决纪律后，仓位策略切到防守（降仓、少动）。",
              "它是应对状态的动作，不是看空预测。"),
    "分位": (("历史区间", "0%低", "—", "当前位置", "—", "100%高"),
             "分位是当前数值在历史区间里的百分位置；分位高＝偏高，分位低＝偏低。",
             "资金分位要和指数分位交叉看，单看一个容易误读。"),
    "宽基": (("覆盖", "全行业", "vs", "行业主题", "⇒", "整体温度"),
             "宽基是覆盖全行业的宽口径指数基金（沪深300、科创50等），与行业主题基金相对。",
             "简报核心池以宽基为主，代表整体资金温度，不偏向单一行业。"),
}

def gloss_figure_generic(term, desc):
    """通用图文化口径框：三要素 + 读法 + 提醒。"""
    parts = FIG_PARTS.get(term)
    if not parts:
        return '<div class="gfig plain"><div class="gf-p">' + desc + '</div></div>'
    (a, b1, op1, c, op2, d), body, note = parts
    return (
        '<div class="gfig">'
        '<div class="gf-row">'
        '<div class="gf-box num"><b>' + a + '</b><span>' + b1 + '</span></div>'
        '<div class="gf-op">' + op1 + '</div>'
        '<div class="gf-box den"><b>' + c + '</b><span>关键环节</span></div>'
        '<div class="gf-op">' + op2 + '</div>'
        '<div class="gf-box res"><b>' + d + '</b><span>结论</span></div>'
        '</div>'
        '<div class="gf-line"></div>'
        '<div class="gf-h">怎么读这个数</div>'
        '<div class="gf-p">' + body + '</div>'
        '<div class="gf-note">' + note + '</div>'
        '</div>')


# 其余词条的专属读法/提醒（富文本解释框）
RICH_TIPS = {
    "资金底": "只标记「资金在低位承接」这一状态，不代表买点；要与指数位置、分位一起看，极端承接也可能是反弹兑现前的最后一波。",
    "净申购": "看正负方向即可：正＝钱进来，负＝钱离开；净申购是流量，资金比率是它的20日滚动存量，两者别混用。",
    "双确认": "关键在「同一周一起向下」和「连续走满4周」两个条件，缺一次都不算；触发后切防御档，是纪律不是预测。",
    "融资": "融资余额上升＝杠杆资金加仓、风险偏好抬升；下降＝降杠杆。它和指数周环比的配合决定双确认是否成立。",
    "中枢": "缠论里价格反复成交的密集区。上沿偏强、下沿偏弱；简报只讲当前处于上沿还是下沿，不预测突破方向。",
    "存量托底": "看的是「厚度」不是「当日动作」，逐日变化很小；短期波动别用它解释，它衡量的是长期承接力量。",
    "国家队": "俗称，指汇金等官方资金。走弱时买 ETF 托底，持仓披露滞后，只能看存量规模，不能预测入场时点。",
    "否决": " veto 纪律走满后的风控状态：按规则切防御档、降仓少动；它是纪律触发，不是对后市方向的判断。",
    "共振": "海外波动与国内趋势同向叠加，档位越高波动越容易被放大；共振抬升时更要按纪律控节奏，不追涨杀跌。",
    "连板": "连板数越多，短线情绪越热，同时分歧也越大；它是情绪温度计，不是买入依据。",
    "防御档": "触发否决纪律后的仓位策略：降仓、少动、等信号明确。它是应对状态的动作，不是看空预测。",
    "分位": "把当前值放进历史区间排位置：分位高＝偏高，分位低＝偏低。资金分位要和指数分位交叉看，单看一个容易误读。",
    "宽基": "覆盖全行业的宽口径指数基金（沪深300、科创50等），与行业主题基金相对；简报核心池以宽基为主，代表整体资金温度。",
}


def gloss_rich(term, desc):
    """全部词条统一富文本：定义 + 专属读法/提醒；资金比率走带数据的口径图。"""
    if term == "资金比率":
        return gloss_figure()
    if term == "缺口":
        return gloss_gap_figure()
    return gloss_figure_generic(term, desc)
    extra = RICH_TIPS.get(term, "")
    return ('<div class="gfig plain">'
            f'<div class="gf-p">{desc}</div>'
            + (f'<div class="gf-note">{extra}</div>' if extra else '')
            + '</div>')


GLOSS_JSON = json.dumps(
    [{"t": t, "d": d, "fig": gloss_rich(t, d)}
     for x in GLOSS for t, d in [x[:2]]],
    ensure_ascii=False)
_GLOSS_ORDER = sorted(range(len(GLOSS)), key=lambda i: -len(GLOSS[i][0]))


def wrap_terms(t):
    """术语替换成占位符（长词优先，避免"存量托底"被"托底"类子串抢先）。"""
    for i in _GLOSS_ORDER:
        t = t.replace(GLOSS[i][0], "\x00%d\x00" % i)
    return t


def expand_terms(t):
    """把占位符还原成术语 span（在 bold_nums 之后调用，属性不被正则污染）。"""
    for i in range(len(GLOSS)):
        t = t.replace(
            "\x00%d\x00" % i,
            '<span class="gterm" data-g="%d">%s</span>' % (i, GLOSS[i][0]))
    return t


def metrics_html(ms):
    if not ms:
        return ""
    cells = []
    for m in ms:
        bar = ""
        if "情绪总分" in m["k"]:
            mm = re.search(r"(\d+)", str(m["v"]))
            if mm:
                pct = min(100, int(mm.group(1)))
                bar = (f'<div class="scorebar"><div class="scorefill" '
                       f'style="width:{pct}%"></div></div>')
        cells.append(
            f'<div class="metric"><div class="mk">{m["k"]}</div>'
            f'<div class="mv {m.get("c", "flat")}">{m["v"]}</div>{bar}</div>'
        )
    return f'<div class="metrics">{"".join(cells)}</div>'


def macro_html():
    items = ((D.get("macro") or {}).get("items") or [])
    if not items:
        return ""
    # 沪深300 是国内核心宽基，排首位；其余外围品种跟后（消歧：这里不是纯"外围"）
    items = sorted(items, key=lambda x: 0 if "沪深300" in x["k"] else 1)
    cells = "".join(
        f'<div class="macro-item"><div class="mk">{x["k"]}</div>'
        f'<div class="mv {x["c"]}">{x["v"]}</div>'
        f'<div class="mc {x["c"]}">{x["chg"]}</div></div>'
        for x in items
    )
    return (
        '<section class="card macro-card"><div class="sec-head">'
        '<span class="tag">市场速览</span>'
        '<span class="data-date">截稿时 · 仅作背景，不预测涨跌</span></div>'
        f'<div class="macro-grid">{cells}</div></section>'
    )


SHOTS = {
    "etf": [("etf.png", "资金温度信号"), ("dist20.png", "20日底部样本"), ("dist120.png", "120日底部样本")],
    "veto": [("veto.png", "双确认周度图 · 融资 × 沪深300")],
    "breadth": [("breadth.png", "情绪分近20交易日 · 六因子状态识别")],
    "chan": [],  # 缠论只念结论文字，不截图
    "gjd": [("gjd.png", "头部300ETF占流通市值比 · 存量托底")],
    "regime": [("regime.png", "共振强度"), ("hs300.png", "沪深300")],
    "confirm": [],  # 底部确认是总收束文字，不截图
}


def shot_html(sec_id):
    parts = []
    for name, caption in SHOTS.get(sec_id, []):
        if not (SITE / "img" / name).exists():
            continue
        parts.append(
            f'<figure class="shot"><img src="img/{name}" alt="面板局部图">'
            f'<figcaption>{caption} · 面板局部</figcaption></figure>'
        )
    return "".join(parts)


def ev_table_html(sec):
    """四证红绿灯矩阵表；旧 brief.json 无 evidence 字段时回退为空。"""
    ev = sec.get("evidence")
    if not ev:
        return ""
    rows = []
    for e in ev:
        ok = e.get("ok")
        if ok is True:
            mark, cls = "✓ 支持", "ok"
        elif ok is None:
            mark, cls = "观察中", "warn"
        else:
            mark, cls = "未满足", "warn"
        rows.append(
            f'<tr><td class="ev-name">{e["name"]}</td>'
            f'<td class="ev-mark {cls}">{mark}</td>'
            f'<td class="ev-desc">{e.get("desc", "")}</td></tr>'
        )
    return ('<table class="ev-table">' + "".join(rows) + "</table>"
            '<div class="ev-note">满足与否只做证据清点，按纪律处理，不构成买卖建议</div>')


sections_html = []
nav_items = []
concl_items = []
for s in B["sections"]:
    lns = line_by_sec.get(s["id"], [])
    if not lns:
        continue
    tag = SEC_TAG.get(s["id"], s["label"])
    nav_items.append((s["id"], tag))
    if s["id"] not in ("confirm", "macro", "opening", "closing"):
        hl = s["headline"] + ("（备选口径）" if s.get("fallback") else "")
        concl_items.append((tag, hl))
    spans = "".join(
        f'<span class="line" data-i="{l["i"]}" data-start="{l["start"]}" '
        f'data-dur="{l["dur"]}">'
        f'{expand_terms(bold_nums(wrap_terms(l["text"])))}</span>'
        for l in lns
    )
    sdate = s.get("data_date", B["data_date"])
    focus = " focus" if s["id"] == "veto" else ""
    seg_start = lns[0]["start"]
    fb_badge = ""
    if s.get("fallback"):
        reason = s.get("fallback_reason", "主口径数据非当日")
        fb_badge = (f'<span class="fb-badge" title="{reason}">'
                    f'⚠ 备选口径 · 数据截至 {sdate}</span>')
    sections_html.append(
        f'<section class="card{focus}" data-sec="{s["id"]}">'
        f'<div class="sec-head"><span class="tag">{s["label"]}</span>'
        f'<span class="head-r">{fb_badge}<button class="segplay" data-start="{seg_start}" '
        f'aria-label="播放本段">▶ 播此段</button>'
        f'<span class="data-date">数据截至 {sdate}</span></span></div>'
        f'<h2>{s["headline"]}</h2>'
        f'{metrics_html(s.get("metrics", []))}'
        f'{shot_html(s["id"])}'
        f'{ev_table_html(s)}'
        f'<div class="transcript">{spans}</div>'
        f'</section>'
    )

nav_html = ""
if nav_items:
    chips = "".join(
        f'<button class="chip" data-target="{sid}">{tag}</button>'
        for sid, tag in nav_items
    )
    nav_html = f'<nav class="nav" aria-label="板块导航">{chips}</nav>'

concl_html = ""
if concl_items:
    cells = []
    for tag, hl in concl_items:
        color = TAG_COLOR.get(tag, "#3b5bdb")
        cells.append(
            '<div class="concl-item"><span class="ctag" style="background:'
            + color + '">' + tag + '</span>' + hl_kw(hl) + '</div>'
        )
    items = "".join(cells)
    concl_html = (
        '<section class="card concl-card">'
        '<div class="sec-head"><span class="tag tag-hl">今日结论</span>'
        f'<span class="data-date">数据截至 {B["data_date"]}</span></div>'
        f'<div class="concl">{items}</div></section>'
    )

# 波形进度条：每句一根柱，宽度按句时长比例（flex-grow），高度随句长微调出"波形"感
wave_bars = "".join(
    '<div class="wb" data-i="%d" style="flex-grow:%.2f;height:%.0fpx"></div>'
    % (l["i"], max(l["dur"], 0.4), max(9, min(32, l["dur"] * 1.7)))
    for l in T["lines"]
)

html = f'''<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{B["title"]} · {B["date"]}</title>
<style>
:root{{--bg:#f7f8fa;--card:#ffffff;--ink:#1a1c1e;--sub:#6b7280;--line:#e5e7eb;
--up:#d92b2b;--down:#1a9c62;--hl:#fff4d6;--hlbar:#e8a90b;--accent:#3b5bdb}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--ink);
font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;
line-height:1.75;padding-bottom:120px}}
.wrap{{max-width:760px;margin:0 auto;padding:28px 20px}}
header{{margin-bottom:14px}}
h1{{font-size:24px;font-weight:600;margin:0 0 6px}}
.meta{{color:var(--sub);font-size:13px}}
.updated{{display:inline-flex;align-items:center;gap:6px;font-size:12px;font-weight:600;
color:var(--accent);background:#eef2ff;border:1px solid #dbe3ff;border-radius:999px;
padding:3px 11px;margin-bottom:9px}}
.updated .dot{{width:7px;height:7px;border-radius:50%;background:var(--accent)}}
.src{{font-size:12px;color:#9ca3af;margin-top:6px}}
.nav{{position:sticky;top:0;z-index:9;display:flex;gap:8px;overflow-x:auto;
padding:10px 2px;margin:0 -2px 14px;background:var(--bg)}}
.chip{{border:1px solid var(--line);background:var(--card);border-radius:999px;
padding:5px 14px;font-size:13px;color:var(--ink);white-space:nowrap;cursor:pointer}}
.chip:hover{{border-color:var(--accent);color:var(--accent)}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:14px;
padding:20px 22px;margin-bottom:20px;transition:border-color .2s,box-shadow .2s}}
.card.active{{border-color:var(--hlbar);box-shadow:0 0 0 3px rgba(232,169,11,.12)}}
.card.focus{{border-color:#c9d4f5;background:linear-gradient(180deg,#fbfcff,#fff 120px)}}
.card.focus h2{{color:var(--accent)}}
.card.focus .shot img{{border-color:#c9d4f5}}
.concl-card{{border-color:#c9d4f5;background:linear-gradient(180deg,#fbfcff,#fff 120px)}}
.tag-hl{{background:var(--accent);color:#fff;font-weight:600}}
.concl{{display:flex;flex-direction:column;gap:8px;margin-top:8px}}
.concl-item{{font-size:15px;line-height:1.75;color:#1f2937}}
.ctag{{display:inline-block;font-size:11px;font-weight:600;color:#fff;
border-radius:6px;padding:1px 8px;margin-right:9px;transform:translateY(-1.5px);letter-spacing:1px}}
.kw{{font-style:normal;font-weight:700;color:#b45309;background:var(--hl);
padding:0 4px;border-radius:4px;box-decoration-break:clone;-webkit-box-decoration-break:clone}}
.sec-head{{display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;gap:10px}}
.head-r{{display:flex;align-items:center;gap:10px}}
.tag{{font-size:12px;color:var(--accent);background:#eef2ff;border-radius:6px;padding:2px 10px}}
.data-date{{font-size:12px;color:var(--sub)}}
.fb-badge{{font-size:11px;color:#b45309;background:#fff7ed;border:1px solid #fed7aa;
border-radius:6px;padding:2px 8px;white-space:nowrap}}
.segplay{{border:1px solid var(--line);background:var(--card);border-radius:8px;
padding:3px 10px;font-size:12px;color:var(--accent);white-space:nowrap}}
.segplay:hover{{border-color:var(--accent)}}
h2{{font-size:18px;font-weight:600;margin:4px 0 14px}}
.metrics{{display:flex;gap:10px;margin-bottom:14px;flex-wrap:wrap}}
.metric{{flex:1;min-width:120px;background:#f9fafb;border-radius:10px;padding:12px 16px}}
.mk{{font-size:11px;color:#9ca3af;letter-spacing:.5px}}
.mv{{font-size:20px;font-weight:600;margin-top:2px}}
.metric .mv{{font-size:24px;line-height:1.3}}
.mv.up{{color:var(--up)}}.mv.down{{color:var(--down)}}.mv.flat{{color:var(--ink)}}
.scorebar{{height:6px;background:#e5e7eb;border-radius:3px;margin-top:8px;overflow:hidden}}
.scorefill{{height:100%;background:var(--up);border-radius:3px}}
.macro-grid{{display:grid;grid-template-columns:repeat(4,1fr);gap:10px}}
.macro-item{{background:#f9fafb;border-radius:10px;padding:10px 12px}}
.macro-item .mk{{font-size:11px;color:#9ca3af}}
.macro-item .mv{{font-size:19px}}
.mc{{font-size:13px;font-weight:600;margin-top:2px}}
.mc.up{{color:var(--up)}}.mc.down{{color:var(--down)}}
.shot{{margin:14px 0 0;text-align:center}}
.shot img{{width:100%;max-width:100%;border:1px solid var(--line);border-radius:8px;display:block}}
.shot figcaption{{font-size:12px;color:var(--sub);margin-top:4px}}
.ev-table{{width:100%;border-collapse:collapse;margin:12px 0 4px;font-size:14px}}
.ev-table td{{padding:8px 10px;border-top:1px solid var(--line)}}
.ev-name{{font-weight:600;white-space:nowrap}}
.ev-mark{{font-weight:600;white-space:nowrap;border-radius:999px;padding:2px 11px;font-size:13px}}
.ev-mark.ok{{color:#17714a;background:#e7f6ef}}
.ev-mark.warn{{color:#b45309;background:#fef3e2}}
.ev-desc{{color:var(--sub);font-size:13px}}
.ev-note{{font-size:12px;color:#9ca3af;margin:2px 0 10px}}
.gterm{{border-bottom:1px dashed var(--accent);cursor:help;color:var(--accent);font-weight:500}}
#tip{{position:fixed;display:none;max-width:min(90vw,470px);width:max-content;background:#111827;color:#f9fafb;
font-size:13px;line-height:1.65;padding:11px 14px;border-radius:10px;z-index:30;
box-shadow:0 6px 24px rgba(0,0,0,.28);pointer-events:auto}}
#tip b{{color:#fbbf24;margin-right:6px;font-weight:600}}
#tip .gfig{{font-size:12px;line-height:1.6;color:#e5e7eb}}
#tip .gf-eq{{font-weight:700;color:#fff;font-size:13px;margin-bottom:9px;letter-spacing:.2px}}
#tip .gf-row{{display:flex;align-items:stretch;gap:6px;flex-wrap:wrap}}
#tip .gf-box{{flex:1;min-width:104px;border-radius:8px;padding:7px 9px;border:1px solid}}
#tip .gf-box b{{display:block;font-size:11px;margin-bottom:2px}}
#tip .gf-box span{{display:block;font-size:10px;color:#9ca3af;line-height:1.5}}
#tip .gf-box.num{{background:rgba(59,130,246,.14);border-color:rgba(59,130,246,.45)}}
#tip .gf-box.num b{{color:#93c5fd}}
#tip .gf-box.den{{background:rgba(16,185,129,.14);border-color:rgba(16,185,129,.45)}}
#tip .gf-box.den b{{color:#6ee7b7}}
#tip .gf-box.res{{background:rgba(245,158,11,.16);border-color:rgba(245,158,11,.5)}}
#tip .gf-box.res b{{color:#fcd34d}}
#tip .gf-op{{display:flex;align-items:center;color:#94a3b8;font-size:16px;font-weight:600}}
#tip .gf-sub{{margin-top:9px;font-size:12px;color:#e5e7eb}}
#tip .gf-line{{border-top:1px solid rgba(255,255,255,.15);margin:9px 0}}
#tip .gf-h{{font-size:12px;color:#fbbf24;font-weight:600;margin-bottom:3px}}
#tip .gf-p{{font-size:12px;color:#e5e7eb;margin:3px 0}}
#tip .gf-note{{font-size:11px;color:#fcd34d;background:rgba(251,191,36,.1);
border-left:2px solid #f59e0b;border-radius:0 6px 6px 0;padding:6px 9px;margin-top:8px}}
.transcript{{font-size:15px;color:#374151;margin-top:6px}}
.line{{display:block;position:relative;padding:3px 4px 3px 18px;border-radius:6px;
cursor:pointer;transition:background .15s}}
.line::before{{content:"";position:absolute;left:5px;top:14px;width:5px;height:5px;
border-radius:50%;background:#d1d5db}}
.line:hover{{background:#f3f4f6}}
.line.active{{background:var(--hl);box-shadow:inset 3px 0 0 var(--hlbar);color:#111827}}
.line.active::before{{background:var(--hlbar)}}
.foot{{font-size:14px;color:var(--sub);margin-top:20px;text-align:center;line-height:1.75;
background:#f9fafb;border:1px dashed #d1d5db;border-radius:12px;padding:14px 18px}}
.foot b{{color:var(--ink);font-weight:600}}
.hist{{margin-top:22px;border:1px solid var(--line);border-radius:12px;background:var(--card);overflow:hidden}}
.hist-h{{font-size:13px;font-weight:600;padding:12px 16px;background:#f3f4f6;color:#374151}}
.hrow{{display:flex;align-items:center;gap:12px;padding:10px 16px;border-top:1px solid var(--line);
text-decoration:none;color:var(--ink);font-size:14px}}
.hrow:hover{{background:#f9fafb}}
.hd{{color:var(--accent);font-variant-numeric:tabular-nums;white-space:nowrap}}
.ht{{flex:1;color:#374151;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
.hdur{{font-size:12px;color:var(--sub);white-space:nowrap}}
.player{{position:fixed;left:0;right:0;bottom:0;background:rgba(255,255,255,.97);
border-top:1px solid var(--line);backdrop-filter:blur(8px);z-index:10;
transition:all .2s ease}}
.player.mini{{left:auto;right:14px;bottom:14px;background:var(--card);
border:1px solid var(--line);border-radius:999px;backdrop-filter:none;
box-shadow:0 6px 20px rgba(0,0,0,.16)}}
.player.mini .pmid,.player.mini .rate,.player.mini .fold{{display:none}}
.player.mini .pinner{{padding:5px;gap:6px}}
.player.mini .exp{{display:flex}}
.pinner{{max-width:760px;margin:0 auto;padding:12px 20px;display:flex;align-items:center;gap:14px}}
button{{cursor:pointer;font-family:inherit}}
.play{{width:44px;height:44px;flex:0 0 44px;border:none;border-radius:50%;
background:var(--accent);color:#fff;font-size:17px;display:flex;align-items:center;justify-content:center}}
.fold,.exp{{border:1px solid var(--line);background:#fff;border-radius:8px;
width:34px;height:34px;flex:0 0 34px;font-size:14px;color:var(--sub)}}
.fold:hover{{border-color:var(--accent);color:var(--accent)}}
.exp{{display:none;border-radius:50%}}
.exp:hover{{color:var(--accent)}}
.pmid{{flex:1;min-width:0}}
.wave{{display:flex;align-items:flex-end;gap:2px;height:36px;cursor:pointer;padding-top:2px}}
.wb{{flex:1 1 0;background:#c7d2fe;border-radius:2px;min-width:2px;transition:background .15s}}
.wb:hover{{background:#93a5f5}}
.wb.active{{background:var(--accent)}}
.tline{{display:flex;justify-content:space-between;font-size:12px;color:var(--sub);margin-top:5px}}
.rate{{border:1px solid var(--line);background:#fff;border-radius:8px;padding:6px 9px;
font-size:13px;color:var(--ink)}}
@media(max-width:520px){{.wrap{{padding:18px 14px}}h1{{font-size:20px}}.metric{{min-width:100px}}
.metric .mv{{font-size:20px}}.concl-item{{font-size:14px}}}}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <h1>{B["title"]}</h1>
    <div class="updated"><span class="dot"></span>{update_time()}</div>
    <div class="meta">{B["date"]} · 全文 {T["total"]:.0f} 秒 · 点句子可跳转播放</div>
    <div class="src">点底部播放键收听，文字随语音逐句高亮；每段右上角可单独播报；正文里<span style="border-bottom:1px dashed var(--accent);color:var(--accent)">虚线词</span>点按可看名词解释；播放器可 ▾ 收成悬浮球</div>
  </header>
  {nav_html}
  {concl_html}
  <div id="cards">{macro_html()}{''.join(sections_html)}</div>
  <div id="history"></div>
  <div class="foot">仅为状态识别与风险揭示，不构成投资建议。<b>市场有风险，投资需谨慎。</b></div>
</div>
<div class="player">
  <div class="pinner">
    <button class="play" id="play" aria-label="播放">▶</button>
    <div class="pmid">
      <div class="wave" id="wave" aria-label="进度">{wave_bars}</div>
      <div class="tline"><span id="cur">0:00</span><span id="dur">{fmt(T["total"])}</span></div>
    </div>
    <select class="rate" id="rate" aria-label="语速">
      <option value="0.75">0.75×</option><option value="1" selected>1×</option>
      <option value="1.25">1.25×</option><option value="1.5">1.5×</option>
    </select>
    <button class="fold" id="fold" aria-label="收起播放器">▾</button>
    <button class="exp" id="exp" aria-label="展开播放器">▴</button>
  </div>
</div>
<div id="tip" role="tooltip"></div>
<audio id="au" src="audio/narration.mp3" preload="metadata"></audio>
<script>
const au=document.getElementById('au');
const lines=[...document.querySelectorAll('.line')];
const cards=[...document.querySelectorAll('.card')];
const play=document.getElementById('play');
const cur=document.getElementById('cur');
const wave=document.getElementById('wave');
const bars=[...wave.children];
const rate=document.getElementById('rate');
const fmt=s=>{{s=Math.max(0,s|0);return (s/60|0)+':'+String(s%60).padStart(2,'0')}};
let active=-1;
function setActive(i){{
  if(i===active)return;active=i;
  lines.forEach(l=>l.classList.toggle('active',+l.dataset.i===i));
  bars.forEach(b=>b.classList.toggle('active',+b.dataset.i===i));
  const el=lines.find(l=>+l.dataset.i===i);
  cards.forEach(c=>c.classList.toggle('active',el&&c.dataset.sec===el.closest('.card').dataset.sec));
  if(el)el.scrollIntoView({{block:'center',behavior:'smooth'}});
}}
function tick(){{
  const t=au.currentTime;
  cur.textContent=fmt(t);
  let hit=-1;
  for(const l of lines){{const s=+l.dataset.start;if(t>=s)hit=+l.dataset.i;else break}}
  setActive(hit);
}}
au.addEventListener('timeupdate',tick);
au.addEventListener('loadedmetadata',tick);
au.addEventListener('ended',()=>{{play.textContent='▶';setActive(-1)}});
play.addEventListener('click',()=>{{
  if(au.paused){{au.play();play.textContent='❚❚'}}else{{au.pause();play.textContent='▶'}}
}});
wave.addEventListener('click',e=>{{
  const r=wave.getBoundingClientRect();
  au.currentTime=Math.max(0,Math.min(1,(e.clientX-r.left)/r.width))*au.duration;
  au.play();play.textContent='❚❚';
}});
lines.forEach(l=>l.addEventListener('click',()=>{{
  au.currentTime=+l.dataset.start;au.play();play.textContent='❚❚';
}}));
document.querySelectorAll('.segplay').forEach(b=>b.addEventListener('click',()=>{{
  au.currentTime=+b.dataset.start;au.play();play.textContent='❚❚';
}}));
document.querySelectorAll('.chip').forEach(c=>c.addEventListener('click',()=>{{
  const t=document.querySelector('.card[data-sec="'+c.dataset.target+'"]');
  if(t)t.scrollIntoView({{block:'start',behavior:'smooth'}});
}}));
rate.addEventListener('change',()=>au.playbackRate=+rate.value);
/* 播放器收起/展开：收起成右下角悬浮球，播放不中断 */
const playerEl=document.querySelector('.player');
document.getElementById('fold').addEventListener('click',()=>playerEl.classList.add('mini'));
document.getElementById('exp').addEventListener('click',()=>playerEl.classList.remove('mini'));
/* 名词解释：悬停/点按弹窗，点空白处关闭 */
const GLOSS={GLOSS_JSON};
const tip=document.getElementById('tip');
function showTip(el){{
  const g=GLOSS[+el.dataset.g];
  if(!g)return;
  tip.innerHTML='<b>'+g.t+'</b>'+(g.fig||g.d);
  tip.style.display='block';
  const r=el.getBoundingClientRect();
  let x=r.left+r.width/2-tip.offsetWidth/2;
  x=Math.max(10,Math.min(x,window.innerWidth-tip.offsetWidth-10));
  let y=r.bottom+8;
  if(y+tip.offsetHeight>window.innerHeight-8)y=r.top-tip.offsetHeight-8;
  tip.style.left=x+'px';tip.style.top=y+'px';
}}
document.querySelectorAll('.gterm').forEach(el=>{{
  el.addEventListener('mouseenter',()=>showTip(el));
  el.addEventListener('mouseleave',()=>{{tip.style.display='none'}});
  el.addEventListener('click',e=>{{
    e.stopPropagation();
    if(tip.style.display==='block'){{tip.style.display='none'}}else showTip(el);
  }});
}});
document.addEventListener('click',()=>{{tip.style.display='none'}});
window.addEventListener('scroll',()=>{{tip.style.display='none'}},{{passive:true}});
</script>
</body>
</html>'''

(SITE / "index.html").write_text(html, encoding="utf-8")
print("OK ->", SITE / "index.html")
