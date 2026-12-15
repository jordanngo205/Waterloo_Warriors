#!/usr/bin/env python3
"""Running score from the play-by-play in the cached official box scores (no requests).

    python3 src/pbp.py           # parse + validate every game

scores(html) -> {'scores': [(t, us, them), ...], 'ends': [(us, them) per period], 'length': seconds}
t = seconds elapsed. Quarters are 10 minutes, overtime 5. The sheet lists each
row's time remaining; '--' means the same time as the row above.

Checked against the box score: the final score and the score at the end of
every quarter must match the official line score, or the game is flagged.

Not used: substitutions. The scorers leave out too many (only 2 of 16 games in
2026-27 have a complete log), so lineup and on/off numbers would be wrong.
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))
from scrape_athletics import cells, text  # noqa: E402

PERIOD_LEN = [600, 600, 600, 600] + [300] * 4


def period_start(i):
    return sum(PERIOD_LEN[:i])


def scores(html):
    periods = []
    for t in re.findall(r'<table[^>]*>(.*?)</table>', html, re.S):
        cap = re.search(r'<caption[^>]*>(.*?)</caption>', t, re.S)
        if cap and text(cap.group(1)).startswith('Play By Play'):
            periods.append([cells(r) for r in re.findall(r'<tr[^>]*>(.*?)</tr>', t, re.S)])
    if not periods:
        return None
    away_is_us = 'WATERLOO' in periods[0][0][1].upper()
    us_col, them_col = (2, 4) if away_is_us else (4, 2)          # 'Away Team Score' / 'Home Team Score'
    out, ends, us, them = [(0, 0, 0)], [], 0, 0
    for pi, rows in enumerate(periods):
        t0, plen = period_start(pi), PERIOD_LEN[pi]
        t = t0
        for r in rows[1:]:
            if len(r) < 6:
                continue
            if re.match(r'\d+:\d+', r[0]):
                m, s = map(int, r[0].split(':'))
                t = t0 + plen - (60 * m + s)
            a, b = re.match(r'(\d+)', r[us_col] or ''), re.match(r'(\d+)', r[them_col] or '')
            if a and b and (int(a.group(1)), int(b.group(1))) != (us, them):
                us, them = int(a.group(1)), int(b.group(1))
                out.append((t, us, them))
        ends.append((us, them))
    return {'scores': out, 'ends': ends, 'length': period_start(len(periods))}


# Hollinger Game Score, applied action by action (same weights as the tournament dashboard's
# mart_game_momentum): PTS + 0.4 FGM - 0.7 FGA - 0.4 (FTA - FTM) + 0.7 ORB + 0.3 DRB + STL + 0.7 AST
# + 0.7 BLK - 0.4 PF - TOV. A made two = 2 + 0.4 - 0.7 = +1.7; a missed shot -0.7.
# Dead-ball rebounds (after a first free throw, out of bounds) don't change possession: 0.
WEIGHTS = [  # (prefix, weight, points)
    ('GOOD 3PTR', 2.7, 3), ('GOOD JUMPER', 1.7, 2), ('GOOD LAYUP', 1.7, 2), ('GOOD DUNK', 1.7, 2), ('GOOD TIPIN', 1.7, 2),
    ('GOOD FT', 1.0, 1), ('MISS FT', -0.4, 0), ('MISS ', -0.7, 0),
    ('REBOUND OFF', 0.7, 0), ('REBOUND DEF', 0.3, 0), ('REBOUND DEADB', 0.0, 0),
    ('STEAL', 1.0, 0), ('ASSIST', 0.7, 0), ('BLOCK', 0.7, 0), ('FOUL', -0.4, 0), ('TURNOVER', -1.0, 0),
]
IGNORED = ('SUB IN', 'SUB OUT', 'TIMEOUT')


def actions(html):
    """Every action that moves a team's Game Score: [(t, side 0 = Waterloo | 1 = opponent, weight, points)].
    Unknown action types are returned separately so a new one can't slip through silently."""
    periods = []
    for t in re.findall(r'<table[^>]*>(.*?)</table>', html, re.S):
        cap = re.search(r'<caption[^>]*>(.*?)</caption>', t, re.S)
        if cap and text(cap.group(1)).startswith('Play By Play'):
            periods.append([cells(r) for r in re.findall(r'<tr[^>]*>(.*?)</tr>', t, re.S)])
    if not periods:
        return [], []
    away_is_us = 'WATERLOO' in periods[0][0][1].upper()
    cols = (1, 5) if away_is_us else (5, 1)                    # (Waterloo column, opponent column)
    out, unknown = [], []
    for pi, rows in enumerate(periods):
        t0, plen = period_start(pi), PERIOD_LEN[pi]
        t = t0
        for r in rows[1:]:
            if len(r) < 6:
                continue
            if re.match(r'\d+:\d+', r[0]):
                m, s = map(int, r[0].split(':'))
                t = t0 + plen - (60 * m + s)
            for side, c in enumerate(cols):
                play = r[c]
                if not play or play.startswith(IGNORED):
                    continue
                w = next(((wt, pts) for pre, wt, pts in WEIGHTS if play.startswith(pre)), None)
                if w is None:
                    unknown.append(play)
                elif w[0]:
                    out.append((t, side, w[0], w[1]))
    return out, unknown


