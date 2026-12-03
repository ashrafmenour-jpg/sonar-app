"""
Explosion study v2 (Ashraf, 3 Dec 2026, «ابدأ»). v1 (pumps.py) found that big moves CAN be anticipated — top-5 picks hit +50 % in
72 h 7× more often than a random coin — but buying them lost more than random, because the signs (a coin already running, volume
far above normal, a coin far under its high) predict a BIG move, not its DIRECTION. v2 asks the next question:

  Among the coins most likely to move big today, can futures positioning tell the direction — and with an exit suited to a
  volatile coin, does that make money?

PRE-REGISTERED (3 Dec 2026, before any result; any change = a new file version, reported as such):
  data      spot 4h candles (as v1) + Binance USDT-M futures: funding (monthly files) and the daily metrics file (open interest,
            top-trader and all-account long/short ratios, taker buy/sell ratio, 5-minute rows). Jan 2022 → now (metrics start Dec
            2021). Train = 2022–2023, holdout = 2024 → now. Survivorship-free spot universe (research-data:research/universe.json),
            coins with a futures contract only.
  pool      each day at 00:00 UTC: v1 eligibility (≥ 30 days, ≥ $50k average 4h quote volume), then the 20 coins with the highest
            vr1d (last 24 h quote volume ÷ its 30-day daily average) — «the coins most likely to move». Futures features use only
            the PREVIOUS day's metrics file and funding settled before 00:00.
  features  v1's 12 + fund_last, fund_3d (mean of the last 72 h), oi_chg (open-interest value change over the previous day),
            ls_top (top traders' long/short position ratio, last), ls_all (all accounts' long/short ratio, last), taker (mean taker
            buy/sell ratio over the previous day).
  exits     σ = the coin's daily volatility (std of 4h log returns over 30 days × √6, clipped 2–30 %). 1R = 1.5σ.
            E1 «at the open»: enter the next 4h open, stop 1.5σ, target 3σ, out after 72 h.
            E2 «on a pullback»: a limit order 0.5σ better than the open, valid 24 h; filled → stop 1.5σ / target 3σ from the fill,
            72 h; not filled → no trade (counted as 0 on that day). Costs 0.2 % round trip; a candle touching stop and target = stop.
            Every pool coin is simulated both long and short.
  picks     gradient boosting and logistic regression, trained on the train years: P(long wins) and P(short wins) per coin-day;
            edge = P(long) − P(short); each day the 5 coins with the largest |edge|, side = its sign.
  baselines (a) 5 random pool coins, random side; (b) 5 random pool coins, side = the direction of the last 24 h (momentum).
  rule      «squeeze», no model: long when price is up over 24 h, funding < 0 and open interest rose (shorts paying while price
            climbs); short when price is down, funding > 0.03 % and open interest rose (longs paying while price falls). All pool
            coins that qualify.
  verdict   per exit, in the HOLDOUT: «worth building» only if the top-5 average R > 0 after costs, t ≥ 2 on daily sums, beats BOTH
            baselines with t ≥ 2 on the daily difference, and both holdout halves are positive. The rule: average R > 0, t ≥ 2
            on daily sums, both halves positive. Otherwise «no edge found».
Limits: funding paid while holding is not charged (small next to σ-sized moves); 4h candles decide stop vs target inside a candle.
Usage: python research/pumps2.py --universe universe.json [--out research/out] [--cache research/cache4h] [--fcache research/cachef]
"""
import argparse, concurrent.futures as cf, datetime as dt, io, json, math, os, sys, time, zipfile
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pumps as P1

FUT = 'https://data.binance.vision/data/futures/um'
START = '2022-01'
TRAIN_END = pd.Timestamp('2024-01-01', tz='UTC')
F2 = ['fund_last', 'fund_3d', 'oi_chg', 'ls_top', 'ls_all', 'taker']
FEATS = P1.FEATS + F2
POOL = 20


def _csv(zb):
    with zipfile.ZipFile(io.BytesIO(zb)) as z: return pd.read_csv(io.BytesIO(z.read(z.namelist()[0])))


