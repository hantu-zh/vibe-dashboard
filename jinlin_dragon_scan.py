# -*- coding: utf-8 -*-
"""金鳞化龙 · 平台突破每日全A扫描

模型（严格版，2026-11-28 全A 4年回测验证）：
  平台（t-1 及之前）：60日收盘振幅<=45% / MA250走平(20日变化<=4%) /
    股价距MA250 ±18% / 量能沉寂(5日均量<=60日均量*1.5)
  突破日：涨幅>=3% 且 量>=5日均量*2 且（创60日收盘新高 或 上穿"上边线"）
  上边线 = 最近一次30日KDJ D<10 当日高点（因果版，无未来函数）
  精品 = 突破日因果CYQ获利比例 >= 95%（上方无套牢盘）

输出 jinlin_dragon.json：最近 5 个交易日信号，按日分组（premium 精品 / watch 候选）。
全部判定只用当日及之前数据，无前视偏差。
"""
import sys, os, json, ssl, time, datetime, urllib.request, random
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from signal_meta import stamp  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_JSON = os.path.join(HERE, 'jinlin_dragon.json')

# ── 模型参数（与回测严格版一致，勿随意改动）─────────────────────────
PLAT_DAYS = 60
QUIET = 1.5      # 量沉寂上限（回测验证 1.5 可抓到燕达技术型温和放量）
AMP = 0.45
BAND = 0.18
MA_SLOPE = 0.04
BRK_PCT = 0.03
BRK_VR = 2.0
PREMIUM_WIN = 95.0   # 获利比例 >= 95% 为精品
WINDOW_DAYS = 5      # 保留最近 5 个交易日
MCAP_MAX = 150e8     # 流通市值上限（回测验证：排除大盘蓝筹的慢牛假信号）
WORKERS = 5          # 并发降到 5：12 并发批量拉东财会被 WAF 限流（实测 3738/4057 失败）

KLINE_BEG = '20221101'
# 候选池数据源：仓库内 all_a.json（稳定代码清单）+ 腾讯 qt.gtimg.cn 批量报价（流通市值）。
# 东财 clist(push2) 在 CI 出口 IP 上频繁 502/整体不可达，已弃用；腾讯批量报价全A约23秒。
UNIVERSE_JSON = os.path.join(HERE, 'abc_pool_engine', 'data', 'all_a.json')
REQ_HEADERS = {'User-Agent': 'Mozilla/5.0', 'Referer': 'https://quote.eastmoney.com/'}
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE


def http_json(url, tries=4, timeout=15):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=REQ_HEADERS)
            with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
                return json.loads(r.read().decode('utf-8-sig'))
        except Exception as e:
            last = e
            time.sleep(0.5 * (i + 1) + random.random())
    raise RuntimeError('http fail %s: %s' % (url[:80], last))


def http_text(url, tries=3, timeout=20, decode='gbk'):
    """拉取文本（腾讯报价为 GBK 编码），失败重试 + 退避。"""
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=REQ_HEADERS)
            with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
                return r.read().decode(decode, 'replace')
        except Exception as e:
            last = e
            time.sleep(0.5 * (i + 1) + random.random())
    raise RuntimeError('http_text fail %s: %s' % (url[:80], last))


