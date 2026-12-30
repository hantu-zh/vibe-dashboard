# -*- coding: utf-8 -*-
"""ETF 交易台快照生成器：批量抓 IOPV/折溢价 -> 算折溢价 -> 生成 etf-desk-data.json。
数据源：东财 push2 ulist.np/get 单次批量（f2 现价 / f402 折溢价率 / f71 IOPV），
主域名失败自动切 push2delay；两者均未达标时回落腾讯 qt.gtimg.cn 批量行情（字段 3 现价 / 78 IOPV）。
避免逐只多次请求触发东财 TLS 重置/IP 限流；失败时不覆盖上一版有效 JSON；
--force 允许低覆盖率写出（用于首次搭链路/测试）。
"""
import argparse
import json
import os
import random
import re
import shutil
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.abspath(__file__))
HTML = os.path.join(ROOT, "etf-desk.html")
OUT = os.path.join(ROOT, "etf-desk-data.json")
BAK_DIR = os.path.join(ROOT, "_sync", "snapshots")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36",
      "Referer": "https://quote.eastmoney.com/"}
TZ = timezone(timedelta(hours=8))
MIN_OK = 10          # 至少成功 10 只才算有效抓取
MIN_RATE = 0.60      # 覆盖率 >= 60% 才算有效抓取
RETRIES = 3

# vibe-dashboard 线上 JSON -> 本地同源镜像（预览面板 CSP connect-src 只放行同源，直连 github.io 会被拦）
MIRROR_BASE = "https://hantu-zh.github.io/vibe-dashboard/"
MIRRORS = [
    ("etf-desk-veto.json", "etf_veto_comment.json", "VETO 三层仲裁"),
    ("etf-desk-signal.json", "etf/data/signal.json", "核心池净申赎信号"),
    ("etf-desk-pulse.json", "etf/data/snapshot.json", "份额与成交快照"),
    ("etf-desk-chan.json", "chan_overlay.json", "日线缠论中枢"),
]


