# -*- coding: utf-8 -*-
"""ABC 池「每周预选」计算：用当月尚未走完的月线做预演，产出观察名单（不进正式池）。

口径说明（关键）：正式池的判定必须用「已收盘月线」，本脚本只是提前预演——
把当月至今（MTD）那根未走完的月线临时当作一根月线喂给**同一套 indicators/pass_set**，
因此公式与正式池逐字一致，唯一差别是最后一根月线未收盘。

输出：
  king/abc_preview.json       最新一周的观察名单（每周整份覆盖，不累积历史）
  king/abc_preview_hist.json  仅用于累计「连续入选周数」的紧凑历史（保留最近 26 周）

用法：python abc_preview.py [--quiet] [--push]
"""
import datetime as dt
import json
import os
import sys
import time
from pathlib import Path

import pandas as pd

# 2026-11-29 云端化：脚本与 stock_pool.py 同目录，去掉本机硬编码路径。
HERE = Path(__file__).resolve().parent
SP_ROOT = HERE
sys.path.insert(0, str(SP_ROOT))
import stock_pool as sp  # noqa: E402

OUT = HERE.parent / "king" / "abc_preview.json"
HIST = HERE.parent / "king" / "abc_preview_hist.json"
LIVE_HIST = "https://hantu-zh.github.io/vibe-dashboard/king/abc_preview_hist.json"
HIST_KEEP = 26          # 只留最近 26 周（半年），足够算连续次数又不撑大仓库

LIVE_ABC = "https://hantu-zh.github.io/vibe-dashboard/king/abc_pool.html"
# 允许自动覆盖 abc_pool.html 的线上基线（sha256 前 12 位）：只有线上仍是「我们的版本」才推，
# 否则说明有人在改这个页面，只推 json、不动 html。
GOOD_HTML = {"e767e5472dc8", "9bfc501754b1"}


def do_push():
    import hashlib
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import guard_king as G
    tok = G.token()
    if not tok:
        return "未配置 token，未推送"
    out = []
    # ① 预选数据 + 连续次数历史（纯数据文件，总是推；一次 commit 完成）
    files = {"king/abc_preview.json": OUT.read_bytes()}
    if HIST.exists():
        files["king/abc_preview_hist.json"] = HIST.read_bytes()
    ok, msg = G.push(files, tok)
    out.append(("OK " if ok else "FAIL ") + "json+hist: " + msg)
    # ② 页面：云端化后本引擎目录不再自带 abc_pool.html，页面交给独立推送流程维护；
    #    这里仍核对线上 sha 是否在已知基线，仅作提示，不再覆盖页面。
    try:
        live = G.fetch(LIVE_ABC + "?cb=%d" % int(time.time()))
        sha = hashlib.sha256(live).hexdigest()[:12]
        out.append("页面基线核对：线上 sha=%s %s" % (
            sha, "在已知版本内" if sha in GOOD_HTML else "有改动（本流程不覆盖页面）"))
    except Exception as e:
        out.append("页面基线核对失败 %s" % str(e)[:60])
    return " ｜ ".join(out)


def iso_week(d):
    """date -> '2026-W46'（ISO 周，跨年也连续）"""
    y, w, _ = d.isocalendar()
    return "%04d-W%02d" % (y, w)


def week_monday(wk):
    y, w = wk.split("-W")
    return dt.date.fromisocalendar(int(y), int(w), 1)


def load_hist():
    if not HIST.exists():
        return {"schema": "abc_preview_hist/1", "weeks": []}
    try:
        d = json.loads(HIST.read_text(encoding="utf-8"))
        if not isinstance(d.get("weeks"), list):
            d["weeks"] = []
        return d
    except Exception:
        return {"schema": "abc_preview_hist/1", "weeks": []}


def merge_online(hist):
    """推送前把线上历史并进来，避免本机陈旧把云端已有周次覆盖掉。"""
    try:
        import guard_king as G
        raw = G.fetch(LIVE_HIST + "?cb=%d" % int(time.time()))
        on = json.loads(raw.decode("utf-8"))
    except Exception as e:
        return hist, "线上历史未取到（%s），仅用本地" % str(e)[:40]
    by = {w.get("week"): w for w in hist.get("weeks", []) if w.get("week")}
    add = 0
    for w in on.get("weeks", []):
        k = w.get("week")
        if k and k not in by:
            by[k] = w
            add += 1
    hist["weeks"] = sorted(by.values(), key=lambda x: x.get("week", ""))
    return hist, "线上历史合并 +%d 周" % add


