"""
Regime-map test — do the "proven" slow rules hold on coins that were NEVER used to design them, each only in its own market state,
and what does the account look like under the risk governor? (28 Dec 2026, Ashraf: «عالج كل شي واعمل تحديث يصحح المسار»)

Why: the decisions account has taken nothing since 26 Nov, and the obvious fix (feed it the proven rules) hides a trap: in
backtest-latest (27 Dec) the daily swing short earns in UP (+0.58R) and is flat in DOWN (+0.03R, t 0.3) — the state we have been in
since the start. The council's setup also looked proven on the 8-year list and failed on new coins. So nothing goes live before this.

PRE-REGISTERED (before any result; changing anything below = a new version, reported as such):
  rules     specs copied from research/rules.json, unchanged except the regime limit (chosen from the 20 majors' table, so the 20 majors
            are NOT evidence here):
              S1 dss_pyramid            only UP / RANGE         (DOWN +0.03R, REBOUND n 26)
              S2 sweep_hi_20d_short_down only DOWN / REBOUND    (as registered)
              L1 dsl_pyramid_regime     only UP / RANGE         (as registered)
              L2 brk_hi_55d_trail       only UP                 (RANGE +0.07R, t 0.6)
            S1 in DOWN / REBOUND is also run as a CONTROL («S1x»), to check the claim that it has no edge there.
  code      the SAME functions as the 8-year numbers: backtest.features / candidates / simulate.
  data      Binance spot 1h, every USDT pair ever listed, delisted included, no leveraged tokens or stablecoins.
  groups    B  = not one of the 20 design majors, 24 h quote volume before the signal >= $5M
            P  = B and in the top 30 coins by the mean daily quote volume of the previous 30 days AT THAT TIME (what we could really trade)
            M  = the 20 design majors (replication only)
  filters   stop distance >= 1.34 % (costs <= 0.15R), one trade per coin and rule at a time.
  costs     0.2 % round trip per unit; funding from the USDT-M archive where the coin had a perp (short receives positive funding, long
            pays it); a trade without archive data gets the average charge of its rule. The judged number is AFTER funding.
  verdict   per rule, on B after funding: HOLDS = n >= 150, mean >= +0.05R, t >= 2 on daily sums, mean > 0 in 2023 -> now, mean > 0
            without its best 3 coins, AND mean > 0 on P. PARTLY = mean > 0 and t >= 1 on B. FAILS = anything else.
            Only HOLDS rules may open new paper trades. PARTLY and FAILS do not.
  account   the HOLDS rules together (and, for information, all four) on the tradeable list (top 30 at that time, majors included):
            0.5 % risk per trade, at most 2 % open risk per side, one trade per coin, no new trades after -1 % in a day or -3 % in 7 days.
            Monte Carlo: 20-day blocks of the account's daily returns, 5,000 one-year paths. Written stop line for the live paper
            account = the 95th percentile of one-year max drawdown.
Limits: spot candles for futures trades, 1h bars (stop and target in one bar = stop), drawdown on closed trades only (open losses are
not marked), no order book, no exchange failures.
Usage: python research/trend_test.py --universe universe.json [--out research/out] [--cache research/cache1h]
"""
import argparse, concurrent.futures as cf, json, os, sys, time
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import backtest as bt, council_test as ct

ORDER = [('S1', 'dss_pyramid', ['UP', 'RANGE']), ('S2', 'sweep_hi_20d_short_down', ['DOWN', 'REBOUND']),
         ('L1', 'dsl_pyramid_regime', ['UP', 'RANGE']), ('L2', 'brk_hi_55d_trail', ['UP']), ('S1x', 'dss_pyramid', ['DOWN', 'REBOUND'])]
NAME = {'S1': 'شورت سوينج + تعزيز (صاعد/عرضي)', 'S2': 'شورت الاختراق الكاذب (نازل/ارتداد)', 'L1': 'لونج سوينج + تعزيز (صاعد/عرضي)', 'L2': 'كسر قمة 55 يوم (صاعد)', 'S1x': 'للمقارنة: الشورت السوينج والسوق نازل'}
COST, MIN_STOP, MIN_LIQ, TOP = 0.2, 1.34, 5e6, 30
GOV = {'risk': 0.5, 'side': 2.0, 'day': 1.0, 'week': 3.0}


