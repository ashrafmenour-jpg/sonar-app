"""
«مركز الاتجاه الكبير» — the big-trend core position on Bitcoin (Ashraf, 3 Dec 2026: «لو دخلنا لونج على 40 ألف وطلع لـ 126 ألف…
لو مسكنا البيتكوين شورت من 80 ألف لحد النهارده»). Not a Sonar engine: a slow position beside Sonar's short trades.

PRE-REGISTERED (3 Dec 2026, before any result; changes = a new version id):
  signal    the BTC weekly close (Sunday, last hourly close of the UTC week) vs its 20-week simple average.
            Above → the trend is up; below → down. The position changes only at a weekly close (no stop inside the week).
  variants  core_long   : long 1× when up, flat (cash) when down.
            core_ls     : long 1× when up, short 1× when down.
            core_ls_2x  : the same at 2× (the most Ashraf's «رافعة» idea can carry: the 2024 and 2025 drops were ~30 %).
  costs     0.2 % per change of position; shorts and the 2× leverage pay 10 %/year on the borrowed / shorted notional (funding).
  compare   buy-and-hold BTC over the same weeks.
  verdict   «worth building» only if, for that variant: CAGR > 0, max drawdown smaller than buy-and-hold, Sharpe (weekly returns,
            annualised) higher than buy-and-hold, and positive in both halves (to end-2021 / 2022 → now) and in 2023 → now.
Data: Binance spot BTCUSDT hourly candles (from Aug 2017), passed in by backtest.py.
"""
import math
import numpy as np, pandas as pd


def run(btc_close_hourly):
    c = btc_close_hourly.dropna()
    w = c.resample('W-SUN').last().dropna()                 # weekly closes (Sunday)
    ma = w.rolling(20).mean()
    sig = np.sign(w - ma).replace(0, np.nan).ffill()
    ret = w.pct_change()
    pos_raw = sig.shift(1)                                    # a weekly close decides the NEXT week's position
    out, rows = {}, []

    def stats(r):
        r = r.dropna()
        if len(r) < 10: return {'weeks': int(len(r))}
        eq = (1 + r).cumprod(); yrs = len(r) / 52.18
        dd = float((1 - eq / eq.cummax()).max())
        sh = float(r.mean() / r.std(ddof=1) * math.sqrt(52.18)) if r.std(ddof=1) > 0 else 0.0
        return {'weeks': int(len(r)), 'total_x': round(float(eq.iloc[-1]), 2), 'cagr_pct': round((float(eq.iloc[-1]) ** (1 / yrs) - 1) * 100, 1) if eq.iloc[-1] > 0 else -100.0,
                'maxdd_pct': round(dd * 100, 1), 'sharpe': round(sh, 2)}

    def variant(name, allow_short, lev):
        p = pos_raw.copy()
        if not allow_short: p = p.clip(lower=0)
        p = p * lev
        change = p.diff().abs().fillna(p.abs())
        carry = (p.clip(upper=0).abs() + (p.clip(lower=0) - 1).clip(lower=0)) * (0.10 / 52.18)   # funding on shorts and borrowed longs
        r = p * ret - change * 0.002 - carry
        return r

    bh = ret.copy()
    split = pd.Timestamp('2022-01-01', tz=w.index.tz); ho = pd.Timestamp('2023-01-01', tz=w.index.tz)
    B = {'all': stats(bh), 'half1': stats(bh[bh.index < split]), 'half2': stats(bh[bh.index >= split]), 'since2023': stats(bh[bh.index >= ho])}
    out['buy_hold'] = B
    for name, sh, lev in [('core_long', False, 1), ('core_ls', True, 1), ('core_ls_2x', True, 2)]:
        r = variant(name, sh, lev)
        S = {'all': stats(r), 'half1': stats(r[r.index < split]), 'half2': stats(r[r.index >= split]), 'since2023': stats(r[r.index >= ho])}
        p = pos_raw if sh else pos_raw.clip(lower=0)
        S['switches'] = int((p.diff().fillna(0) != 0).sum()); S['time_in_market_pct'] = round(float((p != 0).mean() * 100), 1)
        a = S['all']
        ok = (a.get('cagr_pct', -1) > 0 and a.get('maxdd_pct', 999) < B['all']['maxdd_pct'] and a.get('sharpe', -9) > B['all']['sharpe']
              and S['half1'].get('total_x', 0) > 1 and S['half2'].get('total_x', 0) > 1 and S['since2023'].get('total_x', 0) > 1)
        S['verdict'] = 'يستاهل نبنيه' if ok else 'مش أحسن من الشراء والاحتفاظ بأمان كفاية'
        out[name] = S
    last_sig = int(sig.iloc[-1]) if not np.isnan(sig.iloc[-1]) else 0
    flips = sig[sig.diff().fillna(0) != 0]
    out['now'] = {'week': str(w.index[-1])[:10], 'btc': round(float(w.iloc[-1]), 0), 'ma20w': round(float(ma.iloc[-1]), 0),
                  'trend': 'صاعد' if last_sig > 0 else 'هابط', 'since': str(flips.index[-1])[:10] if len(flips) else None}
    g = lambda s: f"{s.get('total_x', '—')}× · سنوي {s.get('cagr_pct', '—')}% · أقصى هبوط {s.get('maxdd_pct', '—')}% · شارب {s.get('sharpe', '—')}"
    md = ['', f"## مركز الاتجاه الكبير على البيتكوين (إغلاق أسبوعي فوق/تحت متوسط 20 أسبوع) · {str(w.index[0])[:10]} → {out['now']['week']}", '',
          '| الطريقة | الفترة كلها | لحد 2021 | 2022 → دلوقتي | 2023 → دلوقتي | تغييرات | الحكم |', '|---|---|---|---|---|---|---|',
          f"| الشراء والاحتفاظ | {g(B['all'])} | {B['half1'].get('total_x')}× | {B['half2'].get('total_x')}× | {B['since2023'].get('total_x')}× | — | — |"]
    for k, nm in [('core_long', 'لونج أو كاش'), ('core_ls', 'لونج أو شورت'), ('core_ls_2x', 'لونج أو شورت ×2')]:
        S = out[k]; md.append(f"| {nm} | {g(S['all'])} | {S['half1'].get('total_x')}× | {S['half2'].get('total_x')}× | {S['since2023'].get('total_x')}× | {S['switches']} | {S['verdict']} |")
    md.append(f"\nدلوقتي: البيتكوين {out['now']['btc']:,.0f} ومتوسط 20 أسبوع {out['now']['ma20w']:,.0f} → الاتجاه {out['now']['trend']} من {out['now']['since']}")
    return out, md
