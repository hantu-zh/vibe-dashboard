# -*- coding: utf-8 -*-
"""生成 chan_overlay.json —— 供 etf_veto.html 指数线性图叠加缠论结构。

复用 run.full_analyze（与 chan_report.html 同源同口径），输出精简结构：
  {
    "asof": "2026-11-27", "generated_at": "...",
    "hs300": {
       "bars": [[date, close], ...],          # 日K收盘（前端据此按日期对齐）
       "bi":   [[sDate,sVal,eDate,eVal], ...],# 笔（折线段）
       "zs":   [[sDate,eDate,zd,zg], ...],    # 中枢矩形（日期区间 + 下沿/上沿）
       "pts":  [[date,price,kind], ...]       # 买卖点 kind: 1buy/2buy/3buy/1sell/2sell/3sell
    },
    "cyb": { ...same... }
  }

输出根目录 chan_overlay.json，由 chan_report.yml 回写（与 chan_report.html 同 push）。
"""
import io, os, sys, json, datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import run as R

OUT = os.path.join(HERE, "..", "chan_overlay.json")
MAP = [("sh000300", "hs300"), ("sz399006", "cyb")]


def pack(sym):
    a = R.full_analyze(sym, sym)
    rd = a["day"]
    rows = a["rows_day"]
    # 日K收盘（前端按日期对齐，用价格映射 Y 轴）
    bars = [[r["date"], r["close"]] for r in rows]
    # 笔：起止日期 + 起止值
    bi = []
    for b in rd.get("bi", []):
        sd, ed = b.get("s_date"), b.get("e_date")
        if sd and ed:
            bi.append([sd, round(b["s_val"], 2), ed, round(b["e_val"], 2)])
    # 中枢：日期区间 + 上下沿
    zs = []
    for z in rd.get("zs_bi", []):
        sd, ed = z.get("s_date"), z.get("e_date")
        if sd and ed:
            zs.append([sd, ed, round(z["zd"], 2), round(z["zg"], 2)])
    # 买卖点
    pts = []
    for p in rd.get("points", []):
        d = p.get("date")
        if d:
            pts.append([d, round(p["price"], 2), p["kind"]])
    return {
        "asof": rows[-1]["date"],
        "bars": bars, "bi": bi, "zs": zs, "pts": pts,
    }


def main():
    out = {
        "asof": "",
        "generated_at": datetime.datetime.now(
            datetime.timezone(datetime.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M"),
        "source": "chan_analysis run.full_analyze · 腾讯日K · 与 chan_report.html 同源",
    }
    for sym, key in MAP:
        d = pack(sym)
        out[key] = d
        if not out["asof"] or d["asof"] > out["asof"]:
            out["asof"] = d["asof"]
        print("%s: %d bars, %d bi, %d zs, %d pts, asof %s" %
              (key, len(d["bars"]), len(d["bi"]), len(d["zs"]), len(d["pts"]), d["asof"]))
    with io.open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    print("wrote", OUT, os.path.getsize(OUT), "bytes")


if __name__ == "__main__":
    main()
