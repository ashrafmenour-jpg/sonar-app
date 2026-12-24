"""Tests: 1) parity with research/backtest.py (the code that produced the 8-year numbers) 2) agents' vetoes and limits 3) replay on real collected prices.
Usage: python server/test_council.py research [collected 5-min frame .pkl]"""
import sys, types, math, copy
import numpy as np, pandas as pd
sys.path.insert(0, sys.argv[1]); import backtest as bt, council as sc
H = sc.HR; RULE = {'signal': 'pump', 'min_pump': 1.7, 'pump_h': 240, 'max_age_h': 120, 'mood': None, 'loc': None, 'stop_mode': 'swing12h', 'stop_buf_atr4h': .25, 'be_at_r': None, 'max_hours': 48, 'side': -1, 'trig': 'ema4h', 'tp_r': 1.0, 'regime': ['DOWN', 'REBOUND']}
T0 = 1767225600000

def coin(seed, n=1500):
    r = np.random.default_rng(seed); x = r.normal(0, .012, n)
    for s in r.integers(260, n - 200, 3): L = r.integers(20, 90); x[s:s + L] += r.uniform(.6, 1.3) / L; x[s + L:s + L + 60] -= r.uniform(.1, .6) / 60
    c = np.exp(np.cumsum(x)); o = np.r_[1, c[:-1]]; w = np.abs(r.normal(0, .006, (2, n)))
    return [[T0 + i * H, o[i], max(o[i], c[i]) * (1 + w[0, i]), min(o[i], c[i]) * (1 - w[1, i]), c[i]] for i in range(n)]

def frame(B): d = pd.DataFrame(B, columns=['t', 'o', 'h', 'l', 'c']); d['v'] = 1.0; d.index = pd.to_datetime(d.t, unit='ms', utc=True); return d.drop(columns='t')

def parity():
    sig = trades = 0
    for seed in range(40):
        B = coin(seed); f = bt.features(frame(B)); ctx = pd.DataFrame({'regime': 'DOWN'}, index=f.index)
        ref = [int(c[0].timestamp() * 1000) + H for c in bt.candidates('X', f, ctx, RULE)]
        ok, _ = sc.pump_state(B); mine = [B[i][0] + H for i in range(1, len(B)) if ok[i] and not ok[i - 1]]
        assert ref == mine, (seed, ref, mine); sig += len(ref)
        for t in ref:                                                         # the cheap pre-filter must never drop a real signal
            i = (t - T0) // H; d0 = t - t % (24 * H); old = [b for b in B[:i] if d0 - 16 * 24 * H <= b[0] < d0]; last = B[max(0, i - 24):i]
            if not old: continue
            w = [d0, max(b[2] for b in old), min(b[3] for b in old)]; assert sc.could_signal({'hi': max(b[2] for b in last), 'lo': min(b[3] for b in last)}, w), (seed, t)
        for t in ref:
            i = (t - T0) // H
            if i + 50 > len(B): continue
            r = bt.simulate(f, pd.Timestamp(t - H, unit='ms', tz='UTC'), -1, RULE, .2)
            win = B[max(0, i - 499):i]; assert sc.hunter_agent(win), 'windowed hunter missed it'
            plan, no = sc.execution_agent(win, B[i][1], dict(sc.CFG, max_cost_r=9))
            assert (plan is None) == (r is None), (no, r)
            if r is None: continue
            tr = dict(plan, sym='X', entry_t=t, hour0=t, from_t=t); c = sc.manage(tr, B[i:i + 50], t + 49 * H, .2, H)
            assert c['why'] == r['why'] and abs(c['R'] - r['R']) < .02 and abs(plan['stop_pct'] - r['stop_pct']) < 1e-6, (c, r); trades += 1
    print(f'parity: {sig} signals and {trades} trades identical to backtest.py')

