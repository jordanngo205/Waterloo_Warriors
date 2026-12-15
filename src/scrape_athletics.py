#!/usr/bin/env python3
"""Waterloo Warriors women's basketball: roster + every box score from the
official athletics site (athletics.uwaterloo.ca, a Sidearm Sports site).

Used for the player-card tracker. Synergy only gives this account a player's
last 5 box scores; the athletics site has every game.

    python3 src/scrape_athletics.py            # season in config.py
    python3 src/scrape_athletics.py 2025-26    # Sidearm season slug

Pacing: every request waits 3-6 s first. Finished box scores and headshots
are cached in data/athletics/raw/ and never fetched twice, so a normal run
is the schedule + roster + any new games (a handful of requests).

Output: data/<season>/athletics.json
"""
import base64
import json
import random
import re
import sys
import time
from datetime import datetime
from html import unescape
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / 'data' / 'athletics' / 'raw'
BASE = 'https://athletics.uwaterloo.ca'
SPORT = '/sports/womens-basketball'
UA = ('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/130 Safari/537.36')
MIN_PAUSE, MAX_PAUSE = 3.0, 6.0
PHOTO_W = 360
BACKOFF = (30, 60, 120)

S = requests.Session()
S.headers['User-Agent'] = UA
n_requests = 0


def get(url, cache=None, binary=False):
    """Fetch with a 3-6 s pause first. With `cache`, reuse the saved copy."""
    global n_requests
    if cache and cache.exists():
        return cache.read_bytes() if binary else cache.read_text()
    for wait in (*BACKOFF, None):                # the site sometimes resets a connection; retry slowly
        time.sleep(random.uniform(MIN_PAUSE, MAX_PAUSE))
        n_requests += 1
        try:
            r = S.get(BASE + url if url.startswith('/') else url, timeout=60)
            if r.status_code < 500:
                break
        except requests.ConnectionError as e:
            if wait is None:
                raise
            print(f'  connection error ({e.__class__.__name__}), retrying in {wait}s', flush=True)
            time.sleep(wait)
            continue
        if wait is None:
            break
        print(f'  HTTP {r.status_code}, retrying in {wait}s', flush=True)
        time.sleep(wait)
    r.raise_for_status()
    body = r.content if binary else r.text
    if cache:
        cache.parent.mkdir(parents=True, exist_ok=True)
        (cache.write_bytes if binary else cache.write_text)(body)
    return body


def text(fragment):
    return re.sub(r'\s+', ' ', unescape(re.sub(r'<[^>]+>', ' ', fragment))).strip()


def cells(row):
    return [text(c) for c in re.findall(r'<t[hd][^>]*>(.*?)</t[hd]>', row, re.S)]


# ---- roster -----------------------------------------------------------------
def parse_heights(html):
    """Name -> height in inches. Height is only in the card layout (first-name / last-name / height spans)."""
    out = {}
    for f, l, ht in re.findall(r'sidearm-roster-player-first-name[^>]*>([^<]+)<.*?sidearm-roster-player-last-name[^>]*>([^<]+)<'
                               r'(?:(?!sidearm-roster-player-first-name).)*?sidearm-roster-player-height[^>]*>([^<]+)<',
                               html, re.S):
        m = re.match(r"(\d+)'\s*(\d+)", unescape(ht))
        if m:
            out[f'{unescape(f).strip()} {unescape(l).strip()}'] = 12 * int(m.group(1)) + int(m.group(2))
    return out


def parse_roster(html):
    heights = parse_heights(html)
    out = []
    for li in re.findall(r'<li class="sidearm-roster-player"(.*?)</li>\s*(?=<li class="sidearm-roster-player"|</ul>)',
                         html, re.S):
        def field(cls):
            m = re.search(rf'class="{cls}[^"]*"[^>]*>(.*?)</(?:span|div|td)>', li, re.S)
            return text(m.group(1)) if m else ''
        name = re.search(r'sidearm-roster-player-name.*?<a[^>]*>([^<]+)</a>', li, re.S)
        img = re.search(r'data-src="([^"]+)"', li)
        out.append({
            'id': re.search(r'data-player-id="(\d+)"', li).group(1),
            'name': re.sub(r'\s+', ' ', unescape(name.group(1))).strip() if name else '',
            'jersey': field('sidearm-roster-player-jersey-number'),
            'pos': field('sidearm-roster-player-position').split(' ')[0],
            'year': field('sidearm-roster-player-custom1'),
            'hometown': field('sidearm-roster-player-hometown'),
            'major': field('sidearm-roster-player-major'),
            'height_in': heights.get(re.sub(r'\s+', ' ', unescape(name.group(1))).strip() if name else ''),
            'photo_url': img.group(1).split('?')[0] if img else None,
        })
    return out


