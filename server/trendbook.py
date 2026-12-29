#!/usr/bin/env python3
"""
Sonar regime book — a PAPER TRIAL of the one slow rule that was worth it after the hard test (28 Dec 2026). Not a proven edge.

Rule: `dss_pyramid` (research/rules.json) only while BTC's regime is UP: short a top-30 coin when its 4h and daily trends have
both just turned down and BTC's mood is «deep» or «pullback». Stop 2.5 x ATR(4h); at +1R (1h close) the stop goes to entry and a second
unit is added; both trail 3 x ATR(4h) behind the best price; out after 20 days.
Evidence (bars written before the results): research/trend_test.py killed the other three slow rules on new coins; research/trend_test2.py (futures
2020+, real fills, funding, top 30 at the time) gave this one in UP +0.14R on 476 trades of coins it was not designed on, 95 % interval
-0.08 to +0.38 → «worth a paper trial» at HALF risk, and FAILED it in RANGE (-0.14R). DOWN / REBOUND: no edge. Expect about 6 % a year.
Paper only: no keys, no orders, public market data. One run every 15 minutes, started by server/collector.py after the council.
State: $DATA_DIR/regime/state.json. `python server/test_trendbook.py research` checks signals and trades against research/backtest.py.
"""
import json, math, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import council as cn

HR, H4, DAY = 3600_000, 4 * 3600_000, 24 * 3600_000
CFG = {
    'equity0': 1000.0, 'risk_pct': 0.25, 'side_pct': 2.0, 'day_stop_pct': 1.0, 'week_stop_pct': 3.0, 'cost_pct': 0.20, 'min_stop_pct': 1.34, 'max_stop_pct': 25.0,
    'stop_atr': 2.5, 'add_r': 1.0, 'trail_after_r': 1.0, 'trail_atr': 3.0, 'max_hours': 480, 'top_n': 30, 'pool_n': 90, 'min_volume_usd': 5e6, 'max_late_min': 60, 'max_drift_r': 0.25, 'round_seconds': 150,
    'regimes': ('UP',), 'moods': ('deep', 'pullback'),
    # written BEFORE the first trade; never loosen after seeing results
    'kill_dd_pct': 10.2, 'judge_n': 60, 'pass_mean_r': 0.05, 'pass_t': 1.65,
}
STABLE = set('USDC FDUSD TUSD USDP DAI BUSD USD1 USDE XUSD BFUSD EUR AEUR EURI PAXG XAUT'.split())


def direction(c):
    """+1 / -1 / 0 for every close: price vs EMA20 vs EMA50 (backtest.direction)"""
    a, b = cn.ema(c, 20), cn.ema(c, 50)
    return [1 if x > p > q else -1 if x < p < q else 0 for x, p, q in zip(c, a, b)]


def market(daily):
    """regime + mood from CLOSED BTC days, exactly as backtest.btc_context (without breadth, which this rule's moods do not need)"""
    c = [d[4] for d in daily]; r = cn.regime_agent(daily)['regime']
    if len(c) < 200: return None, None
    s50, s200 = sum(c[-50:]) / 50, sum(c[-200:]) / 200; dd = (c[-1] / max(d[2] for d in daily[-60:]) - 1) * 100; r7 = (c[-1] / c[-8] - 1) * 100
    reg = 'down' if c[-1] < s50 < s200 else 'up' if c[-1] > s50 > s200 else 'side'
    if dd <= -15 or (c[-1] <= s200 and reg == 'down'): m = 'deep'
    elif dd <= -5 and (reg != 'up' or r7 < 0): m = 'pullback'
    else: m = 'other'
    return r, m


def signal(K4, KD, t):
    """t = a 4h close. True only when both trends are down now and were not both down one 4h bar earlier. K4 / KD: closed bars [t, o, h, l, c]"""
    d4 = direction([k[4] for k in K4]); dd = direction([k[4] for k in KD])
    def both(at):
        i = max((j for j, k in enumerate(K4) if k[0] + H4 <= at), default=-1); n = max((j for j, k in enumerate(KD) if k[0] + DAY <= at), default=-1)
        return i >= 0 and n >= 0 and d4[i] == -1 and dd[n] == -1
    return both(t) and not both(t - HR)


