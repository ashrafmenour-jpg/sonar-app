"""
Council test — does the council's one setup hold on coins that were NEVER used to design it? (23 Dec 2026, Ashraf: «نفذ»)

The setup is `pfd_quick_1r` from research/rules.json: an alt that ran >= 70 % within 10 days, first 4h close under its EMA20 after the
peak, BTC regime DOWN / REBOUND -> short, stop above the last 12 hours' high + 0.25 ATR(4h), target 1R, out after 48 h at the latest.
On the 70 hand-picked alts of backtest.py it shows 245 trades, 61.2 % wins, +0.127R (t 2.23). The red-team review of 23 Dec said that
this is not proof: 127 rules were tried, the rule was designed after seeing results, the 70 coins were chosen today (survivorship),
there is no funding in the test, and the live council scans ~220 coins that the test never saw.

PRE-REGISTERED (before any result; changing anything below = a new version of this file, reported as such):
  code      the SAME functions that produced the 8-year numbers: backtest.features / candidates / simulate, rule spec unchanged.
  data      Binance spot 1h candles, every USDT pair ever listed (research-data:research/universe.json, delisted coins included),
            from each pair's first month to its last. No leveraged tokens, stablecoins, or the 20 majors of backtest.UNIVERSE.
  groups    A = the 70 alts of backtest.ALTS (replication) · B = every other coin (never used in the design: the real test).
  filters   as the live council: stop distance >= 1.34 % (costs <= 0.15R) · 24 h quote volume before the signal >= $5M («liquid») ·
            one trade per coin at a time · «council» = liquid + at most 3 trades open at once, first come first served.
  costs     0.2 % round trip (as backtest.py). Funding: for coins with a USDT-M funding archive, the funding settled between entry
            and exit is added (a short receives positive funding and pays negative funding); reported with and without.
  verdict   on group B «liquid» (before the 3-open cap, so the sample is not cut by luck of ordering):
            HOLDS    = n >= 150, wins >= 57 %, mean >= +0.05R after costs, t >= 2 on daily sums, and mean > 0 in 2023 -> now
            PARTLY   = mean > 0 and t >= 1, but one of the bars above is missed
            FAILS    = anything else. If it fails, the council's paper run should be read as a test of a weak idea, not as an edge.
Limits: spot candles for a futures trade (the short is only possible where a perp exists; the funding subset shows where it did),
1h bars (stop and target inside one bar = stop), no order book, no liquidations.
Usage: python research/council_test.py --universe universe.json [--out research/out] [--cache research/cache1h]
"""
import argparse, concurrent.futures as cf, io, json, math, os, re, sys, time, zipfile
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import backtest as bt

RULE = {'id': 'pfd_quick_1r', 'signal': 'pump', 'universe': 'alts', 'min_pump': 1.7, 'pump_h': 240, 'max_age_h': 120, 'mood': None, 'loc': None,
        'stop_mode': 'swing12h', 'stop_buf_atr4h': 0.25, 'be_at_r': None, 'max_hours': 48, 'side': -1, 'trig': 'ema4h', 'regime': ['DOWN', 'REBOUND'], 'tp_r': 1.0}
COST, MIN_STOP, MIN_LIQ, MAX_OPEN = 0.2, 1.34, 5e6, 3
SPLIT = pd.Timestamp('2023-01-01', tz='UTC')
SKIP = re.compile(r'(UP|DOWN|BULL|BEAR)USDT$')
STABLE = set('USDC BUSD TUSD FDUSD USDP DAI PAX SUSD UST USTC EUR GBP AUD BRL TRY RUB UAH NGN BIDR IDRT BVND ZAR PLN RON ARS AEUR EURI USD1 XUSD BFUSD USDE PAXG WBTC WBETH BNSOL BETH'.split())
FUND = 'https://data.binance.vision/data/futures/um/monthly/fundingRate'


def months(a, b):
    y, m = a; out = []
    while (y, m) <= b:
        out.append((y, m)); m += 1
        if m == 13: y, m = y + 1, 1
    return out


def load(sym, first, last, cache):
    """all 1h spot candles of one pair, one cached file per pair"""
    fn = os.path.join(cache, sym + '.csv.gz')
    if os.path.exists(fn): df = pd.read_csv(fn)
    else:
        parts = []
        for y, m in months(tuple(map(int, first.split('-'))), tuple(map(int, last.split('-')))):
            zb = bt._get(f'{bt.BASE}/monthly/klines/{sym}/1h/{sym}-1h-{y}-{m:02d}.zip')
            p = bt._parse(zb) if zb else None
            if p is not None and len(p): parts.append(p)
        df = pd.concat(parts).drop_duplicates('t').sort_values('t') if parts else pd.DataFrame(columns=['t', 'o', 'h', 'l', 'c', 'v'])
        df.to_csv(fn, index=False)
    if len(df) < 24 * 60: return None
    df.index = pd.to_datetime(df.t, unit='ms', utc=True)
    return df[['o', 'h', 'l', 'c', 'v']].astype(float)