def fetch_stock_list(market='all'):
    """全A候选池（沪深主板/创业板/科创板，已排除北交所），剔除ST/退市、市值过滤。

    数据源：仓库内 all_a.json（离线代码清单，稳定）+ 腾讯 qt.gtimg.cn 批量报价
    （f44=流通市值/亿元，f1=名称）。东财 push2 clist 在 CI 出口 IP 上整体 502，弃用。

    market: all=全A / sh=沪市(6开头,含科创板) / sz=深市(0/3开头,含创业板)。
    """
    if not os.path.exists(UNIVERSE_JSON):
        raise RuntimeError('缺少全A代码清单 %s' % UNIVERSE_JSON)
    with open(UNIVERSE_JSON, encoding='utf-8') as f:
        universe = json.load(f)
    # 只保留沪深（排除北交所 bj），代码必须为 6 位
    entries = []
    for x in universe:
        if not isinstance(x, dict):
            continue
        sym = str(x.get('symbol', ''))
        code = str(x.get('code', ''))
        if sym[:2] not in ('sh', 'sz') or len(code) != 6:
            continue
        mkt = '1' if sym[:2] == 'sh' else '0'
        if market == 'sh' and mkt != '1':
            continue
        if market == 'sz' and mkt != '0':
            continue
        entries.append({'sym': sym, 'code': code, 'mkt': mkt})

    # 腾讯批量报价（每批 80 只），f1=名称 f44=流通市值(亿元)
    quotes = {}
    for i in range(0, len(entries), 80):
        chunk = entries[i:i + 80]
        url = 'https://qt.gtimg.cn/q=' + ','.join(e['sym'] for e in chunk)
        try:
            txt = http_text(url)
        except Exception:
            continue
        for line in txt.splitlines():
            if '="' not in line:
                continue
            sym = line.split('=')[0].replace('v_', '').strip()
            f = line.split('="', 1)[1].rstrip('";').split('~')
            if len(f) > 44:
                quotes[sym] = f

    stocks = []
    for e in entries:
        f = quotes.get(e['sym'])
        if not f:
            continue
        name = f[1]
        if 'ST' in name.upper() or '退' in name:
            continue
        try:
            mcap_yi = float(f[44])   # 流通市值（亿元）
        except (ValueError, TypeError):
            continue
        if mcap_yi <= 0 or mcap_yi * 1e8 > MCAP_MAX:
            continue
        stocks.append({'code': e['code'], 'name': name,
                       'mcap': mcap_yi * 1e8, 'mkt': e['mkt']})
    return stocks


def fetch_kline_em(mkt, code, tries=2, timeout=8):
    """东财前复权日线，含换手率(f61)。只给命中的少数信号股补拉，不做全市场请求。"""
    url = ('https://push2his.eastmoney.com/api/qt/stock/kline/get?secid=%s.%s'
           '&fields1=f1,f2,f3&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61'
           '&klt=101&fqt=1&beg=%s&end=20500101' % (mkt, code, KLINE_BEG))
    j = http_json(url, tries=tries, timeout=timeout)
    kl = (j.get('data') or {}).get('klines') or []
    rows = []
    for line in kl:
        p = line.split(',')
        # date, open, close, high, low, volume, turnover%(f61)
        try:
            rows.append((p[0], float(p[1]), float(p[2]), float(p[3]),
                         float(p[4]), float(p[5]), float(p[10])))
        except (ValueError, IndexError):
            continue
    return rows


def fetch_kline(mkt, code):
    """全市场筛选走腾讯前复权日线（双域名 + 退避），返回 (rows, need_turnover)。

    腾讯 qfqday 无换手率字段，用 None 占位；真正的换手率只对少数信号股
    在 main() 里回东财补拉，避免 4000+ 次请求触发东财 WAF。
    """
    sym = ('sh' if mkt == '1' else 'sz') + code
    last = None
    for i in range(4):
        host = 'ifzq.gtimg.cn' if i % 2 == 0 else 'web.ifzq.gtimg.cn'
        url = ('https://%s/appstock/app/fqkline/get?param=%s,day,,,600,qfq'
               % (host, sym))
        try:
            j = http_json(url, tries=1, timeout=10)
            d = (j.get('data') or {}).get(sym) or {}
            kl = d.get('qfqday') or d.get('day') or []
            rows = []
            for x in kl:
                try:
                    rows.append((x[0], float(x[1]), float(x[2]), float(x[3]),
                                 float(x[4]), float(x[5]), None))
                except (ValueError, IndexError, TypeError):
                    continue
            if len(rows) >= 300:
                return rows
            last = 'bars=%d' % len(rows)
        except Exception as e:
            last = e
        time.sleep(0.8 * (i + 1) + random.random())
    raise RuntimeError('腾讯K线失败 %s: %s' % (sym, last))


# ── 因果引擎（与回测 platform_engine.py 逐算法一致）────────────────────