def box_game_score(tm):
    return (tm['pts'] + .4 * tm['fgm'] - .7 * tm['fga'] - .4 * (tm['fta'] - tm['ftm']) + .7 * tm['oreb']
            + .3 * tm['dreb'] + tm['stl'] + .7 * tm['ast'] + .7 * tm['blk'] - .4 * tm['pf'] - tm['tov'])


def check(r, g):
    """Problems comparing the play-by-play with the box score's line score."""
    probs = []
    cu = ct = 0
    for i, (qu, qt) in enumerate(zip(g['quarters']['us'], g['quarters']['them'])):
        cu, ct = cu + qu, ct + qt
        if i < len(r['ends']) and r['ends'][i] != (cu, ct):
            probs.append(f'end of Q{i + 1}: {r["ends"][i][0]}-{r["ends"][i][1]} vs line score {cu}-{ct}')
    if tuple(r['scores'][-1][1:]) != (g['us'], g['them']):
        probs.append(f'final {r["scores"][-1][1]}-{r["scores"][-1][2]} vs {g["us"]}-{g["them"]}')
    return probs


def all_games(season_slug, data_season):
    ath = json.loads((ROOT / 'data' / data_season / 'athletics.json').read_text())
    out = {}
    for g in ath['games']:
        p = ROOT / 'data' / 'athletics' / 'raw' / season_slug / f'box_{g["id"]}.html'
        r = scores(p.read_text()) if p.exists() else None
        if r:
            r['problems'] = check(r, g)
            acts, unknown = actions(p.read_text())
            r['actions'] = acts
            for side, key in ((0, 'us'), (1, 'them')):
                pts = sum(a[3] for a in acts if a[1] == side)
                if pts != g[key]:
                    r['problems'].append(f'{key}: action points {pts} vs score {g[key]}')
            if unknown:
                r['problems'].append(f'unknown actions: {sorted(set(unknown))[:3]}')
            r['gs'] = [round(sum(a[2] for a in acts if a[1] == s), 1) for s in (0, 1)]
            r['gs_box'] = [round(box_game_score(g['team'][k]), 1) if k in g['team'] else None for k in ('us', 'them')]
            out[g['id']] = r
    return out


if __name__ == '__main__':
    for gid, r in all_games('2026-27', '2026-2027').items():
        print(gid, len(r['scores']), 'scoring plays', len(r['actions']), 'actions',
              'game score pbp', r['gs'], 'box', r['gs_box'], r['problems'] or 'ok')
