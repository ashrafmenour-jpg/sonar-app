"""
Explosion study v3 — the LEAD-TIME question (Ashraf, 7 Dec 2026: «الكاشف بيقول بعد +25%… نختبر الانفجار قبل ما يبان»).

Facts already in hand: v1/v2 showed that big moves CAN be anticipated (top-5 picks hit +50 % in 72 h ≈7× a random coin) but the signs
did not give the DIRECTION; the live detector (3 % in 15 min + 2.5× volume) alerts when a coin is already up ~25 %, and its trigger
tuning (volume 2–4×, liquidity floor 0.5–5M, a 25/40 % «don't chase» cap) changed nothing (research/momo_test.py, 7 Dec). v3 asks:

  Is there a price/volume sign that shows while the coin has NOT yet run (24 h move small), that makes a ≥ +30 % move within 72 h
  several times more likely than for an ordinary quiet coin — and does buying at that sign make money after costs?

PRE-REGISTERED (7 Dec 2026, before any result; changing anything below = a new version of this file, reported as such):
  data      Binance spot 4h candles, Jan 2022 → now, all USDT pairs ever listed (survivorship-free, research-data:research/universe.json,
            same cache and loader as v1). Train = 2022–2023, holdout = 2024 → now. EVERY 4h candle is a decision point (not once a day).
  eligible  ≥ 30 days of history, average 4h quote volume over 7 days ≥ $100k (≈ $600k a day); no leveraged tokens / stablecoins.
  features  (known at the close of the candle; entry = next candle's open) run24 = close ÷ close 6 candles ago − 1; r4h = close ÷ open − 1;
            vr4h = this candle's quote volume ÷ the mean of the previous 180; vr1d = last 24 h quote volume ÷ its 30-day daily average;
            tbr1d = taker-buy share over 24 h; bbw = 4h Bollinger width as a position in its 30-day min–max; comp = 7-day range ÷ 30-day
            range; brk = close above the highest high of the previous 42 candles.
  alerts    L0 (the late detector, 4h analogue):  r4h ≥ 3 % and vr4h ≥ 2.5.                                   → how late it is
            Q1 «quiet volume»:      |run24| ≤ 3 % and vr4h ≥ 3.
            Q2 «squeeze + volume»:  bbw ≤ 0.20 and vr4h ≥ 2 and |run24| ≤ 4 %.
            Q3 «tight breakout»:    comp ≤ 0.35 and brk and vr4h ≥ 2 and run24 ≤ 12 %.
            Q4 «buying builds»:     vr1d ≥ 2 and tbr1d ≥ 0.52 and |run24| ≤ 4 %.
            One alert per coin per 24 h (the next 6 candles are skipped after an alert).
  control   every eligible candle with |run24| ≤ 4 % (ordinary quiet coin) — hit rate for all; trade result for a random 20 000 sample.
  outcome   hit = the highest high of the next 72 h (18 candles) ≥ +30 % over the entry. Trade: buy the next open, stop −8 %, target +25 %,
            else out after 72 h; costs 0.2 % round trip; a candle touching stop and target = stop.
  verdict   per Q rule, in the HOLDOUT: «early sign worth building» only if hit-rate lift vs control ≥ 3 with ≥ 100 hits, AND the trade mean
            > 0 after costs with t ≥ 2 on daily sums, AND both holdout halves > 0, AND the control trade mean is lower. Lift ≥ 3 without a
            positive trade = «predicts the move, not a profit» (still useful as an alert / a pool to pick direction from). Otherwise
            «no edge found». L0 is reported only as the lateness yardstick (median run24 and median distance above the 12-candle low).
Limits: spot 4h candles only (no funding / open interest / order book — those come with the Sonar Next collector); entry is the next 4h
open, a real alert would be faster; 72 h highs are not prices anyone sells at — the trade simulation is the honest number.
Usage: python research/pumps3.py --universe universe.json [--out research/out] [--cache research/cache4h] [--from 2022-01]
"""
import argparse, concurrent.futures as cf, datetime as dt, json, math, os, sys, time
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pumps as P1