def step(T, b, a4, cfg=CFG):
    """one CLOSED 1h bar after the entry, same order of events as backtest.simulate. Returns (price, why) when the trade is over"""
    t, o, h, l, c = b
    if h >= T['stop']: return (max(T['stop'], o) if T['bars'] else T['stop']), 'trail' if T['stop'] < T['entry'] else 'be' if T.get('add') else 'stop'      # a stop the market already passed fills at the open
    T['best'] = min(T['best'], l); R = T['risk']; T['last'] = c
    if not T.get('add') and (T['entry'] - c) / R >= cfg['add_r']: T['add'] = c; T['add_t'] = t + HR; T['stop'] = min(T['stop'], T['entry'])
    if (T['entry'] - T['best']) / R >= cfg['trail_after_r'] and a4: T['stop'] = min(T['stop'], T['best'] + cfg['trail_atr'] * a4)
    T['bars'] += 1
    return (c, 'time') if T['bars'] >= cfg['max_hours'] else None


def finish(T, px, why, at, cost):
    g = (T['entry'] - px) / T['risk'] - cost / 100 * T['entry'] / T['risk']
    if T.get('add'): g += (T['add'] - px) / T['risk'] - cost / 100 * T['add'] / T['risk']
    return dict(T, exit=px, exit_t=at, why=why, R=g)


def allowed(st, now, cfg=CFG):
    if st.get('halt'): return 'الدفتر موقوف: ' + st['halt']
    pnl = lambda since: sum(x['R'] * x['risk_pct'] for x in st['closed'] if x['exit_t'] >= since)
    if pnl(now - now % DAY) <= -cfg['day_stop_pct']: return 'حد خسارة اليوم'
    if pnl(now - 7 * DAY) <= -cfg['week_stop_pct']: return 'حد خسارة الأسبوع'
    if sum(x['risk_pct'] for x in st['open']) + cfg['risk_pct'] > cfg['side_pct'] + 1e-9: return 'مخاطرة الشورت كملت 2%'
    return None


def review(st, cfg=CFG):
    C = st['closed']; n = len(C); R = [x['R'] for x in C]; m = sum(R) / n if n else 0.0; D = {}
    for x in C: k = x['entry_t'] // DAY; D[k] = D.get(k, 0) + x['R']
    v = list(D.values()); mu = sum(v) / len(v) if v else 0; sd = math.sqrt(sum((y - mu) ** 2 for y in v) / (len(v) - 1)) if len(v) > 1 else 0; t = mu / (sd / math.sqrt(len(v))) if sd else 0.0
    st['peak'] = max(st.get('peak', cfg['equity0']), st['equity']); dd = (1 - st['equity'] / st['peak']) * 100
    if dd >= cfg['kill_dd_pct'] and not st.get('halt'): st['halt'] = f'التراجع وصل {dd:.1f}%'
    ver = 'موقوف: ' + st['halt'] if st.get('halt') else 'تجربة على الورق' if n < cfg['judge_n'] else 'نجح في التجربة' if m >= cfg['pass_mean_r'] and t >= cfg['pass_t'] else 'ما حققش الشروط'
    return {'n': n, 'win_pct': 100 * sum(r > 0 for r in R) / n if n else None, 'mean_r': m, 'sum_r': sum(R), 't_day': t, 'dd_pct': dd, 'verdict': ver}


def new_state(cfg=CFG): return {'equity': cfg['equity0'], 'open': [], 'closed': [], 'log': [], 'done': {}, 'pool': None, 'halt': None}


