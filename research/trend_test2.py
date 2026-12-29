"""
Regime-map test, version 2 — the hard version, after the red-team review of trend_test.py (28 Dec 2026).

Version 1 said S1 (`dss_pyramid` in UP / RANGE) holds. The independent review found no look-ahead, but: stops filled at prices that never
traded, years without any futures market (2018-19) in the account, trades on coins with no perp, no funding on the added unit, a t-stat
that random data passes 20 % of the time, RANGE carried by UP, trades picked alphabetically, open losses not marked.

PRE-REGISTERED (before any result of this version; changing anything below = a new version):
  rule      `dss_pyramid`, spec unchanged, judged SEPARATELY in UP and in RANGE. Nothing else is tested here.
  data      Binance USDT-M FUTURES 1h candles, 2020-01 -> now, every USDT perp in the archive (delisted included). A series is cut where
            candles are missing for more than 24 h or one hour moves more than 60 % (re-used tickers, redenominations); each piece is its own
            coin and needs 100 closed days before its first trade. BTC state from spot BTC, as before.
  tradeable only a coin in the top 30 by mean daily quote volume of the previous 30 days, and >= $5M in the last 24 h — filtered BEFORE the
            one-trade-per-coin rule.
  fills     entry at the next hour's open; a short's stop fills at max(stop, that hour's open).
  costs     0.2 % per unit + funding on BOTH units from the archive; a trade whose funding months are missing is dropped and counted.
  sample    judged on N = tradeable coins that are NOT among the 20 design majors. (All tradeable coins are reported beside it.)
  error bar 95 % interval of the mean R from 5,000 resamples of 20-day calendar blocks (days without trades included).
  stress    0.4 % per unit AND entry one hour later, together.
  verdict   per state, on N:
              HOLDS  = n >= 150, mean >= +0.05R, 95 % interval above 0, the same interval above 0 in 2023 -> now, stress mean > 0,
                       mean > 0 without the best 3 coins
              WORTH A PAPER TRIAL = n >= 60, mean >= +0.05R, 2023 -> now mean > 0, stress mean > 0, mean > 0 without the best 3 coins, and
                       at least 80 % of the resamples above 0
              FAILS  = anything else -> it may not open paper trades
  account   all tradeable coins, the states that did not fail: governor 0.5 % per trade / 2 % open short risk / -1 % day / -3 % week, one
            trade per coin; ties by volume rank (as the live book) and 300 random orders; equity marked every day on open trades too.
            HOLDS trades at 0.5 %, a paper trial at 0.25 %. Stop line = 95th percentile of one-year max drawdown, 5,000 paths, 20-day blocks.
"""
import argparse, concurrent.futures as cf, json, os, sys, time
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import backtest as bt, council_test as ct, archive_check as ac

KL = 'https://data.binance.vision/data/futures/um/monthly/klines'
MIN_LIQ, TOP, SPLIT = 5e6, 30, pd.Timestamp('2023-01-01', tz='UTC')
STABLE = ct.STABLE | set('XAUT USDS'.split())
RULE = next(r for r in (lambda R: R if isinstance(R, list) else R['rules'])(json.load(open(os.path.join(bt.HERE, 'rules.json')))) if r['id'] == 'dss_pyramid')
RULE = dict(RULE, regime=['UP', 'RANGE'])


def fload(sym, ms, cache):
    fn = os.path.join(cache, f'um-{sym}.csv.gz')
    if os.path.exists(fn): df = pd.read_csv(fn)
    else:
        P = []
        for ym in ms:
            zb = bt._get(f'{KL}/{sym}/1h/{sym}-1h-{ym}.zip'); p = bt._parse(zb) if zb else None
            if p is not None and len(p): P.append(p)
        df = pd.concat(P).drop_duplicates('t').sort_values('t') if P else pd.DataFrame(columns=['t', 'o', 'h', 'l', 'c', 'v']); df.to_csv(fn, index=False)
    if not len(df): return None
    df.index = pd.to_datetime(df.t, unit='ms', utc=True); return df[['o', 'h', 'l', 'c', 'v']].astype(float)


