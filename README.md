# U SPORTS Women's Basketball Dashboard

Team and player analytics for U SPORTS women's basketball, built from Synergy Sports data.
Same layout as the Canada Basketball 5x5 SWNT dashboard, with conferences
(Canada West / OUA / RSEQ / AUS) in place of competition tiers.

## Run

```bash
pip install -r requirements.txt
# .env at the repo root: SYNERGY_USERNAME=... / SYNERGY_PASSWORD=...

python3 src/synergy_auth.py          # is there a live session?
python3 src/do_auth.py               # only if not -- one interactive login
python3 src/scrape_usports.py        # -> data/2026-2027/
python3 src/build_dashboard.py       # -> docs/index.html (GitHub Pages)
python3 src/waterloo_report.py       # adds the Waterloo Report tab (verdicts, game flow, four factors); run after the line above
python3 src/pbp.py                   # optional: check every play-by-play against the line scores
python3 src/archetypes.py            # optional: print every player's role fits (rules in the file)
python3 tools/audit.py               # data consistency (0 failed = good)
./tools/check_dashboard.sh           # renders the page, checks every tab and label
```

Pass a season to either script for another year, e.g. `2025-2026` (ids in `src/config.py`).

## Player cards (docs/tracker/)

Same design as the Canada Basketball SWNT Tracker, one card per Waterloo player, fed from the official
box scores on athletics.uwaterloo.ca (every game; Synergy only gives this account the last 5).

```bash
python3 src/scrape_athletics.py      # roster, photos, every box score (3-6 s between requests, cached)
python3 src/scrape_shots.py          # Synergy shot locations (optional; cards fall back to points charts)
python3 src/build_tracker.py         # -> docs/tracker/index.html
./tools/check_dashboard.sh tracker   # every card checked against its own game log
```

The scraper checks each box score adds up, and that season totals match the official stats page in all
17 columns. Exhibitions are left out of season averages the same way the official page does it.

## Weekly refresh (automatic)

`weekly.sh` runs every Monday at 7:00 via launchd (`~/Library/LaunchAgents/ca.uwaterloo.warriors-weekly.plist`):
athletics box scores -> Synergy leaderboards + shot locations -> build both pages -> audit + both check suites ->
push `docs/` only if everything passes. Synergy is optional each week: if the session can't be renewed without an
email 2FA code, that step is skipped (never waits), the cards still publish, and a Mac notification says so.
Log: `logs/weekly-YYYY-MM-DD.log`. Run by hand: `./weekly.sh` (or `./weekly.sh --no-push`).

Turn it off: `launchctl bootout gui/$(id -u)/ca.uwaterloo.warriors-weekly`

## Notes

- **Don't log in to Synergy in a browser while a scrape is running.** It ends the script's
  session, and repeated logins lock the account. The token is at `~/.synergy/uwaterloo.json`.
- U SPORTS sits inside Synergy's "College Women" league as competition `CEE`. The leaderboard
  also returns US colleges that played U SPORTS teams in preseason, so teams are filtered by
  conference from the game list.
- Field goals are `shot2* + shot3*`; Synergy's `fgMade`/`fgAttempt` are something else.
- `tools/port_swnt_builder.py` generated `src/build_dashboard.py` from the SWNT builder.