COST = 0.002
TRAIN_END = pd.Timestamp('2024-01-01', tz='UTC')
RULES = {
    'L0': 'الكاشف المتأخر (شمعة 4س: +3% وفوليوم 2.5×) — مقياس التأخير',
    'Q1': 'فوليوم هادي: حركة 24س ≤ 3% وفوليوم الشمعة ≥ 3×',
    'Q2': 'انضغاط + فوليوم: عرض بولينجر في أدنى 20% وفوليوم ≥ 2× وحركة 24س ≤ 4%',
    'Q3': 'اختراق من ضيق: مدى 7 أيام ≤ 35% من مدى 30 يوم + كسر أعلى 7 أيام + فوليوم ≥ 2× + حركة 24س ≤ 12%',
    'Q4': 'شراء بيتراكم: فوليوم اليوم ≥ 2× + حصة الشراء ≥ 52% + حركة 24س ≤ 4%',
}


def prep(df):
    f = pd.DataFrame(index=df.index); c, h, l, q, o = df.c, df.h, df.l, df.q, df.o
    f['run24'] = c / c.shift(6) - 1
    f['r4h'] = c / o - 1
    f['low12'] = c / l.rolling(12).min() - 1
    f['vr4h'] = q / q.shift(1).rolling(180).mean().replace(0, np.nan)
    d24 = q.rolling(6).sum()
    f['vr1d'] = d24 / (q.shift(6).rolling(180).mean() * 6).replace(0, np.nan)
    f['tbr1d'] = df.tb.rolling(6).sum() / d24.replace(0, np.nan)
    m, sd = c.rolling(20).mean(), c.rolling(20).std(); w = 4 * sd / m
    f['bbw'] = (w - w.rolling(180).min()) / (w.rolling(180).max() - w.rolling(180).min()).replace(0, np.nan)
    f['comp'] = (h.rolling(42).max() - l.rolling(42).min()) / (h.rolling(180).max() - l.rolling(180).min()).replace(0, np.nan)
    f['brk'] = (c > h.shift(1).rolling(42).max()).astype(float)
    f['age_d'] = np.arange(len(df)) / 6.0
    f['liq_usd'] = q.rolling(42).mean()
    o1 = df.o.shift(-1); H = df.h.values
    up72 = pd.Series(H[::-1], index=df.index[::-1]).rolling(18, min_periods=18).max()[::-1].shift(-1)
    f['entry'] = o1
    f['hit'] = (up72 / o1 - 1 >= .30).astype(float).where(up72.notna())
    ok = (f.age_d >= 30) & (f.liq_usd >= 1e5)
    f['ok'] = ok
    f['L0'] = (f.r4h >= .03) & (f.vr4h >= 2.5)
    quiet3, quiet4 = f.run24.abs() <= .03, f.run24.abs() <= .04
    f['Q1'] = quiet3 & (f.vr4h >= 3)
    f['Q2'] = (f.bbw <= .20) & (f.vr4h >= 2) & quiet4
    f['Q3'] = (f.comp <= .35) & (f.brk > 0) & (f.vr4h >= 2) & (f.run24 <= .12)
    f['Q4'] = (f.vr1d >= 2) & (f.tbr1d >= .52) & quiet4
    f['ctl'] = quiet4
    return f


def trade(df, i):
    n = len(df)
    if i + 19 > n: return np.nan
    e = df.o.values[i + 1]
    if not (e > 0): return np.nan
    L, H, C = df.l.values, df.h.values, df.c.values
    for j in range(i + 1, i + 19):
        if L[j] <= e * .92: return -.08 - COST
        if H[j] >= e * 1.25: return .25 - COST
    return C[i + 18] / e - 1 - COST


def tstat(day_sums):
    x = np.asarray(day_sums, dtype=float)
    return float(x.mean() / x.std(ddof=1) * math.sqrt(len(x))) if len(x) > 2 and x.std(ddof=1) > 0 else float('nan')


