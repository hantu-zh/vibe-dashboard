# -*- coding: utf-8 -*-
"""GitHub Actions runner 数据源连通性探针（模拟盘云端化前置验证）。
逐个测试引擎依赖的 4 个接口，全部 stdlib，输出 PASS/FAIL 摘要。
"""
import json
import ssl
import time
import urllib.request

CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}

RESULTS = []


def get(url, timeout=20, decode="utf-8"):
    t0 = time.time()
    req = urllib.request.Request(url, headers=UA)
    raw = urllib.request.urlopen(req, timeout=timeout, context=CTX).read()
    return raw.decode(decode, "ignore"), round(time.time() - t0, 2)


def check(name, fn):
    try:
        detail = fn()
        RESULTS.append((name, "PASS", detail))
    except Exception as e:
        RESULTS.append((name, "FAIL", "%s: %s" % (type(e).__name__, str(e)[:160])))


def t_sina_kline():
    txt, dt = get("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
                  "CN_MarketData.getKLineData?symbol=sz000158&scale=240&ma=no&datalen=8")
    d = json.loads(txt)
    assert len(d) == 8, "bars=%d" % len(d)
    return "%d bars, last=%s close=%s (%.2fs)" % (len(d), d[-1]["day"], d[-1]["close"], dt)


def t_sina_list():
    txt, dt = get("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
                  "Market_Center.getHQNodeData?page=1&num=100&sort=symbol&asc=1&node=hs_a")
    rows = json.loads(txt)
    assert rows and "symbol" in rows[0], "no symbol field"
    return "page1 %d rows, first=%s nmc=%s (%.2fs)" % (len(rows), rows[0]["symbol"], rows[0].get("nmc"), dt)


def t_sina_index():
    txt, dt = get("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
                  "CN_MarketData.getKLineData?symbol=sh000001&scale=240&ma=no&datalen=5")
    d = json.loads(txt)
    assert len(d) == 5, "bars=%d" % len(d)
    return "index %d bars, last=%s vol=%s (%.2fs)" % (len(d), d[-1]["day"], d[-1]["volume"], dt)


def t_tencent_qt():
    txt, dt = get("https://qt.gtimg.cn/q=sz000158,sh600000", decode="gbk")
    assert 'v_sz000158="' in txt and 'v_sh600000="' in txt, "missing vars"
    return "2 quotes ok, sample len=%d (%.2fs)" % (len(txt), dt)


def t_sina_batch_speed():
    """估算全市场拉取耗时：5 票 × datalen=40 并发测速。"""
    from concurrent.futures import ThreadPoolExecutor
    codes = ["sz000158", "sh600000", "sz000001", "sh601398", "sz300750"]
    def one(c):
        txt, _ = get("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
                     "CN_MarketData.getKLineData?symbol=%s&scale=240&ma=no&datalen=40" % c)
        return len(json.loads(txt))
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=8) as ex:
        ns = list(ex.map(one, codes))
    el = time.time() - t0
    assert all(n == 40 for n in ns), "bars=%s" % ns
    est = el / len(codes) * 5223 / 60.0
    return "5 stocks %.2fs → 全市场5223只约 %.1f 分钟 (%.2fs/票)" % (el, est, el / len(codes))


check("新浪个股日K", t_sina_kline)
check("新浪全市场快照(universe)", t_sina_list)
check("新浪上证指数日K", t_sina_index)
check("腾讯实时报价", t_tencent_qt)
check("新浪批量速度估算", t_sina_batch_speed)

print("=" * 62)
for name, st, detail in RESULTS:
    print("[%s] %s | %s" % (st, name, detail))
npass = sum(1 for _, s, _ in RESULTS if s == "PASS")
print("=" * 62)
print("SUMMARY: %d/%d PASS" % (npass, len(RESULTS)))
with open(os.environ.get("GITHUB_OUTPUT", "/dev/null"), "a") as f:
    pass
if npass < len(RESULTS):
    import sys
    sys.exit(1)   # 让 step 失败，便于日志定位，但不阻塞其他 step