# ---- schedule ---------------------------------------------------------------
def parse_schedule(html, season):
    games = []
    for cls, li in re.findall(r'<li[^>]*class="([^"]*sidearm-schedule-game[^"]*)"[^>]*>(.*?)</li>\s*'
                              r'(?=<li[^>]*sidearm-schedule-game|</ul>)', html, re.S):
        box = re.search(rf'href="({SPORT}/stats/{season}/[^"]*boxscore/(\d+))"', li)
        opp = re.search(r'sidearm-schedule-game-opponent-name[^>]*>(.*?)</', li, re.S)
        games.append({
            'box_url': box.group(1) if box else None, 'box_id': box.group(2) if box else None,
            'opp': text(opp.group(1)) if opp else '',
            'ha': 'vs' if 'home-game' in cls else '@' if 'away-game' in cls else 'vs',  # neutral -> vs
            'neutral': 'neutral-game' in cls,
            'conference': bool(re.search(r'\bOUA\s*\*', text(li))),   # conference games carry 'OUA *'
        })
    return games


# ---- box score ----------------------------------------------------------------
def split(x):
    m, a = (x or '0-0').split('-')
    return int(m), int(a)


def parse_box(html):
    date = re.search(r'on (\d{1,2}/\d{1,2}/\d{4})', re.search(r'<title>(.*?)</title>', html, re.S).group(1))
    tables = re.findall(r'<table[^>]*>(.*?)</table>', html, re.S)
    head, *score = [cells(r) for r in re.findall(r'<tr[^>]*>(.*?)</tr>', tables[0], re.S)][0:3]
    tot = next(i for i, h in enumerate(head) if h.startswith('Total'))   # by name: 'Records' is sometimes missing
    teams = [(re.sub(r'^Winner\s+', '', r[0]), int(r[tot])) for r in score]   # ('WATERLOO Waterloo', 57)
    us_i = next(i for i, t in enumerate(teams) if 'Waterloo' in t[0])
    us, them = teams[us_i][1], teams[1 - us_i][1]
    players = []
    for t in tables:
        cap = re.search(r'<caption[^>]*>(.*?)</caption>', t, re.S)
        rows = [cells(r) for r in re.findall(r'<tr[^>]*>(.*?)</tr>', t, re.S)]
        if not cap or not text(cap.group(1)).startswith('Waterloo') or not rows or 'GS' not in rows[0]:
            continue
        h = rows[0]
        for r in rows[1:]:
            if len(r) != len(h) or not r[0].isdigit():
                continue                       # team / totals rows
            d = dict(zip(h, r))
            num, rest = d['Player'].split(' ', 1)
            last, first = (rest.split(', ', 1) + [''])[:2] if ', ' in rest else ('', rest)
            fgm, fga = split(d['FG']); tpm, tpa = split(d['3PT']); ftm, fta = split(d['FT'])
            orb, drb = split(d['ORB-DRB'])
            players.append({
                'no': num, 'name': f'{first} {last}'.strip(), 'st': d['GS'] == '*',
                'min': int(d['MIN'] or 0), 'pts': int(d['PTS']), 'reb': int(d['REB']), 'oreb': orb,
                'ast': int(d['A']), 'stl': int(d['STL']), 'blk': int(d['BLK']), 'tov': int(d['TO']),
                'pf': int(d['PF']), 'fgm': fgm, 'fga': fga, 'tpm': tpm, 'tpa': tpa, 'ftm': ftm, 'fta': fta,
            })
        break                                  # first Waterloo table = full game; later ones are quarters
    q = [i for i, h in enumerate(head) if h.isdigit()]           # quarter columns (OT shows up as more)
    quarters = {'us': [int(score[us_i][i] or 0) for i in q], 'them': [int(score[1 - us_i][i] or 0) for i in q]}
    return {'date': datetime.strptime(date.group(1), '%m/%d/%Y').date().isoformat(),
            'us': us, 'them': them, 'wl': 'W' if us > them else 'L', 'players': players,
            'quarters': quarters, 'team': team_totals(tables)}


