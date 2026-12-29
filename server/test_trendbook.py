"""Regime book: 1) signals, trades and BTC state identical to research/backtest.py 2) limits and failure cases.
Usage: python server/test_trendbook.py research"""
import json, os, sys
import numpy as np, pandas as pd
sys.path.insert(0, sys.argv[1]); import backtest as bt, trend_test2 as t2, trendbook as tb, council as cn
H, H4, D = tb.HR, tb.H4, tb.DAY; T0 = 1735689600000                    # 2025-01-01 00:00 UTC
R = json.load(open(os.path.join(sys.argv[1], 'rules.json'))); R = R if isinstance(R, list) else R['rules']
RULE = dict(next(r for r in R if r['id'] == 'dss_pyramid'), regime=['UP', 'RANGE'])

def coin(seed, days=420):
    r = np.random.default_rng(seed); n = days * 24; x = r.normal(0, .008, n) + .0009 * np.sin(np.arange(n) / r.uniform(150, 420) + seed)
    c = np.exp(np.cumsum(x)); o = np.r_[1, c[:-1]]; w = np.abs(r.normal(0, .004, (2, n)))
    return [[T0 + i * H, o[i], max(o[i], c[i]) * (1 + w[0, i]), min(o[i], c[i]) * (1 - w[1, i]), c[i]] for i in range(n)]
def frame(B): d = pd.DataFrame(B, columns=['t', 'o', 'h', 'l', 'c']); d['v'] = 1e9; d.index = pd.to_datetime(d.t, unit='ms', utc=True); return d.drop(columns='t')
def agg(B, ms):
    out = []
    for t, o, h, l, c in B:
        k = t - t % ms
        if out and out[-1][0] == k: q = out[-1]; q[2] = max(q[2], h); q[3] = min(q[3], l); q[4] = c
        else: out.append([k, o, h, l, c])
    return out

def parity():
    ns = nt = nm = 0; exits = {}
    for seed in range(10):
        B = coin(seed); f = bt.features(frame(B)); K4, KD = agg(B, H4), agg(B, D)
        ctx = pd.DataFrame({'regime': 'UP', 'mood': 'pullback', 'r7': 0.0}, index=f.index)
        ref = [int(c[0].timestamp() * 1000) + H for c in bt.candidates('X', f, ctx, RULE)]; ref = [t for t in ref if t >= T0 + 330 * D and t + 481 * H <= B[-1][0]]
        mine = []
        for t in range(T0 + 330 * D, B[-1][0] - 481 * H + 1, H4):
            a = [k for k in K4 if k[0] + H4 <= t][-499:]; b = [k for k in KD if k[0] + D <= t][-499:]
            if tb.signal(a, b, t): mine.append(t)
        assert ref == mine, (seed, len(ref), len(mine)); ns += len(ref)
        for t in ref:
            r = t2.walk(f, pd.Timestamp(t - H, unit='ms', tz='UTC'), .2); i = (t - T0) // H; a4 = cn.atr4h([k for k in K4 if k[0] + H4 <= t]); p = B[i][1]; risk = 2.5 * a4
            if r is None: assert not .0134 <= risk / p <= .25; continue
            T = {'entry': p, 'stop': p + risk, 'risk': risk, 'best': p, 'bars': 0}; e = None
            for b in B[i:]:
                e = tb.step(T, b, cn.atr4h([k for k in K4 if k[0] + H4 <= b[0] + H][-20:]))
                if e: break
            c = tb.finish(T, *e, 0, .2); assert abs(c['R'] - r['R']) < 1e-6 and (c['why'] == 'time') == (r['why'] == 'time'), (seed, t, c['R'], c['why'], r); nt += 1; exits[c['why']] = exits.get(c['why'], 0) + 1
        x = bt.btc_context(frame(B), pd.Series(np.nan, index=f.index))                 # BTC state, day by day
        for d in range(210, 420, 3):
            g, m = tb.market(KD[:d]); y = x.iloc[d * 24]; ym = y.mood if y.mood in ('deep', 'pullback') else 'other'; assert (g, m) == (y.regime, ym), (seed, d, g, m, y.regime, y.mood); nm += 1
    print(f'parity: {ns} signals, {nt} trades {exits}, {nm} days of BTC state identical to the historical test')
    T = {'entry': 100, 'stop': 90, 'risk': 5, 'best': 80, 'bars': 9, 'add': 95}; assert tb.step(T, [0, 97, 98, 96, 97], 1) == (97, 'trail')      # gap past the stop: the open, not the stop