def compute_streaks(hist, now_week, codes):
    """连续入选周数：仅当上一次记录正好是上一自然周时才累加，断周即重置为 1。"""
    weeks = [w for w in hist.get("weeks", []) if w.get("week") != now_week]
    weeks.sort(key=lambda x: x.get("week", ""))
    prev = weeks[-1] if weeks else None
    adjacent = bool(prev) and (week_monday(now_week) - week_monday(prev["week"])).days == 7
    base = (prev.get("streaks") or {}) if adjacent else {}
    streaks = {c: int(base.get(c, 0)) + 1 for c in codes}
    return streaks, weeks, prev, adjacent


def read_month_partial(fp: Path, sym: str):
    """与 stock_pool.read_month 完全一致，唯一区别：**保留**当月未收盘月线。"""
    try:
        raw = json.loads(fp.read_text(encoding="utf-8"))
    except Exception:
        return None
    node = ((raw.get("data") or {}).get(sym) or {})
    arr = node.get("month") or node.get("qfqmonth") or node.get("hfqmonth") or []
    rec = []
    for r in arr:
        try:
            rec.append((r[0], float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5])))
        except (ValueError, IndexError, TypeError):
            continue
    if not rec:
        return None
    d = pd.DataFrame(rec, columns=["date", "open", "close", "high", "low", "volume"])
    d["date"] = pd.to_datetime(d["date"])
    d = d.drop_duplicates("date").sort_values("date").reset_index(drop=True)
    d = d[(d["close"] > 0) & (d["volume"] > 0)].reset_index(drop=True)
    return d if len(d) >= 40 else None