MISC = {'Points in the Paint': 'paint', 'Fast Break Points': 'fastbreak', 'Second Chance Points': 'second',
        'Points off Turnovers': 'pts_off_to', 'Bench Points': 'bench'}


def team_totals(tables):
    """Both teams' full-game 'Totals' rows plus the misc-scoring block that follows each.
    -> {'us': {...}, 'them': {...}}. Team rebounds are included, as on the official sheet."""
    out, side = {}, None
    for t in tables:
        cap = re.search(r'<caption[^>]*>(.*?)</caption>', t, re.S)
        rows = [cells(r) for r in re.findall(r'<tr[^>]*>(.*?)</tr>', t, re.S)]
        if not rows:
            continue
        if cap and 'GS' in rows[0]:                                  # full-game box (quarter boxes lack GS)
            side = 'us' if text(cap.group(1)).startswith('Waterloo') else 'them'
            if side in out:
                side = None
                continue
            d = dict(zip(rows[0], next(r for r in rows if len(r) > 1 and r[1] == 'Totals')))
            fgm, fga = split(d['FG']); tpm, tpa = split(d['3PT']); ftm, fta = split(d['FT'])
            orb, drb = split(d['ORB-DRB'])
            out[side] = {'pts': int(d['PTS']), 'fgm': fgm, 'fga': fga, 'tpm': tpm, 'tpa': tpa, 'ftm': ftm,
                         'fta': fta, 'oreb': orb, 'dreb': drb, 'reb': int(d['REB']), 'ast': int(d['A']),
                         'tov': int(d['TO']), 'stl': int(d['STL']), 'blk': int(d['BLK']), 'pf': int(d['PF'])}
        elif side and rows[0] and rows[0][0].startswith('Technical Fouls'):
            for c in (c for r in rows for c in r):
                k, _, v = c.partition(':')
                if k.strip() in MISC:
                    out[side][MISC[k.strip()]] = int(v.strip() or 0)
            side = None
    return out


def check_box(g):
    """Points must add up for every player and for the team."""
    errs = [f"{p['name']}: {p['pts']} pts vs shooting {2 * (p['fgm'] - p['tpm']) + 3 * p['tpm'] + p['ftm']}"
            for p in g['players'] if 2 * (p['fgm'] - p['tpm']) + 3 * p['tpm'] + p['ftm'] != p['pts']]
    tot = sum(p['pts'] for p in g['players'])
    if tot != g['us']:
        errs.append(f'players total {tot} vs team score {g["us"]}')
    for side in ('us', 'them'):                       # both teams' totals rows and line scores
        t = g['team'].get(side)
        if not t:
            errs.append(f'{side}: no team totals row')
            continue
        if t['pts'] != g[side] or sum(g['quarters'][side]) != g[side]:
            errs.append(f"{side}: totals {t['pts']} / quarters {sum(g['quarters'][side])} vs score {g[side]}")
        if 2 * (t['fgm'] - t['tpm']) + 3 * t['tpm'] + t['ftm'] != t['pts']:
            errs.append(f'{side}: team shooting does not add up to {t["pts"]}')
        if t['oreb'] + t['dreb'] != t['reb']:
            errs.append(f'{side}: ORB+DRB != REB')
    return errs


# column positions in the official individual table
OFFICIAL_COLS = {'gp': 2, 'gs': 3, 'min': 4, 'fgm': 6, 'fga': 7, 'tpm': 9, 'tpa': 10, 'ftm': 12, 'fta': 13,
                 'pts': 15, 'oreb': 17, 'reb': 19, 'pf': 21, 'ast': 22, 'tov': 23, 'stl': 24, 'blk': 25}


def season_totals(games, skip=()):
    tot = {}
    for g in games:
        if g['id'] in skip:
            continue
        for p in g['players']:
            t = tot.setdefault(p['no'], {k: 0 for k in OFFICIAL_COLS})
            t['gp'] += 1
            t['gs'] += p['st']
            for k in OFFICIAL_COLS:
                if k not in ('gp', 'gs'):
                    t[k] += p[k]
    return tot