def run_round(feed, st, now, cfg=CFG):
    log = lambda s, x: st['log'].append({'t': now, 'sym': s, 'text': x}); t0 = time.monotonic(); errors = 0
    for T in list(st['open']):                                                   # 1) manage on closed 1h bars
        try:
            B = [b for b in feed.bars('1h', T['sym'], min(999, (now - T['from_t']) // HR + 3)) if b[0] >= T['from_t']]
            K4 = feed.bars('4h', T['sym'], min(999, (now - T['from_t']) // H4 + 20)) if B else []
        except Exception as e: errors += 1; st['last_error'] = f"{T['sym']}: {e}"[:160]; B = []
        end = None
        for b in B:
            a4 = cn.atr4h([k for k in K4 if k[0] + H4 <= b[0] + HR]); end = step(T, b, a4, cfg); T['from_t'] = b[0] + HR
            if end: break
        if not end and now - T['from_t'] > 6 * HR and not B and not errors: end = (T.get('last', T['stop']), 'data')       # candles stopped (delisted)
        if end:
            c = finish(T, end[0], end[1], T['from_t'], cfg['cost_pct'])
            try: f = (feed.funding(T['sym'], T['entry_t'], c['exit_t']) + (feed.funding(T['sym'], T['add_t'], c['exit_t']) if T.get('add') else 0)) * 100 / T['stop_pct']; c['funding_r'] = f; c['R'] += f
            except Exception: c['funding_r'] = None
            st['open'].remove(T); st['closed'].append(c); st['equity'] += c['R'] * c['risk_usd']; log(T['sym'], f"قفلت ({c['why']}) {c['R']:+.2f}R")
    g, m = market(feed.btc_daily()); on = g in cfg['regimes']; st['review'] = review(st, cfg); q = now - now % H4                               # 2) look for entries at the last 4h close
    name = {'DOWN': 'نازل', 'REBOUND': 'ارتداد في سوق نازل', 'UP': 'صاعد', 'RANGE': 'عرضي'}.get(g, '؟')
    st['market'] = {'regime': g, 'mood': m, 'on': on and m in cfg['moods'], 'why': f'البيتكوين {name}: ' + ('القاعدة مش مسموحة هنا، لأن الاختبار ما لقاش ليها ميزة في الحالة دي' if not on else 'القاعدة مسموحة، ومستنيين تصحيح في البيتكوين' if m not in cfg['moods'] else 'القاعدة شغالة وبتدوّر على إشارات')}
    pending = 0; coins = []
    if st['market']['on'] and now - q <= cfg['max_late_min'] * 60_000:
        d0 = now - now % DAY
        if not st.get('pool') or st['pool'][0] != d0:                         # top 30 by mean daily quote volume of the last 30 closed days
            V = []
            for s in feed.liquid(cfg['pool_n']):
                try: V.append((feed.mean_volume(s, 30), s))
                except Exception as e: errors += 1; st['last_error'] = f'{s}: {e}'[:160]
            if len(V) >= 30: st['pool'] = [d0, [s for v, s in sorted(V, reverse=True)[:cfg['top_n']]]]
        coins = (st.get('pool') or [0, []])[1]
        for s in coins:
            if st['done'].get(s) == q: continue
            if time.monotonic() - t0 > cfg['round_seconds']: pending += 1; continue
            try:
                K4, KD = feed.bars('4h', s, 499), feed.bars('1d', s, 499)
                if not K4 or K4[-1][0] + H4 != q or len(K4) < 200 or len(KD) < 100: pending += K4 != [] and K4[-1][0] + H4 != q; continue
                st['done'][s] = q
                if not signal(K4, KD, q): continue
                a4 = cn.atr4h(K4); px, vol = feed.quote(s); risk = cfg['stop_atr'] * a4; sp = risk / px * 100
                no = ('سيولة أقل من 5 مليون' if vol < cfg['min_volume_usd'] else 'فيه صفقة مفتوحة' if any(x['sym'] == s for x in st['open']) else 'مسافة الوقف برة الحدود' if not cfg['min_stop_pct'] <= sp <= cfg['max_stop_pct']
                      else 'السعر جري قبل ما ندخل' if (K4[-1][4] - px) / risk > cfg['max_drift_r'] else allowed(st, now, cfg))
                if no: log(s, 'رفض: ' + no); continue
                usd = st['equity'] * cfg['risk_pct'] / 100
                st['open'].append({'sym': s, 'side': -1, 'entry': px, 'stop': px + risk, 'stop0': px + risk, 'risk': risk, 'stop_pct': sp, 'best': px, 'bars': 0, 'last': px, 'entry_t': now, 'from_t': q, 'hour0': q, 'risk_pct': cfg['risk_pct'], 'risk_usd': usd, 'notional': usd / (sp / 100), 'regime': g, 'mood': m})
                log(s, f'شورت ورقي: دخول {px:.6g} · وقف {px + risk:.6g} ({sp:.1f}%)')
            except Exception as e: errors += 1; st['last_error'] = f'{s}: {e}'[:160]
        st['done'] = {k: v for k, v in st['done'].items() if v >= q - DAY}
    st['scan'] = {'t': now, 'coins': len(coins), 'pending': pending, 'errors': errors, 'seconds': round(time.monotonic() - t0)}; st['log'] = st['log'][-200:]; st['t'] = now
    return st


class Feed(cn.Binance):
    MS = {'1h': HR, '4h': H4, '1d': DAY}
    def bars(self, tf, sym, n): return self.kl(sym, tf, int(n), self.MS[tf])
    def funding(self, sym, a, b):                                                # up to 20 days: more than one page when funding settles every hour or 4 hours
        out, a = 0.0, a + 1
        while True:
            F = self.get(f'fundingRate?symbol={sym}&startTime={a}&endTime={b}&limit=1000'); out += sum(float(x['fundingRate']) for x in F)
            if len(F) < 1000: return out
            a = F[-1]['fundingTime'] + 1
    def tick(self):
        if not hasattr(self, '_t'): self._t = {x['symbol']: x for x in self.get('ticker/24hr')}
        return self._t
    def liquid(self, n):
        ok = [x for x in self.tick().values() if x['symbol'].isascii() and x['symbol'].endswith('USDT') and cn.base(x['symbol']) not in STABLE and (cn.base(x['symbol']) not in cn.NOT_COINS)]
        return [x['symbol'] for x in sorted(ok, key=lambda x: -float(x['quoteVolume']))[:n]]
    def mean_volume(self, sym, n):
        now = int(time.time() * 1000); time.sleep(.12); K = [float(k[7]) for k in self.get(f'klines?symbol={sym}&interval=1d&limit={n + 1}') if k[0] + DAY <= now][-n:]
        return sum(K) / len(K) if len(K) >= 20 else 0.0
    def quote(self, sym): d = self.get(f'ticker/bookTicker?symbol={sym}'); return float(d['bidPrice']), float(self.tick()[sym]['quoteVolume'])


def main():
    out = os.path.join(os.environ.get('DATA_DIR', '.'), 'regime'); os.makedirs(out, exist_ok=True); p = os.path.join(out, 'state.json')
    st = json.load(open(p, encoding='utf-8')) if os.path.exists(p) else new_state()
    try: st = run_round(Feed(), st, int(time.time() * 1000)); st.pop('fatal', None)
    except Exception as e: st['fatal'] = str(e)[:200]; st['t'] = int(time.time() * 1000); st.setdefault('review', review(st))
    tmp = p + '.tmp'; json.dump(st, open(tmp, 'w', encoding='utf-8'), ensure_ascii=False); os.replace(tmp, p)
    print(time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime()), 'regime book', json.dumps({'market': st.get('market'), 'open': len(st['open']), 'closed': len(st['closed']), 'scan': st.get('scan'), 'fatal': st.get('fatal')}, ensure_ascii=False))


if __name__ == '__main__': main()
