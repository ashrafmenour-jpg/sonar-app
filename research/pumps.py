"""
Explosion study (Ashraf, 3 Dec 2026: «ازاي نصطاد عملة زي EVAA من 6 لـ 17؟ وازاي ندخل صفقة ناخد منها 4–5% ونخرج؟»).

Starts from the target, not from indicators: every coin, every day at 00:00 UTC, on a survivorship-free universe (all USDT spot
pairs Binance ever listed, delisted ones included — research-data:research/universe.json). Question: what was visible BEFORE a
coin exploded, and — the part that decides everything — how often the same signs were there and nothing happened.

PRE-REGISTERED (3 Dec 2026, before any result; changing anything below = a new version of this file, reported as such):
  data      Binance spot 4h candles (data.binance.vision), Jan 2021 → now. Train = 2021–2023, holdout = 2024 → now.
  eligible  a coin on a given day: ≥ 30 days of history, average 4h quote volume over 7 days ≥ $50k; no leveraged tokens
            (UP/DOWN/BULL/BEAR) and no stablecoins / fiat.
  decision  once a day, features from the 4h candle that closes at 00:00 UTC; entry = the next candle's open.
  labels    pump50 = the high within the next 72 h ≥ +50 % over the entry; pump20 = ≥ +20 %;
            quick5 = within the next 24 h the price touches +5 % before −3 % (a 4h candle touching both = loss).
  features  r1d, r7d, rs7 (r7d − BTC r7d), vr1d (last 24 h quote volume ÷ its 30-day daily average), vr4h, tbr1d (taker-buy share,
            24 h), bbw (4h Bollinger width, position in its 30-day min–max), comp (7-day range ÷ 30-day range), dhi (distance under
            the 30-day high), age_d, liq (log average 4h quote volume, 7 days), btc_r7.
  models    logistic regression (standardised) and gradient boosting, trained on the train years only, scored on the holdout.
  picks     each day the 5 highest-scored eligible coins (one model per label). Compared with 5 random eligible coins that day.
  trades    «explosion»: buy the next open, stop −10 %, target +25 %, else out after 72 h. «quick»: target +5 %, stop −3 %, 24 h.
            Costs 0.2 % round trip; a candle touching stop and target = stop.
  verdict   «worth building» only if, in the HOLDOUT, the top-5 picks beat the random-5 baseline on the trade result after costs,
            with t ≥ 2 on daily sums, and both holdout halves positive. Otherwise «no edge found» — written as such.
Limits: spot 4h candles only (no funding, open interest or order book yet — those come with the Sonar Next collector);
a 72 h high is not a price anyone sells at — the trade simulation is the honest number, the pump hit-rate is descriptive.
Usage: python research/pumps.py --universe universe.json [--out research/out] [--cache research/cache4h] [--from 2021-01]
"""
import argparse, concurrent.futures as cf, datetime as dt, io, json, math, os, re, sys, time, urllib.request, zipfile
import numpy as np, pandas as pd

BASE = 'https://data.binance.vision/data/spot/monthly/klines'
SKIP = re.compile(r'(UP|DOWN|BULL|BEAR)USDT$')
STABLE = {'USDCUSDT', 'BUSDUSDT', 'TUSDUSDT', 'USDPUSDT', 'PAXUSDT', 'FDUSDUSDT', 'DAIUSDT', 'USTUSDT', 'USDSUSDT', 'USDSBUSDT',
          'EURUSDT', 'GBPUSDT', 'AUDUSDT', 'TRYUSDT', 'BRLUSDT', 'AEURUSDT', 'EURIUSDT', 'PAXGUSDT', 'XUSDUSDT', 'USD1USDT', 'BFUSDUSDT'}
TRAIN_END = pd.Timestamp('2024-01-01', tz='UTC')
FEATS = ['r1d', 'r7d', 'rs7', 'vr1d', 'vr4h', 'tbr1d', 'bbw', 'comp', 'dhi', 'age_d', 'liq', 'btc_r7']
COST = 0.002