def rules():
    R = json.load(open(os.path.join(bt.HERE, 'rules.json'))); R = R if isinstance(R, list) else R['rules']; R = {r['id']: r for r in R}
    return {k: dict(R[i], regime=g) for k, i, g in ORDER}


def one(args):
    """all trades of one coin + its daily quote volume"""
    sym, first, last, cache, ctx, RU = args
    try:
        df = ct.load(sym, first, last, cache)
        if df is None: return sym, [], None
        f = bt.features(df); q = df.v * df.c; liq = q.rolling(24).sum(); out = []
        for k, rule in RU.items():
            busy = None
            for t, s, sg in bt.candidates(sym, f, ctx, rule):
                if busy is not None and busy > t: continue
                r = bt.simulate(f, t, sg, rule, COST)
                if not r or r['stop_pct'] < MIN_STOP: continue
                busy = r['exit_t']; out.append(dict(r, sym=sym, side=sg, rule=k, liq=float(liq.get(t, np.nan)), reg=ctx.regime.get(t)))
        return sym, out, q.resample('1D').sum()
    except Exception as e: return sym, None, str(e)[:150]


def judge(B, P):
    a, ho, x = B['all'], B.get('holdout', {}), B.get('without_top3_coins', {})
    ok = {'n>=150': a.get('n', 0) >= 150, 'mean>=0.05': a.get('mean', -1) >= .05, 't>=2': a.get('t', 0) >= 2, '2023+': ho.get('mean', -1) > 0, 'without top 3': x.get('mean', -1) > 0, 'top 30': P['all'].get('mean', -1) > 0}
    if all(ok.values()): return 'holds', ok
    return ('partly' if a.get('mean', -1) > 0 and a.get('t', 0) >= 1 else 'fails'), ok


