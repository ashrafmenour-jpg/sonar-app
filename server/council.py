#!/usr/bin/env python3
"""
Sonar Council — a small committee of rule-based agents that proposes quick PAPER trades.

One setup is allowed to trade: the pump fade in a falling market (`pfd_quick_1r` in research/rules.json).
It is the only rule out of 127 with a win rate >= 57 % AND a "proven" label after costs (245 trades since 2018: 61.2 %, +0.127R).
THE WIDE TEST FAILED (research/council_test.py, 23 Dec 2026, bars written before the result): on 970 trades in 332 coins that were
never used to design the rule — 54.8 % wins, -0.010R (t -0.33); with funding -0.042R. The 61 % belonged to the 70 hand-picked alts.
So this is NOT an edge. The council keeps running on paper as an open record of a weak idea; its page says so. Not for real money.
The council never sends an order, holds no keys and reads public market data only.

Agents, in order; any of them can stop a trade:
  1 Regime    what is BTC doing? The setup is only valid in DOWN / REBOUND
  2 Scout     which coins are liquid enough to look at
  3 Hunter    did the coin run >= 70 % in 10 days, top out, and close 4h under its EMA20 for the first time?
  4 Execution entry, stop, 1R target, 48 h limit, cost check
  5 Skeptic   reasons NOT to trade: late, price already ran, duplicate, cooling down, bad data
  6 Risk      0.5 % per trade, all shorts = one bet, daily / weekly loss limits
  7 Reviewer  keeps score, and stops the council by itself when the edge is not there
  +  Observers (order book, funding, open interest) write an opinion next to each trade. It does NOT count: 16 days of
     data showed no reliable edge in them. They are logged so that they can be judged later on real outcomes.

Runs on the server: server/collector.py starts one round every 15 minutes (its own process); server/runner.py serves the result at
/council (page) and /council.json (state); the Sonar page shows it on the first screen (baked update 3.0.62).
The wide historical test of the same rule is research/council_test.py (all coins ever listed, funding included).
Usage:  python council.py            one round
        python council.py --loop     keep running
Standard library only. State: $DATA_DIR/council/state.json, page: $DATA_DIR/council/index.html
"""
import html, json, math, os, sys, time, urllib.request

HR, M5 = 3600_000, 300_000
CFG = {
    'equity0': 1000.0, 'risk_pct': 0.5, 'max_open': 3, 'max_same_side_risk_pct': 1.5,
    'day_stop_pct': 1.0, 'week_stop_pct': 3.0,
    'min_pump': 1.70, 'pump_h': 240, 'max_age_h': 120, 'stop_buf_atr': 0.25, 'max_stop_pct': 25.0, 'tp_r': 1.0, 'max_hours': 48,
    'cost_pct': 0.20, 'max_cost_r': 0.15, 'min_volume_usd': 5e6, 'max_spread_bps': 15.0,
    'max_late_min': 60, 'max_drift_r': 0.25, 'top_n': 220, 'round_seconds': 240,
    # written BEFORE the first trade
    'kill_n': 30, 'kill_mean_r': -0.15, 'pass_n': 200, 'pass_win_pct': 57.0, 'pass_mean_r': 0.05, 'pass_t': 1.65, 'max_dd_r': 12.0,
}
NOT_COINS = set('NVDA SOXL SOXS SNDK SNXX XAU XAG SKHYNIX SKHY QQQ SPY TQQQ KORU MU MUU SPCX BZ CL MSTR EWY GOOGL TSLA ANT MINIMAX USDC FDUSD TUSD U'.split())
MAJORS = set('BTC ETH BNB XRP ADA LTC LINK TRX ETC XLM BCH DOGE ATOM DOT SOL AVAX NEAR UNI FIL AAVE'.split())   # the tested rule used alts only

TESTED = set('AXS SAND MANA GALA CHZ ENJ RUNE ONE HBAR ALGO VET THETA ZIL KAVA LRC IOTX CELR ANKR COTI HOT RSR OGN CTSI STORJ ARPA DUSK SKL GRT 1INCH SUSHI CRV SNX COMP INJ DYDX APE GMT OP ARB APT SUI PEPE WLD TIA PENDLE FET IMX LDO STX MASK CFX MAGIC ID ORDI BLUR TRB ARKM WIF BOME ENA BONK FLOKI SHIB JASMY ROSE AUDIO C98 ALICE BAKE TWT'.split())   # the 70 alts of the 8-year test; results on other coins are reported apart