def summarize(A, ctl_hit, ctl_trade):
    """A: DataFrame of alerts with columns day, hit, ret, run24, low12."""
    def part(X):
        if not len(X): return {'n': 0}
        o = {'n': int(len(X)), 'coins': int(X.sym.nunique()), 'hit_pct': round(float(X.hit.mean()) * 100, 2), 'hits': int(X.hit.sum()),
             'lift': round(float(X.hit.mean()) / ctl_hit, 2) if ctl_hit > 0 else None, 'trade_mean_pct': round(float(X.ret.mean()) * 100, 2),
             'win_pct': round(float((X.ret > 0).mean()) * 100, 1), 'median_run24_pct': round(float(X.run24.median()) * 100, 2),
             'median_above_low12_pct': round(float(X.low12.median()) * 100, 2)}
        ds = X.groupby('day').ret.sum()
        t = tstat(ds.values)
        if t == t: o['t'] = round(t, 2); o['days'] = int(len(ds))
        return o
    tr, ho = A[A.day < TRAIN_END], A[A.day >= TRAIN_END]
    hf = len(ho) // 2; ho = ho.sort_values('day')
    S = {'all': part(A), 'train': part(tr), 'holdout': part(ho), 'ho_half1': part(ho.iloc[:hf]), 'ho_half2': part(ho.iloc[hf:])}
    by_year = {str(y): part(A[A.day.dt.year == y]) for y in sorted(A.day.dt.year.unique())}
    S['by_year'] = {y: {k: v for k, v in d.items() if k in ('n', 'hit_pct', 'trade_mean_pct')} for y, d in by_year.items()}
    liq = A.liq_usd * 6
    S['by_liq_daily_usd'] = {k: part(A[m]) for k, m in (('<1M', liq < 1e6), ('1-5M', (liq >= 1e6) & (liq < 5e6)), ('>=5M', liq >= 5e6))}
    for k in S['by_liq_daily_usd']:
        d = S['by_liq_daily_usd'][k]; S['by_liq_daily_usd'][k] = {kk: d.get(kk) for kk in ('n', 'hit_pct', 'lift', 'trade_mean_pct')}
    return S