class Fake:
    def __init__(s, B): s.B = B; s.now = 0; s.fail = False; s.btc = None; s.px = None
    def bars(s, tf, sym, n):
        if s.fail: raise OSError('network down')
        ms = tb.Feed.MS[tf]; return [k for k in agg(s.B, ms) if k[0] + ms <= s.now][-int(n):]
    def funding(s, *a): return 0.001
    def btc_daily(s): return s.btc
    def liquid(s, n): return [f'C{i}USDT' for i in range(40)]
    def mean_volume(s, sym, n): return 1e8 - int(sym[1:-4])
    def quote(s, sym): return s.px or next(b[1] for b in s.B if b[0] == s.now - s.now % H), 1e8

def cases():
    for seed in range(20):
        B = coin(seed); K4, KD = agg(B, H4), agg(B, D); t = next((t for t in range(T0 + 330 * D, B[-1][0] - 500 * H, H4) if tb.signal([k for k in K4 if k[0] + H4 <= t][-499:], [k for k in KD if k[0] + D <= t][-499:], t)), None)
        if t: break
    f = Fake(B); mk = lambda up: [[i * D, 0, v * 1.0, v, v] for i, v in enumerate(up)]
    rise = [100 + i for i in range(260)]; pull = rise[:-6] + [rise[-7] * k for k in (.98, .96, .95, .94, .93, .92)]; fall = [400 - i for i in range(260)]
    f.now = t + 2 * 60_000; f.btc = mk(fall); st = tb.run_round(f, tb.new_state(), f.now); assert not st['open'] and not st['market']['on'], 'a falling market opens nothing'
    f.btc = mk(rise); st = tb.run_round(f, tb.new_state(), f.now); assert not st['open'] and st['market']['regime'] == 'UP', 'UP without a pullback opens nothing'
    side = mk([300 - i for i in range(200)] + [100 + i * .1 for i in range(60)]); side[-30][2] = 130.0; f.btc = side; st = tb.run_round(f, tb.new_state(), f.now); assert st['market']['regime'] == 'RANGE' and st['market']['mood'] == 'deep' and not st['open'], ('RANGE failed the test', st['market'])
    f.btc = mk(pull); assert tb.market(f.btc) == ('UP', 'pullback'), tb.market(f.btc)
    st = tb.run_round(f, tb.new_state(), f.now); assert len(st['open']) == 8 and len(st['pool'][1]) == 30, 'at most 2 % open risk'; assert sum('2%' in x['text'] for x in st['log']) == 22
    tb.run_round(f, st, f.now + 60_000); assert len(st['open']) == 8, 'no second look at the same 4h close'
    f.fail = True; f.now += 3 * H; tb.run_round(f, st, f.now); assert len(st['open']) == 8 and st['scan']['errors'], 'a network failure closes nothing'
    f.fail = False; f.now = t + 490 * H; e = st['equity']; tb.run_round(f, st, f.now); assert not st['open'] and len(st['closed']) == 8 and abs(st['equity'] - e - sum(c['R'] * c['risk_usd'] for c in st['closed'])) < 1e-9
    st = tb.new_state(); f.now = t + 90 * 60_000; tb.run_round(f, st, f.now); assert not st['open'], 'late signal ignored'
    now = T0 + 400 * D + 5 * H; z = {'R': -1.0, 'risk_pct': .25, 'entry_t': 0}
    st = tb.new_state(); st['closed'] = [dict(z, exit_t=now)] * 4; assert tb.allowed(st, now) == 'حد خسارة اليوم'
    st['closed'] = [dict(z, exit_t=now - 2 * D)] * 12; assert tb.allowed(st, now) == 'حد خسارة الأسبوع'
    st = tb.new_state(); st['peak'] = 1000; st['equity'] = 870; tb.review(st); assert st['halt'] and tb.allowed(st, now)
    print('cases: closed in DOWN, pullback only, 2 % cap, one look per close, network failure, 20-day exit, funding, late signal, day / week stops, kill line')

parity(); cases()