def units():
    st = sc.new_state(); now = T0 + 3 * 24 * H; plan = {'side': -1, 'stop_pct': 5, 'entry': 1, 'risk': .05}
    z, no = sc.risk_agent(plan, st, now); assert not no and abs(z['risk_usd'] - 5) < 1e-9 and abs(z['notional'] - 100) < 1e-9
    st['open'] = [{'side': -1, 'risk_pct': .5, 'sym': 'A'}] * 3; assert sc.risk_agent(plan, st, now)[1]
    st = sc.new_state(); st['closed'] = [{'sym': 'A', 'R': -1.0, 'risk_pct': .5, 'exit_t': now}] * 2; assert sc.risk_agent(plan, st, now)[1] == 'حد خسارة اليوم'
    st['closed'] = [{'sym': 'A', 'R': -1.0, 'risk_pct': .5, 'exit_t': now - 2 * 24 * H}] * 6; assert sc.risk_agent(plan, st, now)[1] == 'حد خسارة الأسبوع'
    st['closed'] = [{'sym': 'A', 'R': -.2, 'risk_pct': .5, 'entry_t': 0, 'exit_t': 0}] * 30; sc.reviewer_agent(st); assert st['halt'] and sc.risk_agent(plan, st, now)[1]
    s = {'t': now}; st = sc.new_state(); assert sc.skeptic_agent('A', {'t': now - 2 * H}, plan, 1, st, now) and sc.skeptic_agent('A', s, plan, 1.02, st, now) and not sc.skeptic_agent('A', s, plan, 1, st, now)
    up = [[i, 0, 0, 0, 100 + i] for i in range(260)]; assert sc.regime_agent(up)['regime'] == 'UP' and not sc.regime_agent(up)['ok']
    dn = [[i, 0, 0, 0, 400 - i] for i in range(260)]; assert sc.regime_agent(dn)['regime'] == 'DOWN' and sc.regime_agent(dn)['ok'] and not sc.regime_agent(dn[:100])['ok']
    T = [{'sym': k, 'vol': 1e8, 'bid': .9999, 'ask': 1.0001} for k in ('龙虾USDT', 'BTCUSDT', 'NVDAUSDT', 'ARXUSDT', 'ARXUSDC')]; assert [x['sym'] for x in sc.scout_agent(T)] == ['ARXUSDT']
    print('units: sizing, exposure, daily/weekly stops, kill rule, late/drift vetoes, regime OK')

class Fake:
    """scripted market for the failure cases the red team reproduced"""
    def __init__(s, B, five, **k): s.B, s.five, s.late, s.fr = B, five, k.get('late', False), k.get('fr', 0.0)
    def bars1h(s, sym, n): return s.B[:-1] if s.late else s.B
    def bars5m(s, sym, n): return s.five
    def daily(s, sym, n): return [[0, 0, max(b[2] for b in s.B[-384:]), min(b[3] for b in s.B[-384:]), 0]]
    def funding(s, sym, a, b): return s.fr
    def btc_daily(s): return [[i, 0, 0, 0, 400 - i] for i in range(260)]
    def tickers(s): return [{'sym': 'PUMPUSDT', 'vol': 1e8, 'bid': .9999, 'ask': 1.0001, 'hi': 0, 'lo': 0}]
    def snapshot(s, sym): return {'price': s.B[-1][4], 'funding': s.fr}

def redteam():
    for seed in range(40):                                                    # find one live signal
        B = coin(seed); ok, _ = sc.pump_state(B); i = next((i for i in range(300, len(B) - 60) if ok[i] and not ok[i - 1]), None)
        if i and sc.execution_agent(B[:i + 1], B[i][4])[0]: break
    W = B[:i + 1]; hour = W[-1][0] + H; p = W[-1][4]; q = lambda t, h=p, l=p, c=p: [t, p, h, l, c]
    f = Fake(W, [], late=True); st = sc.new_state(); sc.run_round(f, st, hour + 60_000); assert not st['open'] and st['scan']['waiting'] == 1
    f.late = False; now = hour + 15 * 60_000; sc.run_round(f, st, now); assert len(st['open']) == 1, 'late candle must be retried'
    t = st['open'][0]; f.five = [q(hour + 10 * 60_000, l=t['target'] * .9), q(hour + 10 * 60_000, h=t['stop'] * 1.1)]
    sc.run_round(f, st, now + 60_000); assert len(st['open']) == 1, 'price action before the entry must not fill'
    f.five = [q(hour + k * 5 * 60_000, l=(t['target'] * .99 if k == 5 else p)) for k in range(4, 7)]; f.fr = -.01; e = st['equity']
    sc.run_round(f, st, hour + 40 * 60_000); c = st['closed'][0]; assert c['why'] == 'target' and abs(c['R'] - (1 - (.2 + 1) / c['stop_pct'])) < 1e-6 and abs(st['equity'] - e - c['R'] * c['risk_usd']) < 1e-9
    st = sc.new_state(); f = Fake(W, []); sc.run_round(f, st, now); sc.run_round(f, st, hour + 51 * H); assert not st['open'] and st['closed'][0]['why'] == 'data'
    assert sc.execution_agent(W, p, sc.CFG, -.02)[1]
    st = sc.new_state(); f = Fake(W, []); sc.run_round(f, st, now, dict(sc.CFG, round_seconds=-1))       # out of time: nothing judged, nothing lost
    assert not st['open'] and st['scan']['pending'] == 1 and not st['done']; sc.run_round(f, st, now + 60_000); assert len(st['open']) == 1
    f = Fake(W, []); f.daily = lambda *a: [[0, 0, 1.0, .9, 0]]; st = sc.new_state(); sc.run_round(f, st, now); assert st['scan']['candidates'] == 0 and not st['open']      # a quiet coin costs no download
    print('red-team cases: retry late data, no fills before entry, funding charged, delisted coin closed, expensive funding refused, time budget, pre-filter')

