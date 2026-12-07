"""
Explosion study 4 — STAGED ENTRY (Ashraf, 7 Dec 2026: «طبقات بتأكد بعض، وكل طبقة لها وزن» → «سجل وشغل»).

Study 3 showed the trade-off: an early sign (quiet volume, Q1) lifts the chance of +30 % in 72 h only ×2, the late detector (L0: +3 % candle on
2.5× volume) lifts it ×4 but fires after the coin is already up ~8 % (15 % above its low). Question: does entering in STAGES — a small «scout»
at the early sign, the rest only when the late layer confirms — beat waiting for the late layer alone? The weight of each layer becomes the SIZE.
It is not a test of independent information sources (both layers come from the same 4h candles; the collector will bring the others).

PRE-REGISTERED (7 Dec 2026, before any result; changing anything = a new file version reported as such). Same data, universe, eligibility,
features, rules Q1 / L0, cooldown (6 candles per coin per rule), costs (0.2 % round trip per tranche) and trade plan (stop −8 %, target +25 %, out after
72 h, a candle touching both = stop) as research/pumps3.py; Train 2022–2023, holdout 2024 → now.
  arm A  «late only»:  at every L0 alert buy size 1.0 at the next open.
  arm B  «staged»:     at every Q1 alert (the scout) buy size 0.5 at the next open; if an L0 alert appears on the same coin within the next 6 candles while the
                       scout has neither been stopped nor reached its target, buy another 0.5 at the open after that L0 candle. Each tranche has its own stop / target /
                       72 h clock measured from its own entry. L0 alerts with no scout before them are NOT traded in arm B.
  arm C  «scout only»: the Q1 scout, size 0.5, never added to.
  metrics per arm: mean profit per EVENT as a share of a full-size (1.0) trade; mean profit per unit of capital actually deployed (sum of profit ÷ sum of size);
                       t on daily sums of profit (day of the event's first entry); holdout halves; by year; the share of scouts that were confirmed and the result of
                       confirmed vs unconfirmed scouts (descriptive only).
  verdict (holdout): arm B is «worth building» only if its profit per unit of capital > 0 after costs, t ≥ 2 on daily sums, BOTH holdout halves > 0, 2024 → now
                       positive in at least 2 of the 3 calendar years 2024 / 2025 / 2026, AND it beats arm A on profit per unit of capital. Otherwise «no edge found».
Limits: 4h candles only; the add happens at the next 4h open (a real system is faster); the confirmation layer is not independent of the scout.
Usage: python research/pumps4.py --universe universe.json [--out research/out] [--cache research/cache4h] [--from 2022-01]
"""
import argparse, concurrent.futures as cf, datetime as dt, json, math, os, sys, time
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pumps as P1, pumps3 as P3

COST = P3.COST; TRAIN_END = P3.TRAIN_END


def keep_cooldown(idx, gap=6):
    out, last = [], -99
    for i in idx:
        if i - last >= gap: out.append(int(i)); last = i
    return out


def tranche(df, i):
    """Net result of a tranche whose DECISION candle is i (entry = open of i+1). None when the 72 h window is not complete."""
    r = P3.trade(df, i)
    return None if r != r else r


def alive_until(df, i, j):
    """Scout entered at the open of i+1; is it still open (no stop, no target) through candle j (inclusive)?"""
    O, L, H = df.o.values, df.l.values, df.h.values; e = O[i + 1]
    for k in range(i + 1, j + 1):
        if L[k] <= e * .92 or H[k] >= e * 1.25: return False
    return True


def stats(rows):
    X = pd.DataFrame(rows, columns=['day', 'pnl', 'size', 'conf', 'sym']) if rows else pd.DataFrame(columns=['day', 'pnl', 'size', 'conf', 'sym'])
    if not len(X): return {'n': 0}
    o = {'n': int(len(X)), 'coins': int(X.sym.nunique()), 'mean_per_event_pct': round(float(X.pnl.mean()) * 100, 3),
         'per_capital_pct': round(float(X.pnl.sum() / X['size'].sum()) * 100, 3), 'capital_per_event': round(float(X['size'].mean()), 3)}
    ds = X.groupby('day').pnl.sum(); t = P3.tstat(ds.values)
    if t == t: o['t'] = round(t, 2); o['days'] = int(len(ds))
    return o