def main():
    quiet = "--quiet" in sys.argv
    do_push_mode = "--push" in sys.argv
    sp.read_month = read_month_partial  # universe() 内按全局名调用，替换即生效

    t0 = time.time()
    u, comp = sp.compute_all()
    if not quiet:
        print("载入 %d 只（含当月临时月线），耗时 %.1fs" % (len(u), time.time() - t0))

    as_of = max(d["date"].iloc[-1] for d in u.values() if len(d))
    prov = as_of.strftime("%Y-%m")               # 临时月线所属月份
    st = sp.json_read(sp.STATE_FP) or {}
    tier = (st.get("meta") or {}).get("tier", "core")
    mem = sp.active(st)
    confirmed = (st.get("meta") or {}).get("baseline_month", "")

    detail = {}
    cur = sp.pass_set(comp, prov, tier, detail=detail)
    names = sp.name_map()
    fin_all = {}

    def yi(v):
        return None if v is None else round(float(v) / 1e8, 2)

    def row(sym, with_conds=False, with_loss=False):
        x = comp[sym]
        i = sp.month_index(x).get(prov)
        c = detail.get(sym) or {}
        close = float(x["close"].iloc[i]) if i is not None else None
        mtd = None
        if i is not None and i >= 1:
            prev = float(x["close"].iloc[i - 1])
            if prev:
                mtd = close / prev - 1.0
        bias = None
        try:
            e30 = float(x["E30"].iloc[i])
            bias = close / e30 - 1.0 if e30 else None
        except Exception:
            pass
        out = {
            "code": sym,
            "name": names.get(sym, ""),
            "grade": sp.grade_of(c) if c else "-",
            "close": round(close, 3) if close else None,
            "mtd_pct": round(mtd * 100, 2) if mtd is not None else None,
            "bias30_pct": round(bias * 100, 1) if bias is not None else None,
        }
        if with_conds:
            out["conds"] = {k: bool(c.get(k)) for k in sp.CONDS}
        if with_loss:
            f = sp.loss_info(fin_all.get(sym) or {})
            out["loss"] = f["label"] or "-"
            out["loss_prev"] = yi(f.get("prev_np"))
            out["loss_cur"] = yi(f.get("cur_np"))
            out["loss_period"] = f.get("cur_period") or ""
            out["loss_q"] = {k: yi(v) for k, v in (f.get("all") or {}).items()}
        return out

    preview = sorted((s for s in cur if s not in mem),
                     key=lambda s: (sp.grade_of(detail.get(s) or {}) if detail.get(s) else "Z", s))
    drop = sorted(s for s in mem if s not in cur)

    # 亏损列：只给预选名单补财务（缓存命中直接复用，缺的现抓；抓不到不阻塞）
    try:
        fin_all = (sp.fetch_financials(preview) or {}).get("data") or {}
    except Exception as e:
        if not quiet:
            print("财务抓取失败，亏损列可能显示「无数据」：", str(e)[:60])

    # 连续入选周数：本周整份覆盖旧表，只把「上周的次数」留作基线（断周即重置为 1）
    hist = load_hist()
    if do_push_mode:
        hist, hmsg = merge_online(hist)
        if not quiet:
            print("历史：", hmsg)
    now_week = iso_week(as_of.date())
    streaks, prev_weeks, prev, adjacent = compute_streaks(hist, now_week, preview)
    rep = sum(1 for v in streaks.values() if v >= 2)

    payload = {
        "schema": "abc_preview/2",
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "as_of": as_of.strftime("%Y-%m-%d"),
        "week": now_week,
        "prev_week": prev["week"] if adjacent else "",
        "repeat_count": rep,
        "provisional_month": prov,
        "confirmed_month": confirmed,
        "tier": tier,
        "pool_size": len(mem),
        "pass_all": len(cur),
        "preview_count": len(preview),
        "drop_count": len(drop),
        "preview": [dict(row(s, with_conds=True, with_loss=True), streak=streaks.get(s, 1))
                    for s in preview],
        "drop_risk": [row(s) for s in drop[:40]],
        "note": ("预演口径：把 %s 至今未走完的月线临时当一根月线，公式与正式池完全一致；"
                 "%s 收盘确认后才可能正式入池。" % (prov, prov)),
        "disclaimer": ("本表只显示最新一周（每周整份覆盖，不累积历史）；"
                       "「连续」= 连续出现在预选名单的周数，断一周即重新计数。"),
    }
    payload["loss_any"] = sum(1 for r in payload["preview"]
                              if r.get("loss") not in ("-", "无数据", None))
    payload["loss_both"] = sum(1 for r in payload["preview"] if r.get("loss") == "上年+本期")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_bytes(json.dumps(payload, ensure_ascii=False, indent=1).encode("utf-8"))

    hist["schema"] = "abc_preview_hist/1"
    hist["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    hist["weeks"] = (prev_weeks + [{"week": now_week,
                                    "as_of": as_of.strftime("%Y-%m-%d"),
                                    "count": len(preview),
                                    "streaks": streaks}])[-HIST_KEEP:]
    HIST.write_bytes(json.dumps(hist, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))

    if do_push_mode:
        print("推送：", do_push())

    if not quiet:
        print("as_of=%s 临时月=%s 正式月=%s tier=%s" % (as_of.date(), prov, confirmed, tier))
        print("池内 %d 只 ｜ 当前全部通过 %d 只 ｜ 预选新进 %d 只 ｜ 临时掉出 %d 只"
              % (len(mem), len(cur), len(preview), len(drop)))
        print("本周 %s（上周 %s，相邻=%s）｜ 连续入选≥2 周 %d 只 ｜ 历史保留 %d 周"
              % (now_week, prev["week"] if prev else "-", adjacent, rep, len(hist["weeks"])))
        top = sorted(preview, key=lambda s: -streaks.get(s, 1))[:5]
        for s in top:
            if streaks.get(s, 1) >= 2:
                print("   连%d周: %s %s" % (streaks[s], s, names.get(s, "")))
        print("写出 ->", OUT, OUT.stat().st_size, "bytes")
        for r in payload["preview"][:8]:
            print("   %s %-6s %s 今月%+.1f%% 距30月线%+.0f%%"
                  % (r["code"], r["name"][:6], r["grade"],
                     r["mtd_pct"] or 0, r["bias30_pct"] or 0))
    return 0


if __name__ == "__main__":
    sys.exit(main())