def sma(vals, w):
    out = [None] * len(vals)
    s = 0.0
    for i, v in enumerate(vals):
        s += v
        if i >= w:
            s -= vals[i - w]
        if i >= w - 1:
            out[i] = s / w
    return out


def kdj_d(rows, n=30):
    N = len(rows)
    D = [None] * N
    k_prev = d_prev = None
    for i in range(N):
        lo = min(r[4] for r in rows[max(0, i - n + 1):i + 1])
        hi = max(r[3] for r in rows[max(0, i - n + 1):i + 1])
        rsv = (rows[i][2] - lo) / (hi - lo) * 100 if hi > lo else 50.0
        k = (1 * rsv + 2 * k_prev) / 3 if k_prev is not None else rsv
        d = (1 * k + 2 * d_prev) / 3 if d_prev is not None else k
        D[i] = d
        k_prev, d_prev = k, d
    return D


def upper_line(rows, t, kd, n=30, oversold=10.0):
    for j in range(t - 1, -1, -1):
        if kd[j] is not None and kd[j] < oversold:
            return rows[j][3]
    return None


def cyq_winner(rows, t, lookback=250, bins=150):
    """因果CYQ获利比例（当前价以下筹码占比）。"""
    start = max(0, t - lookback + 1)
    seg = rows[start:t + 1]
    if any(r[6] is None for r in seg):
        return None   # 换手率缺失，CYQ 不可判定，不猜测数据
    lo = min(r[4] for r in seg)
    hi = max(r[3] for r in seg)
    if hi <= lo:
        return None
    step = (hi - lo) / bins
    grid = [0.0] * (bins + 1)

    def bin_of(p):
        if p < lo or p >= hi:
            return None
        return min(bins - 1, int((p - lo) / step))

    for r in seg:
        rt = max(0.001, min(0.99, r[6] / 100.0))
        for i in range(bins + 1):
            grid[i] *= (1 - rt)
        avg_p = (r[3] + r[4] + 2 * r[2]) / 4.0
        b = bin_of(avg_p)
        if b is not None:
            grid[b] += rt
    total = sum(grid)
    if total <= 0:
        return None
    cb = bin_of(seg[-1][2])
    below = sum(grid[:cb + 1]) if cb is not None else 0.0
    return below / total * 100.0


def scan_breakouts(rows):
    """返回突破日候选列表 [dict(t, nh, cu)]。因果筛选，与回测一致。"""
    n = len(rows)
    if n < 300:
        return []
    close = [r[2] for r in rows]
    vol = [r[5] for r in rows]
    ma250 = sma(close, 250)
    vma5 = sma(vol, 5)
    vma60 = sma(vol, 60)
    kd = kdj_d(rows)
    out = []
    for t in range(260, n):
        j = t - 1
        if ma250[j] is None or ma250[j - 20] is None:
            continue
        win = close[j - PLAT_DAYS + 1:j + 1]
        mn, mx = min(win), max(win)
        if mn <= 0 or (mx / mn - 1) > AMP:
            continue
        if abs(ma250[j] / ma250[j - 20] - 1) > MA_SLOPE:
            continue
        if not (ma250[j] * (1 - BAND) < close[j] < ma250[j] * (1 + BAND)):
            continue
        if vma5[j] is None or vma60[j] is None or vma5[j] > vma60[j] * QUIET:
            continue
        pct = close[t] / close[t - 1] - 1
        if pct < BRK_PCT:
            continue
        if vma5[t - 1] is None or vol[t] < vma5[t - 1] * BRK_VR:
            continue
        nh = close[t] > max(close[j - PLAT_DAYS + 1:j + 1])
        upper = upper_line(rows, t, kd)
        cu = upper is not None and close[t] > upper and close[j] <= upper
        if nh or cu:
            out.append({'t': t, 'nh': nh, 'cu': cu, 'upper': upper})
    return out