def pieces(df):
    cut = (df.index.to_series().diff() > pd.Timedelta('24h')) | ((df.o / df.c.shift() - 1).abs() > .6) | ((df.c / df.c.shift() - 1).abs() > .6)
    return [g for _, g in df.groupby(cut.cumsum()) if len(g) >= 24 * 101]


def walk(f, t, cost, delay=0):
    """backtest.simulate for this rule, with real fills, the add-on time and a mark for every day"""
    i = f.index.get_loc(t) + 1
    if i + delay >= len(f): return None
    risk = RULE['stop_atr4h'] * f.atr4h.iat[i - 1]; i += delay; O, H, L, C, A, X = f.o.values, f.h.values, f.l.values, f.c.values, f.atr4h.values, f.index
    e = O[i]
    if not risk > 0 or not 1.34 <= risk / e * 100 <= 25: return None
    stop, add, tadd, best, end, marks = e + risk, None, None, e, min(len(f) - 1, i + RULE['max_hours'] - 1), []
    net = lambda px: (e - px) / risk - cost / 100 * e / risk + ((add - px) / risk - cost / 100 * add / risk if add else 0.0)
    px, why = C[end], 'time'
    for j in range(i, end + 1):
        if H[j] >= stop: px, why = max(stop, O[j]) if j > i else stop, 'stop'; break
        best = min(best, L[j])
        if add is None and (e - C[j]) / risk >= 1: add, tadd, stop = C[j], X[j], min(stop, e)
        if (e - best) / risk >= 1 and A[j] == A[j]: stop = min(stop, best + 3 * A[j])
        if X[j].hour == 23: marks.append((X[j].floor('D'), net(C[j])))
    return {'t': X[i], 'exit_t': X[j], 'entry': e, 'R': net(px), 'why': why, 'stop_pct': risk / e * 100, 'tadd': tadd, 'marks': marks}


def one(a):
    sym, ms, cache, ctx, rk = a
    try:
        df = fload(sym, ms, cache); out = {'base': [], 'stress': []}
        if df is None: return sym, out, None
        for k, g in enumerate(pieces(df)):
            f = bt.features(g); liq = (g.v * g.c).rolling(24).sum(); first = g.index[0] + pd.Timedelta('100D')
            C = [t for t, s, sg in bt.candidates(sym, f, ctx, RULE) if t >= first and liq.get(t, 0) >= MIN_LIQ and rk.get(t.floor('D'), 999) <= TOP]
            for name, cost, delay in (('base', .2, 0), ('stress', .4, 1)):
                busy = None
                for t in C:
                    if busy is not None and busy > t: continue
                    r = walk(f, t, cost, delay)
                    if not r: continue
                    busy = r['exit_t']; out[name].append(dict(r, sym=sym, piece=k, reg=ctx.regime.get(t), rank=float(rk.get(t.floor('D')))))
        return sym, out, None
    except Exception as e: return sym, None, f'{type(e).__name__}: {e}'[:150]


def boot(T, a, b, n=5000, L=20):
    """mean R with its 95 % interval: 20-day calendar blocks, empty days included"""
    d = pd.date_range(a, b, freq='D'); k = T.t.dt.floor('D'); s = T.groupby(k).Rn.sum().reindex(d, fill_value=0).values; c = T.groupby(k).Rn.size().reindex(d, fill_value=0).values
    if len(d) < 3 * L or not c.sum(): return None
    rng = np.random.default_rng(7); st = rng.integers(0, len(d) - L + 1, size=(n, int(np.ceil(len(d) / L)))); cs, cc = np.r_[0, np.cumsum(s)], np.r_[0, np.cumsum(c)]
    S, N = (cs[st + L] - cs[st]).sum(1), (cc[st + L] - cc[st]).sum(1); m = S[N > 0] / N[N > 0]
    return {'lo': round(float(np.percentile(m, 2.5)), 3), 'hi': round(float(np.percentile(m, 97.5)), 3), 'p_pos': round(float((m > 0).mean() * 100), 1)}


