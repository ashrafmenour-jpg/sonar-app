"""
Phase 0 of Sonar Next (30 Nov 2026): what history exists for free, and which coins existed when.

1. Coverage of Binance's public archive (data.binance.vision) for the data the Early Radar needs:
   futures metrics (open interest, long/short ratios, taker volume), bookDepth (depth bands), funding rates,
   premium index klines, aggTrades — first and last file per series, for a few large coins.
2. A survivorship-free universe: every USDT spot pair that ever had 1h candles in the archive, with its first and
   last month. The old historical test only used coins that still trade today; this list includes the delisted ones.

Output (to --out): archive-coverage.json, universe.json, archive-coverage.md. Standard library only.
"""
import argparse, json, os, re, time, urllib.parse, urllib.request
import xml.etree.ElementTree as ET

S3 = 'https://s3-ap-northeast-1.amazonaws.com/data.binance.vision'
NS = {'s': 'http://s3.amazonaws.com/doc/2006-03-01/'}


def ls(prefix, delimiter=None):
    """all keys (or common prefixes when delimiter is set) under prefix, following pagination"""
    keys, marker = [], ''
    while True:
        q = {'prefix': prefix}
        if delimiter: q['delimiter'] = delimiter
        if marker: q['marker'] = marker
        for i in range(4):
            try:
                with urllib.request.urlopen(S3 + '?' + urllib.parse.urlencode(q), timeout=60) as r: root = ET.fromstring(r.read()); break
            except Exception:
                if i == 3: raise
                time.sleep(2 + 3 * i)
        got = [e.text for e in root.findall('s:CommonPrefixes/s:Prefix', NS)] if delimiter else [e.text for e in root.findall('s:Contents/s:Key', NS)]
        keys += got
        if root.findtext('s:IsTruncated', default='false', namespaces=NS) != 'true': return keys
        nxt = root.findtext('s:NextMarker', namespaces=NS)
        marker = nxt or (got[-1] if got else '')
        if not marker: return keys


DATE = re.compile(r'(\d{4}-\d{2}(?:-\d{2})?)\.zip$')
def span(prefix):
    ds = sorted(m.group(1) for k in ls(prefix) if (m := DATE.search(k)))
    return {'first': ds[0], 'last': ds[-1], 'files': len(ds)} if ds else None


SERIES = {
    'futures metrics (OI, long/short, taker)': 'data/futures/um/daily/metrics/{s}/',
    'futures bookDepth (depth bands)': 'data/futures/um/daily/bookDepth/{s}/',
    'futures fundingRate (monthly)': 'data/futures/um/monthly/fundingRate/{s}/',
    'futures premiumIndexKlines 1h (monthly)': 'data/futures/um/monthly/premiumIndexKlines/{s}/1h/',
    'futures aggTrades (monthly)': 'data/futures/um/monthly/aggTrades/{s}/',
    'futures klines 1h (monthly)': 'data/futures/um/monthly/klines/{s}/1h/',
    'spot klines 1h (monthly)': 'data/spot/monthly/klines/{s}/1h/',
}
COINS = ['BTCUSDT', 'ETHUSDT', 'SOLUSDT', 'DOGEUSDT', 'LINKUSDT']


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--out', default='/tmp/out'); a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    cov = {name: {c: span(tpl.format(s=c)) for c in COINS} for name, tpl in SERIES.items()}
    syms = [p.rstrip('/').split('/')[-1] for p in ls('data/spot/monthly/klines/', '/')]
    usdt = sorted(s for s in syms if s.endswith('USDT'))
    uni = {}
    for s in usdt:
        try: uni[s] = span(f'data/spot/monthly/klines/{s}/1h/')
        except Exception as e: uni[s] = {'error': str(e)[:100]}
    last = max((v['last'] for v in uni.values() if v and 'last' in v), default='')
    gone = sorted(s for s, v in uni.items() if v and v.get('last') and v['last'] < last)
    meta = {'at': time.strftime('%Y-%m-%dT%H:%MZ', time.gmtime()), 'usdt_pairs_ever': len(usdt), 'still_trading': len(usdt) - len(gone), 'delisted': len(gone), 'latest_month': last}
    json.dump({'meta': meta, 'coverage': cov}, open(os.path.join(a.out, 'archive-coverage.json'), 'w'), indent=1)
    json.dump({'meta': meta, 'pairs': uni}, open(os.path.join(a.out, 'universe.json'), 'w'), indent=1)
    md = [f"# Binance archive coverage · {meta['at']}", '', '| series | ' + ' | '.join(COINS) + ' |', '|---|' + '---|' * len(COINS)]
    for name, row in cov.items():
        md.append(f'| {name} | ' + ' | '.join(f"{v['first']} → {v['last']}" if v else '—' for v in row.values()) + ' |')
    md += ['', f"USDT spot pairs ever in the archive: {meta['usdt_pairs_ever']} · still trading: {meta['still_trading']} · delisted: {meta['delisted']}"]
    open(os.path.join(a.out, 'archive-coverage.md'), 'w').write('\n'.join(md) + '\n')
    print('\n'.join(md))


if __name__ == '__main__':
    main()
