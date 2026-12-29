# Sonar — working rules for Claude

Owner: Ashraf (Arabic, Egyptian dialect in replies; code comments in English). He dislikes the command line: updates must arrive by themselves.

## How changes reach Ashraf (the update gate)
- **Push to `dev`, never straight to `main`.** `.github/workflows/test.yml` tests `dev`; only if it passes is `dev` fast-forwarded to `main`.
  The Android/Mac apps (web/version.json every 3 h) and the server (`server/runner.py`, every 20 min) all update from `main`.
- Exception: a commit that changes `.github/workflows/*` cannot be promoted by the workflow token — after the test passes, push it to `main` yourself.
- Every page change = a new baked block `/* ===== baked update X.Y.Z ===== */` before `</script>` + `window.SONAR_WEB` + `web/version.json` `web`.
- Before pushing: `python server/smoke_test.py web` (needs playwright + chromium).
- App code changes (`android/`, `mac/`) trigger `build.yml` via the gate. After a build, set `apk`/`mac` in `web/version.json` to the new build number so installed apps offer the update.
- Never run `server/runner.py` locally with `REPO_DIR` pointing at your working clone: it does `git reset --hard origin/main`.

## The server (live since 18 Nov 2026)
- https://ashraf.zedshub.net — one Sonar running 24/7 in headless Chromium; Ashraf opens it from a browser or the apps (🌐 السيرفر).
- Read-only checks: `/status.json?k=<READ_TOKEN>`, `/f/diagnosis?k=…` (also `/f/learning`, `/f/all`, `/f/errors`). Ashraf gives the token in chat; never store it in the repo.
- The sandbox shell cannot reach it; WebFetch can.

## Server code (since 30 Nov 2026)
- The container runs `server/launch.py` (baked), which runs the REPO copies of `server/runner.py` and `server/collector.py`; runner.py exits by itself after a pull that changes it, so server code also arrives with the 20-min update (no rebuild). launch.py, the Dockerfile and docker-compose.yml still need Ahmed (`docker compose up -d --build`).
- `server/collector.py` (Sonar Next phase 0) writes `/data/collect/YYYY-MM-DD.jsonl.gz`; `/c?k=<READ_TOKEN>` lists them; `.github/workflows/collect-sync.yml` copies finished days to `research-data/collect/` daily (needs the repo secret SONAR_READ_TOKEN — set by Ahmed; the proxy cannot set secrets).

## Research discipline (agreed 18 Nov 2026)
1. **No new live engines/filters until the historical test has a verdict.** New ideas go into `research/rules.json` first.
2. Rules are **pre-registered**: add a new id, never edit a rule that already has results. `research/backtest.py` runs weekly on GitHub
   (`backtest.yml`) and publishes to the `research-data` branch; the app shows it in the brain tab (📚 الاختبار على 8 سنين).
3. «مثبت» = positive after costs over 2018→now, t ≥ 2 on daily sums, positive in the unseen period (2023+) and in both halves.
4. Judge every idea by market state (DOWN / REBOUND / RANGE / UP) — keep engines that fail in one state, re-test when the market turns.
5. Goals: 30–40 real decisions while winning; the second half as good as the first; survive a regime change.

## Working discipline (agreed 3 Dec 2026 — «احنا بنجرب بدون عقل»)
- Old Sonar (`web/index.html`) is frozen: bug fixes only, and the shadow tests already running (v3054/v3056/v3057/v3058) run to their verdicts. No new filters or shadow tests from one day's file.
- Daily learning/diagnosis files are for watching, not for new changes: a quick look morning and evening. Decisions happen in the weekly review every **Friday** on a full week of data, and before any decision an independent reviewer (a fresh sub-agent that did not see the work) tries to disprove the conclusions («الفريق الأحمر»).
- A new idea is taken only if it answers: which layer (market / opportunities / selection / execution / risk), why it should earn (who loses on the other side), and what 8-year evidence supports it (`research/rules.json` first).
- The reference is «دستور Sonar» in the plan doc (Sonar — نقد شامل وخطة البناء الجديد); new work goes into Sonar Next, not old Sonar.
- When reading files: export from the 🌐 server screen; a Mac that slept exports stale training state.
- Adopted 3 Dec from the external «master prompt» review: a 90-day paper period with pre-written acceptance criteria before any bigger real stake; Monte Carlo / risk-of-ruin on the real account's trades in every Friday review; US news days (FOMC, CPI — `research/macro_dates.json`) tested in the weekly backtest (`report.macro`); daily 1 % / weekly 3 % loss limits with a full stop belong to the Sonar Next risk governor. Rejected: the $1k→$1M target (≈ 3.2× a month), LLM agents taking trade decisions (they have seen the future in training, so they cannot be backtested honestly).

