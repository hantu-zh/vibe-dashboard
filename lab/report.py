# -*- coding: utf-8 -*-
"""模拟盘看板生成器（云端版）→ king/paper.html（GitHub Pages 直接可见）。
基于 shortline_lab/paper_report.py 移植：路径改 lab/paper_account.json，
注入 king 统一导航（模拟盘高亮），页脚标注 Actions 自动同步。"""
import json
import os

BASE = os.path.dirname(os.path.abspath(__file__))
ACC_PATH = os.path.join(BASE, "paper_account.json")
OUT_PATH = os.path.join(BASE, "..", "king", "paper.html")

NAV = '''<nav class="nav">
    <a href="index.html">K线分析</a>
    <a href="sim.html">近似走势<i>找相似</i></a>
    <a href="formula_backtest.html">选股公式<i>回测优化</i></a>
    <a href="abc_pool.html">选股公式<i>ABC优化</i></a>
    <a href="index.html?tab=dragon">金鳞化龙<i>平台突破</i></a>
    <a href="strategy_backtest.html">回测平台<i>信号叠加</i></a>
    <a href="ab_signal.html">A/B 信号<i>筹码回踩</i></a>
    <a href="daily.html">每日跟踪<i>V2管线</i></a>
    <a href="paper.html" class="on">模拟盘<i>100万狙击枪</i></a>
  </nav>'''
NAV_CSS = '''<style>
.nav{display:flex;gap:8px;flex-wrap:wrap;margin:0 0 16px}
.nav a{display:inline-block;padding:9px 15px;border-radius:10px;background:#0d1424;border:1px solid #1e2740;color:#8b95b8;text-decoration:none;font-size:.85em;line-height:1.2;transition:filter .15s,color .15s,border-color .15s}
.nav a:hover{filter:brightness(1.18);color:#c6d4f0}
.nav a.on{background:linear-gradient(180deg,#1d3b66,#16294a);border-color:#2b4a7d;color:#dceaff;font-weight:600}
.nav a i{font-style:normal;font-size:.86em;color:#6b7799;margin-left:4px}
.nav a.on i{color:#8fb4e0}
@media(max-width:600px){.nav a{padding:8px 10px;font-size:.8em}}
</style>'''


def _rows(trades):
    if not trades:
        return "<tr><td colspan='8' class='muted'>暂无平仓记录——空仓等待也是执行纪律</td></tr>"
    s = ""
    for t in trades:
        cm = "var(--red)" if t["pnl"] > 0 else "var(--green)"
        s += (f"<tr><td>{t['exit_date']}</td><td>{t['code']}</td><td>{t['name'][:8]}</td>"
              f"<td>{t['entry']}</td><td>{t['exit']}</td>"
              f"<td style='color:{cm}'><b>{t['pnl']:+.2f}%</b></td>"
              f"<td>¥{t['amount']:,.0f}</td><td class='muted'>{t['reason']}</td></tr>")
    return s