def funding(sym, ym, cache):
    """[(time ms, rate)] for one month, [] when the coin had no perp then"""
    fn = os.path.join(cache, f'fund-{sym}-{ym[0]}-{ym[1]:02d}.json')
    if os.path.exists(fn): return json.load(open(fn))
    out = []
    for s in (sym, '1000' + sym):                                      # PEPE on spot = 1000PEPE on futures
        try: zb = bt._get(f'{FUND}/{s}/{s}-fundingRate-{ym[0]}-{ym[1]:02d}.zip')
        except Exception: zb = None
        if not zb: continue
        with zipfile.ZipFile(io.BytesIO(zb)) as z: raw = z.read(z.namelist()[0]).decode()
        for l in raw.strip().splitlines():
            c = l.split(',')
            if c and c[0].isdigit(): out.append([int(c[0]), float(c[-1])])
        break
    json.dump(out, open(fn, 'w')); return out


def trades_of(sym, df, ctx):
    f = bt.features(df); liq = (df.v * df.c).rolling(24).sum()
    out, busy = [], None
    for t, s, sg in bt.candidates(sym, f, ctx, RULE):
        if busy is not None and busy > t: continue                     # one trade per coin at a time
        r = bt.simulate(f, t, sg, RULE, COST)
        if not r or r['stop_pct'] < MIN_STOP: continue
        r.update(sym=sym, liq=float(liq.get(t, np.nan))); out.append(r); busy = r['exit_t']
    return out


def wilson(k, n, z=1.96):
    if not n: return [0, 100]
    p = k / n; d = 1 + z * z / n; c = p + z * z / 2 / n; r = z * math.sqrt(p * (1 - p) / n + z * z / 4 / n / n)
    return [round(100 * (c - r) / d, 1), round(100 * (c + r) / d, 1)]


def block(T, col='R'):
    if not len(T): return {'all': {'n': 0}}
    T = T.sort_values('t'); R = T[col].values; day = T.t.dt.floor('D').astype(str).values; h = len(T) // 2; new = (T.t >= SPLIT).values
    S = {'all': bt.stats(R, day), 'train': bt.stats(R[~new], day[~new]), 'holdout': bt.stats(R[new], day[new]), 'half1': bt.stats(R[:h], day[:h]), 'half2': bt.stats(R[h:], day[h:]),
         'ci': wilson(int((R > 0).sum()), len(R)), 'coins': int(T.sym.nunique()), 'exits': T.why.value_counts().to_dict(), 'median_stop_pct': round(float(T.stop_pct.median()), 2),
         'by_year': {str(y): bt.stats(g[col].values) for y, g in T.groupby(T.t.dt.year)}}
    top = T.groupby('sym')[col].sum().sort_values(ascending=False).head(3).index                      # is it three lucky coins?
    S['without_top3_coins'] = bt.stats(T[~T.sym.isin(top)][col].values)
    return S


def cap(T, n=MAX_OPEN):
    keep, open_until = [], []
    for i, r in T.sort_values('t').iterrows():
        open_until = [x for x in open_until if x > r.t]
        if len(open_until) < n: keep.append(i); open_until.append(r.exit_t)
    return T.loc[keep]