## Sonar Council (23 Dec 2026 — «Sonar لا يقدم أي صفقات … نفذ»)
- `server/council.py`: a model beside old Sonar. Seven rule-based agents, ONE setup (`pfd_quick_1r`), paper only, no keys, no orders. `server/collector.py` runs one round every 15 min (log: `/data/council/_run.log`); state in `/data/council/`; `/council` (page), `/council.json`, and `المجلس` in `/status.json` (read token or login).
- **The setup FAILED its pre-registered wide test (23 Dec):** `research/council_test.py` on 970 trades in 332 coins never used in the design → 54.8 % wins, -0.010R (t -0.33), with funding -0.042R. The 61 % was the 70 hand-picked alts. The council stays on paper as an open record; its page and the card say «مفيش ميزة مثبتة». Never describe it to Ashraf as a winning model. `council.yml` re-runs the wide test weekly → `research-data:research/council-latest.md`.
- Its pass/stop bars are in `CFG`, written before the first trade — never loosen them after seeing results. A new setup enters only with its own pre-registered wide test (all coins, funding) that HOLDS. Real money: never from this code.
- `python server/test_council.py research` must pass before any change to council.py (signals and trades identical to `research/backtest.py`).
- The apps serve the page themselves and proxy only `/state` (= the server's `/f/all`): anything new the page needs from the server must ride inside `/f/all` (as `council.state` does) — a `fetch('/x')` from the page never reaches the server inside the apps. Test page changes in app mode (`window.SonarApp.getMirror`), not only in a browser. (3.0.62 shipped a card that could not work in the apps.)
- After a server change, verify on the server itself (`/status.json`) before telling Ashraf it works. (3.0.62: the council stood still 7 h unnoticed.)

## Regime book + what «مثبت» is worth (28 Dec 2026 — «عالج كل شي»)
- The label «مثبت» in `backtest.py` (20 hand-picked majors) is NOT enough. On all coins, three of the four slow rules it calls proven failed (`research/trend_test.py` → `research-data:research/trend-latest.md`): the false-breakout short, the daily swing long and the 55-day breakout. A rule may open new trades only after a wide test on coins it was not designed on.
- The daily swing short + add-on (`dss_pyramid`) has no edge in DOWN / REBOUND (its live −11R in Dec 2026 is what the test shows there) and FAILED in RANGE. In UP: +0.14R on 476 trades, 95 % interval −0.08…+0.38, about 6 %/year at 0.25 % risk (`research/trend_test2.py` → `trend2-latest.md`) → a PAPER TRIAL at half risk, never «proven».
- `server/trendbook.py` runs that trial (state `/data/regime/`, `/regime.json`, `دفتر حالة السوق` in `/status.json`, key `regime.state` inside `/f/all`). Its limits and stop line (10.2 % drawdown) are in `CFG`, written before the first trade: never loosen them. `python server/test_trendbook.py research` must pass.
- t-stats on entry days are inflated: with random data |t| > 2 came up ~20 % of the time (red team). Use 20-day calendar-block intervals, futures candles 2020+, `max(stop, open)` fills and funding on every unit.
- Page trap (3.0.64): anything pushed into `TRN.st.open` from inside `TRN.step` was lost by `open.filter(...)`; add-ons of 3.0.25 / 3.0.30 / 3.0.35 almost never existed before 3.0.64, so their live records before 29 Dec are not the tested rules.
- The old decisions account (v22) has opened nothing since 26 Nov: the weekly-oversold gate refused 50 of 53 candidates (they averaged −0.14R, so the gate stays).