def _get(url, tries=3):
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'sonar-research'}), timeout=60) as r: return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404: return None
        except Exception: pass
        time.sleep(2 * (k + 1))
    return None


def _parse(zb):
    with zipfile.ZipFile(io.BytesIO(zb)) as z: raw = z.read(z.namelist()[0]).decode()
    rows = [l.split(',') for l in raw.strip().splitlines() if l and l[0].isdigit()]
    if not rows: return None
    a = np.array([[float(x) for x in r[:11]] for r in rows])
    t = a[:, 0]; t = np.where(t > 1e14, t / 1000, t)
    return pd.DataFrame({'t': t.astype('int64'), 'o': a[:, 1], 'h': a[:, 2], 'l': a[:, 3], 'c': a[:, 4], 'q': a[:, 7], 'tb': a[:, 10]})


def months_between(a, b):
    y, m = a; out = []
    while (y, m) <= b:
        out.append((y, m)); m += 1
        if m == 13: y, m = y + 1, 1
    return out


def load(sym, first, last, start, cache):
    f0 = max(tuple(map(int, first.split('-'))), start); f1 = tuple(map(int, last.split('-')))
    parts = []
    for y, m in months_between(f0, f1):
        fn = os.path.join(cache, f'{sym}-4h-{y}-{m:02d}.csv')
        if os.path.exists(fn):
            df = pd.read_csv(fn)
        else:
            zb = _get(f'{BASE}/{sym}/4h/{sym}-4h-{y}-{m:02d}.zip')
            df = _parse(zb) if zb else None
            if df is None: df = pd.DataFrame(columns=['t', 'o', 'h', 'l', 'c', 'q', 'tb'])
            df.to_csv(fn, index=False)
        if len(df): parts.append(df)
    if not parts: return None
    df = pd.concat(parts).drop_duplicates('t').sort_values('t')
    df.index = pd.to_datetime(df.t, unit='ms', utc=True)
    return df[['o', 'h', 'l', 'c', 'q', 'tb']].astype(float)


def features(df, btc_r7):
    f = pd.DataFrame(index=df.index); c, h, l, q = df.c, df.h, df.l, df.q
    f['r1d'] = c / c.shift(6) - 1
    f['r7d'] = c / c.shift(42) - 1
    f['btc_r7'] = btc_r7.reindex(df.index).values
    f['rs7'] = f.r7d - f.btc_r7
    d24 = q.rolling(6).sum()
    f['vr1d'] = d24 / (q.shift(6).rolling(180).mean() * 6).replace(0, np.nan)
    f['vr4h'] = q / q.shift(1).rolling(180).mean().replace(0, np.nan)
    f['tbr1d'] = df.tb.rolling(6).sum() / d24.replace(0, np.nan)
    m, sd = c.rolling(20).mean(), c.rolling(20).std(); w = 4 * sd / m
    f['bbw'] = (w - w.rolling(180).min()) / (w.rolling(180).max() - w.rolling(180).min()).replace(0, np.nan)
    f['comp'] = (h.rolling(42).max() - l.rolling(42).min()) / (h.rolling(180).max() - l.rolling(180).min()).replace(0, np.nan)
    f['dhi'] = c / h.rolling(180).max() - 1
    f['age_d'] = np.arange(len(df)) / 6.0
    f['liq'] = np.log10(q.rolling(42).mean().clip(lower=1))
    f['liq_usd'] = q.rolling(42).mean()
    # labels / trades from the NEXT candle on (entry = next open)
    o1 = df.o.shift(-1); H, L, C = df.h.values, df.l.values, df.c.values; n = len(df)
    up72 = pd.Series(H[::-1], index=df.index[::-1]).rolling(18, min_periods=18).max()[::-1].shift(-1)   # highs of candles t+1..t+18
    f['pump50'] = (up72 / o1 - 1 >= .5).astype(float).where(up72.notna())
    f['pump20'] = (up72 / o1 - 1 >= .2).astype(float).where(up72.notna())
    f['entry'] = o1
    ex, qk = np.full(n, np.nan), np.full(n, np.nan)
    O = o1.values; HR = df.index.hour.values
    for i in range(n - 19):
        if HR[i] != 20: continue          # labels are only needed at the daily decision candle
        e = O[i]
        if not (e > 0): continue
        # explosion trade: stop −10 %, target +25 %, 72 h
        r = None
        for j in range(i + 1, i + 19):
            if L[j] <= e * .90: r = -.10; break
            if H[j] >= e * 1.25: r = .25; break
        ex[i] = (r if r is not None else C[i + 18] / e - 1) - COST
        r = None
        for j in range(i + 1, i + 7):
            if L[j] <= e * .97: r = -.03; break
            if H[j] >= e * 1.05: r = .05; break
        qk[i] = (r if r is not None else C[i + 6] / e - 1) - COST
    f['ret_ex'], f['ret_qk'] = ex, qk
    f['quick5'] = (f.ret_qk >= .05 - COST - 1e-9).astype(float).where(f.ret_qk.notna())
    return f