def scan_one(stock):
    """返回 (res, rows, need_turnover)。res 为突破日候选列表。"""
    rows = fetch_kline(stock['mkt'], stock['code'])
    res = scan_breakouts(rows)
    out = []
    for s in res:
        t = s['t']
        r = rows[t]
        out.append({'t': t, 'nh': s['nh'], 'cu': s['cu'], 'date': r[0],
                    'price': r[2],
                    'pct': (r[2] / rows[t - 1][2] - 1) * 100.0})
    return out, rows, any(r[6] is None for r in rows)


def main(workers=WORKERS, market='all'):
    t0 = time.time()
    stocks = fetch_stock_list(market)
    print('[jinlin][%s] 候选池 %d 只（剔除ST/北交所/市值>150亿）'
          % (market, len(stocks)), flush=True)
    # 分片后单市场约 1700(沪)/2300(深) 只，阈值降到 800 仍能有效识别数据源故障
    min_pool = 800 if market != 'all' else 1000
    if len(stocks) < min_pool:
        raise RuntimeError('候选池异常偏少(%d<%d)，疑似数据源故障，拒绝产出'
                           % (len(stocks), min_pool))

    all_last_dates = []
    fail = 0
    signals = []   # (date, rec_dict, need_profit bool)
    done = 0
    # 换手率补拉熔断：东财 push2his 在 CI 出口 IP 上整体不可达，
    # 首次失败后不再逐只重试（否则数百信号股 × 每次退避会拖垮 job）。
    em_turnover_ok = [True]

    def work(st):
        return st, scan_one(st)

    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(work, st): st for st in stocks}
        for fut in as_completed(futs):
            done += 1
            if done % 400 == 0:
                print('[jinlin] 已扫 %d/%d 失败%d' % (done, len(stocks), fail), flush=True)
            try:
                st, r = fut.result()
                res, rows, need_turnover = r
                all_last_dates.append(rows[-1][0])
            except Exception:
                fail += 1
                continue
            if res:
                if need_turnover and em_turnover_ok[0]:
                    # 腾讯 K 线无换手率：回东财补拉算 CYQ 精品分级。
                    # 东财在 CI 整体不可达时首次即熔断，绝不编造换手率；
                    # 熔断后全部信号归 watch（信号本身不丢，只是无 premium 分级）。
                    try:
                        em_rows = fetch_kline_em(st['mkt'], st['code'], tries=2, timeout=8)
                        em_map = {x[0]: x[6] for x in em_rows}
                        rows = [x[:6] + (em_map.get(x[0]),) for x in rows]
                        need_turnover = any(x[6] is None for x in rows)
                    except Exception as e:
                        em_turnover_ok[0] = False
                        print('[jinlin] 换手率补拉失败 %s，已熔断后续补拉：%s'
                              % (st['code'], str(e)[:80]), flush=True)
                vma5 = sma([x[5] for x in rows], 5)
                for x in res:
                    t = x['t']
                    vr = rows[t][5] / vma5[t - 1] if vma5[t - 1] else None
                    types = []
                    if x['nh']:
                        types.append('新高')
                    if x['cu']:
                        types.append('上边线')
                    rec = {
                        'code': st['code'], 'name': st['name'],
                        'date': x['date'], 'type': '+'.join(types),
                        'price': round(x['price'], 2),
                        'pct': round(x['pct'], 2),
                        'vol_ratio': round(vr, 2) if vr else None,
                        'mcap_yi': round(st['mcap'] / 1e8, 1),
                    }
                    signals.append((x['date'], rec, t, rows))

    if done == 0 or fail > done * 0.4:
        raise RuntimeError('K线拉取失败率过高 (done=%d fail=%d)，拒绝产出' % (done, fail))

    # 交易日历：取出现频次最高的"末交易日"作为 asof（剔除长期停牌股干扰）
    from collections import Counter
    cnt = Counter(all_last_dates)
    asof = cnt.most_common(1)[0][0]
    # 窗口：asof 之前（含）的全部出现日期取最近 5 个
    all_dates = set()
    for d, _, _, _ in signals:
        all_dates.add(d)
    all_dates.add(asof)
    window = sorted(all_dates)[-WINDOW_DAYS:]
    window_set = set(window)

    out_signals = []
    for d, rec, t, rows in signals:
        if d not in window_set:
            continue
        win = cyq_winner(rows, t)
        rec['group'] = 'premium' if (win is not None and win >= PREMIUM_WIN) else 'watch'
        if rec['group'] == 'premium':
            rec['profit_pct'] = round(win, 1)
        out_signals.append(rec)

    days = []
    for d in sorted(window, reverse=True):
        sigs = [r for r in out_signals if r['date'] == d]
        sigs.sort(key=lambda r: (0 if r['group'] == 'premium' else 1, r['code']))
        days.append({'date': d, 'premium': [r for r in sigs if r['group'] == 'premium'],
                     'watch': [r for r in sigs if r['group'] == 'watch']})

    data = stamp({'days': days}, source='eastmoney', asof=asof)
    out_path = OUT_JSON if market == 'all' else os.path.join(
        HERE, 'jinlin_dragon_%s.json' % market)
    with open(out_path, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    n_p = sum(len(d['premium']) for d in days)
    n_w = sum(len(d['watch']) for d in days)
    print('[jinlin][%s] 完成 asof=%s 精品%d 候选%d 用时%.0fs -> %s'
          % (market, asof, n_p, n_w, time.time() - t0, out_path), flush=True)


def merge_shards():
    """合并沪/深两路分片为最终 jinlin_dragon.json。

    两路各自算出 asof 与最近 WINDOW_DAYS 个交易日，这里按日期合并
    premium/watch，再按 code 排序、取最近 WINDOW_DAYS 天，重新 stamp。
    """
    shards = []
    for mk in ('sh', 'sz'):
        p = os.path.join(HERE, 'jinlin_dragon_%s.json' % mk)
        if not os.path.exists(p):
            raise RuntimeError('缺少分片 %s，拒绝合并' % p)
        with open(p, encoding='utf-8') as f:
            shards.append(json.load(f))
    asofs = [s.get('_meta', {}).get('asof') for s in shards]
    valid_asofs = [a for a in asofs if a]
    # 非交易日两路都是空分片(asof='')，此时取空串，不能让 max() 抛异常
    asof = max(valid_asofs) if valid_asofs else ''
    if len(set(a for a in asofs if a)) > 1:
        print('[jinlin][merge] 警告：两路 asof 不一致 %s，取最新 %s'
              % (asofs, asof), flush=True)

    by_date = {}
    for s in shards:
        for day in s.get('days', []):
            d = day['date']
            bucket = by_date.setdefault(d, {'premium': [], 'watch': []})
            bucket['premium'].extend(day.get('premium') or [])
            bucket['watch'].extend(day.get('watch') or [])

    days = []
    for d in sorted(by_date, reverse=True)[:WINDOW_DAYS]:
        b = by_date[d]
        prem = sorted(b['premium'], key=lambda r: r.get('code', ''))
        watch = sorted(b['watch'], key=lambda r: r.get('code', ''))
        days.append({'date': d, 'premium': prem, 'watch': watch})

    data = stamp({'days': days}, source='eastmoney', asof=asof)
    with open(OUT_JSON, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    n_p = sum(len(d['premium']) for d in days)
    n_w = sum(len(d['watch']) for d in days)
    print('[jinlin][merge] 完成 asof=%s 天数%d 精品%d 候选%d -> %s'
          % (asof, len(days), n_p, n_w, OUT_JSON), flush=True)


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=WORKERS,
                    help='并发数（默认5；东财/腾讯批量抓取过高并发会被 WAF 限流）')
    ap.add_argument('--market', choices=['all', 'sh', 'sz'], default='all',
                    help='扫描市场：all=全A / sh=沪市 / sz=深市（分片并行用）')
    ap.add_argument('--merge', action='store_true',
                    help='合并 sh/sz 两路分片为 jinlin_dragon.json')
    args = ap.parse_args()
    if args.merge:
        merge_shards()
    else:
        # 上限放宽到 20：K线源已是腾讯（无 WAF），高并发缩短凌晨抓取时间
        main(workers=max(1, min(args.workers, 20)), market=args.market)