def parse_official(html):
    """Official season table ('Overall' individual stats): jersey -> (gp, pts)."""
    # The page has Overall and Conference player tables (and splits), in no
    # reliable order or position. Overall is the one with the most games played.
    best = {}
    for t in re.findall(r'<table[^>]*>(.*?)</table>', html, re.S):
        out = {}
        try:                                   # per-game/split tables have decimals here: not totals, skip
            for r in re.findall(r'<tr[^>]*>(.*?)</tr>', t, re.S):
                c = cells(r)
                if len(c) > 25 and c[0].isdigit() and c[2].isdigit():
                    out[c[0]] = {k: int(c[i] or 0) for k, i in OFFICIAL_COLS.items()}
        except ValueError:
            continue
        if out and max(v['gp'] for v in out.values()) > max([v['gp'] for v in best.values()] or [0]):
            best = out
    return best


def find_exhibitions(games, official):
    """The official season stats leave some games out (exhibitions) without
    saying which. Find the set of non-conference games whose removal makes
    every player's GP and points match the official table exactly."""
    from itertools import combinations
    pool = [g for g in games if not g['conference']]
    for k in range(len(pool) + 1):
        for drop in combinations(pool, k):
            ids = {g['id'] for g in drop}
            tot = season_totals(games, ids)
            if {k: (v['gp'], v['pts']) for k, v in tot.items()} == {k: (v['gp'], v['pts']) for k, v in official.items()}:
                return ids, True
    return set(), False


def main():
    sys.path.insert(0, str(ROOT / 'src'))
    from config import DEFAULT_SEASON
    season = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_SEASON.replace('-20', '-')   # 2026-2027 -> 2026-27
    out_season = DEFAULT_SEASON if len(sys.argv) == 1 else season

    schedule = parse_schedule(get(f'{SPORT}/schedule/{season}'), season)        # always fresh
    roster = parse_roster(get(f'{SPORT}/roster/{season}'))                       # always fresh
    print(f'{len(roster)} players, {sum(1 for g in schedule if g["box_id"])} completed games')

    games, problems = [], []
    for s in schedule:
        if not s['box_id']:
            continue
        g = parse_box(get(s['box_url'], cache=RAW / season / f'box_{s["box_id"]}.html'))
        g.update(id=s['box_id'], opp=s['opp'], ha=s['ha'], neutral=s['neutral'], conference=s['conference'])
        errs = check_box(g)
        # The opponent's half of the sheet is typed by their stat crew and sometimes doesn't add up
        # (2026-27: Lakehead, Toronto). Keep the game, flag the opponent stats, leave Waterloo's checked.
        opp_errs = [e for e in errs if e.startswith('them:')]
        g['opp_box_ok'] = not opp_errs
        for e in opp_errs:
            print(f'  note: {g["date"]} {g["opp"]}: official sheet inconsistent ({e}); opponent box stats flagged')
        problems += [f'{g["date"]} {g["opp"]}: {e}' for e in errs if e not in opp_errs]
        games.append(g)
    games.sort(key=lambda g: g['date'])

    official = parse_official(get(f'{SPORT}/stats/{season}'))                   # always fresh
    exhib, matched = find_exhibitions(games, official)
    for g in games:
        g['exhibition'] = g['id'] in exhib
    if matched:
        # every other column must agree too (minutes, starts, shooting, rebounds, assists, ...)
        tot = season_totals(games, exhib)
        for no, o in sorted(official.items(), key=lambda x: int(x[0])):
            diff = {k: (tot[no][k], o[k]) for k in o if tot[no][k] != o[k]}
            if diff:
                problems.append(f'#{no} differs from official stats (ours, official): {diff}')
        print('official season stats: every player\'s GP and points match'
              + (f' (exhibitions: {", ".join(g["date"] + " " + g["opp"] for g in games if g["exhibition"])})' if exhib else ''))
    else:
        problems.append('season totals do not match the official stats page for any choice of exhibitions')

    for p in roster:                                                             # headshots, cached
        if p['photo_url']:
            img = get(f'{p["photo_url"]}?width={PHOTO_W}&quality=85',
                      cache=RAW / season / 'photos' / f'{p["id"]}.jpg', binary=True)
            p['photo'] = 'data:image/jpeg;base64,' + base64.b64encode(img).decode()

    out = ROOT / 'data' / out_season / 'athletics.json'
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({'season': season, 'official_match': matched, 'scraped_at': datetime.now().isoformat(timespec='minutes'),
                               'source': BASE + SPORT, 'roster': roster, 'games': games}))
    print(f'{len(games)} box scores ({n_requests} requests this run) -> {out}')
    print('box score checks:', 'all add up' if not problems else f'{len(problems)} problem(s)')
    for p in problems:
        print('  ', p)


if __name__ == '__main__':
    main()
