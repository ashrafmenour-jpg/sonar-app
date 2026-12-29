"""
Sonar data collector — phase 0 of Sonar Next (29 Nov 2026).

Every 5 minutes, for the 30 most traded USDT perpetuals on Binance (list refreshed daily), it records:
  * Binance futures: mark price, last funding rate, open interest, order-book depth bands
  * XT and KuCoin spot: order-book depth bands for the same coins (when listed there)
Depth bands = USDT notional resting within ±0.5 %, ±1 %, ±2 %, ±5 % of the mid price, bids and asks separately,
plus the spread. Raw books are not kept (≈ 3.6 GB a year); the bands are ≈ 100 MB a year compressed.

Output: $DATA_DIR/collect/YYYY-MM-DD.jsonl.gz (one JSON line per coin per exchange per round, UTC) and
$DATA_DIR/collect/_status.json (last round, counts, errors) for the runner's /status page.
Standard library only. Read-only public endpoints: no keys, no orders.
"""
import gzip, json, os, time, traceback, urllib.request
from datetime import datetime, timezone

DATA = os.environ.get('DATA_DIR', '/data')
OUT = os.path.join(DATA, 'collect')
EVERY = int(os.environ.get('COLLECT_SEC', '300'))
TOP_N = int(os.environ.get('COLLECT_TOP', '30'))
BANDS = (0.005, 0.01, 0.02, 0.05)
os.makedirs(OUT, exist_ok=True)