def base(sym): b = sym[:-4]; return b[4:] if b.startswith('1000') else b


# ------------------------------------------------------------------------------------------------ indicators
def ema(x, n):
    a, out, e = 2 / (n + 1), [], None
    for v in x:
        e = v if e is None else a * v + (1 - a) * e
        out.append(e)
    return out


def bars4h(B):
    """closed 4h bars [t, o, h, l, c] from closed 1h bars, aligned to UTC; the last one only if it is complete"""
    out = []
    for t, o, h, l, c in B:
        k = t - t % (4 * HR)
        if out and out[-1][0] == k: q = out[-1]; q[2] = max(q[2], h); q[3] = min(q[3], l); q[4] = c
        else: out.append([k, o, h, l, c])
    if out and B[-1][0] + HR < out[-1][0] + 4 * HR: out.pop()
    return out


def atr4h(K, n=14):
    if len(K) < n + 1: return None
    return sum(max(K[i][2] - K[i][3], abs(K[i][2] - K[i - 1][4]), abs(K[i][3] - K[i - 1][4])) for i in range(len(K) - n, len(K))) / n


# ------------------------------------------------------------------------------------------------ agents
def regime_agent(daily):
    """daily: closed BTC days [t, o, h, l, c], same definition as research/backtest.py"""
    c = [d[4] for d in daily]
    if len(c) < 200: return {'regime': None, 'ok': False, 'why': 'بيانات البيتكوين أقل من 200 يوم'}
    s50, s200 = sum(c[-50:]) / 50, sum(c[-200:]) / 200
    r7, r20 = (c[-1] / c[-8] - 1) * 100, (c[-1] / c[-21] - 1) * 100
    if c[-1] < s200 and (c[-1] < s50 or r20 <= -10): g = 'REBOUND' if r7 >= 8 else 'DOWN'
    elif c[-1] > s200 and s50 > s200: g = 'UP'
    else: g = 'RANGE'
    ok = g in ('DOWN', 'REBOUND')
    name = {'DOWN': 'نازل', 'REBOUND': 'ارتداد في سوق نازل', 'UP': 'صاعد', 'RANGE': 'عرضي'}[g]
    return {'regime': g, 'ok': ok, 'r7': r7, 'why': f'السوق {name}: ' + ('الإعداد مسموح' if ok else 'مفيش إعداد سريع مثبت في الحالة دي، فالمجلس واقف')}


def scout_agent(tickers, cfg=CFG):
    """tickers: [{sym, vol, bid, ask, hi, lo}] -> the liquid alts worth watching, most traded first"""
    out = []
    for x in sorted(tickers, key=lambda x: -x['vol']):
        b = base(x['sym'])
        if not x['sym'].isascii() or not x['sym'].endswith('USDT') or b in NOT_COINS or b in MAJORS or x['vol'] < cfg['min_volume_usd']: continue   # non-ASCII tickers (龙虾USDT, 24 Dec) broke the request URL
        mid = (x['bid'] + x['ask']) / 2
        if mid <= 0 or (x['ask'] - x['bid']) / mid * 1e4 > cfg['max_spread_bps']: continue
        out.append(x)
    return out[:cfg['top_n']]


def could_signal(x, wide, cfg=CFG):
    """cheap test before the 499-bar download: the hunter needs peak / low >= min_pump with the peak inside the last 5 days and the low
    inside the 10 days before it, so (highest high / lowest low of the last 16 days) >= min_pump is necessary. Never drops a signal:
    `wide` = [day, high, low] of the last 16 closed days, x['hi'] / x['lo'] = the last 24 hours from the ticker."""
    return max(wide[1], x.get('hi') or 0) / max(1e-12, min(wide[2], x.get('lo') or wide[2])) >= cfg['min_pump'] * 0.999


