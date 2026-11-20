#!/usr/bin/env python3
"""Build the Waterloo Warriors player-card page -> docs/tracker/index.html

    python3 src/scrape_athletics.py     # first: roster + box scores
    python3 src/build_tracker.py

Same design as the Canada Basketball SWNT Tracker, fed from the official
Waterloo box scores (data/<season>/athletics.json).

Season rows follow the official stats page: "Overall" excludes exhibitions
(the scraper works out which games those are by matching the official
totals), "OUA" is conference games only, exhibitions are listed separately.
"""
import base64
import datetime as dt
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))
from config import DEFAULT_SEASON  # noqa: E402

SEASON = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_SEASON
D = json.loads((ROOT / 'data' / SEASON / 'athletics.json').read_text())
_shots_file = ROOT / 'data' / SEASON / 'shots.json'           # Synergy (src/scrape_shots.py); optional
SHOTS = json.loads(_shots_file.read_text())['shots'] if _shots_file.exists() else []
OUT = ROOT / 'docs' / 'tracker' / 'index.html'
TODAY = dt.date.today()


def r1(x):
    return None if x is None else round(x, 1)


def summary(games):
    n = len(games)
    s = {k: sum(g[k] for g in games) for k in ('min', 'pts', 'reb', 'ast', 'stl', 'blk', 'tov',
                                              'fgm', 'fga', 'tpm', 'tpa', 'ftm', 'fta')}
    pct = lambda m, a: None if a == 0 else round(100 * m / a, 1)
    tsa = s['fga'] + 0.44 * s['fta']
    return {'gp': n, 'gs': sum(1 for g in games if g['st']),
            'mpg': r1(s['min'] / n), 'ppg': r1(s['pts'] / n), 'rpg': r1(s['reb'] / n), 'apg': r1(s['ast'] / n),
            'spg': r1(s['stl'] / n), 'bpg': r1(s['blk'] / n), 'tpg': r1(s['tov'] / n),
            'fg': pct(s['fgm'], s['fga']), 'tp': pct(s['tpm'], s['tpa']), 'tpa': r1(s['tpa'] / n),
            'ft': pct(s['ftm'], s['fta']), 'ts': None if tsa == 0 else round(100 * s['pts'] / (2 * tsa), 1)}


def short_opp(name):
    """'Lakehead Thunderwolves' -> 'Lakehead', "Queen's Gaels" -> "Queen's"."""
    keep = {'western university': 'Western', 'upei panthers': 'UPEI', 'mount royal cougars': 'Mount Royal',
            'toronto metropolitan': 'TMU', 'tmu bold': 'TMU'}
    k = name.lower()
    for full, ab in keep.items():
        if k.startswith(full):
            return ab
    return name.rsplit(' ', 1)[0] if ' ' in name else name


def main():
    team_games = D['games']                              # chronological
    season_games = [g for g in team_games if not g['exhibition']]
    last_team = season_games[-1] if season_games else team_games[-1]
    wins = sum(g['wl'] == 'W' for g in season_games)
    oua = [g for g in season_games if g['conference']]
    record = (f"{wins}-{len(season_games) - wins} overall · "
              f"{sum(g['wl'] == 'W' for g in oua)}-{sum(g['wl'] == 'L' for g in oua)} OUA")

    players = []
    for r in D['roster']:
        games = []
        for g in reversed(team_games):                   # newest first, like the SWNT tracker
            p = next((x for x in g['players'] if x['no'] == r['jersey']), None)
            if not p:
                continue
            games.append({
                'd': g['date'], 's': 'exh' if g['exhibition'] else 'oua' if g['conference'] else 'nc', 'po': False,
                'opp': short_opp(g['opp']), 'oppab': short_opp(g['opp']), 'ha': g['ha'], 'wl': g['wl'],
                'sc': f"{g['us']}-{g['them']}", 'st': p['st'], **{k: p[k] for k in (
                    'min', 'pts', 'reb', 'oreb', 'ast', 'stl', 'blk', 'tov', 'pf',
                    'fgm', 'fga', 'tpm', 'tpa', 'ftm', 'fta')}})
        base = {'name': r['name'], 'jersey': r['jersey'], 'pos': r['pos'], 'year': r['year'],
                'hometown': r['hometown'], 'photo': r.get('photo'), 'shots': {}}
        if not games:
            players.append({**base, 'covered': False,
                            'status': {'cls': 'none', 'text': 'No games yet', 'rank': 3}})
            continue

        seasons = []
        sg = [g for g in games if g['s'] != 'exh']
        if sg:
            seasons.append({'key': 'all', 'parts': ['oua', 'nc'], 'title': f'{D["season"]} overall', **summary(sg)})
        og = [g for g in games if g['s'] == 'oua']
        if og:
            seasons.append({'key': 'oua', 'title': f'{D["season"]} OUA', **summary(og)})
        eg = [g for g in games if g['s'] == 'exh']
        if eg:
            seasons.append({'key': 'exh', 'title': 'Exhibition', **summary(eg)})

        # Status from Waterloo's own schedule: did she play in the team's most recent games?
        missed = 0
        for g in reversed(season_games):
            if any(x['no'] == r['jersey'] for x in g['players']):
                break
            missed += 1
        days = (TODAY - dt.date.fromisoformat(games[0]['d'])).days
        if missed == 0:
            st = {'cls': 'good', 'text': 'Played today' if days == 0 else f'Played {days}d ago', 'rank': 0}
        else:
            st = {'cls': 'warn', 'text': f'Missed last {missed} game' + ('s' if missed > 1 else ''), 'rank': 1}
        # shot locations per split, matched to this player by jersey number and to splits by game date
        mine = [x for x in SHOTS if x['no'] == r['jersey']]
        split_dates = {k: {g['d'] for g in games if (g['s'] in ('oua', 'nc') if k == 'all' else g['s'] == k)}
                       for k in ('all', 'oua', 'exh')}
        base['shots'] = {k: [[x['x'], x['y'], x['made']] for x in mine if x['date'] in ds]
                         for k, ds in split_dates.items()}
        players.append({**base, 'covered': True, 'seasons': seasons, 'games': games,
                        'last_game': games[0]['d'], 'days_since': days, 'status': st})

    payload = {'built': TODAY.isoformat(), 'data_through': team_games[-1]['date'], 'record': record,
               'players': players}
    logo = (ROOT / 'assets' / 'warriors_logo.svg').read_bytes()
    html = (ROOT / 'tracker' / 'template.html').read_text()
    html = (html.replace('/*__DATA__*/null', json.dumps(payload, separators=(',', ':')))
                .replace('/*__CB_LOGO__*/', 'data:image/svg+xml;base64,' + base64.b64encode(logo).decode())
                .replace('/*__SEASON__*/', D['season']))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(html)
    print(f'{len(players)} players, {len(team_games)} games ({record}) -> {OUT} '
          f'({OUT.stat().st_size / 1e6:.1f} MB)')


if __name__ == '__main__':
    main()