def judge(S):
    a, ho = S['all'], S.get('holdout', {})
    if a.get('n', 0) >= 150 and a['win'] >= 57 and a['mean'] >= .05 and a.get('t', 0) >= 2 and ho.get('mean', -1) > 0: return ['holds', 'صمد برة العملات الأصلية: الشروط الخمسة اتحققت']
    if a.get('n', 0) and a['mean'] > 0 and a.get('t', 0) >= 1: return ['partly', 'موجب برة العملات الأصلية، بس واحد من الشروط ناقص — مش مثبت']
    return ['fails', 'ما صمدش برة العملات الأصلية — تجربة المجلس الورقية اختبار لفكرة ضعيفة، مش ميزة']


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--universe', required=True); ap.add_argument('--out', default=os.path.join(bt.HERE, 'out'))
    ap.add_argument('--cache', default=os.path.join(bt.HERE, 'cache1h')); ap.add_argument('--limit', type=int, default=0)
    a = ap.parse_args(); os.makedirs(a.out, exist_ok=True); os.makedirs(a.cache, exist_ok=True); t0 = time.time()
    U = json.load(open(a.universe))['pairs']; majors = set(bt.UNIVERSE)
    syms = [s for s in sorted(U) if s.endswith('USDT') and not SKIP.search(s) and s[:-4] not in STABLE and s not in majors]
    if a.limit: syms = syms[:a.limit]
    btc = load('BTCUSDT', U['BTCUSDT']['first'], U['BTCUSDT']['last'], a.cache)
    ctx = bt.btc_context(btc, pd.Series(np.nan, index=btc.index))
    def one(s):
        try:
            df = load(s, U[s]['first'], U[s]['last'], a.cache)
            return trades_of(s, df, ctx) if df is not None else []
        except Exception as e: print(f'{s}: {e}', flush=True); return None
    rows, failed = [], []
    with cf.ThreadPoolExecutor(12) as ex:
        for s, r in zip(syms, ex.map(one, syms)):
            if r is None: failed.append(s)
            else: rows += r
    T = pd.DataFrame(rows)
    if not len(T): sys.exit('no trades at all — data problem')
    T['grp'] = np.where(T.sym.isin(bt.ALTS), 'A', 'B'); T['liquid'] = T.liq >= MIN_LIQ
    def fund(r):
        try:
            F = [x for ym in months((r.t.year, r.t.month), (r.exit_t.year, r.exit_t.month)) for x in funding(r.sym[:-4] + 'USDT', ym, a.cache)]
            if not F: return np.nan
            lo, hi = r.t.value // 10**6, r.exit_t.value // 10**6 + 3600_000
            return sum(x[1] for x in F if lo < x[0] <= hi) * 100 / r.stop_pct
        except Exception: return np.nan
    with cf.ThreadPoolExecutor(12) as ex: T['fund_r'] = list(ex.map(fund, [r for r in T.itertuples()]))
    T['R_f'] = T.R + T.fund_r
    B = T[T.grp == 'B']; BL = B[B.liquid]; W = BL[BL.fund_r.notna()]
    G = {'A_original_70': block(T[T.grp == 'A']), 'B_new_all': block(B), 'B_new_liquid': block(BL), 'B_new_council': block(cap(BL)),
         'B_new_liquid_perp_no_funding': block(W), 'B_new_liquid_perp_with_funding': block(W, 'R_f'), 'ALL_liquid': block(T[T.liquid])}
    v = judge(G['B_new_liquid'])
    rep = {'app': 'sonar-council-test', 'v': 1, 'at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'rule': RULE, 'registered': '2026-12-23',
           'coins_scanned': len(syms), 'coins_failed': failed, 'coins_with_trades': int(T.sym.nunique()), 'from': str(T.t.min())[:10], 'to': str(T.t.max())[:10],
           'costs_pct_round_trip': COST, 'groups': G, 'verdict': v, 'funding_mean_r': None if not len(W) else round(float(W.fund_r.mean()), 3), 'seconds': round(time.time() - t0),
           'last': [{'t': str(r.t)[:16], 'sym': r.sym, 'R': round(r.R, 2), 'why': r.why} for r in BL.sort_values('t').tail(15).itertuples()]}
    json.dump(rep, open(os.path.join(a.out, 'council-latest.json'), 'w'), ensure_ascii=False, indent=1)
    name = {'A_original_70': 'أ · الـ70 عملة الأصلية (إعادة)', 'B_new_all': 'ب · عملات جديدة — الكل', 'B_new_liquid': 'ب · عملات جديدة بسيولة ≥ 5M$ (الحكم هنا)', 'B_new_council': 'ب · زي المجلس: سيولة + 3 صفقات مفتوحة بالكتير',
            'B_new_liquid_perp_no_funding': 'ب · اللي عليها فيوتشر — من غير تمويل', 'B_new_liquid_perp_with_funding': 'ب · اللي عليها فيوتشر — بالتمويل', 'ALL_liquid': 'كل العملات بسيولة'}
    f = lambda s: '—' if not s.get('n') else f"{s['mean']:+.3f} ({s['n']})"
    L = [f"# اختبار المجلس برة العملات الأصلية — {rep['from']} → {rep['to']}", '', f"{len(syms)} عملة اتفحصت (منها المشطوبة) · {rep['coins_with_trades']} عملة طلع عليها صفقات · مصاريف {COST}% · القاعدة: pfd_quick_1r زي ما هي", '',
         f"**الحكم: {v[1]}**", '', '| المجموعة | صفقات | عملات | كسب % | المدى 95% | متوسط R | t | قبل 2023 | 2023+ | النص 1 / 2 | من غير أحسن 3 عملات |', '|---|---|---|---|---|---|---|---|---|---|---|']
    for k, S in G.items():
        s = S['all']
        if not s.get('n'): L.append(f'| {name[k]} | 0 | | | | | | | | | |'); continue
        L.append(f"| {name[k]} | {s['n']} | {S['coins']} | {s['win']} | {S['ci'][0]}–{S['ci'][1]} | {s['mean']:+.3f} | {s.get('t', '—')} | {f(S['train'])} | {f(S['holdout'])} | {f(S['half1'])} / {f(S['half2'])} | {f(S['without_top3_coins'])} |")
    Y = G['B_new_liquid'].get('by_year', {})
    L += ['', 'ب بسيولة، سنة بسنة: ' + ' · '.join(f"{y}: {s['win']}% {s['mean']:+.2f}R ({s['n']})" for y, s in Y.items()), '', f"متوسط التمويل على الصفقة (للشورت): {rep['funding_mean_r']}R", '',
          'الحدود: شموع سبوت ساعة لصفقة فيوتشر · وقف وهدف في نفس الشمعة = وقف · من غير دفتر أوامر. شروط الحكم مكتوبة في أول الملف قبل النتيجة.']
    open(os.path.join(a.out, 'council-latest.md'), 'w', encoding='utf-8').write('\n'.join(L) + '\n'); print('\n'.join(L))


if __name__ == '__main__': main()