def pump_state(B, cfg=CFG):
    """for every closed 1h bar: is the setup condition true? B = consecutive closed 1h bars [t, o, h, l, c]"""
    W, n = cfg['pump_h'], len(B)
    K = bars4h(B); e = ema([k[4] for k in K], 20)
    known = {}                                     # last closed 4h close and EMA20 as known at the close of each 1h bar
    j = -1
    for i, b in enumerate(B):
        while j + 1 < len(K) and K[j + 1][0] + 4 * HR <= b[0] + HR: j += 1
        known[i] = (K[j][4], e[j]) if j >= 0 else None
    ok, meta = [False] * n, [None] * n
    pk = plo = None; age = None
    for i in range(n):
        if i >= W - 1:
            hi = max(x[2] for x in B[i - W + 1:i + 1])
            if B[i][2] >= hi: pk, plo, age = B[i][2], min(x[3] for x in B[i - W + 1:i + 1]), 0
            elif age is not None: age += 1
        if pk is None or not known[i]: continue
        ok[i] = pk / plo >= cfg['min_pump'] and 1 <= age <= cfg['max_age_h'] and known[i][0] < known[i][1]
        meta[i] = {'pump_pct': (pk / plo - 1) * 100, 'age_h': age, 'peak': pk, 'off_peak_pct': (B[i][4] / pk - 1) * 100}
    return ok, meta


def hunter_agent(B, cfg=CFG):
    """signal on the LAST closed 1h bar only when the condition has just become true"""
    if len(B) < cfg['pump_h'] + 24: return None
    ok, meta = pump_state(B, cfg)
    return dict(meta[-1], t=B[-1][0] + HR) if ok[-1] and not ok[-2] else None


def execution_agent(B, price, cfg=CFG, funding=0.0):
    a = atr4h(bars4h(B))
    if not a or not price > 0: return None, 'مفيش بيانات كفاية لحساب الوقف'
    stop = max(x[2] for x in B[-12:]) + cfg['stop_buf_atr'] * a; risk = stop - price
    if risk <= 0: return None, 'السعر فوق الوقف'
    sp = risk / price * 100
    if sp > cfg['max_stop_pct']: return None, f'الوقف بعيد ({sp:.1f}%)'
    cost_r = (cfg['cost_pct'] + max(0.0, -funding) * 100 * cfg['max_hours'] / 8) / sp     # a short pays when funding is negative
    if cost_r > cfg['max_cost_r']: return None, f'المصاريف تاكل {cost_r:.2f}R'
    return {'side': -1, 'entry': price, 'stop': stop, 'target': price - cfg['tp_r'] * risk, 'risk': risk, 'stop_pct': sp, 'cost_r': cost_r, 'max_hours': cfg['max_hours']}, None


def skeptic_agent(sym, sig, plan, close, state, now, cfg=CFG):
    if now - sig['t'] > cfg['max_late_min'] * 60_000: return 'الإشارة قديمة'
    if any(t['sym'] == sym for t in state['open']): return 'فيه صفقة مفتوحة على نفس العملة'
    if any(t['sym'] == sym and now - t['exit_t'] < 24 * HR for t in state['closed'][-50:]): return 'العملة اتقفلت عليها صفقة من أقل من يوم'
    if (close - plan['entry']) / plan['risk'] > cfg['max_drift_r']: return 'السعر جري قبل ما ندخل'
    return None


def risk_agent(plan, state, now, cfg=CFG):
    if state.get('halt'): return None, 'المجلس موقوف: ' + state['halt']
    day, week = now - now % (24 * HR), now - 7 * 24 * HR
    pnl = lambda since: sum(t['R'] * t['risk_pct'] for t in state['closed'] if t['exit_t'] >= since)
    if pnl(day) <= -cfg['day_stop_pct']: return None, 'حد خسارة اليوم'
    if pnl(week) <= -cfg['week_stop_pct']: return None, 'حد خسارة الأسبوع'
    if len(state['open']) >= cfg['max_open']: return None, 'أقصى عدد صفقات مفتوحة'
    if sum(t['risk_pct'] for t in state['open'] if t['side'] == plan['side']) + cfg['risk_pct'] > cfg['max_same_side_risk_pct'] + 1e-9: return None, 'مخاطرة الاتجاه الواحد كملت'
    usd = state['equity'] * cfg['risk_pct'] / 100
    return {'risk_pct': cfg['risk_pct'], 'risk_usd': usd, 'notional': usd / (plan['stop_pct'] / 100)}, None


