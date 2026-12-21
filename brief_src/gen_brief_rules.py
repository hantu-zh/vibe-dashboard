#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""规则文案生成器：读 digest.json -> 按状态规则生成 brief.json。

云端 GitHub Actions 没有大模型，用规则模板把当天数据填进方瑟风格的句子里。
覆盖 ETF 信号各状态与跨资产各档位，严守 风格模板与口径.md 的铁律。

用法: python gen_brief_rules.py
输出: 覆盖 brief.json
"""
import json
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
D = json.loads((HERE / "digest.json").read_text(encoding="utf-8"))
E, S, R = D["etf"], D["etf"]["signal"], D["regime"]
F = lambda v, n=1: f"{v:.{n}f}"

# ---- 分段降级门控 ----
# stale 的段一律跳过，绝不用错日期数据凑数；有当天新鲜备选的段用备选顶上。
# 核心段（ETF snapshot/signal）stale 由上游 guard 处理，本生成器不自行造假。
STALE = D.get("stale_flags") or {}
AUX_STALE = D.get("aux_stale") or {}
ACT = D.get("activity") or None          # 市场活跃度备选（fetch 层已校验严格新鲜）


def sgn(v):
    if v is None:
        return "—"
    return ("+" if v >= 0 else "−") + f"{abs(v):.1f}%"


# ---------- 当日 ETF 增减评判（独立于 20 日资金信号） ----------
def etf_today_lines():
    """把「当日净申赎」与「当日涨跌家数」对账，识别价量背离。
    口径：当日净申赎=真进钱；成交/涨跌=价格表现。两者背离才是题眼。"""
    T = E.get("today") or {}
    if T.get("net_flow_yi") is None:
        return [], None
    nf = T["net_flow_yi"]                       # 当日全池净申赎（亿元）
    au, ad = T.get("all_up"), T.get("all_down")
    cu, ct = T.get("core_up"), T.get("core_total")
    sh = T.get("share_chg_yi")
    up_strong = (au is not None and ad is not None and au + ad > 0
                 and au / (au + ad) >= 0.7)     # 七成以上上涨
    dn_strong = (au is not None and ad is not None and au + ad > 0
                 and ad / (au + ad) >= 0.7)     # 七成以上下跌

    # 精简版（语音 360s 硬上限，原 300s）：3 句内讲清「当日增减 vs 涨跌」的背离，细节留在指标卡/页面
    flow_txt = f"净赎回{abs(nf)}亿" if nf < 0 else (f"净申购{nf}亿" if nf > 0 else "申赎基本持平")
    updown = f"{au}只涨、{ad}只跌" if (au is not None and ad is not None) else ""
    head = f"再看当天这一笔，全池{flow_txt}" + (f"，{updown}" if updown else "") + "。"

    verdict = None
    if nf < 0 and up_strong:
        second = "价涨钱撤，逢涨兑现，不是增量进场。"
        verdict = "价涨钱撤"
    elif nf > 0 and dn_strong:
        second = "价在跌、钱在进，这是跌里承接，和资金底口径对上了。"
        verdict = "跌里承接"
    elif nf < 0 and dn_strong:
        second = "价跌钱也撤，杀跌和赎回同向，弱势还在延续。"
    elif nf > 0 and up_strong:
        second = "价涨钱也进，量价同向，但单日不构成趋势。"
    else:
        second = "涨跌分化或申赎方向不明显，单日信号弱，只做记录不下判断。"

    # 补回被压时长砍掉的结构分化：宽基在撤、成长在进，这是「价涨钱撤」的题眼
    outs = T.get("top_out") or []
    ins = T.get("top_in") or []
    if outs and ins and nf < 0:
        o, i = outs[0], ins[0]
        second += (f"拆开看，{o['name']}单日撤了{abs(o['flow_yi'])}亿是主要拖累，"
                   f"但{i['name']}反倒进了{i['flow_yi']}亿——撤的是宽基，进的是成长。")
    # v2.3 双线校验浓缩：核心池净申购的集中度/覆盖率/缺口，一句话讲清"钱主攻哪里"
    CD = T.get("core_dual") or {}
    if nf > 0 and CD.get("net_yi") is not None and CD.get("net_yi") > 0:  # 仅净申购语境追加，避免与"价涨钱撤"叙事冲突
        net, share, cov = CD["net_yi"], CD.get("top_share") or 0, CD.get("coverage")
        tn, gap = CD.get("top_name") or "头部宽基", CD.get("gap")
        if share >= 60 and cov is not None and cov >= 85:
            second += f"双线校验看，当天核心池净申购{net}亿，{share}%集中在{tn}，覆盖已铺到{cov}%——主攻方向很明确。"
        elif share >= 60:
            gtxt = f"缺口主要在{gap['name']}，约{gap['yi']}亿" if gap else "中小盘还没覆盖"
            second += f"拆开核心池，当天净申购{net}亿，{share}%砸在{tn}这类大盘宽基，是典型的大盘托底；覆盖率{cov if cov is not None else '—'}%，{gtxt}。"
        elif share >= 35:
            second += f"当天核心池净申购{net}亿，{share}%集中在{tn}，覆盖率{cov if cov is not None else '—'}%，承接面相对分散。"
        else:
            second += f"当天核心池净申购{net}亿但资金分散，覆盖率{cov if cov is not None else '—'}%，托盘意图不明确。"
    # 评判已由 second 给出；免责套话只在结尾统一说一次，中间不重复
    return [head, second], verdict


# ---------- ETF 段 ----------
def etf_section():
    state = S.get("state")
    ratio20 = E["ratio20"]
    flow20, pr, pidx = S["flow20_yi"], S["pr"], S["pidx"]
    sb = D["etf"]["stats_bottom"]
    lines = ["先看背景，ETF资金观测台。"]

    if state == "bottom":
        lines.append(f"20天净申购{flow20}亿，流温度{F(S['ratio'])}%、历史{pr}分位，指数却在120日的{pidx}分位。")
        if ratio20 < 0.9:
            lines.append(f"钱在跌里进场，但成交只有20日均量的{F(ratio20,2)}倍——有人接盘，没人抢筹。")
        elif ratio20 > 1.15:
            lines.append(f"钱在跌里进场，成交放大到20日均量的{F(ratio20,2)}倍，量能跟上了。")
        else:
            lines.append(f"钱在跌里进场，成交在20日均量的{F(ratio20,2)}倍附近，量能不温不火。")
        lines.append(f"历史{sb['n']}段同类信号，20日中位{sgn(sb['t20m'])}、胜率{sb['t20w']}%。")
        tail = "资金底，不是买点。"
        if ratio20 < 0.9:
            tail += "确认看放量上行，失效看跌破近月低点且赎回放大。"
        else:
            tail += "盯住后续量价能不能接力。"
        lines.append(tail)
        headline = "资金底亮灯，但不是买点"
        metrics = [
            {"k": "20 日净申购", "v": f"{flow20} 亿", "c": "up"},
            {"k": "历史分位", "v": f"{pr}%", "c": "up"},
            {"k": "核心池量比", "v": f"{F(ratio20,2)}×", "c": "down" if ratio20 < 1 else "up"},
        ]
    elif state == "top":
        sp = D["etf"]["stats_top"]
        lines.append(f"宽基资金持续净赎回，20日累计{flow20}亿，却处在历史{pr}分位的高位。")
        lines.append("钱在涨里撤退，这是顶部出逃区。")
        lines.append(f"历史上{sp['n']}段同类信号，60日胜率只有{sp['t60w']}%，三个周期中位全为负。")
        lines.append("资金边拉边撤，注意控制仓位，别在高位追。")
        headline = "资金边拉边撤，注意高位风险"
        metrics = [
            {"k": "20 日净申赎", "v": f"{flow20} 亿", "c": "down"},
            {"k": "历史分位", "v": f"{pr}%", "c": "down"},
            {"k": "指数分位", "v": f"{pidx}%", "c": "up"},
        ]
    elif state == "warm":
        lines.append(f"资金在进，历史{pr}分位，但指数不在{('低' if pidx < 50 else '相对低')}位。")
        lines.append("这类组合历史上不构成底部信号，只说明承接较强。")
        lines.append("跟随意义有限，先观察，别急着下结论。")
        headline = "流入偏多，但还不是底部信号"
        metrics = [
            {"k": "历史分位", "v": f"{pr}%", "c": "up"},
            {"k": "指数分位", "v": f"{pidx}%", "c": "flat"},
            {"k": "核心池量比", "v": f"{F(ratio20,2)}×", "c": "flat"},
        ]
    elif state == "cool":
        lines.append(f"资金在退，历史{pr}分位，而价格并不低。")
        lines.append("多出现在上涨后的整理期，观察是否升级为顶部出逃。")
        lines.append("先减一分急躁，盯住资金有没有继续流出。")
        headline = "流出偏空，观察是否升级"
        metrics = [
            {"k": "历史分位", "v": f"{pr}%", "c": "down"},
            {"k": "指数分位", "v": f"{pidx}%", "c": "up"},
            {"k": "核心池量比", "v": f"{F(ratio20,2)}×", "c": "flat"},
        ]
    else:  # neutral / unknown
        lines.append(f"资金流温度{F(S['ratio'])}%，处在历史{pr}分位，指数在120日{pidx}分位。")
        lines.append("既没有极端承接，也没有明显出逃，中性区不下结论。")
        lines.append("继续观察，等信号走到极端再动。")
        headline = "资金中性，等信号明确"
        metrics = [
            {"k": "流温度", "v": f"{F(S['ratio'])}%", "c": "flat"},
            {"k": "历史分位", "v": f"{pr}%", "c": "flat"},
            {"k": "核心池量比", "v": f"{F(ratio20,2)}×", "c": "flat"},
        ]
    # 当日增减评判：接在 20 日信号之后，两段口径分开讲
    T = E.get("today") or {}
    tl, verdict = etf_today_lines()
    if tl:
        lines.extend(tl)
        if T.get("net_flow_yi") is not None:
            nf = T["net_flow_yi"]
            metrics.append({"k": "当日净申赎", "v": f"{nf} 亿", "c": "up" if nf > 0 else "down"})
            if verdict:
                headline += f"｜当日{verdict}"
    return {"id": "etf", "label": "ETF 资金观测台", "headline": headline,
            "metrics": metrics, "lines": lines}


# ---------- 跨资产段 ----------
def regime_section():
    if STALE.get("regime"):
        return None  # 数据非当日，整段跳过，不用旧数据冒充
    rg, up, down = R["regime"], R["up"], R["down"]
    lvl = (R.get("level") or "").replace("⚠️", "").strip()
    n = R["event_count"]
    lines = ["再看背景，跨资产共振。"]

    cross = R.get("last_cross_up_2_5") or {}
    cd = cross.get("date")
    close = R.get("hs300_latest", {}).get("close")
    cont = R.get("consecutive_ge_2_5_days", 0)

    if rg >= 2.5:
        cstr = f"{int(cd[5:7])}月{int(cd[8:10])}号" if cd else ""
        lines.append(f"海外{up}升{down}降，共振{rg}档" + (f"，{cstr}上穿、连续{cont}天" if cstr else "") +
                     (f"，沪深300{F(close,0)}点" if close else "") + f";状态是{lvl}。")
        lines.append("这是风险释放的观察窗，不是减仓指令。")
        headline = "海外波动齐升，先别急着抄底"
    elif rg >= 1.5:
        direction = "方向有分歧" if up > 0 and down > 0 else "方向尚未齐升"
        lines.append(f"共振处在{rg}档，{direction}，还没到齐升的风险确认。")
        lines.append(f"面板状态是{lvl}。盯住档位会不会继续抬升，再决定要不要更谨慎。")
        headline = "海外波动分歧，关注档位变化" if up > 0 and down > 0 else "海外波动未齐升，关注档位变化"
    else:
        lines.append(f"共振强度只有{rg}档，海外波动整体平缓。")
        lines.append(f"面板状态是{lvl}，风险信号不强。")
        lines.append("按状态管理，不必过度反应。")
        headline = "海外波动平缓，风险信号不强"

    metrics = [
        {"k": "共振强度", "v": f"{rg} / 3 档", "c": "up" if rg >= 2.5 else "flat"},
        {"k": "方向一致性", "v": f"{up} 升 {down} 降", "c": "up" if up > down else "down"},
        {"k": "连续", "v": f"{cont} 日", "c": "flat"},
    ]
    return {"id": "regime", "label": "跨资产共振", "headline": headline,
            "metrics": metrics, "lines": lines}


# ---------- 双确认段（周度，单独口径） ----------
def veto_section():
    # 周度数据落后两周即整段跳过，绝不拿旧数字冒充当期信号
    if AUX_STALE.get("veto"):
        return None
    V = D.get("veto") or {}
    if not V:
        return None
    last = V.get("last_week") or {}
    streak, n = V.get("fin_down_streak"), V.get("n_threshold") or 4
    hist = V.get("hist_veto_count")
    run = V.get("longest_both_run") or {}
    lines = ["重点看这张双确认图。蓝柱是融资周环比，绿柱是指数周环比；两根柱子同一周朝下，才算一次双确认。"]
    if hist is not None:
        tail = f"历史上{hist}次。"
    else:
        tail = ""
    if run.get("weeks"):
        tail += f"最近{run['start'][5:7]}月{run['start'][8:10]}号到{run['end'][5:7]}月{run['end'][8:10]}号连着{run['weeks']}周朝下，亮了{len(run.get('veto_weeks') or [])}次三角。"
    lines.append(f"连着{n}周双确认，否决才触发，{tail}")
    fin, idx = last.get("fin"), last.get("idx")
    if fin is not None and idx is not None:
        d = last.get("date", "")
        lines.append(f"到{d[8:10]}号这周，融资负{abs(fin):.2f}%、指数负{abs(idx):.2f}%，两柱又同向朝下。")
    if streak is not None:
        lines.append(f"可连降才{streak}周，离{n}周还差{n - streak}周，否决{'触发' if V.get('veto_triggered') else '没触发'}，防御档不动。"
                     + ("末周融资T+1未出，尾部不完整，等补齐再看。" if V.get("t1_missing") else ""))
    headline = "两柱一起朝下，但还差三周" if streak is not None and streak < n else "双确认达标，按纪律处理"
    metrics = [
        {"k": "融资周环比", "v": f"{fin}%" if fin is not None else "—", "c": "down" if (fin or 0) < 0 else "up"},
        {"k": "沪深300周环比", "v": f"{idx}%" if idx is not None else "—", "c": "down" if (idx or 0) < 0 else "up"},
        {"k": "连降计数", "v": f"{streak} / {n} 周", "c": "flat"},
    ]
    return {"id": "veto", "label": "融资 × 指数双确认", "headline": headline,
            "data_date": f"{V.get('last_fin')} / {V.get('last_idx')}",
            "metrics": metrics, "lines": lines}


# ---------- 市场宽度 / 情绪段（状态识别，非买卖信号） ----------
def breadth_section():
    if AUX_STALE.get("breadth"):
        return None  # 宽度快照非当日：跳过，由 activity 备选段顶上（若无 activity 则整段缺席）
    B = D.get("breadth")
    if not B:
        return None
    full = [x for x in B["factors"] if x.get("full")]
    weak = [x for x in B["factors"] if not x.get("full")]
    level = B.get("level")
    lines = ["接着看市场宽度，也就是全市场的赚钱效应。"]
    lines.append(f"情绪总分{B['score']:.0f}分，档位是{B['level_txt']}。")
    if B.get("up") is not None and B.get("down") is not None:
        # 宽度措辞跟档位走，不再写死"铺开"：强势=铺开 / 震荡=分化 / 退潮=收敛
        spread = {"green": "宽度是铺开的", "yellow": "宽度是分化的",
                  "red": "宽度明显收敛"}.get(level, "宽度按档位看")
        lines.append(f"全市场涨{B['up']}家、跌{B['down']}家，上涨占比{B['up_ratio']}%，{spread}。")
    factor_total = len(B.get("factors") or [])
    if full:
        names = "、".join(x["label"] for x in full[:4])
        suffix = "都拿了满分" if len(full) <= 4 else f"等{len(full)}项拿了满分"
        lines.append(f"{factor_total}个因子里，{names}{suffix}，说明不只是指数在涨。")
    if weak:
        # 没拿满可能不止一个：强势档说“拖后腿”，其余档位说“热度不够”
        if len(weak) == 1:
            w = weak[0]
            tail = "拖了后腿" if level == "green" else "热度还不够"
            lines.append(f"唯一没拿满的是{w['label']}，{w['score']}比{w['max']}，{tail}。")
        else:
            names = "、".join(x["label"] for x in weak[:3])
            tail = "拖了后腿" if level == "green" else "热度还不够"
            lines.append(f"没拿满的是{names}等{len(weak)}项，{tail}。")
    lines.append("分数只是当下的温度计，不代表明天还能接着涨。")
    headline = {"green": "赚钱效应铺开，但情绪分不是买点",
                "yellow": "赚钱效应分化，情绪分不是买点",
                "red": "赚钱效应退潮，情绪分不是买点"}.get(level, "赚钱效应看档位，情绪分不是买点")
    metrics = [
        {"k": "情绪总分", "v": f"{B['score']:.0f} 分 · {B['level_txt']}", "c": "up" if level == "green" else ("down" if level == "red" else "flat")},
        {"k": "上涨占比", "v": f"{B['up_ratio']}%", "c": "up" if (B.get("up_ratio") or 0) >= 50 else "down"},
        {"k": "涨跌家数", "v": f"{B['up']}/{B['down']}", "c": "up" if (B.get("up") or 0) >= (B.get("down") or 0) else "down"},
    ]
    return {"id": "breadth", "label": "市场宽度 · 赚钱效应", "headline": headline,
            "data_date": B.get("trading_day"), "metrics": metrics, "lines": lines}


# ---------- 市场活跃度·备选段（breadth stale 时顶上，只用板块轮动 + RPS） ----------
def activity_section():
    """市场活跃度备选口径：明确标注 fallback，不构成买卖信号。
    数据来自当天新鲜的 sector_snapshot + sector_funnel（fetch 层已严格校验日期）。"""
    # 只在 breadth 快照非当日（stale）时才顶上；breadth 新鲜时必须缺席，
    # 否则同一期里既有正常宽度段、又有"快照没更新"的备选段，自相矛盾。
    if not AUX_STALE.get("breadth"):
        return None
    if not ACT:
        return None
    lines = ["市场宽度的快照没更新，改用当天的板块轮动看活跃度。"]
    iu, it = ACT.get("industry_up"), ACT.get("industry_total")
    cu, ct = ACT.get("concept_up"), ACT.get("concept_total")
    if iu is not None and it:
        lines.append(f"行业板块里{iu}个涨、{it - iu}个跌，上涨占比{100 * iu / it:.0f}%。")
    if cu is not None and ct:
        ratio = cu / ct
        spread = "热度较为普遍" if ratio >= 0.6 else ("热度集中在少数题材" if ratio < 0.4 else "热度有分化")
        lines.append(f"概念板块{cu}个涨、{ct - cu}个跌，{spread}。")
    tc = ACT.get("top_concept") or []
    if tc:
        names = "、".join(f"{x['name']}涨{x['change']}%" for x in tc[:3] if x.get("change") is not None)
        if names:
            lines.append(f"领涨的是{names}，这是当天的强势方向。")
    tb = ACT.get("top_board") or []
    if tb and tb[0].get("rps60") is not None:
        b = tb[0]
        lines.append(f"RPS最强的板块是{b['name']}，60日强弱分位{b['rps60']}。")
    lines.append("板块热度是状态识别，轮动快、不代表能持续，别当买点。")
    headline = f"板块轮动备选口径：{iu}/{it}行业上涨"
    metrics = [
        {"k": "行业上涨", "v": f"{iu}/{it}", "c": "up" if iu and it and iu / it >= 0.5 else "down"},
        {"k": "概念上涨", "v": f"{cu}/{ct}", "c": "flat"},
        {"k": "领涨概念", "v": (tc[0]["name"] if tc else "—"), "c": "up"},
    ]
    return {"id": "activity", "label": "市场活跃度 · 备选口径",
            "headline": headline, "data_date": ACT.get("data_date"),
            "fallback": True, "fallback_reason": "breadth 快照非当日，改用板块轮动+RPS",
            "metrics": metrics, "lines": lines}


# ---------- 大盘技术结构段（只讲位置，不讲预测；If-Then 条件式） ----------
def chan_section():
    if AUX_STALE.get("chan"):
        return None  # 技术结构数据非当日，整段跳过
    C = D.get("chan")
    if not C:
        return None
    lines = ["再看大盘技术结构，只讲位置，不做预测。"]
    v = C.get("verdict_first")
    if v:
        # 去掉「结构位置：」前缀念起来更顺，保留数字
        v = v.replace("结构位置：", "").strip()
        lines.append(v)
    p = C.get("plan_state")
    if p:
        p = p.replace("当前状态：", "").strip()
        lines.append(f"今日预案的状态是，{p}。")
    lines.append("If-Then 是条件式预案：到了触发条件再按纪律对照。")
    headline = "指数在中枢下沿，只讲位置不预测"
    metrics = []
    return {"id": "chan", "label": "大盘技术结构", "headline": headline,
            "data_date": C.get("data_date"), "metrics": metrics, "lines": lines}


# ---------- 国家队托底段（存量口径，区别于 ETF 资金流向） ----------
def gjd_section():
    if AUX_STALE.get("gjd"):
        return None  # 国家队数据非当日，整段跳过
    G = D.get("gjd")
    if not G:
        return None
    lines = ["再看一块，国家队的存量托底。"]
    lines.append(f"四只头部沪深300ETF，占沪深300流通市值的{G['ratio_pct']}%，处在近252个交易日的{G['ratio_pct252']}分位。")
    if G.get("net20_bp"):
        # 资金与价格方向随数据走，不写死"同向"：当前 +34.8bp / 指数 -1.2% 是量升价跌
        bp = str(G["net20_bp"])
        px = str(G.get("px20") or "持平")
        if bp.startswith("+") and px.startswith("-"):
            rel = "量升价跌，托而不举"
        elif bp.startswith("-") and px.startswith("+"):
            rel = "量价背离，涨里撤退"
        elif (bp.startswith("+") and px.startswith("+")) or (bp.startswith("-") and px.startswith("-")):
            rel = "资金与价格同向"
        else:
            rel = "量价方向待确认"
        lines.append(f"近20日净申购强度{bp}，同期指数{px}，{rel}。")
    lines.append("这里看的是存量托底有多厚，和前面那份 ETF 资金流不是一回事。")
    lines.append("这类交叉信号历史上没到统计显著，只标状态切换。")
    headline = f"存量托底处{G['ratio_pct252'] or '—'}分位，和 ETF 资金流是两码事"
    metrics = [
        {"k": "占流通市值", "v": f"{G['ratio_pct']}%", "c": "flat"},
        {"k": "252日分位", "v": G["ratio_pct252"] or "—", "c": "flat"},
        {"k": "20D净申购", "v": G["net20_bp"] or "—", "c": "up" if (G["net20_bp"] or "").startswith("+") else "flat"},
    ]
    return {"id": "gjd", "label": "国家队 · 存量托底", "headline": headline,
            "data_date": G.get("as_of"), "metrics": metrics, "lines": lines}


# ---------- 底部确认综合段（总收束：四证对照，政策按历史规律表述） ----------
def confirm_section():
    """把前面四块证据放一起做状态确认，不下买卖结论。
    政策催化只讲历史规律（这类底部区的持续增持常伴随稳市政策/汇金进场这类突发催化），
    不写死任何当日事件、不点名来源，每天自动跑都成立。"""
    B, G, V = D.get("breadth"), D.get("gjd"), D.get("veto")
    S0 = S.get("state")
    # 四条证据对账：stale 的证据不计入，但公共口径不去强调"数据缺失/跳过"
    ev = []
    ev.append(("资金底", S0 == "bottom", "ETF资金底亮灯、钱在跌里进场" if S0 == "bottom" else "ETF资金没到极端底部区"))
    gjd_fresh = not AUX_STALE.get("gjd") and bool(G)
    ev.append(("存量托底", bool(str((G or {}).get("net20_bp") or "").startswith("+")) if gjd_fresh else None,
               "头部ETF占流通市值比近一个月持续抬升" if gjd_fresh and (G.get("net20_bp") or "").startswith("+")
               else ("存量托底没有继续加厚" if gjd_fresh else "存量托底暂无当日结论")))
    if AUX_STALE.get("breadth"):
        # 宽度 stale：有备选 activity 只做参考不计入绿灯
        ev.append(("市场宽度", None,
                   f"板块轮动备选{ACT['industry_up']}/{ACT['industry_total']}行业上涨（仅供参考）" if ACT else "市场宽度暂无当日结论"))
    else:
        lv = (B or {}).get("level")
        ev.append(("市场宽度", bool(B and lv == "green"),
                   f"全市场上涨占比{B['up_ratio']}%、宽度铺开" if B and lv == "green"
                   else (f"全市场上涨占比{B['up_ratio']}%、宽度收敛" if lv == "red" else "市场宽度没到强势档")))
    if AUX_STALE.get("veto"):
        # 双确认数据过期：该段不纳入证据，不用旧数字判断纪律状态
        ok_discipline = None
        ev.append(("双确认纪律", None, "周度双确认暂无当日结论"))
    else:
        # “支持底部”指风控否决尚未触发；不能用“已连降满 N 周”当支持，那恰恰是否决条件
        ok_discipline = bool(V and V.get("veto_triggered") is False)
        ev.append(("双确认纪律", ok_discipline,
                   "周度双确认未触发否决" if ok_discipline else "周度双确认已触发否决"))
    yes = sum(1 for _, good, _ in ev if good)
    total = len(ev)
    checkable = sum(1 for _, good, _ in ev if good is not None)

    lines = ["最后把这几块放一起，回答一个问题：这个底，稳不稳。"]
    if checkable == total:
        lines.append(f"资金底、存量托底、市场宽度、周度纪律，四条证据{yes}条支持。")
    else:
        lines.append(f"四项证据里可核验{checkable}项，其中{yes}项支持底部。")
    # 政策催化：有人工确认的注入事件则播具体（用户通知+二次确认），否则回落通用历史规律
    inj = D.get("inject_events") or []
    if inj:
        lines.append("催化上，" + "；".join(e["short"] for e in inj[:2]) + "——这属于突发，不在事前预判里。")
    else:
        lines.append("这类底部区的持续增持，历史上常伴着稳市政策、汇金进场这类突发催化，没法提前算到。")
    watch = "双确认会不会触发" if ok_discipline is True else "双确认的后续变化"
    lines.append(f"真要确认，还得盯两件事：资金能不能接力、{watch}。")

    headline = f"四证对照：{yes}条支持"
    metrics = [
        {"k": "证据支持", "v": f"{yes} / {total}", "c": "up" if yes >= 3 else "flat"},
        {"k": "资金底", "v": "亮灯" if S0 == "bottom" else "未亮", "c": "up" if S0 == "bottom" else "flat"},
        {"k": "纪律", "v": "未触发" if ok_discipline is True else ("已触发" if ok_discipline is False else "观察中"), "c": "up" if ok_discipline is True else "flat"},
    ]
    return {"id": "confirm", "label": "底部确认 · 综合", "headline": headline,
            "data_date": E["trade_date"], "metrics": metrics, "lines": lines,
            "evidence": [{"name": nm, "ok": ok, "desc": ds} for nm, ok, ds in ev]}


def seal_rate_comment(seal_rate):
    """按实际封板率生成评语，避免把六成阈值写死成否定句。"""
    if seal_rate >= 60:
        return "已回到六成上方。"
    if seal_rate >= 50:
        return "站在五成上方，但还没回到六成。"
    return "还在六成下方。"


def sentiment_comment(level):
    """情绪措辞跟当日档位走，不能在强势日仍写“偏冷”。"""
    return {"green": "投机情绪偏热", "yellow": "投机情绪分化",
            "red": "投机情绪偏冷"}.get(level, "投机情绪按档位观察")


def review_section():
    """突发/重大事件点评 = 外部事件（注入清单，按期号过滤）+ 本地情绪内核（breadth 同源）。
    两条来源都没有则整段缺席，不影响正常出稿。情绪句只用与简报同一数据日的冻结收盘数据。"""
    reviews = D.get("inject_reviews") or []
    lines = []
    for r in reviews[:2]:
        for ln in (r.get("lines") or []):
            if ln:
                lines.append(ln)

    # 情绪内核：直接引用看板「市场情绪·赚钱效应」同源数据（breadth_snapshot），
    # 数据日必须等于本期数据交易日，避免拿盘中/次日快照串进前一交易日的简报。
    B = D.get("breadth") or {}
    if (B and B.get("trading_day") == E.get("trade_date")
            and B.get("score") is not None and B.get("up") is not None):
        seal = (f"封板率{B['seal_rate']:.1f}%，{seal_rate_comment(B['seal_rate'])}"
                if B.get("seal_rate") is not None else "封板率暂无数据")
        lb = f"最高{B['max_lb']}板" if B.get("max_lb") is not None else "最高板暂无数据"
        inner = (f"再看情绪内核，赚钱效应{B['score']:.0f}分，档位是{B['level_txt']}。"
                 f"涨停{B.get('zt')}家、跌停{B.get('dt')}家，{lb}，{seal}。")
        if lines:
            lines.append("把外围和内盘放一起，" + inner + sentiment_comment(B.get("level")) +
                         "，先按状态识别看待，别急着下方向。")
        else:
            lines.append(inner)

    if not lines:
        return None
    r0 = reviews[0] if reviews else {}
    label = r0.get("label") or ("市场点评" if not reviews else "突发点评")
    headline = r0.get("headline") or ("影响市场的突发与重大事件" if reviews else "情绪内核速览")
    return {"id": "review", "label": label, "headline": headline,
            "data_date": E["trade_date"], "metrics": [], "lines": lines}


# ---------- 全周小结（仅周五期，数据汇总口径） ----------
def weekly_section():
    """每个交易周最后一个交易日专属：本周回顾 + 与上一交易周重点对比 + 下周关注方向。
    数据由 fetch 层 build_weekly 派生，非周末最后交易日或周数据不全则整段缺席。
    对比只挑最有信息量的点（指数动能，资金动能反向时补一句），不逐条对齐；
    关注方向基于四证状态 + 两周动能给适度强弱倾向，仍守"不预测涨跌、不喊买卖点"铁律。
    """
    wk = D.get("weekly")
    if not wk:
        return None
    lines = ["最后做个周度小结。"]
    pct, prev_pct = wk.get("hs300_pct"), wk.get("prev_hs300_pct")
    delta, prev_delta = wk.get("ratio_delta"), wk.get("prev_ratio_delta")
    # ---- 1) 本周回顾（原有口径）----
    if pct is not None:
        d = "涨" if pct >= 0 else "跌"
        lines.append(f"沪深300全周{d}{abs(pct):.1f}%，从上周五的{wk['hs300_prev_fri']:.0f}点到本周五的{wk['hs300_last']:.0f}点，"
                     f"周内高点{wk['hs300_high']:.0f}、低点{wk['hs300_low']:.0f}。")
    rf, rl = wk.get("regime_first"), wk.get("regime_last")
    if rf is not None and rl is not None:
        if rf == rl:
            lines.append(f"跨资产共振整周维持在{rf}档，没有切换档位。")
        else:
            lines.append(f"跨资产共振从周初的{rf}档走到周末的{rl}档，"
                         + ("档位抬升，谨慎度要跟着上调。" if rl > rf else "档位回落，压力有所缓解。"))
    if delta is not None:
        rd = wk.get("ratio_date") or ""
        tail = f"（截至{rd[5:7]}月{rd[8:10]}日，比指数晚一个交易日）" if len(rd) >= 10 else ""
        lines.append(f"ETF资金比率全周从{wk['ratio_prev']:.1f}到{wk['ratio_last']:.1f}，"
                     + ("抬升" if delta >= 0 else "回落") + f"{abs(delta):.1f}{tail}。")
    # ---- 2) 与上一交易周对比：挑重点，不做逐字段对齐 ----
    if pct is not None and prev_pct is not None:
        if pct >= 0 and prev_pct >= 0:
            cmp = "两周都收涨，" + ("涨幅收窄，反弹动能在减弱" if pct < prev_pct else "涨幅扩大，节奏在走强")
        elif pct < 0 and prev_pct < 0:
            cmp = "连续两周收跌，" + ("跌幅收窄，抛压有所缓和" if abs(pct) < abs(prev_pct) else "跌幅扩大，弱势还在延续")
        elif pct >= 0 > prev_pct:
            cmp = "上周跌、本周涨，行情由弱转稳，但仍属反复，不算趋势确立"
        else:
            cmp = "上周涨、本周跌，冲高后回落，近期是震荡反复的节奏"
        pd = "涨" if prev_pct >= 0 else "跌"
        lines.append(f"对比上一交易周{pd}{abs(prev_pct):.1f}%，{cmp}——这是近两周的行情特点。")
    if (delta is not None and prev_delta is not None and (delta >= 0) != (prev_delta >= 0)):
        pw = "抬升" if prev_delta >= 0 else "回落"
        dw = "抬升" if delta >= 0 else "回落"
        lines.append(f"资金动能上，上一周比率{pw}{abs(prev_delta):.1f}、本周{dw}{abs(delta):.1f}，方向反了，"
                     "资金承接的持续性要打个问号，先观察别急着跟。")
    # 本周重大金融事件：复用 inject_reviews 的 headline，压缩成一句"事件 + 对A股影响"的口径
    wr = D.get("weekly_reviews") or []
    if wr:
        ev = []
        for r in wr[:2]:
            h = (r.get("headline") or "").split("·")[-1].strip()
            if h:
                ev.append(h)
        if ev:
            lines.append("重大金融事件方面，" + "、".join(ev) + "。"
                         "对A股，这类外围变化主要影响风险偏好和节奏，"
                         "资金底与周度纪律的判断不变，先记下来继续跟。")
    # ---- 3) 下周关注方向：四证状态 + 两周动能 -> 适度强弱倾向（条件式观察，不喊单）----
    yes = 0
    conf = confirm_section()
    if conf:
        m = next((x for x in (conf.get("metrics") or []) if x.get("k") == "证据支持"), None)
        if m:
            try:
                a, b = str(m.get("v", "")).split("/")
                yes = int(a.strip())
            except Exception:
                pass
    mom = 0
    if pct is not None and prev_pct is not None:
        mom += 1 if pct > prev_pct else (-1 if pct < prev_pct else 0)
    if delta is not None and prev_delta is not None:
        mom += 1 if delta > prev_delta else (-1 if delta < prev_delta else 0)
    score = yes + 0.5 * mom
    if score >= 3:
        watch = "证据面偏积极，权重可以往上调一档，但资金底不等于买点，仍按确认信号走"
    elif score <= 1.5:
        watch = "证据面偏谨慎，先按防御思路控制节奏，等资金和纪律给出确认"
    else:
        watch = "多空证据没有一边倒，维持中性观察，等信号走到极端再动"
    lines.append(f"下周关注方向上，{watch}。重点盯三件事：资金能不能接力、双确认会不会触发、共振档位会不会抬升；"
                 "这些是条件式观察，不预测涨跌，也不构成买卖建议。")
    if len(lines) == 1:
        return None
    metrics = []
    if pct is not None:
        metrics.append({"k": "沪深300周涨跌", "v": f"{pct:+.2f}%", "c": "up" if pct >= 0 else "down"})
    if delta is not None:
        metrics.append({"k": "资金比率周变化", "v": f"{delta:+.1f}", "c": "up" if delta >= 0 else "down"})
    head = "本周沪深300" + ("收涨" if (pct or 0) >= 0 else "收跌") + f"{abs(pct or 0):.1f}%" if pct is not None else "本周市场回顾"
    return {"id": "weekly", "label": "本周小结", "headline": head,
            "metrics": metrics, "lines": lines}


def main():
    # 期号=数据交易日（快照 trade_date），标题日期与"数据截至"永远一致；
    # 早上/深夜补跑自动归到正确期号，不再出现"标题12-2、数据12-1"错位
    date = E.get("trade_date") or datetime.now().strftime("%Y-%m-%d")
    data_date = E["trade_date"]
    # 分段门控：每段自己判断数据是否当日新鲜，stale 返回 None 被跳过
    etf = etf_section()
    rg = regime_section()
    vt = veto_section()
    bd, ch, gj = breadth_section(), chan_section(), gjd_section()
    act = activity_section()      # breadth stale 时的备选顶上
    cf = confirm_section()
    rv = review_section()         # 突发/重大事件点评（按期号注入，无则缺席）
    wk = weekly_section()         # 全周小结（仅周五期）

    # 开场只交待数据日与本期覆盖范围；缺段处理留在内部门控，不在公共口径里强调
    degraded = [n for n, s in (("跨资产", rg), ("市场宽度", bd), ("大盘技术", ch)) if s is None]
    if vt is None:
        degraded.append("双确认纪律")
    scope = "从资金、板块轮动到存量托底，把大盘捋一遍。"

    brief = {
        "title": "每日市场语音简报",
        "date": date,
        "data_date": data_date,
        "voice": "zh-CN-XiaoxiaoNeural",
        "rate": "+0%",
        "sections": [
            {"id": "opening", "label": "开场", "headline": "今天的几件事", "metrics": [],
             "lines": [
                 "欢迎收听今天的每日市场语音简报。",
                 f"数据截至{data_date[5:7]}月{data_date[8:10]}日收盘。" + scope,
             ]},
            etf,
            *([vt] if vt else []),
            *([bd] if bd else []),
            *([act] if act else []),
            *([ch] if ch else []),
            *([gj] if gj else []),
            *([rg] if rg else []),
            *([cf] if cf else []),
            *([rv] if rv else []),
            *([wk] if wk else []),
            {"id": "closing", "label": "结尾", "headline": "风险提示", "metrics": [],
             "lines": [
                 "以上就是今天的简报。",
                 "内容仅为状态识别与风险揭示，不构成投资建议。市场有风险，投资需谨慎。我们下期见。",
             ]},
        ],
    }
    n = sum(len(s["lines"]) for s in brief["sections"])
    chars = sum(len(l) for s in brief["sections"] for l in s["lines"])
    (HERE / "brief.json").write_text(json.dumps(brief, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"OK -> brief.json  ({n} 句 / {chars} 字)")
    for x in (etf, vt, bd, act, ch, gj, rg, cf, rv, wk):
        if x:
            print(x["id"] + (" [备选]" if x.get("fallback") else "") + ":", x["headline"])
    print("已跳过(stale):", "， ".join(degraded) if degraded else "无")


if __name__ == "__main__":
    main()