class Replay:
    """real 5-min mids from the collector → hourly bars; price = mid minus half the spread"""
    def __init__(s, P, S): s.P, s.S = P, S; s.now = 0; s.fail = False
    def bars1h(s, sym, n):
        if s.fail: raise OSError('network down')
        x = s.P[sym]; x = x[(x.index < s.now - s.now % H)]; g = x.groupby(x.index // H); d = pd.DataFrame({'o': g.first(), 'h': g.max(), 'l': g.min(), 'c': g.last()})
        d = d.reindex(range(d.index.min(), d.index.max() + 1)) if len(d) else d
        if d.isna().any().any(): d = d[d.isna().any(axis=1).iloc[::-1].cumsum().iloc[::-1] == 0]      # only the unbroken stretch up to now
        return [[int(k) * H, *map(float, r)] for k, r in zip(d.index[-n:], d.values[-n:])]
    def bars5m(s, sym, n): x = s.P[sym]; x = x[x.index < s.now - 300_000].iloc[-n:]; return [[int(t), v, v, v, v] for t, v in x.items()]
    def funding(s, *a): return 0.0
    def daily(s, sym, n): x = s.P[sym]; x = x[(x.index < s.now - s.now % (24 * H)) & (x.index >= s.now - s.now % (24 * H) - n * 24 * H)]; return [[0, 0, float(x.max()), float(x.min()), 0]] if len(x) else []
    def btc_daily(s): return [[i, 0, 0, 0, 400 - i] for i in range(260)]                              # regime DOWN over these days, as the weekly test reports
    def last(s, sym): x = s.P[sym]; x = x[x.index <= s.now]; return x.iloc[-1] if len(x) and s.now - x.index[-1] < 12 * 60e3 else None
    def day(s, k): x = s.P[k]; return x[(x.index > s.now - 24 * H) & (x.index <= s.now)]
    def tickers(s): return [{'sym': k, 'vol': 1e8, 'bid': v * .9999, 'ask': v * 1.0001, 'hi': float(s.day(k).max()), 'lo': float(s.day(k).min())} for k in s.P if (v := s.last(k))]
    def snapshot(s, sym): return {'price': s.last(sym) * (1 - s.S.get(sym, 3) / 2e4)}

def replay(pkl):
    D = pd.read_pickle(pkl); D = D[(D.ex == 'binance_f') & D.mid.notna()]; P = {k: g.set_index('t').mid.sort_index() for k, g in D.groupby('sym')}
    f = Replay(P, D.groupby('sym').spr_bps.median().to_dict()); st = sc.new_state(); a, b = int(D.t.min()), int(D.t.max())
    for now in range(a - a % H + 11 * 24 * H, b, H): f.now = now + 5 * 60_000; sc.run_round(f, st, f.now)
    for t in st['closed']: print('  closed', t['sym'], pd.to_datetime(t['entry_t'], unit='ms'), t['why'], round(t['R'], 2), f"stop {t['stop_pct']:.1f}%", {k: round(v) for k, v in t['sig'].items() if k in ('pump_pct', 'age_h')})
    for t in st['open']: print('  open  ', t['sym'], pd.to_datetime(t['entry_t'], unit='ms'), f"stop {t['stop_pct']:.1f}%", 'now', round((t['entry'] - f.last(t['sym'])) / t['risk'], 2) if f.last(t['sym']) else 'coin left the collector list')
    print('replay log', [(x['sym'], x['agent'], x['text']) for x in st['log']][:12]); print('scan', st.get('scan'), 'err', st.get('last_error'), sc.reviewer_agent(st))
    f.fail = True; n = len(st['open']); sc.run_round(f, st, f.now + H); assert len(st['open']) == n; print('network failure: nothing opened or closed'); return st

if __name__ == '__main__':
    parity(); units(); redteam()
    st = replay(sys.argv[2]) if len(sys.argv) > 2 else sc.new_state()
    h = sc.page(st); assert '<script' not in h; print('page', len(h))