def split(rows):
    tr = [r for r in rows if r[0] < TRAIN_END]; ho = sorted([r for r in rows if r[0] >= TRAIN_END], key=lambda r: r[0]); h = len(ho) // 2
    S = {'all': stats(rows), 'train': stats(tr), 'holdout': stats(ho), 'ho_half1': stats(ho[:h]), 'ho_half2': stats(ho[h:])}
    S['by_year'] = {str(y): stats([r for r in rows if r[0].year == y]) for y in sorted({r[0].year for r in rows})}
    S['by_year'] = {y: {k: v for k, v in d.items() if k in ('n', 'per_capital_pct')} for y, d in S['by_year'].items()}
    return S


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--universe', required=True); ap.add_argument('--out', default='research/out')
    ap.add_argument('--cache', default='research/cache4h'); ap.add_argument('--from', dest='start', default='2022-01'); ap.add_argument('--limit', type=int, default=0)
    a = ap.parse_args(); os.makedirs(a.out, exist_ok=True); os.makedirs(a.cache, exist_ok=True)
    start = tuple(map(int, a.start.split('-'))); t0 = time.time()
    U = json.load(open(a.universe))['pairs']
    syms = [s for s, v in U.items() if s.endswith('USDT') and not P1.SKIP.search(s) and s not in P1.STABLE and v and v.get('first') and v.get('last') and v['last'] >= a.start]
    if a.limit: syms = syms[:a.limit]
    prev_m = (dt.date.today().replace(day=1) - dt.timedelta(days=1)).strftime('%Y-%m'); latest = json.load(open(a.universe))['meta'].get('latest_month', prev_m)
    last_of = lambda s: prev_m if ((U.get(s) or {}).get('last') or latest) >= latest else U[s]['last']
    data = {}
    with cf.ThreadPoolExecutor(16) as ex:
        fut = {ex.submit(P1.load, s, (U.get(s) or {}).get('first') or a.start, last_of(s), start, a.cache): s for s in syms}
        for fu in cf.as_completed(fut):
            s = fut[fu]
            try: df = fu.result()
            except Exception as e: print(s, 'failed', e, flush=True); continue
            if df is not None and len(df) > 400: data[s] = df
    print(f'loaded {len(data)} pairs in {time.time() - t0:.0f}s', flush=True)
    A, B, C, conf_r, unconf_r = [], [], [], [], []
    for s, df in data.items():
        f = P3.prep(df).replace([np.inf, -np.inf], np.nan)
        ok = f.ok.values & f.hit.notna().values & f.run24.notna().values
        day = (df.index + pd.Timedelta('4h')).floor('D')
        l0_all = np.flatnonzero(ok & f.L0.values.astype(bool))
        for i in keep_cooldown(l0_all):                                   # arm A
            r = tranche(df, i)
            if r is not None: A.append((day[i], r, 1.0, 0, s))
        l0_set = set(int(x) for x in l0_all)
        for i in keep_cooldown(np.flatnonzero(ok & f.Q1.values.astype(bool))):   # arms B and C
            r1 = tranche(df, i)
            if r1 is None: continue
            C.append((day[i], .5 * r1, .5, 0, s))
            j = next((k for k in range(i + 1, i + 7) if k in l0_set and alive_until(df, i, k)), None)
            r2 = tranche(df, j) if j is not None else None
            if r2 is not None:
                B.append((day[i], .5 * r1 + .5 * r2, 1.0, 1, s)); conf_r.append((day[i], r1, 1.0, 1, s))
            else:
                B.append((day[i], .5 * r1, .5, 0, s)); unconf_r.append((day[i], r1, 1.0, 0, s))
    rep = {'app': 'sonar-pumps4', 'v': 1, 'at': dt.datetime.now(dt.timezone.utc).isoformat()[:19] + 'Z', 'pairs_loaded': len(data), 'seconds': round(time.time() - t0), 'arms': {}}
    for k, rows, name in (('A', A, 'المتأخر لوحده: دخول كامل عند الكاشف المتأخر'), ('B', B, 'على مراحل: كشاف بنص حجم، والنص التاني لما المتأخر يأكد'), ('C', C, 'الكشاف لوحده بنص حجم')):
        rep['arms'][k] = {'name': name, 'stats': split(rows)}
    sc = pd.DataFrame(B, columns=['day', 'pnl', 'size', 'conf', 'sym']); ho = sc[sc.day >= TRAIN_END]
    rep['confirmed_share_holdout_pct'] = round(float(ho.conf.mean()) * 100, 1) if len(ho) else None
    rep['scout_first_tranche_holdout'] = {'confirmed': stats([r for r in conf_r if r[0] >= TRAIN_END]), 'unconfirmed': stats([r for r in unconf_r if r[0] >= TRAIN_END])}
    SB, SA = rep['arms']['B']['stats'], rep['arms']['A']['stats']
    h, h1, h2 = SB['holdout'], SB['ho_half1'], SB['ho_half2']
    yrs = [SB['by_year'].get(y, {}).get('per_capital_pct', -1) for y in ('2024', '2025', '2026')]
    good = (h.get('n', 0) >= 100 and h['per_capital_pct'] > 0 and h.get('t', 0) >= 2 and h1.get('per_capital_pct', -1) > 0 and h2.get('per_capital_pct', -1) > 0
            and sum(1 for y in yrs if y > 0) >= 2 and h['per_capital_pct'] > SA['holdout'].get('per_capital_pct', 1e9))
    rep['verdict'] = ['proven', 'المراحل بتكسب وبتغلب المتأخر لوحده'] if good else ['no', 'مفيش ميزة']
    json.dump(rep, open(os.path.join(a.out, 'pumps4-latest.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=str)
    L = [f"# دراسة الانفجار 4 — الدخول على مراحل ({len(data)} عملة، شمعة 4س، 2022 → الآن)", '',
         '| الطريقة | أحداث (2024→) | ربح الحدث | ربح لكل وحدة رأس مال | t | النص 1 / 2 | السنين 2024 / 25 / 26 |', '|' + '---|' * 7]
    for k in 'ABC':
        S = rep['arms'][k]['stats']; h = S['holdout']; g = lambda x: '—' if not x.get('n') else f"{x['per_capital_pct']:+.2f}%"
        y = S['by_year']; yy = ' / '.join(g(y.get(v, {'n': 0})) if y.get(v, {}).get('n') else '—' for v in ('2024', '2025', '2026'))
        L.append(f"| {k}: {rep['arms'][k]['name']} | {h.get('n', 0)} | {h.get('mean_per_event_pct', '—')}% | {h.get('per_capital_pct', '—')}% | {h.get('t', '—')} | {g(S['ho_half1'])} / {g(S['ho_half2'])} | {yy} |")
    L += ['', f"نسبة الكشافات اللي اتأكدت (2024→): {rep['confirmed_share_holdout_pct']}%", f"الحكم: {rep['verdict'][1]}"]
    open(os.path.join(a.out, 'pumps4-latest.md'), 'w', encoding='utf-8').write('\n'.join(L) + '\n'); print('\n'.join(L))


if __name__ == '__main__': main()
