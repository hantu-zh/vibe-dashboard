# -*- coding: utf-8 -*-
"""逆推选股·每日重算（GitHub Actions / 本地均可跑）

从线上股票池（king/abc_pool.json + jinlin_dragon.json）取标的，
腾讯 qfq 日线抓近半年，按「暴涨股规律逆推」条件扫描最新收盘，
写入 king/pick_result.json 的 days 结构，保留最近 KEEP_DAYS=5 天。

条件（与 king/surge_pick.html、回测平台口径一致）：
  启动型 launch：位置<0.5 + 近3日 GSPT18 粉柱 + 短期顾比>长期 + 10日涨幅<25%
  埋伏型 ambush：位置<0.382 + MA5/25/30 收敛<8% + 10日涨幅<20% + 未出现(粉柱且3日涨15%)
"""
import json, os, sys, time, urllib.request, concurrent.futures

BASE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BASE, 'king', 'pick_result.json')
KEEP_DAYS = 5
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36'
SITE = 'https://hantu-zh.github.io/vibe-dashboard/'


def get_json(url, timeout=25):
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Cache-Control': 'no-cache'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8'))


def prefix(code):
    return ('sh' if code[0] in '69' else 'sz') + code


def load_universe():
    """线上股票池 + 页面可见自选，去重 → {code: name}"""
    uni = {}
    try:
        d = get_json(SITE + 'king/abc_pool.json?t=' + str(int(time.time())))
        for m in d.get('members', []):
            c = str(m.get('code', ''))
            import re
            c = re.sub(r'^[a-z]+', '', c)
            if re.fullmatch(r'\d{6}', c):
                uni[c] = m.get('name', '')
    except Exception as e:
        print('WARN abc_pool:', e)
    try:
        d = get_json(SITE + 'jinlin_dragon.json?t=' + str(int(time.time())))
        for day in d.get('days', []):
            for k in ('watch', 'premium'):
                for r in day.get(k, []) or []:
                    import re
                    c = re.sub(r'^[a-z]+', '', str(r.get('code', '')))
                    if re.fullmatch(r'\d{6}', c):
                        uni.setdefault(c, r.get('name', ''))
    except Exception as e:
        print('WARN dragon:', e)
    # 用户截图里的自选（含 000597 东北制药）——固定纳入，保证覆盖面
    for c, n in [('601992', '金隅集团'), ('601816', '京沪高铁'), ('600795', '国电电力'),
                 ('603045', '福达合金'), ('000597', '东北制药'), ('603896', '寿仙谷'),
                 ('601176', '神力股份')]:
        uni.setdefault(c, n)
    return uni


def fetch_bars(item):
    code, name = item
    sym = prefix(code)
    # 注意：老接口 fqkline 已被腾讯 WAF 拦（501 + JS 跳转），必须用 newfqkline
    url = ('https://web.ifzq.gtimg.cn/appstock/app/newfqkline/get?param='
           + sym + ',day,,,160,qfq')
    for a in range(3):
        try:
            d = get_json(url)
            node = d['data'][sym]
            bars = node.get('qfqday') or node.get('day') or []
            bars = bars[-125:]
            if bars:
                return code, name, bars
        except Exception:
            pass
        time.sleep(0.6 * (a + 1))
    return code, name, []


def ema(a, n):
    k = 2.0 / (n + 1); out = [a[0]]
    for x in a[1:]:
        out.append(k * x + (1 - k) * out[-1])
    return out


def ma(a, n):
    out = []
    for i in range(len(a)):
        s = max(0, i - n + 1)
        out.append(sum(a[s:i + 1]) / (i - s + 1))
    return out


def cross(a, b, i):
    return i > 0 and a[i - 1] <= b[i - 1] and a[i] > b[i]