def verdict(S, ctl_trade_mean):
    h, a, b = S['holdout'], S['ho_half1'], S['ho_half2']
    if h.get('n', 0) < 100 or h.get('hits', 0) < 100: return ('few', 'عينة قليلة')
    lift_ok = (h.get('lift') or 0) >= 3
    trade_ok = h['trade_mean_pct'] > 0 and h.get('t', 0) >= 2 and a.get('trade_mean_pct', -1) > 0 and b.get('trade_mean_pct', -1) > 0 and h['trade_mean_pct'] > ctl_trade_mean * 100
    if lift_ok and trade_ok: return ('proven', 'علامة بدري تستاهل البناء')
    if lift_ok: return ('predicts', 'بتتوقع الحركة مش بتكسب منها')
    return ('no', 'مفيش ميزة')


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--universe', required=True); ap.add_argument('--out', default='research/out')
    ap.add_argument('--cache', default='research/cache4h'); ap.add_argument('--from', dest='start', default='2022-01'); ap.add_argument('--limit', type=int, default=0)
    a = ap.parse_args(); os.makedirs(a.out, exist_ok=True); os.makedirs(a.cache, exist_ok=True)
    start = tuple(map(int, a.start.split('-'))); t0 = time.time()
    U = json.load(open(a.universe))['pairs']
    syms = [s for s, v in U.items() if s.endswith('USDT') and not P1.SKIP.search(s) and s not in P1.STABLE and v and v.get('first') and v.get('last') and v['last'] >= a.start]
    if a.limit: syms = syms[:a.limit]
    print(f'{len(syms)} pairs', flush=True)
    data = {}
    prev_m = (dt.date.today().replace(day=1) - dt.timedelta(days=1)).strftime('%Y-%m'); latest = json.load(open(a.universe))['meta'].get('latest_month', prev_m)
    last_of = lambda s: prev_m if ((U.get(s) or {}).get('last') or latest) >= latest else U[s]['last']
    with cf.ThreadPoolExecutor(16) as ex:
        fut = {ex.submit(P1.load, s, (U.get(s) or {}).get('first') or a.start, last_of(s), start, a.cache): s for s in syms}
        for fu in cf.as_completed(fut):
            s = fut[fu]
            try: df = fu.result()
            except Exception as e: print(s, 'failed', e, flush=True); continue
            if df is not None and len(df) > 400: data[s] = df
    print(f'loaded {len(data)} pairs in {time.time() - t0:.0f}s', flush=True)
    rng = np.random.default_rng(7)
    alerts = {k: [] for k in RULES}; ctl_rows = []
    for s, df in data.items():
        f = prep(df).replace([np.inf, -np.inf], np.nan)
        base_ok = f.ok.values & f.hit.notna().values & f.run24.notna().values
        day = (df.index + pd.Timedelta('4h')).floor('D')
        c = np.flatnonzero(base_ok & f.ctl.values)
        if len(c): ctl_rows.append(pd.DataFrame({'sym': s, 'day': day[c], 'hit': f.hit.values[c], 'idx': c, 'si': s}))
        for k in RULES:
            idx = np.flatnonzero(base_ok & f[k].fillna(False).values.astype(bool)); last = -99; keep = []
            for i in idx:
                if i - last >= 6: keep.append(i); last = i
            for i in keep:
                alerts[k].append((s, day[i], f.hit.values[i], trade(df, i), f.run24.values[i], f.low12.values[i], f.liq_usd.values[i]))
    CTL = pd.concat(ctl_rows); CTL = CTL[CTL.day >= pd.Timestamp('2022-01-01', tz='UTC')]
    ctl_ho = CTL[CTL.day >= TRAIN_END]
    ctl_hit = float(ctl_ho.hit.mean()); print(f'control candles: {len(CTL)} (holdout {len(ctl_ho)}), hit rate holdout {ctl_hit * 100:.3f} %', flush=True)
    samp = ctl_ho.sample(min(20000, len(ctl_ho)), random_state=7); rets = []
    for s, g in samp.groupby('sym'):
        for i in g.idx.values: rets.append(trade(data[s], int(i)))
    rets = np.array([r for r in rets if r == r]); ctl_trade = float(rets.mean()) if len(rets) else 0.0
    rep = {'app': 'sonar-pumps3', 'v': 1, 'at': dt.datetime.now(dt.timezone.utc).isoformat()[:19] + 'Z', 'pairs_loaded': len(data), 'seconds': round(time.time() - t0),
           'control': {'holdout_candles': int(len(ctl_ho)), 'hit_pct': round(ctl_hit * 100, 3), 'trade_mean_pct': round(ctl_trade * 100, 3), 'train_hit_pct': round(float(CTL[CTL.day < TRAIN_END].hit.mean()) * 100, 3)},
           'rules': {}}
    L = [f"# دراسة الانفجار 3 — علامة بدري قبل ما العملة تجري ({len(data)} عملة، شمعة 4س، 2022 → الآن)", '',
         f"الشمعة الهادية العادية (مقارنة): نسبة وصول +30% في 72 ساعة = {ctl_hit * 100:.2f}% · متوسط الصفقة {ctl_trade * 100:+.2f}%", '',
         '| العلامة | تنبيهات (2024→) | وصلت +30% | الزيادة عن العادي | متوسط الصفقة | t | النص 1 / 2 | الحركة قبل التنبيه (وسيط) | الحكم |', '|' + '---|' * 9]
    for k, text in RULES.items():
        A = pd.DataFrame(alerts[k], columns=['sym', 'day', 'hit', 'ret', 'run24', 'low12', 'liq_usd']).dropna(subset=['hit', 'ret'])
        if not len(A): rep['rules'][k] = {'name': text, 'verdict': ['few', 'ولا تنبيه']}; continue
        S = summarize(A, ctl_hit, ctl_trade); vd = verdict(S, ctl_trade) if k != 'L0' else ('yardstick', 'مقياس التأخير')
        rep['rules'][k] = {'name': text, 'stats': S, 'verdict': list(vd)}
        h = S['holdout']; g = lambda x: '—' if not x.get('n') else f"{x['trade_mean_pct']:+.2f}% ({x['n']})"
        if not h.get('n'): L.append(f'| {k} {text} | 0 |' + ' — |' * 6 + f' {vd[1]} |'); continue
        L.append(f"| {k} {text} | {h['n']} | {h['hit_pct']}% | ×{h['lift']} | {h['trade_mean_pct']:+.2f}% | {h.get('t', '—')} | {g(S['ho_half1'])} / {g(S['ho_half2'])} | {h['median_run24_pct']:+.1f}% | {vd[1]} |")
        print(k, json.dumps({'holdout': h, 'verdict': vd[0]}, ensure_ascii=False), flush=True)
    json.dump(rep, open(os.path.join(a.out, 'pumps3-latest.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=str)
    open(os.path.join(a.out, 'pumps3-latest.md'), 'w', encoding='utf-8').write('\n'.join(L) + '\n'); print('\n'.join(L))


if __name__ == '__main__': main()