def cell(T, S, last):
    if not len(T): return {'n': 0}, 'fails', {}
    new, top = T[T.t >= SPLIT], T.groupby('sym').Rn.sum().sort_values(ascending=False).head(3).index; m = lambda x: round(float(x.Rn.mean()), 3) if len(x) else None
    o = {'n': len(T), 'coins': int(T.sym.nunique()), 'win_pct': round(100 * float((T.Rn > 0).mean()), 1), 'mean': m(T), 'ci': boot(T, pd.Timestamp('2020-04-10', tz='UTC'), last), 'n_2023': len(new), 'mean_2023': m(new), 'ci_2023': boot(new, SPLIT, last) if len(new) else None,
         'stress_mean': m(S), 'without_top3': m(T[~T.sym.isin(top)]), 'by_year': {str(y): [len(g), m(g)] for y, g in T.groupby(T.t.dt.year)}, 'median_stop_pct': round(float(T.stop_pct.median()), 1), 'median_days': round(float((T.exit_t - T.t).dt.total_seconds().median() / 86400), 1)}
    z = lambda x: x if x is not None else -9
    tr = {'n>=60': o['n'] >= 60, 'mean>=0.05': z(o['mean']) >= .05, '2023+ mean>0': z(o['mean_2023']) > 0, 'stress>0': z(o['stress_mean']) > 0, 'without top 3>0': z(o['without_top3']) > 0, '80% of resamples>0': bool(o['ci']) and o['ci']['p_pos'] >= 80}
    ho = {'n>=150': o['n'] >= 150, 'ci>0': bool(o['ci']) and o['ci']['lo'] > 0, '2023+ ci>0': bool(o['ci_2023']) and o['ci_2023']['lo'] > 0}
    return o, 'holds' if all(tr.values()) and all(ho.values()) else 'trial' if all(tr.values()) else 'fails', dict(tr, **ho)


def account(T, order, last, rate):
    """rate = {regime: risk % per trade}. Daily equity with open trades marked at every day's last close"""
    D = pd.Timedelta('1D'); op, pnl, closed, taken, no = [], {}, [], [], {}
    for r in T.assign(o=order).sort_values(['t', 'o']).to_dict('records'):
        t = r['t']; op = [x for x in op if x['exit_t'] >= t]; k = rate.get(r['reg'])
        if not k: continue
        live = [x for x in closed if x[0] < t]
        why = 'coin' if any(x['sym'] == r['sym'] for x in op) else 'side' if sum(x['k'] for x in op) + k > 2 + 1e-9 else 'day' if sum(p for a, p in live if a >= t.floor('D')) <= -1 else 'week' if sum(p for a, p in live if a >= t - 7 * D) <= -3 else None
        if why: no[why] = no.get(why, 0) + 1; continue
        r['k'] = k; op.append(r); closed.append((r['exit_t'], r['Rn'] * k)); closed = closed[-60:]; taken.append(r); prev = 0.0
        for d, x in [m for m in r['marks'] if m[0] < r['exit_t'].floor('D')] + [(r['exit_t'].floor('D'), r['Rn'])]: pnl[d] = pnl.get(d, 0) + (x - prev) * k; prev = x
    if not taken: return None
    s = pd.Series(pnl).reindex(pd.date_range(pd.Timestamp('2020-04-10', tz='UTC'), last, freq='D'), fill_value=0.0); e = (1 + s / 100).cumprod(); y = len(s) / 365.25
    return {'s': s, 'trades': len(taken), 'refused': no, 'cagr': (float(e.iloc[-1]) ** (1 / y) - 1) * 100, 'dd': float((1 - e / e.cummax()).max() * 100), 'mean_r': float(np.mean([x['Rn'] for x in taken])), 'years': {str(a): round((float((1 + g / 100).prod()) - 1) * 100, 1) for a, g in s.groupby(s.index.year)}}