def funding(sym, months, cache):
    parts = []
    for y, m in months:
        fn = os.path.join(cache, f'{sym}-fr-{y}-{m:02d}.csv')
        if os.path.exists(fn): df = pd.read_csv(fn)
        else:
            zb = P1._get(f'{FUT}/monthly/fundingRate/{sym}/{sym}-fundingRate-{y}-{m:02d}.zip')
            df = pd.DataFrame(columns=['t', 'r'])
            if zb:
                try:
                    d = _csv(zb); tc = [c for c in d.columns if 'time' in c][0]; rc = [c for c in d.columns if 'rate' in c][0]
                    df = pd.DataFrame({'t': d[tc].astype('int64'), 'r': d[rc].astype(float)})
                except Exception: pass
            df.to_csv(fn, index=False)
        if len(df): parts.append(df)
    if not parts: return None
    d = pd.concat(parts).drop_duplicates('t').sort_values('t')
    return pd.Series(d.r.values, index=pd.to_datetime(d.t, unit='ms', utc=True))


def metrics(sym, day, cache):
    """summary of the futures metrics file for one UTC day → dict (or None)"""
    fn = os.path.join(cache, f'{sym}-m-{day}.json')
    if os.path.exists(fn):
        try: return json.load(open(fn))
        except Exception: pass
    zb = P1._get(f'{FUT}/daily/metrics/{sym}/{sym}-metrics-{day}.zip'); out = None
    if zb:
        try:
            d = _csv(zb)
            oi = d['sum_open_interest_value'].astype(float).replace(0, np.nan).dropna()
            out = {'oi_chg': float(oi.iloc[-1] / oi.iloc[0] - 1) if len(oi) > 10 else None,
                   'ls_top': float(d['sum_toptrader_long_short_ratio'].astype(float).dropna().iloc[-1]),
                   'ls_all': float(d['count_long_short_ratio'].astype(float).dropna().iloc[-1]),
                   'taker': float(d['sum_taker_long_short_vol_ratio'].astype(float).dropna().mean())}
        except Exception: out = None
    json.dump(out, open(fn, 'w')); return out


def trades(df):
    """per 4h candle that closes at 00:00 UTC: σ and the four trade results (E1/E2 × long/short) in R, costs in"""
    O, H, L, C = df.o.values, df.h.values, df.l.values, df.c.values; n = len(df)
    lr = np.log(df.c).diff(); sig = (lr.rolling(180).std() * math.sqrt(6)).clip(.02, .30).values
    HR = df.index.hour.values; res = {k: np.full(n, np.nan) for k in ['sig', 'e1L', 'e1S', 'e2L', 'e2S', 'e2fill']}

    def run(e, j0, s, side):          # from candle j0 on, 18 candles; stop 1.5σ, target 3σ
        st, tg = (e * (1 - 1.5 * s), e * (1 + 3 * s)) if side > 0 else (e * (1 + 1.5 * s), e * (1 - 3 * s))
        for j in range(j0, min(j0 + 18, n)):
            if side > 0:
                if L[j] <= st: return -1.5 * s
                if H[j] >= tg: return 3 * s
            else:
                if H[j] >= st: return -1.5 * s
                if L[j] <= tg: return 3 * s
        j = min(j0 + 17, n - 1); return side * (C[j] / e - 1)
    for i in range(n - 25):
        if HR[i] != 20 or not np.isfinite(sig[i]): continue
        s = sig[i]; e = O[i + 1]; R = 1.5 * s; res['sig'][i] = s
        if not (e > 0): continue
        for side, k in [(1, 'L'), (-1, 'S')]:
            res['e1' + k][i] = (run(e, i + 1, s, side) - P1.COST) / R
            lim = e * (1 - .5 * s) if side > 0 else e * (1 + .5 * s); r = 0.0; fill = 0
            for j in range(i + 1, i + 7):
                if (side > 0 and L[j] <= lim) or (side < 0 and H[j] >= lim):
                    # filled inside candle j: judge stop/target from the next candle (the fill candle's own path is unknown)
                    r = (run(lim, j + 1, s, side) - P1.COST) / R; fill = 1; break
            res['e2' + k][i] = r
            if side > 0: res['e2fill'][i] = fill
    return pd.DataFrame(res, index=df.index)