def calc(bars):
    C = [float(x[2]) for x in bars]; O = [float(x[1]) for x in bars]
    H = [float(x[3]) for x in bars]; L = [float(x[4]) for x in bars]
    V = [float(x[5]) for x in bars]; n = len(C)
    if n < 70:
        return None
    e = [ema(C, k) for k in (3, 5, 8, 10, 12, 15, 30, 35, 40, 45, 50, 60)]
    short = [sum(e[j][i] for j in range(6)) / 6 for i in range(n)]
    long = [sum(e[j][i] for j in range(6, 12)) / 6 for i in range(n)]
    prevMid = [(O[i - 1] + C[i - 1]) / 2 if i > 0 else O[i] for i in range(n)]
    g3 = [max(H[i], prevMid[i]) for i in range(n)]
    g4 = [min(L[i], prevMid[i]) for i in range(n)]
    rng5 = ma([g3[i] - g4[i] for i in range(n)], 5)
    ma13 = ma(C, 13)
    dragon = [ma13[i] + rng5[i] / 2 for i in range(n)]
    phoenix = [ma13[i] - rng5[i] / 2 for i in range(n)]
    c6 = [cross(C, dragon, i) for i in range(n)]
    c7 = [cross(phoenix, C, i) for i in range(n)]

    def barslast(flags):
        out = []; last = -10 ** 9
        for i, f in enumerate(flags):
            if f:
                last = i
            out.append(i - last)
        return out

    bl6, bl7 = barslast(c6), barslast(c7)
    tf18 = [C[i] > prevMid[i] and bl6[i] < bl7[i] for i in range(n)]
    st = max(0, n - 120)
    hi, lo = max(H[st:]), min(L[st:])
    kj = hi - lo or 1
    lv191 = lo + kj * 0.191
    m5, m25, m30 = ma(C, 5), ma(C, 25), ma(C, 30)
    mx = [max(m5[i], m25[i], m30[i]) for i in range(n)]
    mn = [min(m5[i], m25[i], m30[i]) for i in range(n)]
    conv = [(mx[i] - mn[i]) / mn[i] if mn[i] else 9 for i in range(n)]
    return dict(C=C, V=V, n=n, short=short, long=long, tf18=tf18, lv191=lv191,
                kj=kj, lo=lo, hi=hi, conv=conv, dates=[x[0] for x in bars])


def scan():
    uni = load_universe()
    print('UNIVERSE', len(uni))
    data = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        futs = [ex.submit(fetch_bars, it) for it in uni.items()]
        for f in concurrent.futures.as_completed(futs):
            code, name, bars = f.result()
            if bars:
                data[code] = {'name': name, 'bars': bars}
    print('BARS_OK', len(data))
    if not data:
        raise RuntimeError('no bars fetched')

    rows = []
    for code, obj in data.items():
        a = calc(obj['bars'])
        if not a:
            continue
        i = a['n'] - 1; C = a['C']
        pos = (C[i] - a['lo']) / a['kj'] * 100
        ret10 = (C[i] / C[i - 10] - 1) * 100 if i >= 10 else 0
        ret3 = (C[i] / C[i - 3] - 1) * 100 if i >= 3 else 0
        short_up = a['short'][i] > a['long'][i]
        gold_cross = any(a['short'][j] <= a['long'][j] and a['short'][j + 1] > a['long'][j + 1]
                         for j in range(max(0, i - 3), i))
        tf18_today = a['tf18'][i]
        tf18_recent = any(a['tf18'][j] for j in range(max(0, i - 3), i + 1))
        zone = '低吸' if pos < 19.1 else '关注' if pos < 38.2 else '突破' if pos < 50 else '警示' if pos < 61.8 else '压力'
        volratio = a['V'][i] / (sum(a['V'][i - 5:i]) / 5) if i >= 5 else 1
        rows.append(dict(
            code=code, name=obj['name'], date=a['dates'][i], close=round(C[i], 2),
            pos=round(pos, 1), zone=zone, ret10=round(ret10, 1), ret3=round(ret3, 1),
            short_up=short_up, gold_cross=gold_cross, tf18_today=tf18_today, tf18_recent=tf18_recent,
            conv=round(a['conv'][i] * 100, 1), volratio=round(volratio, 2),
            near191=round((C[i] / a['lv191'] - 1) * 100, 1),
            ambush=(pos < 38.2 and a['conv'][i] < 0.08 and ret10 < 20 and not (tf18_today and ret3 > 15)),
            launch=(pos < 50 and tf18_recent and short_up and ret10 < 25),
        ))

    ambush = [r for r in rows if r['ambush']]
    launch = [r for r in rows if r['launch']]
    ambush.sort(key=lambda x: (x['conv'], -x['volratio']))
    launch.sort(key=lambda x: (not x['tf18_today'], x['pos']))
    date = max(r['date'] for r in rows)
    return dict(date=date, total=len(rows), ambush=ambush, launch=launch)


def main():
    today = scan()
    days = []
    if os.path.exists(OUT):
        try:
            old = json.load(open(OUT, encoding='utf-8'))
            days = old.get('days', []) if isinstance(old, dict) else []
        except Exception:
            days = []
    # 同一交易日覆盖，不同日追加，保留最近 KEEP_DAYS 天
    days = [d for d in days if d.get('date') != today['date']]
    days.append(today)
    days.sort(key=lambda x: x.get('date', ''))
    days = days[-KEEP_DAYS:]
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({'schema': 'surge_pick_v1', 'days': days},
              open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print('DATE', today['date'], 'TOTAL', today['total'],
          'LAUNCH', len(today['launch']), 'AMBUSH', len(today['ambush']),
          'DAYS', [d['date'] for d in days])
    print('LAUNCH_LIST', ' '.join(r['code'] + ':' + r['name'] for r in today['launch'][:10]))


if __name__ == '__main__':
    main()