def monte(s, L=20):
    rng = np.random.default_rng(28122026); v = s.values; st = rng.integers(0, len(v) - L, size=(5000, 19)); path = np.concatenate([v[st + i][:, :, None] for i in range(L)], axis=2).reshape(5000, -1)[:, :365]
    E = np.cumprod(1 + path / 100, axis=1); m = (1 - E / np.maximum.accumulate(np.maximum(E, 1), axis=1)).max(1) * 100; y = (E[:, -1] - 1) * 100; q = lambda a, p: round(float(np.percentile(a, p)), 1)
    return {'year_median': q(y, 50), 'year_p5': q(y, 5), 'year_p95': q(y, 95), 'losing_year_pct': round(float((y < 0).mean() * 100), 1), 'dd_median': q(m, 50), 'dd_p95': q(m, 95)}


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--universe', required=True); ap.add_argument('--out', default=os.path.join(bt.HERE, 'out')); ap.add_argument('--cache', default=os.path.join(bt.HERE, 'cache1h')); a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True); os.makedirs(a.cache, exist_ok=True); t0 = time.time(); U = json.load(open(a.universe))['pairs']
    lf = os.path.join(a.cache, 'um-list.json')
    if os.environ.get('UM_LIST'): M = json.load(open(os.environ['UM_LIST']))
    else:
        P = [p.split('/')[-2] for p in ac.ls('data/futures/um/monthly/klines/', '/')]; P = [s for s in P if s.endswith('USDT') and s.isascii() and s[:-4] not in STABLE]
        with cf.ThreadPoolExecutor(12) as ex: M = dict(zip(P, ex.map(lambda s: sorted(k[-11:-4] for k in ac.ls(f'data/futures/um/monthly/klines/{s}/1h/') if k.endswith('.zip')), P)))
        json.dump(M, open(lf, 'w'))
    M = {s: m for s, m in M.items() if m}; failed = {}
    def fetch(s):
        try: d = fload(s, M[s], a.cache); return s, None if d is None else (d.v * d.c).resample('1D').sum()
        except Exception as e: failed[s] = str(e)[:120]; return s, None
    with cf.ThreadPoolExecutor(12) as ex: V = {s: q for s, q in ex.map(fetch, M) if q is not None}
    rank = pd.DataFrame(V).rolling(30, min_periods=20).mean().shift(1).rank(axis=1, ascending=False)
    btc = ct.load('BTCUSDT', U['BTCUSDT']['first'], U['BTCUSDT']['last'], a.cache); ctx = bt.btc_context(btc, pd.Series(np.nan, index=btc.index)); last = btc.index[-1].floor('D')
    rows = {'base': [], 'stress': []}
    with cf.ProcessPoolExecutor(os.cpu_count() or 2) as ex:
        for s, o, err in ex.map(one, [(s, M[s], a.cache, ctx, rank[s].dropna().to_dict()) for s in V]):
            if o is None: failed[s] = err; continue
            for k in rows: rows[k] += o[k]
    dropped = {}
    def fund(r):
        ym = ct.months((r['t'].year, r['t'].month), (r['exit_t'].year, r['exit_t'].month)); F = []
        for m in ym:
            x = ct.funding(r['sym'], m, a.cache)
            if not x: return np.nan
            F += x
        ms = lambda t, h: t.value // 10**6 + h * 3600_000; hi = ms(r['exit_t'], 1); g = lambda lo: sum(x[1] for x in F if lo < x[0] <= hi)
        return (g(ms(r['t'], 0)) + (g(ms(r['tadd'], 1)) if r['tadd'] is not None else 0)) * 100 / r['stop_pct']
    TT = {}
    for k in rows:
        T = pd.DataFrame(rows[k])
        with cf.ThreadPoolExecutor(12) as ex: T['fund_r'] = list(ex.map(fund, rows[k]))
        dropped[k] = int(T.fund_r.isna().sum()); T = T[T.fund_r.notna()].copy(); T['Rn'] = T.R + T.fund_r; T['maj'] = T.sym.isin(set(bt.UNIVERSE)); TT[k] = T
    T, S = TT['base'], TT['stress']; res = {}
    for g in ('UP', 'RANGE'):
        o, v, c = cell(T[(T.reg == g) & ~T.maj], S[(S.reg == g) & ~S.maj], last); allc = cell(T[T.reg == g], S[S.reg == g], last)[0]; res[g] = {'judged': o, 'verdict': v, 'checks': c, 'all_tradeable': allc}
    rate = {g: {'holds': .5, 'trial': .25}[res[g]['verdict']] for g in res if res[g]['verdict'] != 'fails'}; acc = {}
    for name, R in (('live', rate), ('info_both_at_0.5', {'UP': .5, 'RANGE': .5})):
        if not R: acc[name] = None; continue
        x = account(T, T['rank'], last, R); rng = np.random.default_rng(3); Z = [account(T, rng.random(len(T)), last, R) for _ in range(300)]
        acc[name] = {'trades': x['trades'], 'refused': x['refused'], 'mean_r': round(x['mean_r'], 3), 'cagr_pct': round(x['cagr'], 1), 'maxdd_marked_pct': round(x['dd'], 1), 'years': x['years'], 'mc': monte(x['s']),
                     'random_orders': {'cagr_p5_p50_p95': [round(float(np.percentile([z['cagr'] for z in Z], p)), 1) for p in (5, 50, 95)], 'dd_p5_p50_p95': [round(float(np.percentile([z['dd'] for z in Z], p)), 1) for p in (5, 50, 95)]}}
    big = [{'sym': r.sym, 't': str(r.t)[:16], 'exit': str(r.exit_t)[:16], 'R': round(r.Rn, 2), 'stop_pct': round(r.stop_pct, 1)} for r in T.sort_values('Rn', ascending=False).head(30).itertuples()]
    rep = {'app': 'sonar-trend-test', 'v': 2, 'registered': '2026-12-28', 'at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'perps': len(V), 'failed': failed, 'from': str(T.t.min())[:10], 'to': str(last)[:10], 'dropped_no_funding': dropped, 'states': res, 'rate': rate, 'account': acc, 'biggest': big, 'seconds': round(time.time() - t0)}
    json.dump(rep, open(os.path.join(a.out, 'trend2-latest.json'), 'w'), ensure_ascii=False, indent=1, default=str)
    W = {'holds': '✅ صمدت', 'trial': '🟡 تستاهل تجربة على الورق بنص المخاطرة', 'fails': '❌ ما صمدتش'}; ci = lambda c: f"{c['lo']:+.2f} لـ {c['hi']:+.2f} ({c['p_pos']:.0f}% موجب)" if c else '—'
    L = [f"# الشورت السوينج + التعزيز: الاختبار الأصعب — {rep['from']} → {rep['to']}", '', f"{len(V)} عقد فيوتشر (منها المشطوبة) · أسعار تنفيذ حقيقية · تمويل على الوحدتين · أكبر 30 عملة وقتها · الشروط مكتوبة في `research/trend_test2.py` قبل النتيجة", '',
         '| حالة البيتكوين | صفقات | متوسط R | المدى 95% | 2023+ | المدى 95% (2023+) | تكلفة مضاعفة وتأخير ساعة | من غير أحسن 3 | كل العملات | الحكم |', '|' + '---|' * 10]
    for g, n in (('UP', 'صاعد'), ('RANGE', 'عرضي')):
        o = res[g]['judged']; q = res[g]['all_tradeable']; L.append(f"| {n} | {o['n']} | {o.get('mean')} | {ci(o.get('ci'))} | {o.get('mean_2023')} ({o.get('n_2023')}) | {ci(o.get('ci_2023'))} | {o.get('stress_mean')} | {o.get('without_top3')} | {q.get('mean')} ({q['n']}) | {W[res[g]['verdict']]} |")
    for k, x in acc.items():
        if x: L += ['', f"**{'الدفتر الحي' if k == 'live' else 'للعلم: الحالتين بنص % للصفقة'}** ({R if k != 'live' else rate}): {x['trades']} صفقة · {x['mean_r']:+.3f}R · سنوي {x['cagr_pct']}% · أقصى تراجع بالمفتوح {x['maxdd_marked_pct']}% · ترتيب عشوائي: سنوي {x['random_orders']['cagr_p5_p50_p95']} وتراجع {x['random_orders']['dd_p5_p50_p95']} · محاكاة سنة: {x['mc']}", '', ' · '.join(f'{y}: {v:+.1f}%' for y, v in x['years'].items())]
    L += ['', 'أكبر 10 صفقات: ' + ' · '.join(f"{b['sym']} {b['t'][:10]} {b['R']:+.1f}R" for b in big[:10]), '', f"صفقات اتشالت لعدم وجود تمويل: {dropped}"]
    open(os.path.join(a.out, 'trend2-latest.md'), 'w', encoding='utf-8').write('\n'.join(L) + '\n'); print('\n'.join(L)); print('failed', failed)


if __name__ == '__main__': main()