def tstat(x):
    x = np.asarray(x, float); x = x[np.isfinite(x)]
    if len(x) < 3 or x.std(ddof=1) == 0: return 0.0
    return float(x.mean() / (x.std(ddof=1) / math.sqrt(len(x))))


def pick_eval(D, score, ret, k=5, seed=7):
    """per day: top-k by score vs k random eligible coins; returns daily mean returns for both"""
    rng = np.random.default_rng(seed); top, rnd, rows = [], [], []
    for day, g in D.groupby('day'):
        g = g[g[ret].notna()]
        if len(g) < 20: continue
        s = g.assign(_s=score.loc[g.index]).sort_values('_s', ascending=False).head(k)
        top.append((day, s[ret].mean())); rows += [{'day': str(day)[:10], 'sym': x.sym, 'ret': round(float(x[ret]) * 100, 2)} for _, x in s.iterrows()]
        rnd.append((day, g.iloc[rng.choice(len(g), size=k, replace=False)][ret].mean()))
    T = pd.Series(dict(top)); R = pd.Series(dict(rnd))
    return T, R, rows


def summarize(T, R):
    d = (T - R).dropna(); h = len(T) // 2
    return {'days': int(len(T)), 'top_mean_pct': round(float(T.mean()) * 100, 3), 'random_mean_pct': round(float(R.mean()) * 100, 3),
            'diff_pct': round(float(d.mean()) * 100, 3), 't_top': round(tstat(T), 2), 't_diff': round(tstat(d), 2),
            'half1_top_pct': round(float(T.iloc[:h].mean()) * 100, 3), 'half2_top_pct': round(float(T.iloc[h:].mean()) * 100, 3)}


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--universe', required=True); ap.add_argument('--out', default='research/out')
    ap.add_argument('--cache', default='research/cache4h'); ap.add_argument('--from', dest='start', default='2021-01'); ap.add_argument('--limit', type=int, default=0)
    a = ap.parse_args(); os.makedirs(a.out, exist_ok=True); os.makedirs(a.cache, exist_ok=True)
    start = tuple(map(int, a.start.split('-'))); t0 = time.time()
    U = json.load(open(a.universe))['pairs']
    syms = [s for s, v in U.items() if s.endswith('USDT') and not SKIP.search(s) and s not in STABLE and v and v.get('first') and v.get('last') and v['last'] >= a.start]
    if 'BTCUSDT' not in syms: syms.append('BTCUSDT')
    if a.limit: syms = ['BTCUSDT'] + [s for s in syms if s != 'BTCUSDT'][:a.limit]
    print(f'{len(syms)} pairs', flush=True)
    data = {}
    with cf.ThreadPoolExecutor(16) as ex:
        prev_m = (dt.date.today().replace(day=1) - dt.timedelta(days=1)).strftime('%Y-%m'); latest = json.load(open(a.universe))['meta'].get('latest_month', prev_m)
        last_of = lambda s: prev_m if ((U.get(s) or {}).get('last') or latest) >= latest else U[s]['last']   # still trading → through last month
        fut = {ex.submit(load, s, (U.get(s) or {}).get('first') or a.start, last_of(s), start, a.cache): s for s in syms}
        for fu in cf.as_completed(fut):
            s = fut[fu]
            try: df = fu.result()
            except Exception as e: print(s, 'failed', e, flush=True); continue
            if df is not None and len(df) > 200: data[s] = df
    print(f'loaded {len(data)} pairs in {time.time() - t0:.0f}s', flush=True)
    btc = data['BTCUSDT'].c; btc_r7 = btc / btc.shift(42) - 1
    rows = []
    for s, df in data.items():
        if s == 'BTCUSDT': continue
        f = features(df, btc_r7)
        f = f[(f.index.hour == 20)]          # the 4h candle opening 20:00 closes at 00:00 UTC → the daily decision
        f = f[(f.age_d >= 30) & (f.liq_usd >= 5e4)]
        if not len(f): continue
        f = f.assign(sym=s, day=(f.index + pd.Timedelta('4h')).floor('D')); rows.append(f)
    D = pd.concat(rows); D = D.replace([np.inf, -np.inf], np.nan)
    D = D[D[FEATS].notna().all(axis=1)]
    D.index = pd.RangeIndex(len(D))
    tr, ho = D[D.day < TRAIN_END], D[D.day >= TRAIN_END]
    print(f'coin-days: train {len(tr)}, holdout {len(ho)}', flush=True)
    rep = {'app': 'sonar-pumps', 'v': 1, 'at': dt.datetime.now(dt.timezone.utc).isoformat()[:19] + 'Z', 'pairs_loaded': len(data),
           'coin_days': {'train': int(len(tr)), 'holdout': int(len(ho))}, 'from': str(D.day.min())[:10], 'to': str(D.day.max())[:10]}
    # 1) base rates
    rep['base'] = {lab: {'train_pct': round(float(tr[lab].mean()) * 100, 3), 'holdout_pct': round(float(ho[lab].mean()) * 100, 3),
                         'holdout_events': int(ho[lab].sum())} for lab in ['pump50', 'pump20', 'quick5']}
    rep['base']['trade_all'] = {'ex_mean_pct': round(float(ho.ret_ex.mean()) * 100, 3), 'qk_mean_pct': round(float(ho.ret_qk.mean()) * 100, 3)}
    # 2) single features: pump50 rate by train-decile, in train and holdout
    lift = {}
    for k in FEATS:
        try: qs = np.unique(np.nanquantile(tr[k], np.linspace(0, 1, 11)))
        except Exception: continue
        if len(qs) < 4: continue
        bt, bh = pd.cut(tr[k], qs, include_lowest=True, duplicates='drop'), pd.cut(ho[k].clip(qs[0], qs[-1]), qs, include_lowest=True, duplicates='drop')
        g1 = tr.groupby(bt, observed=True).pump50.mean(); g2 = ho.groupby(bh, observed=True).pump50.mean()
        lift[k] = {'edges': [round(float(x), 4) for x in qs], 'train_pct': [round(float(x) * 100, 2) for x in g1.values], 'holdout_pct': [round(float(x) * 100, 2) for x in g2.values]}
    rep['single_feature_pump50'] = lift
    # 3) models → top-5 picks per day in the holdout
    from sklearn.linear_model import LogisticRegression
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.preprocessing import StandardScaler
    from sklearn.metrics import roc_auc_score
    X = lambda d: d[FEATS].clip(d[FEATS].quantile(.005), d[FEATS].quantile(.995), axis=1).values
    xtr, xho = X(tr), X(ho); sc = StandardScaler().fit(xtr)
    rep['models'] = {}
    for lab, ret in [('pump50', 'ret_ex'), ('pump20', 'ret_ex'), ('quick5', 'ret_qk')]:
        ytr = tr[lab].fillna(0).values; yho = ho[lab].fillna(0).values
        for name, mdl, xa, xb in [('logit', LogisticRegression(max_iter=2000, class_weight='balanced'), sc.transform(xtr), sc.transform(xho)),
                                  ('gbm', HistGradientBoostingClassifier(max_iter=300, learning_rate=.05, max_leaf_nodes=31, l2_regularization=1.0, random_state=7), xtr, xho)]:
            mdl.fit(xa, ytr); p = mdl.predict_proba(xb)[:, 1]
            auc = float(roc_auc_score(yho, p)) if yho.sum() and yho.sum() < len(yho) else None
            score = pd.Series(p, index=ho.index)
            T, R, picks = pick_eval(ho, score, ret)
            hit = float(ho.assign(_s=score).sort_values('_s', ascending=False).groupby('day').head(5)[lab].mean())
            S = summarize(T, R)
            ok = S['diff_pct'] > 0 and S['t_diff'] >= 2 and S['half1_top_pct'] > 0 and S['half2_top_pct'] > 0
            v = 'يستاهل نبنيه: أقوى 5 كل يوم كسبانين بعد المصاريف وأحسن من الاختيار العشوائي بثقة' if ok else 'مفيش ميزة: أقوى 5 مش أحسن من 5 عشوائي بثقة كفاية (أو خسرانين في نص من الفترة)'
            rep['models'][f'{lab}|{name}'] = {'auc_holdout': None if auc is None else round(auc, 3), 'top5_hit_pct': round(hit * 100, 2),
                                             'base_hit_pct': rep['base'][lab]['holdout_pct'], 'trade': ret, **S, 'verdict': v, 'last_picks': picks[-15:]}
            print(lab, name, rep['models'][f'{lab}|{name}']['auc_holdout'], S, flush=True)
    rep['seconds'] = round(time.time() - t0)
    json.dump(rep, open(os.path.join(a.out, 'pumps-latest.json'), 'w'), ensure_ascii=False, indent=1, default=str)
    L = [f"# دراسة الانفجارات — {rep['from']} → {rep['to']} · {rep['pairs_loaded']} عملة (منهم اللي اتشالوا)", '',
         f"أيام-عملات: تدريب {rep['coin_days']['train']:,} · فترة جديدة (2024+) {rep['coin_days']['holdout']:,}", '',
         '**كام مرة بيحصل (الفترة الجديدة):** ' + ' · '.join(f"{k}: {v['holdout_pct']}% ({v['holdout_events']:,} مرة)" for k, v in rep['base'].items() if k != 'trade_all'), '',
         '| النموذج | AUC | إصابة أقوى 5 | إصابة عشوائي | صفقة أقوى 5 % | صفقة عشوائي % | الفرق % | t الفرق | النص 1 / 2 % | الحكم |', '|' + '---|' * 10]
    for k, m in rep['models'].items():
        L.append(f"| {k} | {m['auc_holdout']} | {m['top5_hit_pct']}% | {m['base_hit_pct']}% | {m['top_mean_pct']:+.2f} | {m['random_mean_pct']:+.2f} | {m['diff_pct']:+.2f} | {m['t_diff']} | {m['half1_top_pct']:+.2f} / {m['half2_top_pct']:+.2f} | {m['verdict']} |")
    L += ['', '**حدود:** شموع سبوت 4 ساعات بس (من غير تمويل ولا عقود مفتوحة ولا دفتر أوامر) · أعلى سعر في 72 ساعة مش سعر بيع حقيقي — رقم الصفقة هو الرقم الأمين.']
    open(os.path.join(a.out, 'pumps-latest.md'), 'w').write('\n'.join(L) + '\n'); print('\n'.join(L))


if __name__ == '__main__': main()
