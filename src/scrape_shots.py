#!/usr/bin/env python3
"""Waterloo shot locations from Synergy -> data/<season>/shots.json

    python3 src/scrape_shots.py

One team-level request (paged): /court/8/shots with the CEE competition key.
Don't pass zoneNames -- with the zone list other projects use, U SPORTS
returns nothing (no error, just an empty result).

Coordinates are in tenths of a foot on Synergy's half-court image, rim at
pixel (249, 330), y growing toward the baseline. Fitted 2026-11-20: the
reported shotDistance equals the pixel distance to the rim within 1.2 units,
and 2PA/3PA split at 221/228 units, i.e. the 22.15 ft (6.75 m) line.
Stored here as feet with the rim at (25, 0), the SWNT Tracker's convention.
"""
import json
import random
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))
import synergy_auth  # noqa: E402
from config import BASE, COMP_KEY, SEASONS, DEFAULT_SEASON  # noqa: E402

WATERLOO = '54457de7300969b132fd0aa0'
RIM_X, RIM_Y = 249.0, 330.0
TAKE = 1000
TORONTO = timezone(timedelta(hours=-5))   # game dates as the athletics site shows them


def fetch(season_id):
    out, skip = [], 0
    while True:
        time.sleep(random.uniform(3.0, 6.0))
        r = requests.post(f'{BASE}/court/8/shots', headers=synergy_auth.headers(), timeout=60, json={
            'competitionDefinitionKey': COMP_KEY, 'defense': False, 'seasonId': season_id,
            'skip': skip, 'take': TAKE, 'teamId': WATERLOO})
        if r.status_code == 401:
            synergy_auth.audit('api_401', path='/court/8/shots',
                               token_seconds_left=round(synergy_auth.seconds_left()), action='stop')
            sys.exit('401 from Synergy: the session was ended elsewhere (a browser login does this). '
                     'Stopping without retrying.')
        r.raise_for_status()
        batch = r.json().get('result', [])
        out += batch
        if len(batch) < TAKE:
            return out
        skip += TAKE


def main():
    season = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_SEASON
    raw = fetch(SEASONS[season])
    shots, skipped = [], 0
    for s in raw:
        c = s.get('coordinates') or {}
        if 'x' not in c or 'y' not in c:
            skipped += 1
            continue
        utc = datetime.fromisoformat(s['gameDate'].replace('Z', '+00:00'))
        shots.append({
            'date': utc.astimezone(TORONTO).date().isoformat(), 'game': s.get('gameName'),
            'no': str(s.get('playerNumber', '')), 'name': (s.get('player') or {}).get('name', ''),
            'x': round((c['x'] - RIM_X) / 10 + 25, 1), 'y': round((RIM_Y - c['y']) / 10, 1),
            'made': int('Make' in s.get('description', '')), 'pts': s.get('pointsAttempted'),
        })
    out = ROOT / 'data' / season / 'shots.json'
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({'scraped_at': datetime.now().isoformat(timespec='minutes'), 'shots': shots}))
    print(f'{len(shots)} shots ({skipped} without coordinates skipped) -> {out}')


if __name__ == '__main__':
    main()