def render():
    acc = json.load(open(ACC_PATH, encoding="utf-8"))
    cash = acc["cash"]
    pos_val = sum(p["shares"] * p["entry"] for p in acc["positions"].values())
    equity = cash + pos_val
    pnl = equity - acc["principal"]
    trades = acc.get("trades", [])
    wins = [t for t in trades if t["pnl"] > 0]
    win_rate = round(100 * len(wins) / len(trades), 1) if trades else None

    pend = acc.get("pending") or {}
    cands = pend.get("candidates") or []
    if cands:
        pend_rows = "".join(
            f"<tr><td>{c['code']}</td><td>{(c.get('name') or '')[:8]}</td>"
            f"<td>{c['break_close']:.2f}</td><td>{c['t_low']:.2f}</td>"
            f"<td class='muted'>高开0~5%且竞价站上突破价→买10万；高开&gt;5%秒板→放弃；低开&gt;2%→放弃</td></tr>"
            for c in cands)
    else:
        pend_rows = "<tr><td colspan='5' class='muted'>无候选（无效周纪律：不硬凑交易）</td></tr>"

    pos_rows = ""
    for code, p in acc.get("positions", {}).items():
        pos_rows += (f"<tr><td>{code}</td><td>{p['name'][:8]}</td><td>{p['entry']}</td>"
                     f"<td>{p['shares']}</td><td>¥{p['shares']*p['entry']:,.0f}</td>"
                     f"<td class='muted'>硬止损 {p['t_low']:.2f}｜时间止损5日</td></tr>")
    if not pos_rows:
        pos_rows = "<tr><td colspan='6' class='muted'>空仓</td></tr>"

    gate_rows = ""
    for g in (acc.get("gate_log") or [])[-10:]:
        acts = "".join(f"<div>{d['code']} {d.get('name','')[:6]} → {d.get('act','')}</div>"
                       for d in g.get("decisions", [])) or "<div>—</div>"
        prem = g.get("auction_premium")
        prem_txt = (f"<span class='red'>{prem}%</span> ★全撤" if prem is not None and prem < 0
                    else f"{prem}%" if prem is not None else "—")
        gate_rows += (f"<tr><td>{g.get('date')}</td><td>{prem_txt}</td>"
                      f"<td>{g.get('yesterday_limitups_n','—')}</td>"
                      f"<td class='muted'>{g.get('decision') or ''}{acts}</td></tr>")
    if not gate_rows:
        gate_rows = "<tr><td colspan='4' class='muted'>暂无竞价闸门记录</td></tr>"

    daily_rows = "".join(
        f"<tr><td>{d['date']}</td><td>¥{d['equity']:,.0f}</td><td>¥{d['cash']:,.0f}</td>"
        f"<td>{d['positions']}</td><td class='muted'>{d['note']}</td></tr>"
        for d in reversed((acc.get("daily") or [])[-15:])) or \
        "<tr><td colspan='5' class='muted'>暂无</td></tr>"

    jr_rows = "".join(
        f"<tr><td>{j['date']} {j.get('time','')}</td><td>{j['note']}</td></tr>"
        for j in reversed((acc.get("journal") or [])[-12:])) or \
        "<tr><td colspan='2' class='muted'>暂无——每次心浮气躁或手痒时，先写一条再决定</td></tr>"

    equity_cm = "var(--red)" if pnl >= 0 else "var(--green)"
    gate_note = pend.get("gate") or {}
    gate_line = ""
    if gate_note:
        gate_line = f"｜突破日情绪闸门：<b class={'red' if not gate_note.get('allow') else 'green'}>{gate_note.get('allow')}（{gate_note.get('reason')}）</b>"

    html = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>模拟盘看板 · 牛市放大器的狙击枪</title>
{NAV_CSS}
<style>
:root{{--bg:#0d1117;--card:#161b22;--border:#30363d;--text:#e6edf3;--muted:#8b949e;
--red:#f85149;--green:#3fb950;--accent:#58a6ff;--gold:#d29922;--purple:#bc8cff}}
*{{box-sizing:border-box;margin:0;padding:0}}
body{{background:var(--bg);color:var(--text);font-family:-apple-system,"Microsoft YaHei",sans-serif;line-height:1.7;padding:28px 20px}}
.wrap{{max-width:1140px;margin:0 auto}}
h1{{font-size:24px;margin-bottom:6px}}
.sub{{color:var(--muted);font-size:13px;margin-bottom:24px}}
.kpis{{display:grid;grid-template-columns:repeat(5,1fr);gap:14px;margin-bottom:20px}}
.kpi{{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:14px 16px}}
.kpi .l{{color:var(--muted);font-size:12px}} .kpi .v{{font-size:20px;font-weight:700;margin-top:4px}}
.card{{background:var(--card);border:1px solid var(--border);border-radius:12px;padding:20px;margin-bottom:18px}}
h2{{font-size:16px;margin-bottom:12px;color:var(--accent);border-left:3px solid var(--accent);padding-left:10px}}
table{{width:100%;border-collapse:collapse;font-size:13px;margin:8px 0}}
th,td{{padding:8px 10px;text-align:left;border-bottom:1px solid var(--border)}}
th{{color:var(--muted);font-weight:600;background:#0d1117}}
.red{{color:var(--red)}} .green{{color:var(--green)}} .muted{{color:var(--muted)}}
.rules{{background:#161b22;border:1px solid var(--gold);border-left:5px solid var(--gold);border-radius:10px;padding:16px;font-size:13px}}
.rules li{{margin:6px 0;list-style:none}} .rules li::before{{content:"⛔ ";color:var(--red)}}
.foot{{color:var(--muted);font-size:12px;text-align:center;margin-top:24px}}
</style></head><body><div class="wrap">
{NAV}
<h1>模拟盘看板 <span style="font-size:15px;color:var(--gold)">· 牛市放大器的狙击枪</span></h1>
<div class="sub">100万虚拟资金 ｜ 单笔红线 10万 ｜ 竞价溢价率闸门 ｜ 断板不买绝不追高 ｜ GitHub Actions 自动同步 ｜ 生成于 {__import__('datetime').datetime.now().strftime('%Y-%m-%d %H:%M')}</div>

<div class="kpis">
<div class="kpi"><div class="l">总净值</div><div class="v" style="color:{equity_cm}">¥{equity:,.0f}</div></div>
<div class="kpi"><div class="l">累计盈亏</div><div class="v" style="color:{equity_cm}">{pnl:+,.0f}</div></div>
<div class="kpi"><div class="l">可用现金</div><div class="v">¥{cash:,.0f}</div></div>
<div class="kpi"><div class="l">持仓市值</div><div class="v">¥{pos_val:,.0f}</div></div>
<div class="kpi"><div class="l">平仓笔数 / 胜率</div><div class="v">{len(trades)} / {win_rate if win_rate is not None else '—'}</div></div>
</div>

<div class="card">
<h2>今日预案（下一交易日竞价执行）</h2>
<table><tr><th>代码</th><th>名称</th><th>突破收盘</th><th>首板最低（硬止损）</th><th>竞价预案</th></tr>
{pend_rows}</table>
<p class="muted" style="font-size:12px">预案数据截至 {pend.get('as_of','—')} 晚盘扫描{gate_line}。
次日竞价闸门由 Actions 自动执行（北京时间约 09:25-10:00 间）。
已备竞价样本：昨日涨停 <b>{len(pend.get('yesterday_limitups') or [])}</b> 只（竞价后计算其平均溢价率，&lt;0% 全撤）。</p>
</div>

<div class="card">
<h2>竞价闸门日志（溢价率 &lt;0 全撤 · 高开&gt;5% 放弃）</h2>
<table><tr><th>日期</th><th>竞价溢价率</th><th>昨日涨停数</th><th>逐票决策</th></tr>
{gate_rows}</table>
</div>

<div class="card">
<h2>当前持仓</h2>
<table><tr><th>代码</th><th>名称</th><th>成本</th><th>股数</th><th>市值</th><th>卖出纪律</th></tr>
{pos_rows}</table>
</div>

<div class="card">
<h2>平仓记录</h2>
<table><tr><th>出场日</th><th>代码</th><th>名称</th><th>成本</th><th>卖价</th><th>收益</th><th>仓位</th><th>原因</th></tr>
{_rows(trades)}</table>
</div>

<div class="card">
<h2>账户日志</h2>
<table><tr><th>日期</th><th>净值</th><th>现金</th><th>持仓数</th><th>备注</th></tr>
{daily_rows}</table>
</div>

<div class="card">
<h2>心性日志（连续空仓 2-3 个月是常态，手痒先写一条）</h2>
<table><tr><th>时间</th><th>记录</th></tr>{jr_rows}</table>
</div>

<div class="card">
<div class="rules">
<b style="color:var(--gold)">四条防坑铁律（引擎强制执行，不可绕过）</b>
<li>断板不买，绝不追高：高开&gt;5% 秒板直接放弃，只做高开 0~5%（理想 2-4%）稳步放量突破</li>
<li>竞价溢价率 = 昨日涨停股今日平均竞价溢价，&lt;0% 当日全部作废，关掉交易软件</li>
<li>单笔仓位红线 10 万（初始本金 10%），资金不足自动放弃——试错 10 次不爆仓</li>
<li>无效周纪律：连续 2-3 个月没票是常态，绝不降低标准硬凑——短线最大亏损来自手痒</li>
</div>
</div>

<div class="foot">云端引擎 lab/engine.py（GitHub Actions 托管）：工作日 15:05 settle+scan → 次日 09:25 竞价闸门 → 自动同步本页<br>
模拟盘目的：在虚拟资金里跑通"买不到的挫败感"与"低开闷杀的心理波动"这两关，代码逻辑已封存 ｜ 心性日志可在 Actions 手动触发 note 命令</div>

</div></body></html>"""
    with open(OUT_PATH, "w", encoding="utf-8", newline="\n") as f:
        f.write(html)
    return OUT_PATH


if __name__ == "__main__":
    print("generated:", render(), os.path.getsize(OUT_PATH))