def account(T, gov=GOV):
    """trades in time order through the governor; equity moves when a trade closes. Returns daily returns (%) + what was refused"""
    ev, open_, eq, taken, no = [], [], 100.0, [], {}
    D = pd.Timedelta('1D'); closed = []
    def settle(t):
        nonlocal eq, open_
        for x in sorted([x for x in open_ if x['exit_t'] <= t], key=lambda x: x['exit_t']): p = x['Rn'] * gov['risk']; eq *= 1 + p / 100; closed.append((x['exit_t'], p))
        open_ = [x for x in open_ if x['exit_t'] > t]
    for r in T.sort_values(['t', 'sym']).to_dict('records'):
        t = r['t']; settle(t); d0 = t.floor('D'); why = None
        if any(x['sym'] == r['sym'] for x in open_): why = 'coin'
        elif gov.get('side') and sum(gov['risk'] for x in open_ if x['side'] == r['side']) + gov['risk'] > gov['side'] + 1e-9: why = 'side'
        elif gov.get('day') and sum(p for a, p in closed[-200:] if a >= d0) <= -gov['day']: why = 'day'
        elif gov.get('week') and sum(p for a, p in closed[-400:] if a >= t - 7 * D) <= -gov['week']: why = 'week'
        if why: no[why] = no.get(why, 0) + 1; continue
        open_.append(r); taken.append(r)
    settle(pd.Timestamp.max.tz_localize('UTC'))
    if not closed: return None
    s = pd.Series([p for a, p in closed], index=pd.DatetimeIndex([a for a, p in closed])).resample('1D').sum()
    e = (1 + s / 100).cumprod(); yrs = max(.1, (s.index[-1] - s.index[0]).days / 365.25); dd = (1 - e / e.cummax()) * 100
    Rn = [x['Rn'] for x in taken]
    o = {'trades': len(taken), 'refused': no, 'per_month': round(len(taken) / yrs / 12, 1), 'win_pct': round(100 * float(np.mean([x > 0 for x in Rn])), 1), 'mean_r': round(float(np.mean(Rn)), 3),
         'cagr_pct': round((float(e.iloc[-1]) ** (1 / yrs) - 1) * 100, 1), 'maxdd_pct': round(float(dd.max()), 1), 'years': {str(y): round((float((1 + g / 100).prod()) - 1) * 100, 1) for y, g in s.groupby(s.index.year)}}
    rng = np.random.default_rng(28122026); v = s.values; n, L = len(v), 20
    if n > 200:
        st = rng.integers(0, n - L, size=(5000, 19)); path = np.concatenate([v[st + i][:, :, None] for i in range(L)], axis=2).reshape(5000, -1)[:, :365]
        E = np.cumprod(1 + path / 100, axis=1); pk = np.maximum.accumulate(np.maximum(E, 1), axis=1); mdd = ((1 - E / pk).max(axis=1)) * 100; y = (E[:, -1] - 1) * 100
        o['mc'] = {'year_median_pct': round(float(np.median(y)), 1), 'year_p5_pct': round(float(np.percentile(y, 5)), 1), 'year_p95_pct': round(float(np.percentile(y, 95)), 1), 'losing_year_pct': round(float((y < 0).mean() * 100), 1),
                   'dd_median_pct': round(float(np.median(mdd)), 1), 'dd_p95_pct': round(float(np.percentile(mdd, 95)), 1), 'dd_over_20_pct': round(float((mdd > 20).mean() * 100), 1)}
    return o


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--universe', required=True); ap.add_argument('--out', default=os.path.join(bt.HERE, 'out')); ap.add_argument('--cache', default=os.path.join(bt.HERE, 'cache1h')); ap.add_argument('--limit', type=int, default=0)
    a = ap.parse_args(); os.makedirs(a.out, exist_ok=True); os.makedirs(a.cache, exist_ok=True); t0 = time.time(); RU = rules()
    U = json.load(open(a.universe))['pairs']; maj = set(bt.UNIVERSE)
    syms = [s for s in sorted(U) if s.endswith('USDT') and not ct.SKIP.search(s) and s[:-4] not in ct.STABLE and U[s] and U[s].get('first') and U[s].get('last')]
    if a.limit: syms = [s for s in syms if s in maj][:a.limit] + [s for s in syms if s not in maj][:a.limit]
    def fetch(s):
        try: ct.load(s, U[s]['first'], U[s]['last'], a.cache)
        except Exception as e: print(f'{s}: {e}', flush=True)               # tried again (and reported) in one()
    with cf.ThreadPoolExecutor(12) as ex: list(ex.map(fetch, syms))   # download first, then compute in processes
    btc = ct.load('BTCUSDT', U['BTCUSDT']['first'], U['BTCUSDT']['last'], a.cache); ctx = bt.btc_context(btc, pd.Series(np.nan, index=btc.index))
    rows, vol, failed = [], {}, {}
    with cf.ProcessPoolExecutor(os.cpu_count() or 2) as ex:
        for s, r, q in ex.map(one, [(s, U[s]['first'], U[s]['last'], a.cache, ctx, RU) for s in syms]):
            if r is None: failed[s] = q; continue
            rows += r
            if q is not None: vol[s] = q
    T = pd.DataFrame(rows)
    if not len(T): sys.exit('no trades at all — data problem')
    rank = pd.DataFrame(vol).rolling(30, min_periods=20).mean().shift(1).rank(axis=1, ascending=False)                       # known before the day starts
    T['rank'] = [rank.at[t.floor('D'), s] if t.floor('D') in rank.index else np.nan for t, s in zip(T.t, T.sym)]
    T = T[T.liq >= MIN_LIQ].copy()
    def fund(r):
        try:
            F = [x for ym in ct.months((r.t.year, r.t.month), (r.exit_t.year, r.exit_t.month)) for x in ct.funding(r.sym, ym, a.cache)]
            if not F: return np.nan
            lo, hi = r.t.value // 10**6, r.exit_t.value // 10**6 + 3600_000
            return -r.side * sum(x[1] for x in F if lo < x[0] <= hi) * 100 / r.stop_pct
        except Exception: return np.nan
    with cf.ThreadPoolExecutor(12) as ex: T['fund_r'] = list(ex.map(fund, list(T.itertuples())))
    T['Rn'] = T.R + T.fund_r.fillna(T.groupby('rule').fund_r.transform('mean')).fillna(0)
    T['major'] = T.sym.isin(maj); T['top'] = T['rank'] <= TOP
    out = {}
    for k in RU:
        X = T[T.rule == k]; B, P, M = X[~X.major], X[~X.major & X.top], X[X.major]
        S = {'B': ct.block(B, 'Rn'), 'P': ct.block(P, 'Rn'), 'M': ct.block(M, 'Rn'), 'B_before_funding': ct.block(B)['all'], 'fund_mean_r': None if X.fund_r.isna().all() else round(float(X.fund_r.mean()), 3),
             'fund_coverage_pct': round(100 * float(X.fund_r.notna().mean()), 1) if len(X) else 0, 'B_by_regime': {g: bt.stats(x.Rn.values, x.t.dt.floor('D').astype(str).values) for g, x in B.groupby('reg')}}
        S['verdict'], S['checks'] = judge(S['B'], S['P']); out[k] = S
    live = [k for k in ('S1', 'S2', 'L1', 'L2') if out[k]['verdict'] == 'holds']; tr = T[T.top]
    acc = {'holds': account(tr[tr.rule.isin(live)]) if live else None, 'all_four': account(tr[tr.rule != 'S1x']), 'all_four_no_governor': account(tr[tr.rule != 'S1x'], {'risk': GOV['risk']})}
    rep = {'app': 'sonar-trend-test', 'v': 1, 'registered': '2026-12-28', 'at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'coins': len(vol), 'failed': failed, 'from': str(T.t.min())[:10], 'to': str(T.t.max())[:10],
           'rules': out, 'live': live, 'account': acc, 'governor': GOV, 'top_n': TOP, 'regime_now': str(ctx.regime.iloc[-1]), 'seconds': round(time.time() - t0)}
    json.dump(rep, open(os.path.join(a.out, 'trend-latest.json'), 'w'), ensure_ascii=False, indent=1, default=str)
    f = lambda s: '—' if not s.get('n') else f"{s['mean']:+.3f} ({s['n']})"; V = {'holds': '✅ صمدت', 'partly': '🟡 موجبة بس ناقصة شرط', 'fails': '❌ ما صمدتش'}
    L = [f"# خريطة القواعد حسب حالة السوق — {rep['from']} → {rep['to']}", '', f"{len(vol)} عملة (منها المشطوبة) · مصاريف {COST}% · بعد التمويل · الشروط مكتوبة في أول `research/trend_test.py` قبل النتيجة", '',
         '| القاعدة | عملات جديدة (الحكم) | t | كسب % | 2023+ | من غير أحسن 3 | أكبر 30 عملة وقتها | العشرين الأصليين | التمويل | الحكم |', '|' + '---|' * 10]
    for k, S in out.items():
        b = S['B']; L.append(f"| {NAME[k]} | {f(b['all'])} | {b['all'].get('t', '—')} | {b['all'].get('win', '—')} | {f(b.get('holdout', {}))} | {f(b.get('without_top3_coins', {}))} | {f(S['P']['all'])} | {f(S['M']['all'])} | {S['fund_mean_r']} | {V[S['verdict']]} |")
    L += ['', '## الحساب بمدير المخاطر (0.5% للصفقة · 2% للاتجاه · وقف يوم 1% وأسبوع 3%)', '', '| | صفقات | في الشهر | كسب % | متوسط R | سنوي % | أقصى تراجع % | سنة وسيطة (محاكاة) | احتمال سنة خسرانة | تراجع 95% |', '|' + '---|' * 10]
    for k, n in [('holds', 'القواعد اللي صمدت'), ('all_four', 'الأربعة (للعلم)'), ('all_four_no_governor', 'الأربعة من غير مدير مخاطر')]:
        x = acc[k]
        if x: m = x.get('mc', {}); L.append(f"| {n} | {x['trades']} | {x['per_month']} | {x['win_pct']} | {x['mean_r']:+.3f} | {x['cagr_pct']} | {x['maxdd_pct']} | {m.get('year_median_pct')} | {m.get('losing_year_pct')} | {m.get('dd_p95_pct')} |")
        else: L.append(f'| {n} | 0 |' + ' |' * 8)
    for k in ('holds', 'all_four'):
        if acc[k]: L += ['', f"{'اللي صمدت' if k == 'holds' else 'الأربعة'} سنة بسنة: " + ' · '.join(f'{y}: {v:+.1f}%' for y, v in acc[k]['years'].items())]
    L += ['', 'الحدود: شموع سبوت ساعة لصفقات فيوتشر · التراجع على الصفقات المقفولة بس · من غير دفتر أوامر.']
    open(os.path.join(a.out, 'trend-latest.md'), 'w', encoding='utf-8').write('\n'.join(L) + '\n'); print('\n'.join(L))
    if failed: print('failed', failed)


if __name__ == '__main__': main()