def observers(x):
    """opinions only, never a vote"""
    o = {}
    if x.get('bid1') and x.get('ask1'): o['book'] = round((x['bid1'] - x['ask1']) / (x['bid1'] + x['ask1']), 3)
    if x.get('funding') is not None: o['funding'] = x['funding']
    if x.get('oi') is not None: o['oi'] = x['oi']
    return o


def manage(t, bars, now, cost_pct, step=M5):
    """walk the bars that START after the entry; stop and target inside one bar = stop. Returns the closed trade or None"""
    end = t['hour0'] + t['max_hours'] * HR
    for b in bars:
        if b[0] < t['from_t']: continue
        px = why = None
        if b[2] >= t['stop']: px, why = max(t['stop'], b[1]), 'stop'         # a gap through the stop fills at the open
        elif b[3] <= t['target']: px, why = t['target'], 'target'
        elif b[0] + step >= end: px, why = b[4], 'time'
        t['from_t'], t['last'] = b[0] + step, b[4]
        if why: return close(t, px, min(b[0] + step, now), why, cost_pct)
    if now > end + 2 * HR: return close(t, t.get('last', t['stop']), now, 'data', cost_pct)      # candles stopped (delisting?): never leave it hanging
    return None


def close(t, px, at, why, cost_pct): return dict(t, exit=px, exit_t=at, why=why, R=(t['entry'] - px) / t['risk'] - cost_pct / t['stop_pct'])


def wilson(k, n, z=1.96):
    if not n: return 0.0, 1.0
    p = k / n; d = 1 + z * z / n; c = p + z * z / 2 / n; r = z * math.sqrt(p * (1 - p) / n + z * z / 4 / n / n)
    return (c - r) / d, (c + r) / d


def reviewer_agent(state, cfg=CFG):
    R = [t['R'] for t in state['closed']]; n = len(R); win = sum(r > 0 for r in R); m = sum(R) / n if n else 0.0
    cum = peak = dd = 0.0
    for r in R: cum += r; peak = max(peak, cum); dd = max(dd, peak - cum)
    lo, hi = wilson(win, n); D = {}
    for t in state['closed']: k = t['entry_t'] // (24 * HR); D[k] = D.get(k, 0) + t['R']                 # trades of one day are one bet
    x = list(D.values()); mu = sum(x) / len(x) if x else 0; sd = math.sqrt(sum((y - mu) ** 2 for y in x) / (len(x) - 1)) if len(x) > 1 else 0
    tst = mu / (sd / math.sqrt(len(x))) if sd else 0.0; T = [t['R'] for t in state['closed'] if t.get('tested')]
    v = {'n': n, 'win_pct': 100 * win / n if n else None, 'ci': (100 * lo, 100 * hi), 'mean_r': m, 'sum_r': cum, 'dd_r': dd, 't_day': tst, 'tested_n': len(T), 'tested_mean_r': sum(T) / len(T) if T else 0.0, 'verdict': 'تجربة على الورق'}
    if dd >= cfg['max_dd_r']: state['halt'] = f'التراجع وصل {dd:.1f}R'
    elif n >= cfg['kill_n'] and m <= cfg['kill_mean_r']: state['halt'] = f'المتوسط {m:+.2f}R بعد {n} صفقة'
    if state.get('halt'): v['verdict'] = 'موقوف: ' + state['halt']
    elif n >= cfg['pass_n']: v['verdict'] = 'نجح في التجربة' if v['win_pct'] >= cfg['pass_win_pct'] and m >= cfg['pass_mean_r'] and tst >= cfg['pass_t'] else 'ما حققش الشروط'
    return v


# ------------------------------------------------------------------------------------------------ one round
def new_state(cfg=CFG): return {'equity': cfg['equity0'], 'open': [], 'closed': [], 'log': [], 'done': {}, 'halt': None}