def get(url, timeout=15):
    req = urllib.request.Request(url, headers={'User-Agent': 'sonar-collector/1'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8'))


def bands(bids, asks):
    """bids/asks: [(price, qty), ...] best first → mid, spread (bps) and notional per band per side"""
    if not bids or not asks: return None
    bb, ba = bids[0][0], asks[0][0]
    if not (bb > 0 and ba > bb): return None
    mid = (bb + ba) / 2
    row = {'mid': round(mid, 10), 'spr_bps': round((ba - bb) / mid * 1e4, 3)}
    for b in BANDS:
        k = str(b * 100).rstrip('0').rstrip('.')
        row['b' + k] = round(sum(p * q for p, q in bids if p >= mid * (1 - b)), 2)
        row['a' + k] = round(sum(p * q for p, q in asks if p <= mid * (1 + b)), 2)
    row['deep'] = round(min(bids[-1][0] / mid, mid / asks[-1][0]), 4)   # how far the fetched book reaches (<0.95 = 5 % band complete)
    return row


def nums(side):
    return [(float(p), float(q)) for p, q, *_ in side]


UNIVERSE = {'t': 0, 'syms': []}
def universe():
    if time.time() - UNIVERSE['t'] < 86400 and UNIVERSE['syms']: return UNIVERSE['syms']
    tick = get('https://fapi.binance.com/fapi/v1/ticker/24hr')
    rows = [t for t in tick if t['symbol'].endswith('USDT') and t['symbol'].isalnum()]
    rows.sort(key=lambda t: float(t.get('quoteVolume') or 0), reverse=True)
    UNIVERSE['syms'] = [t['symbol'] for t in rows[:TOP_N]]; UNIVERSE['t'] = time.time()
    return UNIVERSE['syms']


def base(sym):
    b = sym[:-4]
    return b[4:] if b.startswith('1000') else b    # 1000PEPEUSDT on futures = PEPE on spot


def one_round():
    t = int(time.time() * 1000); out, errs = [], {}
    syms = universe()
    try: prem = {p['symbol']: p for p in get('https://fapi.binance.com/fapi/v1/premiumIndex')}
    except Exception as e: prem = {}; errs['premium'] = str(e)[:120]
    for s in syms:
        row = {'t': t, 'ex': 'binance_f', 'sym': s}
        p = prem.get(s)
        if p: row.update(mark=float(p['markPrice']), fr=float(p['lastFundingRate']))
        try: row['oi'] = float(get(f'https://fapi.binance.com/fapi/v1/openInterest?symbol={s}')['openInterest'])
        except Exception as e: errs['oi'] = str(e)[:120]
        try:
            d = get(f'https://fapi.binance.com/fapi/v1/depth?symbol={s}&limit=1000')
            b = bands(nums(d['bids']), nums(d['asks']))
            if b: row.update(b)
        except Exception as e: errs['binance_depth'] = str(e)[:120]
        out.append(row)
        bs = base(s)
        try:   # XT spot
            d = get(f'https://sapi.xt.com/v4/public/depth?symbol={bs.lower()}_usdt&limit=500')['result']
            b = bands(nums(d['bids']), nums(d['asks']))
            if b: out.append(dict({'t': t, 'ex': 'xt', 'sym': s}, **b))
        except Exception as e: errs['xt'] = str(e)[:120]
        try:   # KuCoin spot
            d = get(f'https://api.kucoin.com/api/v1/market/orderbook/level2_100?symbol={bs}-USDT')['data']
            b = bands(nums(d['bids']), nums(d['asks']))
            if b: out.append(dict({'t': t, 'ex': 'kucoin', 'sym': s}, **b))
        except Exception as e: errs['kucoin'] = str(e)[:120]
    day = datetime.fromtimestamp(t / 1000, timezone.utc).strftime('%Y-%m-%d')
    with gzip.open(os.path.join(OUT, f'{day}.jsonl.gz'), 'at', encoding='utf-8') as fh:   # gzip members append cleanly
        for r in out: fh.write(json.dumps(r, separators=(',', ':')) + '\n')
    st = {'last': t, 'rows': len(out), 'syms': len(syms), 'errors': errs,
          'by_ex': {ex: sum(1 for r in out if r['ex'] == ex) for ex in ('binance_f', 'xt', 'kucoin')}}
    tmp = os.path.join(OUT, '_status.json.tmp')
    with open(tmp, 'w') as fh: json.dump(st, fh)
    os.replace(tmp, os.path.join(OUT, '_status.json'))
    return st


def prune(keep_days=30):   # the daily files are copied to GitHub (research-data/collect/) by .github/workflows/collect-sync.yml
    cut = time.time() - keep_days * 86400
    for n in os.listdir(OUT):
        p = os.path.join(OUT, n)
        if n.endswith('.jsonl.gz') and os.path.getmtime(p) < cut: os.remove(p)


def council_loop():
    """Sonar Council (paper trades only — server/council.py): one round every 15 minutes, 45 s after the quarter hour, in its own
    process, so a failure there never touches the collector and a new council.py is picked up without a restart"""
    import subprocess, sys
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'council.py')
    while True:
        time.sleep(900 - time.time() % 900 + 45)
        if not os.path.exists(p): continue
        d = os.path.join(DATA, 'council'); lp = os.path.join(d, '_run.log')   # what the last rounds printed — shown in /status.json, so a silent failure is visible
        try:
            os.makedirs(d, exist_ok=True)
            if os.path.exists(lp) and os.path.getsize(lp) > 200_000: os.replace(lp, lp + '.old')
            with open(lp, 'a', encoding='utf-8') as fh:
                try: rc = subprocess.run([sys.executable, p], timeout=420, env=dict(os.environ, DATA_DIR=DATA), stdout=fh, stderr=subprocess.STDOUT).returncode
                except subprocess.TimeoutExpired: rc = 'killed after 420 s'
                if rc != 0: fh.write(datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S') + f' council exit: {rc}\n')
        except Exception:
            with open(os.path.join(OUT, '_error.log'), 'a') as fh: fh.write(datetime.now(timezone.utc).isoformat() + ' council\n' + traceback.format_exc() + '\n')
        try:   # the regime book (paper — server/trendbook.py): its own process and log, after the council, never blocked by it
            tp = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'trendbook.py'); d = os.path.join(DATA, 'regime'); lp = os.path.join(d, '_run.log')
            if os.path.exists(tp):
                os.makedirs(d, exist_ok=True)
                if os.path.exists(lp) and os.path.getsize(lp) > 200_000: os.replace(lp, lp + '.old')
                with open(lp, 'a', encoding='utf-8') as fh:
                    try: rc = subprocess.run([sys.executable, tp], timeout=300, env=dict(os.environ, DATA_DIR=DATA), stdout=fh, stderr=subprocess.STDOUT).returncode
                    except subprocess.TimeoutExpired: rc = 'killed after 300 s'
                    if rc != 0: fh.write(datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S') + f' regime book exit: {rc}\n')
        except Exception:
            with open(os.path.join(OUT, '_error.log'), 'a') as fh: fh.write(datetime.now(timezone.utc).isoformat() + ' regime\n' + traceback.format_exc() + '\n')


def main():
    os.makedirs(OUT, exist_ok=True)
    import threading; threading.Thread(target=council_loop, daemon=True).start()
    while True:
        t0 = time.time()
        try: one_round(); prune()
        except Exception:
            with open(os.path.join(OUT, '_error.log'), 'a') as fh: fh.write(datetime.now(timezone.utc).isoformat() + '\n' + traceback.format_exc() + '\n')
        time.sleep(max(5, EVERY - (time.time() - t0)))


if __name__ == '__main__':
    main()
