"""
Sonar server launcher (the container's main process, 30 Nov 2026).

Before: the image ran its own baked copy of runner.py, so a fix to runner.py only arrived after a manual
`docker compose up -d --build`. Now this small launcher runs the copies in the pulled repo instead, so server code
arrives with the same 20-minute GitHub update as the page:
  * runner.py   — repo copy (/app/repo/server/runner.py) when it compiles; the baked /app/runner.py otherwise.
                  If the repo copy dies within 2 minutes twice in a row, the baked copy runs until the repo copy changes.
                  runner.py exits with code 0 by itself when it sees a newer runner.py after a pull → started again here.
  * collector.py — started, restarted when it dies, and restarted when its file in the repo changes.
This file itself is baked into the image and changes only with a rebuild; keep it small.
"""
import hashlib, os, subprocess, sys, time

REPO = os.environ.get('REPO_DIR', '/app/repo')
HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(REPO, 'server')


def h(p):
    try: return hashlib.sha256(open(p, 'rb').read()).hexdigest()
    except Exception: return ''


def ok(p):
    try: compile(open(p, encoding='utf-8').read(), p, 'exec'); return True
    except Exception: return False


def pick(name, bad):
    rp, bp = os.path.join(SRC, name), os.path.join(HERE, name)
    if os.path.exists(rp) and ok(rp) and bad.get(name) != h(rp): return rp
    return bp if os.path.exists(bp) else None


def log(m):
    print(time.strftime('%Y-%m-%d %H:%M:%S'), 'launch:', m, flush=True)


def main():
    procs, started, fast, bad = {}, {}, {}, {}
    while True:
        for name in ('runner.py', 'collector.py'):
            p = procs.get(name)
            if p is not None:
                rc = p.poll()
                if rc is None:
                    if name == 'runner.py' and not started[name][0].startswith(SRC) and pick(name, bad) != started[name][0]:   # baked fallback, repo copy fixed
                        log('repo runner changed while on the baked copy → switch'); p.terminate()
                        try: p.wait(60)
                        except Exception: p.kill()
                        procs[name] = None; continue
                    if name == 'collector.py' and h(os.path.join(SRC, name)) not in ('', started[name][1]):   # newer collector pulled
                        log('collector changed → restart'); p.terminate()
                        try: p.wait(20)
                        except Exception: p.kill()
                        procs[name] = None
                    continue
                path = started[name][0]
                if rc != 0 and time.time() - started[name][2] < 120 and path.startswith(SRC):
                    fast[name] = fast.get(name, 0) + 1
                    if fast[name] >= 2: bad[name] = h(path); log(f'{name} from the repo keeps failing → baked copy until it changes')
                else: fast[name] = 0
                log(f'{name} exited ({rc}) → start again'); procs[name] = None
            path = pick(name, bad)
            if not path: continue
            procs[name] = subprocess.Popen([sys.executable, path], cwd=os.path.dirname(path))
            started[name] = (path, h(path), time.time()); log(f'started {path}')
        time.sleep(5 if procs.get('runner.py') is None else 15)


if __name__ == '__main__':
    main()