def run_round(feed, state, now, cfg=CFG):
    log = lambda **k: state['log'].append(dict(k, t=now))
    for t in list(state['open']):
        try: bars = feed.bars5m(t['sym'], min(1000, (now - t['from_t']) // M5 + 3))
        except Exception as e: bars = []; log(sym=t['sym'], agent='بيانات', text=str(e)[:100])
        c = manage(t, bars, now, cfg['cost_pct'])
        if c:
            try: c['funding_r'] = feed.funding(t['sym'], t['entry_t'], c['exit_t']) * 100 / t['stop_pct']; c['R'] += c['funding_r']
            except Exception: c['funding_r'] = None                          # unknown, shown as unknown
            state['open'].remove(t); state['closed'].append(c); state['equity'] += c['R'] * c['risk_usd']
            log(sym=t['sym'], agent='المراجع', text=f"قفلت {c['why']} {c['R']:+.2f}R")
    reg = regime_agent(feed.btc_daily()); state['regime'] = reg; state['review'] = reviewer_agent(state, cfg)
    hour = now - now % HR; day = now - now % (24 * HR); done = state['done']; wide = state.setdefault('wide', {})
    seen = errors = waiting = cands = pending = 0; t0 = time.monotonic(); late = lambda: time.monotonic() - t0 > cfg['round_seconds']
    if reg['ok'] and now - hour <= cfg['max_late_min'] * 60_000:
        coins = scout_agent(feed.tickers(), cfg)
        for x in coins:                                                      # 1) once a day per coin: its 16-day high and low (one light request)
            w = wide.get(x['sym'])
            if w and w[0] == day: continue
            if late(): pending += 1; continue
            try: d = feed.daily(x['sym'], 16); wide[x['sym']] = [day, max(k[2] for k in d), min(k[3] for k in d)] if d else [day, 0, 1e18]
            except Exception as e: errors += 1; state['last_error'] = f"{x['sym']}: {e}"[:160]
        for x in coins:                                                      # 2) every hour: only the coins that ran enough to be able to signal
            sym = x['sym']; w = wide.get(sym)
            if not w or w[0] != day or not could_signal(x, w, cfg): continue
            cands += 1
            if done.get(sym) == hour: continue                               # each coin is judged once per closed hour, retried until its data is there
            if late(): pending += 1; continue                                # out of time: the next round (15 min) continues from here
            try:
                B = feed.bars1h(sym, 499)
                if not B or B[-1][0] + HR != hour: waiting += 1; continue
                sig = hunter_agent(B, cfg); snap = feed.snapshot(sym) if sig else None
                done[sym] = hour; seen += 1
                if not sig: continue
                plan, no = execution_agent(B, snap['price'], cfg, snap.get('funding') or 0.0); who = 'التنفيذ'
                if not no: who, no = 'المتشكك', skeptic_agent(sym, sig, plan, B[-1][4], state, now, cfg)
                if not no: who = 'المخاطرة'; size, no = risk_agent(plan, state, now, cfg)
                if no: log(sym=sym, agent=who, text='رفض: ' + no); continue
                state['open'].append(dict(plan, **size, sym=sym, entry_t=now, hour0=hour, from_t=now - now % M5 + M5, sig=sig, regime=reg['regime'], tested=base(sym) in TESTED, obs=observers(snap)))
                log(sym=sym, agent='المجلس', text=f"شورت ورقي: دخول {plan['entry']:.6g} · وقف {plan['stop']:.6g} · هدف {plan['target']:.6g}")
            except Exception as e: errors += 1; state['last_error'] = f'{sym}: {e}'[:160]
        for k in [k for k, v in done.items() if v < hour - 3 * HR]: done.pop(k)
        for k in [k for k, v in wide.items() if v[0] < day - 2 * 24 * HR]: wide.pop(k)
        state['scan'] = {'t': now, 'watched': len(coins), 'candidates': cands, 'judged': seen, 'waiting': waiting, 'pending': pending, 'errors': errors, 'seconds': round(time.monotonic() - t0)}
        if waiting or errors or pending: log(sym='', agent='بيانات', text=f'{waiting + errors + pending} عملة لسه ما اتفحصتش، هتتعاد الجولة الجاية')
    state['log'] = state['log'][-300:]; state['t'] = now
    return state


# ------------------------------------------------------------------------------------------------ live data (public endpoints, no keys)
class Binance:
    U = 'https://fapi.binance.com/fapi/v1/'
    def get(self, p):
        self.n = getattr(self, 'n', 0) + 1
        with urllib.request.urlopen(urllib.request.Request(self.U + p, headers={'User-Agent': 'sonar-council/1'}), timeout=8) as r: return json.load(r)
    def kl(self, sym, tf, n, ms):
        now = int(time.time() * 1000); time.sleep(.12)                         # a light daily request per coin + ~20 hourly downloads: far under Binance's limit
        return [[k[0]] + [float(x) for x in k[1:5]] for k in self.get(f'klines?symbol={sym}&interval={tf}&limit={n}') if k[0] + ms <= now]
    def bars1h(self, sym, n): return self.kl(sym, '1h', n, HR)
    def bars5m(self, sym, n): return self.kl(sym, '5m', n, M5)
    def daily(self, sym, n): return self.kl(sym, '1d', n + 1, 24 * HR)[-n:]
    def funding(self, sym, a, b): return sum(float(x['fundingRate']) for x in self.get(f'fundingRate?symbol={sym}&startTime={a}&endTime={b}&limit=100'))   # + = the short receives
    def btc_daily(self): return self.kl('BTCUSDT', '1d', 260, 24 * HR)
    def tickers(self):
        T = {x['symbol']: x for x in self.get('ticker/24hr')}
        return [{'sym': x['symbol'], 'vol': float(T[x['symbol']]['quoteVolume']), 'hi': float(T[x['symbol']]['highPrice']), 'lo': float(T[x['symbol']]['lowPrice']),
                 'bid': float(x['bidPrice']), 'ask': float(x['askPrice'])} for x in self.get('ticker/bookTicker') if x['symbol'] in T]
    def snapshot(self, sym):
        d = self.get(f'depth?symbol={sym}&limit=500'); b, a = [[(float(p), float(q)) for p, q in d[k]] for k in ('bids', 'asks')]; m = (b[0][0] + a[0][0]) / 2
        s = {'price': b[0][0], 'bid1': sum(p * q for p, q in b if p >= m * .99), 'ask1': sum(p * q for p, q in a if p <= m * 1.01)}   # a short sells at the bid
        try: s['funding'] = float(self.get(f'premiumIndex?symbol={sym}')['lastFundingRate']); s['oi'] = float(self.get(f'openInterest?symbol={sym}')['openInterest'])
        except Exception: pass
        return s


# ------------------------------------------------------------------------------------------------ page
def page(st, cfg=CFG):
    E = lambda x: html.escape(str(x)); ts = lambda t: time.strftime('%d/%m %H:%M', time.gmtime(t / 1000)); v = st.get('review') or reviewer_agent(st, cfg); g = st.get('regime') or {}
    op = ''.join(f"<article><h3><bdi>{E(t['sym'])}</bdi> <em>شورت ورقي</em></h3><dl><dt>دخول</dt><dd>{t['entry']:.6g}</dd><dt>وقف</dt><dd>{t['stop']:.6g} ({t['stop_pct']:.1f}%)</dd><dt>هدف</dt><dd>{t['target']:.6g}</dd><dt>حجم</dt><dd>${t['notional']:.0f}</dd></dl>"
                 f"<p>طلعت {t['sig']['pump_pct']:.0f}% في 10 أيام، والقمة من {t['sig']['age_h']} ساعة. تتقفل بالكتير {ts(t['entry_t'] + t['max_hours'] * HR)} UTC.</p></article>" for t in st['open']) or '<p>مفيش صفقة مفتوحة دلوقتي.</p>'
    cl = ''.join(f"<tr><td><bdi>{E(t['sym'])}</bdi><td>{ts(t['exit_t'])}<td>{ {'stop': 'وقف', 'target': 'هدف', 'time': 'وقت', 'data': 'بيانات وقفت'}[t['why']]}<td class={'up' if t['R'] > 0 else 'dn'}><bdi>{t['R']:+.2f}R</bdi>" for t in reversed(st['closed'][-40:]))
    lg = ''.join(f"<li><b>{E(x['agent'])}</b> <bdi>{E(x['sym'])}</bdi> {E(x['text'])} <small>{ts(x['t'])}</small>" for x in reversed(st['log'][-40:]))
    win = '—' if v['win_pct'] is None else f"{v['win_pct']:.0f}%"
    return f"""<!DOCTYPE html><html lang=ar dir=rtl><meta charset=utf-8><meta name=viewport content="width=device-width"><meta http-equiv=refresh content=300><title>مجلس Sonar</title>
<style>body{{font:16px/1.7 system-ui;margin:0;background:#0d1820;color:#e8eef0}}main{{max-width:820px;margin:auto;padding:24px 16px}}h1{{font-size:26px;margin:0}}h2{{font-size:18px;margin:32px 0 8px}}.s{{display:flex;flex-wrap:wrap;gap:8px 32px;margin-top:16px}}.s b{{display:block;font-size:24px}}article{{background:#152630;border-radius:10px;padding:12px 16px;margin:8px 0}}h3{{margin:0}}em{{font-style:normal;color:#ffb35c;font-size:14px}}dl{{display:grid;grid-template-columns:repeat(4,auto);gap:0 16px;margin:8px 0}}dt{{color:#9db2ba;grid-row:1}}dd{{margin:0}}table{{width:100%;border-collapse:collapse}}td{{padding:6px 0;border-bottom:1px solid #243843}}.up{{color:#5fd6a3}}.dn{{color:#ff8a73}}li{{margin:4px 0}}small,.m{{color:#9db2ba}}</style>
<main><h1>مجلس Sonar</h1><p>{E(g.get('why', ''))}</p>{'<p class=dn>آخر جولة فشلت: مفيش اتصال ببيانات السوق</p>' if st.get('fatal') else ''}<div class=s><span>النجاح<b>{win}</b></span><span>الصفقات<b>{v['n']}</b></span><span>المتوسط<b><bdi>{v['mean_r']:+.2f}R</bdi></b></span><span>الرصيد الورقي<b>${st['equity']:.0f}</b></span></div>
<p class=dn>الاختبار الواسع (23 ديسمبر): القاعدة دي على 970 صفقة في 332 عملة جديدة كسبت 55% بمتوسط <bdi>-0.01R</bdi> — يعني مفيش ميزة مثبتة. الصفقات دي للمتابعة على الورق، مش للدخول بفلوس.</p>
<p class=m>{E(v['verdict'])}. الحكم بعد {cfg['pass_n']} صفقة. منهم {v['tested_n']} على عملات اختبار الـ8 سنين، متوسطهم <bdi>{v['tested_mean_r']:+.2f}R</bdi>. المدى المحتمل للنجاح الحقيقي دلوقتي: {v['ci'][0]:.0f}–{v['ci'][1]:.0f}%.</p>
<h2>المفتوح</h2>{op}<h2>المقفول</h2><table>{cl}</table><h2>كلام الوكلاء</h2><ul>{lg}</ul><p class=m>ورقي بالكامل: مفيش أوامر حقيقية ولا مفاتيح. آخر تحديث {ts(st.get('t', 0))} UTC.</p></main></html>"""


def main():
    out = os.path.join(os.environ.get('DATA_DIR', '.'), 'council'); os.makedirs(out, exist_ok=True); p = os.path.join(out, 'state.json')
    while True:
        st = json.load(open(p, encoding='utf-8')) if os.path.exists(p) else new_state()
        f = Binance(); t0 = time.time()
        try: st = run_round(f, st, int(time.time() * 1000)); st.pop('fatal', None)
        except Exception as e: st['fatal'] = str(e)[:200]; print('round failed:', e, file=sys.stderr)
        st['run'] = {'t': int(time.time() * 1000), 'seconds': round(time.time() - t0), 'requests': getattr(f, 'n', 0), 'ok': 'fatal' not in st}
        print(time.strftime('%Y-%m-%d %H:%M:%S'), 'council round', json.dumps({k: st.get(k) for k in ('run', 'scan', 'fatal', 'last_error')}, ensure_ascii=False), flush=True)
        for name, body in (('state.json', json.dumps(st, ensure_ascii=False)), ('index.html', page(st))):
            tmp = os.path.join(out, name + '.tmp')
            with open(tmp, 'w', encoding='utf-8') as fh: fh.write(body)
            os.replace(tmp, os.path.join(out, name))
        if '--loop' not in sys.argv: break
        time.sleep(900 - time.time() % 900 + 20)


if __name__ == '__main__': main()