def refresh_mirrors():
    """拉取 4 份 vibe-dashboard JSON 写成本地镜像；校验失败/网络失败则保留旧镜像不覆盖。"""
    ok_n = 0
    for name, remote, label in MIRRORS:
        dst = os.path.join(ROOT, name)
        url = MIRROR_BASE + remote + "?t=" + str(int(time.time()))
        done = False
        for attempt in range(2):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": UA["User-Agent"]})
                with urllib.request.urlopen(req, timeout=20) as r:
                    raw = r.read()
                data = json.loads(raw.decode("utf-8", "replace"))
                if not isinstance(data, dict) or not data:
                    raise ValueError("空对象或非对象 JSON")
                tmp = dst + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
                os.replace(tmp, dst)
                print("MIRROR %-22s <- %-26s %d KB  %s" % (name, remote, len(raw) // 1024, label))
                ok_n += 1
                done = True
                break
            except Exception as e:
                err = type(e).__name__ + ": " + str(e)[:70]
                time.sleep(0.6)
        if not done:
            print("MIRROR FAIL %s (%s) -> 保留旧镜像：%s" % (name, label, err))
    print("MIRROR: %d/%d 刷新成功" % (ok_n, len(MIRRORS)))
    return ok_n


def parse_html_snapshot():
    txt = open(HTML, encoding="utf-8").read()
    snap_time = re.search(r'(?:const|let)\s+SNAP_TIME\s*=\s*"([^"]+)"', txt).group(1)
    snap_date = re.search(r'(?:const|let)\s+SNAP_DATE\s*=\s*"([^"]+)"', txt).group(1)
    block = re.search(r'const UNIVERSE\s*=\s*\[([\s\S]*?)\n\];', txt).group(1)
    items = []
    for m in re.finditer(r'\{code:"(\d{6})",\s*mkt:"(sh|sz)",\s*name:"([^"]+)",\s*group:"(\w+)",\s*kind:"(\w+)",\s*idx:"([^"]*)",\s*t0:(true|false),\s*premium:([^,}]+)', block):
        code, mkt, name, group, kind, idx, t0, prem = m.groups()
        p = None if prem.strip() == "null" else float(prem)
        items.append({"code": code, "mkt": mkt, "name": name, "group": group,
                      "kind": kind, "idx": idx, "t0": t0 == "true", "basePremium": p})
    return snap_time, snap_date, items


BATCH_HOSTS = ["push2.eastmoney.com", "push2delay.eastmoney.com"]
BATCH_FIELDS = "f12,f13,f14,f2,f71,f402"
TENCENT_HOST = "qt.gtimg.cn"
EM_SOURCE = "东方财富 push2 ulist.np/get（f2 现价 / f402 折溢价 / f71 IOPV）"
TENCENT_SOURCE = "腾讯 qt.gtimg.cn（字段 3 现价 / 78 IOPV，东财兜底）"


def fetch_tencent(items):
    """第三源兜底：腾讯 qt.gtimg.cn 一次批量取现价与 IOPV，口径与东财 f71 一致。"""
    syms = ",".join(it["mkt"] + it["code"] for it in items)
    err = "IOPV 未提供"
    for attempt in range(RETRIES):
        try:
            url = ("https://" + TENCENT_HOST + "/q=" + syms
                   + "&r=" + str(int(time.time() * 1000)))
            req = urllib.request.Request(url, headers={"User-Agent": UA["User-Agent"]})
            with urllib.request.urlopen(req, timeout=10) as r:
                text = r.read().decode("gbk", "replace")
            by_code = {}
            for line in text.strip().split("\n"):
                if '="' not in line:
                    continue
                key, val = line.split('="', 1)
                by_code[key.replace("v_", "").strip()[2:]] = val.rstrip('";').split("~")
            results, bad = [], []
            for it in items:
                f = by_code.get(it["code"]) or []
                try:
                    price = float(f[3]) if len(f) > 3 and f[3] else None
                    iopv = float(f[78]) if len(f) > 78 and f[78] else None
                except ValueError:
                    price = iopv = None
                if price and price > 0 and iopv and iopv > 0 and 0.2 < price / iopv < 5:
                    results.append({"ok": True, "code": it["code"], "name": f[1] or it["name"],
                                    "price": price, "iopv": round(iopv, 4),
                                    "premium": round((price / iopv - 1) * 100, 2)})
                else:
                    bad.append({"ok": False, "code": it["code"], "name": it["name"], "error": "IOPV 未提供"})
            if len(results) >= MIN_OK and len(results) / len(items) >= MIN_RATE:
                print("TENCENT %s: %d/%d 达标（东财兜底）" % (TENCENT_HOST, len(results), len(items)))
                return results + bad
            err = "批量覆盖率不足 %d/%d" % (len(results), len(items))
        except Exception as e:
            err = type(e).__name__ + ": " + str(e)[:80]
        if attempt < RETRIES - 1:
            time.sleep(0.6 * (attempt + 1) + random.random() * 0.3)
    print("TENCENT FAIL %s: %s" % (TENCENT_HOST, err))
    return []


def fetch_all(items):
    """一次批量请求取回全部 UNIVERSE 的现价/IOPV/折溢价；东财双域名失败后切腾讯源。返回 (results, source)。"""
    secids = ",".join(("1." if it["mkt"] == "sh" else "0.") + it["code"] for it in items)
    err = "IOPV 未提供"
    for host in BATCH_HOSTS:
        for attempt in range(RETRIES):
            url = ("https://" + host + "/api/qt/ulist.np/get?fltt=2&secids=" + secids
                   + "&fields=" + BATCH_FIELDS + "&r=" + str(int(time.time() * 1000))
                   + str(random.randint(100, 999)))
            try:
                req = urllib.request.Request(url, headers=UA)
                with urllib.request.urlopen(req, timeout=10) as r:
                    d = json.loads(r.read().decode("utf-8", "replace"))
                diff = ((d.get("data") or {}).get("diff") or [])
                rows = diff.values() if isinstance(diff, dict) else diff
                by_code = {str(row.get("f12")): row for row in rows if row.get("f12")}
                results, bad = [], []
                for it in items:
                    row = by_code.get(it["code"]) or {}
                    price, iopv, f402 = row.get("f2"), row.get("f71"), row.get("f402")
                    prem = None
                    if isinstance(f402, (int, float)):
                        prem = round(-f402, 2)  # f402 = (净值-现价)/净值*100，负值代表溢价
                        iopv = round(price / (1 + prem / 100), 4) if isinstance(price, (int, float)) and price > 0 and prem > -100 else None
                    elif isinstance(price, (int, float)) and isinstance(iopv, (int, float)) and iopv > 0:
                        prem = round((price / iopv - 1) * 100, 2)
                    if isinstance(price, (int, float)) and price > 0 and prem is not None and isinstance(iopv, (int, float)) and iopv > 0:
                        results.append({"ok": True, "code": it["code"], "name": row.get("f14") or it["name"],
                                        "price": price, "iopv": iopv, "premium": prem})
                    else:
                        bad.append({"ok": False, "code": it["code"], "name": it["name"], "error": "IOPV 未提供"})
                if len(results) >= MIN_OK and len(results) / len(items) >= MIN_RATE:
                    if bad:
                        print("BATCH %s: %d/%d 达标，跳过 %d 只（%s）" % (
                            host, len(results), len(items), len(bad), ",".join(b["code"] for b in bad[:5])))
                    return results + bad, EM_SOURCE
                err = "批量覆盖率不足 %d/%d" % (len(results), len(items))
            except Exception as e:
                err = type(e).__name__ + ": " + str(e)[:80]
            if attempt < RETRIES - 1:
                time.sleep(0.6 * (attempt + 1) + random.random() * 0.3)
        print("BATCH FAIL %s: %s" % (host, err))
    fallback = fetch_tencent(items)
    if fallback:
        return fallback, TENCENT_SOURCE
    return [{"ok": False, "code": it["code"], "name": it["name"], "error": err} for it in items], EM_SOURCE + " / " + TENCENT_SOURCE


def build_alerts(premiums, items, manual_rows, source=""):
    src_tag = "腾讯 qt.gtimg.cn" if "腾讯" in source else "东财 f43/f71"
    name_map = {it["code"]: it["name"] for it in items}
    covered = set()
    for a in manual_rows:
        covered.update(re.findall(r"\d{6}", a.get("data", "")))
    rows = []
    high = sorted([(c, p) for c, p in premiums.items() if p is not None and p > 5 and c not in covered], key=lambda x: -x[1])
    for code, p in high:
        rows.append({"lvl": "red", "tag": "禁买", "code": code, "name": name_map.get(code, code),
                     "data": "实时 IOPV 折溢价 +%.2f%%（%s，快照）" % (p, src_tag),
                     "meaning": "买入即先付 %.0f%% 稀缺价 + 溢价收敛风险" % p})
    watch = sorted([(c, p) for c, p in premiums.items() if p is not None and 3 < p <= 5 and c not in covered], key=lambda x: -x[1])
    for code, p in watch:
        rows.append({"lvl": "amber", "tag": "暂不追高", "code": code, "name": name_map.get(code, code),
                     "data": "实时 IOPV 折溢价 +%.2f%%（>3%% 关注区）" % p,
                     "meaning": "溢价已偏高，暂不追高"})
    rows.extend(manual_rows)
    return rows


def read_prev():
    if not os.path.exists(OUT):
        return None
    try:
        return json.load(open(OUT, encoding="utf-8"))
    except Exception:
        return None


def compute_changes(prev, premiums, items):
    if not prev:
        return ["首次生成外置快照（基线来自 etf-desk.html 内嵌快照）"]
    old = prev.get("premiums") or {}
    name_map = {it["code"]: it["name"] for it in items}
    out = []
    old_ban = {c for c, p in old.items() if p is not None and p > 5}
    new_ban = {c for c, p in premiums.items() if p is not None and p > 5}
    for c in sorted(new_ban - old_ban):
        out.append("新增高溢价禁买：%s %s（+%.2f%%）" % (c, name_map.get(c, ""), premiums[c]))
    for c in sorted(old_ban - new_ban):
        out.append("解除高溢价禁买：%s %s（现 %s）" % (c, name_map.get(c, ""),
                   ("%+.2f%%" % premiums[c]) if premiums.get(c) is not None else "无数据"))
    for c in sorted(set(old) | set(premiums)):
        a, b = old.get(c), premiums.get(c)
        if a is None or b is None:
            continue
        if (a <= 3 < b) or (a > 3 >= b):
            out.append("溢价跨 3%% 线：%s %s（%+.2f%% → %+.2f%%）" % (c, name_map.get(c, ""), a, b))
    old_codes = set((prev.get("universe") or {}).keys()) or set(old.keys())
    new_codes = {it["code"] for it in items}
    if old_codes - new_codes:
        out.append("白名单待人工确认移除：" + "、".join(sorted(old_codes - new_codes)))
    if new_codes - old_codes:
        out.append("白名单待人工确认新增：" + "、".join(sorted(new_codes - old_codes)))
    return out or ["折溢价与禁买名单无阈值变化"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="允许低覆盖率写出（仅用于首次搭链路）")
    args = ap.parse_args()
    refresh_mirrors()
    snap_time, snap_date, items = parse_html_snapshot()
    if len(items) < 20:
        print("ERR: 解析 UNIVERSE 失败，仅得 %d 只" % len(items))
        return 2
    print("UNIVERSE: %d 只，内嵌基线 %s" % (len(items), snap_time))
    results, source = fetch_all(items)
    ok = [r for r in results if r["ok"]]
    rate = len(ok) / len(items)
    print("IOPV 批量抓取：%d/%d (%.0f%%) [%s]" % (len(ok), len(items), rate * 100, source))
    if results and len(ok) < MIN_OK or rate < MIN_RATE:
        print("WARN: 未达有效阈值（>=%d 只且 >=%.0f%%）" % (MIN_OK, MIN_RATE * 100))
        for r in results:
            if not r["ok"]:
                print("  FAIL", r["code"], r["error"])
                break
        if not args.force:
            print("STOP: 保留上一版 etf-desk-data.json，不覆盖")
            return 1
        print("FORCE: 按要求写出不完整快照，并在 JSON 中标注 incomplete=true")

    prev = read_prev()
    premiums = {it["code"]: it["basePremium"] for it in items}
    iopv = {}
    for r in ok:
        premiums[r["code"]] = r["premium"]
        iopv[r["code"]] = r["iopv"]
    stale = sorted(set(premiums) - {r["code"] for r in ok})

    now = datetime.now(TZ)
    version = now.strftime("%Y%m%d.%H%M")
    data_date = now.strftime("%Y-%m-%d")
    changes = compute_changes(prev, premiums, items)
    changes.append("本次 IOPV 抓取 %d/%d 只%s" % (len(ok), len(items), "（不完整，沿用旧值/基线）" if stale else ""))

    prev_alerts = (prev or {}).get("alerts") or []
    manual = [a for a in prev_alerts if a.get("lvl") == "amber" and "临停" in (a.get("name") or "")]
    if not manual:
        manual = [{
            "lvl": "amber", "tag": "事件", "code": "16 只", "name": "跨境 ETF 集体临停",
            "data": "12-23 开市起停牌至 10:30（国泰、博时、富国等公告），含 513100 / 513110 / 513390 / 513500 / 513870 / 159941 等",
            "meaning": "公告类快照需人工核对基金公司/交易所原文，不随 IOPV 自动刷新"
        }]
    alerts = build_alerts(premiums, items, manual, source)

    payload = {
        "version": version,
        "updatedAt": now.strftime("%Y-%m-%d %H:%M:%S"),
        "snapDate": data_date,
        "snapTime": data_date + " 收盘",
        "snapNoteTime": data_date + " 收盘",
        "source": source,
        "coverage": {"ok": len(ok), "total": len(items), "rate": round(rate, 3)},
        "incomplete": bool(stale),
        "staleCodes": stale,
        "premiums": premiums,
        "iopv": iopv,
        "alerts": alerts,
        "universe": {it["code"]: {"name": it["name"], "group": it["group"], "mkt": it["mkt"]} for it in items},
        "changes": changes,
        "prevVersion": (prev or {}).get("version")
    }
    os.makedirs(BAK_DIR, exist_ok=True)
    if prev:
        shutil.copy2(OUT, os.path.join(BAK_DIR, "etf-desk-data-%s.json" % (prev.get("version") or "prev")))
        baks = sorted(os.listdir(BAK_DIR))
        for f in baks[:-10]:
            try:
                os.remove(os.path.join(BAK_DIR, f))
            except OSError:
                pass
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
    os.replace(tmp, OUT)
    print("WROTE", OUT, "version", version, "incomplete", payload["incomplete"])
    for c in changes:
        print("  -", c)
    return 0


if __name__ == "__main__":
    sys.exit(main())