def daily_t(s):
    return round(P1.tstat(s.values), 2)


def evaluate(H, score, k=5, seed=11):
    rng = np.random.default_rng(seed); out = {}
    for ex in ['e1', 'e2']:
        top, ra, mo = {}, {}, {}
        for day, g in H.groupby('day'):
            if len(g) < 10: continue
            s = score.loc[g.index]; o = s.abs().sort_values(ascending=False).head(k).index
            top[day] = np.mean([g.at[i, ex + ('L' if s[i] > 0 else 'S')] for i in o])
            idx = rng.choice(g.index.values, size=k, replace=False)
            ra[day] = np.mean([g.at[i, ex + ('L' if rng.random() < .5 else 'S')] for i in idx])
            mo[day] = np.mean([g.at[i, ex + ('L' if g.at[i, 'r1d'] > 0 else 'S')] for i in idx])
        T, R, M = pd.Series(top), pd.Series(ra), pd.Series(mo); h = len(T) // 2
        S = {'days': len(T), 'top_R': round(T.mean(), 3), 't_top': daily_t(T), 'random_R': round(R.mean(), 3), 'momentum_R': round(M.mean(), 3),
             't_vs_random': daily_t(T - R), 't_vs_momentum': daily_t(T - M), 'half1_R': round(T.iloc[:h].mean(), 3), 'half2_R': round(T.iloc[h:].mean(), 3)}
        S['verdict'] = ('يستاهل نبنيه' if S['top_R'] > 0 and S['t_top'] >= 2 and S['t_vs_random'] >= 2 and S['t_vs_momentum'] >= 2 and S['half1_R'] > 0 and S['half2_R'] > 0
                        else 'مفيش ميزة')
        out[ex] = S
    return out


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--universe', required=True); ap.add_argument('--out', default='research/out')
    ap.add_argument('--cache', default='research/cache4h'); ap.add_argument('--fcache', default='research/cachef'); ap.add_argument('--limit', type=int, default=0)
    a = ap.parse_args(); [os.makedirs(d, exist_ok=True) for d in (a.out, a.cache, a.fcache)]; t0 = time.time()
    from archive_check import ls
    fut = {p.rstrip('/').split('/')[-1] for p in ls('data/futures/um/monthly/fundingRate/', '/')}
    U = json.load(open(a.universe)); latest = U['meta'].get('latest_month'); U = U['pairs']
    prev_m = (dt.date.today().replace(day=1) - dt.timedelta(days=1)).strftime('%Y-%m')
    syms = [s for s, v in U.items() if s in fut and v and v.get('first') and v.get('last') and v['last'] >= START
            and not P1.SKIP.search(s) and s not in P1.STABLE]
    if 'BTCUSDT' not in syms: syms.append('BTCUSDT')
    if a.limit: syms = ['BTCUSDT'] + [s for s in syms if s != 'BTCUSDT'][:a.limit]
    print(f'{len(fut)} futures symbols, {len(syms)} with spot history', flush=True)
    last_of = lambda s: prev_m if (U[s]['last'] or latest) >= latest else U[s]['last']
    start = tuple(map(int, START.split('-'))); data = {}
    with cf.ThreadPoolExecutor(16) as ex:
        fu = {ex.submit(P1.load, s, max(U[s]['first'], '2021-06'), last_of(s), (2021, 6), a.cache): s for s in syms}
        for f in cf.as_completed(fu):
            try: df = f.result()
            except Exception: continue
            if df is not None and len(df) > 300: data[fu[f]] = df
    print(f'candles: {len(data)} pairs, {time.time() - t0:.0f}s', flush=True)
    btc = data['BTCUSDT'].c; btc_r7 = btc / btc.shift(42) - 1; rows = []
    for s, df in data.items():
        if s == 'BTCUSDT': continue
        f = P1.features(df, btc_r7).join(trades(df))
        f = f[(f.index.hour == 20) & (f.index >= pd.Timestamp(START + '-01', tz='UTC'))]
        f = f[(f.age_d >= 30) & (f.liq_usd >= 5e4) & f.e1L.notna()]
        if len(f): rows.append(f.assign(sym=s, day=(f.index + pd.Timedelta('4h')).floor('D')))
    D = pd.concat(rows).replace([np.inf, -np.inf], np.nan)
    D = D[D[P1.FEATS].notna().all(axis=1)]
    D = D.sort_values(['day', 'vr1d'], ascending=[True, False]).groupby('day').head(POOL)
    D.index = pd.RangeIndex(len(D))
    print(f'pool coin-days: {len(D)}', flush=True)
    # futures features for the pool
    need = D[['sym', 'day']].copy(); need['prev'] = (need.day - pd.Timedelta('1D')).dt.strftime('%Y-%m-%d')
    with cf.ThreadPoolExecutor(16) as ex:
        M = list(ex.map(lambda r: metrics(r[0], r[1], a.fcache), zip(need.sym, need.prev)))
    for k in ['oi_chg', 'ls_top', 'ls_all', 'taker']: D[k] = [m.get(k) if m else np.nan for m in M]
    fr = {}
    for s in D.sym.unique():
        ds = D.day[D.sym == s]; ms = P1.months_between((ds.min() - pd.Timedelta('5D')).timetuple()[:2], ds.max().timetuple()[:2])
        fr[s] = ms
    with cf.ThreadPoolExecutor(16) as ex:
        FR = dict(zip(fr, ex.map(lambda s: funding(s, fr[s], a.fcache), fr)))
    fl, f3 = [], []
    for s, d in zip(D.sym, D.day):
        x = FR.get(s)
        if x is None or not len(x): fl.append(np.nan); f3.append(np.nan); continue
        w = x[(x.index < d) & (x.index >= d - pd.Timedelta('3D'))]
        fl.append(float(x[x.index < d].iloc[-1]) if (x.index < d).any() else np.nan); f3.append(float(w.mean()) if len(w) else np.nan)
    D['fund_last'], D['fund_3d'] = fl, f3
    have = D[F2].notna().all(axis=1)
    print(f'futures features present: {have.mean() * 100:.1f}% of pool rows, {time.time() - t0:.0f}s', flush=True)
    D = D[have]
    tr, ho = D[D.day < TRAIN_END], D[D.day >= TRAIN_END]
    rep = {'app': 'sonar-pumps2', 'v': 1, 'at': dt.datetime.now(dt.timezone.utc).isoformat()[:19] + 'Z', 'pairs': len(data),
           'pool_rows': {'train': int(len(tr)), 'holdout': int(len(ho))}, 'from': str(D.day.min())[:10], 'to': str(D.day.max())[:10],
           'e2_fill_pct': round(float(ho.e2fill.mean()) * 100, 1)}
    rep['pool_all'] = {k: {'avgR': round(float(ho[k].mean()), 3)} for k in ['e1L', 'e1S', 'e2L', 'e2S']}
    # pre-registered rule, no model
    up = (D.r1d > 0) & (D.fund_last < 0) & (D.oi_chg > 0); dn = (D.r1d < 0) & (D.fund_last > .0003) & (D.oi_chg > 0)
    rule = {}
    for ex in ['e1', 'e2']:
        r = pd.concat([D.loc[up, ['day', ex + 'L']].rename(columns={ex + 'L': 'R'}).assign(side='L'), D.loc[dn, ['day', ex + 'S']].rename(columns={ex + 'S': 'R'}).assign(side='S')])
        rh = r[r.day >= TRAIN_END]; dly = rh.groupby('day').R.mean(); h = len(dly) // 2
        S = {'trades': int(len(rh)), 'long': int((rh.side == 'L').sum()), 'short': int((rh.side == 'S').sum()), 'avgR': round(float(rh.R.mean()), 3),
             't_daily': daily_t(dly), 'half1_R': round(float(dly.iloc[:h].mean()), 3), 'half2_R': round(float(dly.iloc[h:].mean()), 3),
             'train_avgR': round(float(r[r.day < TRAIN_END].R.mean()), 3)}
        S['verdict'] = 'يستاهل نبنيه' if S['avgR'] > 0 and S['t_daily'] >= 2 and S['half1_R'] > 0 and S['half2_R'] > 0 else 'مفيش ميزة'
        rule[ex] = S
    rep['rule_squeeze'] = rule
    # models
    from sklearn.linear_model import LogisticRegression
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.preprocessing import StandardScaler
    lo, hi = tr[FEATS].quantile(.005), tr[FEATS].quantile(.995)
    X = lambda d: d[FEATS].clip(lo, hi, axis=1).values
    xtr, xho = X(tr), X(ho); sc = StandardScaler().fit(xtr); rep['models'] = {}
    for name in ['gbm', 'logit']:
        sco = {}
        for ex in ['e1', 'e2']:
            pr = {}
            for side in 'LS':
                y = (tr[ex + side] > 0).astype(int).values
                m = (HistGradientBoostingClassifier(max_iter=300, learning_rate=.05, max_leaf_nodes=31, l2_regularization=1.0, random_state=7).fit(xtr, y) if name == 'gbm'
                     else LogisticRegression(max_iter=3000, class_weight='balanced').fit(sc.transform(xtr), y))
                pr[side] = m.predict_proba(xho if name == 'gbm' else sc.transform(xho))[:, 1]
            sco[ex] = pd.Series(pr['L'] - pr['S'], index=ho.index)
        res = {ex: evaluate(ho, sco[ex])[ex] for ex in ['e1', 'e2']}
        rep['models'][name] = res; print(name, res, flush=True)
    # how futures features split next-day direction in the holdout (descriptive)
    desc = {}
    for k in F2:
        q = ho[k].quantile([.1, .9]).values
        desc[k] = {'low10_longR': round(float(ho.loc[ho[k] <= q[0], 'e1L'].mean()), 3), 'high10_longR': round(float(ho.loc[ho[k] >= q[1], 'e1L'].mean()), 3),
                   'low10_shortR': round(float(ho.loc[ho[k] <= q[0], 'e1S'].mean()), 3), 'high10_shortR': round(float(ho.loc[ho[k] >= q[1], 'e1S'].mean()), 3)}
    rep['futures_deciles_holdout'] = desc; rep['seconds'] = round(time.time() - t0)
    json.dump(rep, open(os.path.join(a.out, 'pumps2-latest.json'), 'w'), ensure_ascii=False, indent=1, default=str)
    L = [f"# دراسة الانفجارات 2 — الاتجاه من بيانات الفيوتشر · {rep['from']} → {rep['to']}", '',
         f"أقوى {POOL} عملة حركة كل يوم · صفوف: تدريب {rep['pool_rows']['train']:,} · فترة جديدة {rep['pool_rows']['holdout']:,} · أمر الارتداد اتنفذ {rep['e2_fill_pct']}%", '',
         '| الطريقة | الخروج | الأيام | متوسط R | t | عشوائي R | زخم R | t ضد العشوائي | t ضد الزخم | النص 1 / 2 | الحكم |', '|' + '---|' * 11]
    for name, res in rep['models'].items():
        for ex, S in res.items():
            L.append(f"| نموذج {name} | {ex} | {S['days']} | {S['top_R']:+.3f} | {S['t_top']} | {S['random_R']:+.3f} | {S['momentum_R']:+.3f} | {S['t_vs_random']} | {S['t_vs_momentum']} | {S['half1_R']:+.3f} / {S['half2_R']:+.3f} | {S['verdict']} |")
    for ex, S in rule.items():
        L.append(f"| قاعدة العصر ({S['trades']} صفقة) | {ex} | — | {S['avgR']:+.3f} | {S['t_daily']} | — | — | — | — | {S['half1_R']:+.3f} / {S['half2_R']:+.3f} | {S['verdict']} |")
    L += ['', 'e1 = دخول على الفتح · e2 = دخول على ارتداد 0.5σ · 1R = 1.5σ من تقلب العملة اليومي · التكاليف محسوبة']
    open(os.path.join(a.out, 'pumps2-latest.md'), 'w').write('\n'.join(L) + '\n'); print('\n'.join(L))


if __name__ == '__main__': main()
