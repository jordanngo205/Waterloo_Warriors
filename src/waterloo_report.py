#!/usr/bin/env python3
"""Waterloo Report tab: what's working, what to clean up -> injected into docs/index.html

    python3 src/build_dashboard.py      # first
    python3 src/waterloo_report.py

Sources, each labelled on the page with its date and sample:
  * official box scores (data/<season>/athletics.json): current, both teams' totals
  * Synergy team + play-type data (teams_all.json): U SPORTS benchmarks and play types
  * Synergy shot locations (shots.json): shot diet

Every verdict comes from a written rule with a threshold (see RULES below), so the
weekly refresh can change what the page says only when the numbers do.

Possessions: box scores use FGA - OREB + TOV + 0.44 FTA; Synergy counts more
possessions (each offensive rebound starts one). So turnover rates are only
compared within one source, never box-score vs Synergy.
"""
import datetime as dt
import html
import json
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))
from config import DEFAULT_SEASON  # noqa: E402
import pbp  # noqa: E402
import archetypes  # noqa: E402

SEASON = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_SEASON
DATA = ROOT / 'data' / SEASON
PAGE = ROOT / 'docs' / 'index.html'
TEAM = 'Waterloo Warriors'
e = html.escape


def load(name, default=None):
    p = DATA / name
    return json.loads(p.read_text()) if p.exists() else default


ATH = load('athletics.json')
TEAMS = load('teams_all.json', [])
META = load('meta.json', {})
SHOTS = (load('shots.json') or {}).get('shots', [])
SHOTS_AT = (load('shots.json') or {}).get('scraped_at', '')[:10]


def mdy(iso):
    d = dt.date.fromisoformat(iso)
    return f'{d:%b} {d.day}'


def pct(m, a):
    return None if not a else 100 * m / a


# ---- box-score team stats ----------------------------------------------------
def factors(games, side):
    """Team rates for `side` ('us' = Waterloo offense, 'them' = opponents = Waterloo defense)."""
    o = 'them' if side == 'us' else 'us'
    S = lambda k, s=side: sum(g['team'][s][k] for g in games)
    poss = S('fga') - S('oreb') + S('tov') + 0.44 * S('fta')
    n = len(games)
    return {'n': n, 'poss_pg': poss / n, 'rtg': 100 * S('pts') / poss, 'ppg': S('pts') / n,
            'efg': pct(S('fgm') + .5 * S('tpm'), S('fga')), 'tov': pct(S('tov'), poss),
            'orb': pct(S('oreb'), S('oreb') + S('dreb', o)), 'ftr': pct(S('fta'), S('fga')),
            'p2': pct(S('fgm') - S('tpm'), S('fga') - S('tpa')), 'p3': pct(S('tpm'), S('tpa')),
            'tpar': pct(S('tpa'), S('fga')), 'ft': pct(S('ftm'), S('fta')), 'astr': pct(S('ast'), S('fgm')),
            'tov_pg': S('tov') / n}


def misc(games, key):
    """Per-game for/against for a misc stat; games where neither side has it recorded are skipped."""
    gs = [g for g in games if g['team']['us'].get(key, 0) + g['team']['them'].get(key, 0) > 0]
    if not gs:
        return None
    return {'n': len(gs), 'us': sum(g['team']['us'][key] for g in gs) / len(gs),
            'them': sum(g['team']['them'][key] for g in gs) / len(gs)}


# ---- Synergy benchmarks + play types -----------------------------------------
def league_rates(teams):
    S = lambda k: sum(t['overall']['offense'][k] for t in teams)
    fga = S('shot2Attempt') + S('shot3Attempt')
    fgm = S('shot2Made') + S('shot3Made')
    return {'efg': pct(fgm + .5 * S('shot3Made'), fga), 'p3': pct(S('shot3Made'), S('shot3Attempt')),
            'p2': pct(S('shot2Made'), S('shot2Attempt')), 'ft': pct(S('ftMade'), S('ftAttempt')),
            'ftr': pct(S('ftAttempt'), fga), 'tpar': pct(S('shot3Attempt'), fga),
            'tov': pct(S('turnover'), S('possessions'))}


def play_types(side):
    """Waterloo's play types on one side with league average and ranks (1 = best, both sides)."""
    w = next(t for t in TEAMS if t['team']['name'] == TEAM)
    total = w['overall'][side]['possessions']
    out = []
    for pt, v in w['play_types'][side].items():
        if not v.get('possessions'):
            continue
        has = [t for t in TEAMS if t['play_types'][side].get(pt, {}).get('possessions', 0) > 0]
        ppp = lambda t: t['play_types'][side][pt]['pointMade'] / t['play_types'][side][pt]['possessions']
        order = lambda ts: sorted(ts, key=ppp, reverse=(side == 'offense'))   # defense: fewest allowed = #1
        oua = [t for t in has if t['team']['conf'] == 'OUA']
        out.append({'pt': pt, 'poss': v['possessions'], 'freq': 100 * v['possessions'] / total, 'ppp': ppp(w),
                    'lg': sum(t['play_types'][side][pt]['pointMade'] for t in has)
                    / sum(t['play_types'][side][pt]['possessions'] for t in has),
                    'rank': order(has).index(w) + 1, 'of': len(has),
                    'oua_rank': order(oua).index(w) + 1, 'oua_of': len(oua),
                    'tov': 100 * v['turnover'] / v['possessions']})
    return sorted(out, key=lambda r: -r['poss'])


# ---- shot zones -------------------------------------------------------------
ZONES = ['At the rim (<4 ft)', 'Short 2 (4-14 ft)', 'Long 2 (14 ft+)', 'Corner 3', 'Above-break 3']
ZONE_NOUN = dict(zip(ZONES, ['shots at the rim', 'short twos (4-14 ft)', 'long twos', 'corner threes',
                             'above-break threes']))
PT_NAME = {'Spot Up': 'Spot-up', 'Offensive Rebounds': 'Putback', 'P&R Ball Handler':
           'Pick-and-roll ball handler', 'P&R Roll Man': 'Pick-and-roll roll man', 
           'Post-Up': 'Post-up', 'Off Screen': 'Off-screen'}


def zone(s):
    d = math.hypot(s['x'] - 25, s['y'])               # feet from the rim
    if s['pts'] == 3:
        return ZONES[3] if s['y'] < 8.5 else ZONES[4]  # corner 3 runs ~14 ft up from the baseline
    return ZONES[0] if d < 4 else ZONES[1] if d < 14 else ZONES[2]


def shot_zones():
    if not SHOTS:
        return None
    rows = {z: [0, 0, 0] for z in ZONES}
    for s in SHOTS:
        r = rows[zone(s)]
        r[0] += 1; r[1] += s['made']; r[2] += s['made'] * s['pts']
    n = len(SHOTS)
    return {'n': n, 'games': len({s['date'] for s in SHOTS}),
            'pps': sum(r[2] for r in rows.values()) / n,
            'rows': [{'zone': z, 'fga': a, 'share': 100 * a / n, 'fg': pct(m, a), 'pps': p / a if a else 0}
                     for z, (a, m, p) in rows.items()]}


# ---- players ------------------------------------------------------------------
def players(games):
    team = {k: sum(g['team']['us'][k] for g in games) for k in ('fga', 'fta', 'tov')}
    team_min = sum(p['min'] for g in games for p in g['players'])
    team_use = team['fga'] + .44 * team['fta'] + team['tov']
    out = []
    for r in ATH['roster']:
        rows = [p for g in games for p in g['players'] if p['no'] == r['jersey'] and p['min'] > 0]
        if not rows:
            continue
        S = lambda k: sum(p[k] for p in rows)
        n, mins = len(rows), S('min')
        use = S('fga') + .44 * S('fta') + S('tov')
        out.append({'name': r['name'], 'no': r['jersey'], 'gp': n, 'mpg': mins / n, 'ppg': S('pts') / n,
                    'rpg': S('reb') / n, 'apg': S('ast') / n, 'tpg': S('tov') / n,
                    'ts': pct(S('pts'), 2 * (S('fga') + .44 * S('fta'))), 'tsa': S('fga') + .44 * S('fta'),
                    'usg': 100 * use * (team_min / 5) / (mins * team_use) if mins else 0,
                    'tov_share': pct(S('tov'), team['tov'])})
    return sorted(out, key=lambda p: -p['mpg'])


# ---- the rules ----------------------------------------------------------------
def build():
    G = [g for g in ATH['games'] if not g['exhibition']]
    ok = [g for g in G if g.get('opp_box_ok', True)]          # both sides' sheets add up
    bad = [g for g in G if not g.get('opp_box_ok', True)]
    W = [g for g in ok if g['wl'] == 'W']
    L = [g for g in ok if g['wl'] == 'L']
    us_all = factors(G, 'us')                                 # Waterloo-only numbers: every game
    us, them = factors(ok, 'us'), factors(ok, 'them')          # head-to-head: same games both sides
    lg = league_rates(TEAMS) if TEAMS else None
    wsyn = next((t for t in TEAMS if t['team']['name'] == TEAM), None)
    syn_date = mdy(META['scraped_at'][:10]) if META.get('scraped_at') else '?'
    syn_gp = wsyn['overall']['offense']['gp'] if wsyn else 0
    zones = shot_zones()
    pl = players(G)
    quarters = [sum(g['quarters']['us'][i] - g['quarters']['them'][i] for g in G) / len(G) for i in range(4)]
    q_loss = [sum(g['quarters']['us'][i] - g['quarters']['them'][i] for g in G if g['wl'] == 'L')
              / max(1, sum(g['wl'] == 'L' for g in G)) for i in range(4)]
    pot = misc(G, 'pts_off_to')
    sec = misc(G, 'second')

    BOX = f'Box scores · {len(G)} games'
    H2H = f'Box scores · {len(ok)} games' if bad else BOX
    SYN = f'Synergy · first {syn_gp} games (to {syn_date})'
    SHOT = f'Synergy shots · {zones["games"]} games (to {mdy(SHOTS_AT)})' if zones else ''
    keep, fix = [], []

    def add(lst, title, detail, src, weight):
        lst.append({'title': title, 'detail': detail, 'src': src, 'w': weight})

    # 1. turnover battle (box score, same definition both sides)
    gap = them['tov'] - us['tov']
    if gap >= 2:
        add(keep, 'Forcing turnovers',
            f"Opponents turn it over on {them['tov']:.1f}% of possessions; Waterloo on {us['tov']:.1f}%."
            + (f" Points off turnovers: {pot['us']:.1f} for, {pot['them']:.1f} against per game." if pot else ''),
            H2H, gap)
    elif gap <= -2:
        add(fix, 'Losing the turnover battle',
            f"Waterloo turns it over on {us['tov']:.1f}% of possessions; opponents on {them['tov']:.1f}%.", H2H, -gap)
    # 1b. ball security against the league (Synergy, one definition)
    if wsyn and lg:
        o = wsyn['overall']['offense']
        to_rate = 100 * o['turnover'] / o['possessions']
        rank = 1 + sum(100 * t['overall']['offense']['turnover'] / t['overall']['offense']['possessions'] < to_rate
                       for t in TEAMS)
        if to_rate >= lg['tov'] + 2:
            worst = sorted(pl, key=lambda p: -p['tpg'])[:3]
            add(fix, 'Ball security',
                f"About 1 in {round(100 / us_all['tov'])} possessions ends in a turnover "
                f"({us_all['tov_pg']:.1f} per game). Synergy: {to_rate:.1f}% vs U SPORTS avg {lg['tov']:.1f}% "
                f"(#{rank} of {len(TEAMS)} teams, 1 = fewest). Most come from "
                + ', '.join(f"{p['name'].split()[-1]} ({p['tpg']:.1f})" for p in worst) + '.',
                f'{BOX} + {SYN}', to_rate - lg['tov'])
    # 2. rebounding battle
    gap = them['orb'] - us['orb']
    if gap >= 3:
        add(fix, 'Defensive rebounding',
            f"Opponents get back {them['orb']:.0f}% of their misses; Waterloo gets {us['orb']:.0f}% of its own."
            + (f" Second-chance points: {sec['us']:.1f} for, {sec['them']:.1f} against per game." if sec else ''),
            H2H, gap)
    elif gap <= -3:
        add(keep, 'Owning the offensive glass',
            f"Waterloo gets back {us['orb']:.0f}% of its misses; opponents {them['orb']:.0f}% of theirs.", H2H, -gap)
    if lg:
        # 3. three-point shooting and volume
        if us_all['p3'] >= lg['p3'] + 3:
            add(keep, '3-point shooting',
                f"{us_all['p3']:.1f}% from three (U SPORTS avg {lg['p3']:.1f}%).", f'{BOX} + {SYN}',
                us_all['p3'] - lg['p3'])
            if us_all['tpar'] <= lg['tpar'] - 2:
                extra = ''
                if zones:
                    z = {r['zone']: r for r in zones['rows']}
                    extra = (f" Above-break threes return {z[ZONES[4]]['pps']:.2f} pts per shot; "
                             f"short twos {z[ZONES[1]]['pps']:.2f}.")
                add(fix, 'Take more threes',
                    f"Only {us_all['tpar']:.0f}% of shots are threes (U SPORTS avg {lg['tpar']:.0f}%) "
                    f"despite hitting {us_all['p3']:.1f}%.{extra}", f'{BOX} + {SYN}',
                    lg['tpar'] - us_all['tpar'])
        elif us_all['p3'] <= lg['p3'] - 3:
            add(fix, '3-point shooting', f"{us_all['p3']:.1f}% from three (U SPORTS avg {lg['p3']:.1f}%).",
                f'{BOX} + {SYN}', lg['p3'] - us_all['p3'])
        # 4. free throws
        if us_all['ft'] >= lg['ft'] + 3:
            add(keep, 'Free-throw shooting',
                f"{us_all['ft']:.1f}% at the line (U SPORTS avg {lg['ft']:.1f}%; opponents {them['ft']:.1f}% "
                f"against Waterloo).", f'{BOX} + {SYN}', us_all['ft'] - lg['ft'])
        elif us_all['ft'] <= lg['ft'] - 3:
            add(fix, 'Free-throw shooting', f"{us_all['ft']:.1f}% at the line (U SPORTS avg {lg['ft']:.1f}%).",
                f'{BOX} + {SYN}', lg['ft'] - us_all['ft'])
        # 5. shooting defense
        if them['efg'] <= lg['efg'] - 2:
            add(keep, 'Shooting defense', f"Opponents' eFG% {them['efg']:.1f} (U SPORTS avg {lg['efg']:.1f}).",
                f'{H2H} + {SYN}', lg['efg'] - them['efg'])
        elif them['efg'] >= lg['efg'] + 2:
            add(fix, 'Shooting defense', f"Opponents' eFG% {them['efg']:.1f} (U SPORTS avg {lg['efg']:.1f}).",
                f'{H2H} + {SYN}', them['efg'] - lg['efg'])
        # 6. finishing inside
        if us_all['p2'] <= lg['p2'] - 2:
            add(fix, 'Finishing inside', f"{us_all['p2']:.1f}% on twos (U SPORTS avg {lg['p2']:.1f}%).",
                f'{BOX} + {SYN}', lg['p2'] - us_all['p2'])
    # 7. shot diet
    if zones:
        rows = zones['rows']
        worst = min((r for r in rows if r['share'] >= 15), key=lambda r: r['pps'], default=None)
        if worst and worst['pps'] <= zones['pps'] - 0.1:
            rim = next(r for r in rows if r['zone'] == ZONES[0])
            add(fix, 'Shot selection',
                f"{worst['share']:.0f}% of shots are {ZONE_NOUN[worst['zone']]} at {worst['fg']:.0f}% "
                f"({worst['pps']:.2f} pts per shot, team avg {zones['pps']:.2f}): the least efficient shot Waterloo "
                f"takes this often. Rim attempts return {rim['pps']:.2f} ({rim['fg']:.0f}% made).", SHOT,
                zones['pps'] - worst['pps'])
        best = max((r for r in rows if r['share'] >= 15), key=lambda r: r['pps'], default=None)
        if best and best['pps'] >= zones['pps'] + 0.1:
            add(keep, 'Getting to the rim' if best['zone'] == ZONES[0] else f"Taking {ZONE_NOUN[best['zone']]}",
                f"{best['share']:.0f}% of shots, {best['pps']:.2f} pts per shot (team avg {zones['pps']:.2f}).",
                SHOT, best['pps'] - zones['pps'])
    # 8. quarters
    qn = ['1st', '2nd', '3rd', '4th']
    wq = min(range(4), key=lambda i: quarters[i])
    if quarters[wq] < 0:
        others = [quarters[i] for i in range(4) if i != wq]
        add(fix, f'{qn[wq]} quarters',
            f"Outscored by {-quarters[wq]:.1f} per game in the {qn[wq]} "
            f"(other quarters {min(others):+.1f} to {max(others):+.1f}). In losses: {q_loss[wq]:+.1f}.",
            BOX, -quarters[wq] + 1)
    # 9. play types (Synergy)
    if wsyn:
        lab = lambda r: (f"{r['ppp']:.2f} PPP vs U SPORTS avg {r['lg']:.2f}, {r['freq']:.0f}% of possessions, "
                         f"#{r['oua_rank']} of {r['oua_of']} in OUA")
        for r in play_types('offense'):
            if r['pt'] == 'Miscellaneous Plays':
                continue
            if r['freq'] >= 8 and r['ppp'] >= r['lg'] + 0.05:
                add(keep, f"{PT_NAME.get(r['pt'], r['pt'])} offense", lab(r) + '.', SYN, 5 * (r['ppp'] - r['lg']))
            elif r['freq'] >= 5 and r['ppp'] <= r['lg'] - 0.08:
                extra = f" Turnovers on {r['tov']:.0f}% of them." if r['tov'] >= 20 else ''
                add(fix, f"{PT_NAME.get(r['pt'], r['pt'])} offense", lab(r) + '.' + extra, SYN, 5 * (r['lg'] - r['ppp']))
        cutoff = META.get('scraped_at', '')[:10]
        for r in play_types('defense'):
            if r['pt'] == 'Miscellaneous Plays' or r['freq'] < 8:
                continue
            allowed = lab(r).replace(' PPP', ' PPP allowed')
            if r['ppp'] <= r['lg'] - 0.08:
                add(keep, f"{PT_NAME.get(r['pt'], r['pt'])} defense", allowed + '.', SYN, 5 * (r['lg'] - r['ppp']))
            elif r['ppp'] >= r['lg'] + 0.08:
                since = [g for g in ok if g['date'] > cutoff]
                if r['pt'] == 'Spot Up' and lg and len(since) >= 3:     # box-score follow-up after Synergy's date
                    p3 = pct(sum(g['team']['them']['tpm'] for g in since), sum(g['team']['them']['tpa'] for g in since))
                    if p3 <= lg['p3'] - 3:
                        add(keep, 'Spot-up defense has turned around',
                            f"Synergy had it at {r['ppp']:.2f} PPP allowed through {syn_date} "
                            f"(#{r['oua_rank']} of {r['oua_of']} in OUA). Since then opponents are shooting "
                            f"{p3:.0f}% from three in {len(since)} games (U SPORTS avg {lg['p3']:.0f}%).",
                            f'{SYN} + box scores since', 5 * (r['ppp'] - r['lg']))
                        continue
                add(fix, f"{PT_NAME.get(r['pt'], r['pt'])} defense", allowed + '.', SYN, 5 * (r['ppp'] - r['lg']))
    keep.sort(key=lambda x: -x['w'])
    fix.sort(key=lambda x: -x['w'])

    # play-by-play: running score per game (validated against the line score in pbp.py)
    PBP = pbp.all_games(SEASON.replace('-20', '-'), SEASON)
    pbp_bad = [g for g in ATH['games'] if g['id'] in PBP and PBP[g['id']]['problems']]
    for g in pbp_bad:
        print(f'  play-by-play skipped for {g["date"]} {g["opp"]}: {PBP[g["id"]]["problems"]}')
    PBP = {k: v for k, v in PBP.items() if not v['problems']}

    def per_minute(r):
        u, th = [0] * 40, [0] * 40
        prev = (0, 0)
        for t, a, b in r['scores'][1:]:
            m = min(39, max(0, (t - 1) // 60)) if t > 0 else 0   # a basket at 10:00 elapsed belongs to minute 10
            if t <= 2400:
                u[m] += a - prev[0]; th[m] += b - prev[1]
            prev = (a, b)
        return u, th
    MIN = {g['id']: per_minute(PBP[g['id']]) for g in G if g['id'] in PBP}
    mg = [g for g in G if g['id'] in MIN]
    net_min = [sum(MIN[g['id']][0][m] - MIN[g['id']][1][m] for g in mg) / len(mg) for m in range(40)] if mg else []
    # worst / best 3-minute stretch, for the verdicts
    if net_min:
        win3 = [(sum(net_min[m:m + 3]), m) for m in range(38)]
        lo, hi = min(win3), max(win3)
        clock = lambda m: f"Q{m // 10 + 1} {10 - m % 10}:00"
        span = lambda m: (f"{clock(m)} to {(clock(m + 3)[3:] if (m + 3) % 10 else f'end of Q{m // 10 + 1}')}"
                          if (m + 3) // 10 == m // 10 or (m + 3) % 10 == 0 else f"{clock(m)} to {clock(m + 3)}")
        if lo[0] <= -1.0:
            add(fix, 'Worst stretch of the game',
                f"{span(lo[1])}: outscored by {-lo[0]:.1f} per game over those 3 minutes "
                f"(minutes {lo[1] + 1}-{lo[1] + 3} of 40).", f'Play-by-play · {len(mg)} games', -lo[0])
        if hi[0] >= 1.5:
            add(keep, 'Best stretch of the game',
                f"{span(hi[1])}: +{hi[0]:.1f} per game over those 3 minutes "
                f"(minutes {hi[1] + 1}-{hi[1] + 3} of 40).", f'Play-by-play · {len(mg)} games', hi[0])
        keep.sort(key=lambda x: -x['w'])
        fix.sort(key=lambda x: -x['w'])

    # wins vs losses: biggest gaps
    WL = [('Waterloo eFG%', 'efg', 'us', True), ('Opponent eFG%', 'efg', 'them', False),
          ('Waterloo TOV%', 'tov', 'us', False), ('Opponent TOV%', 'tov', 'them', True),
          ('Waterloo OREB%', 'orb', 'us', True), ('Opponent OREB%', 'orb', 'them', False),
          ('Waterloo FT rate', 'ftr', 'us', True), ('Opponent FT rate', 'ftr', 'them', False),
          ('Waterloo assist rate', 'astr', 'us', True), ('Waterloo 3P%', 'p3', 'us', True),
          ('Opponent 3P%', 'p3', 'them', False)]
    wl_rows = []
    if W and L:
        fw, fl = {'us': factors(W, 'us'), 'them': factors(W, 'them')}, {'us': factors(L, 'us'), 'them': factors(L, 'them')}
        for label, k, side, hi in WL:
            wl_rows.append({'label': label, 'w': fw[side][k], 'l': fl[side][k], 'hi': hi,
                            'gap': abs(fw[side][k] - fl[side][k])})
    return locals()


# ---- rendering ------------------------------------------------------------------
GOOD, BAD = 'var(--green)', 'var(--red)'


def edge(val, ref, higher_better, thresh):
    """Small text verdict vs a reference, colour plus words."""
    if val is None or ref is None:
        return ''
    d = val - ref
    if abs(d) < thresh:
        return '<span class="wr-even">even</span>'
    good = (d > 0) == higher_better
    return f'<span class="wr-{"good" if good else "bad"}">{"better" if good else "worse"}</span>'


def render(R):
    G, us_all, us, them, lg = R['G'], R['us_all'], R['us'], R['them'], R['lg']
    wins = sum(g['wl'] == 'W' for g in G)
    oua = [g for g in G if g['conference']]
    ow = sum(g['wl'] == 'W' for g in oua)
    last5 = G[-5:]
    pf, pa = sum(g['us'] for g in G) / len(G), sum(g['them'] for g in G) / len(G)
    h = []
    h.append(f'''<div class="wr-intro">Waterloo Warriors {e(ATH["season"])}: {len(G)} regular-season games through
      {mdy(G[-1]["date"])}. Every verdict below comes from a fixed rule (thresholds in <code>src/waterloo_report.py</code>);
      each says where its numbers come from and how big the sample is.</div>''')
    streak = ''.join(f'<span class="wr-chip wr-{g["wl"].lower()}" title="{mdy(g["date"])} {e(g["ha"])} '
                     f'{e(g["opp"])} {g["us"]}-{g["them"]}">{g["wl"]}</span>' for g in last5)
    h.append(f'''<div class="stat-cards">
      <div class="stat-card"><div class="wr-k">Record</div><div class="wr-v">{wins}-{len(G) - wins}</div><div class="wr-s">{ow}-{len(oua) - ow} OUA</div></div>
      <div class="stat-card"><div class="wr-k">Last 5</div><div class="wr-v">{streak}</div><div class="wr-s">oldest &rarr; newest</div></div>
      <div class="stat-card"><div class="wr-k">Points per game</div><div class="wr-v">{pf:.1f}</div><div class="wr-s">{pa:.1f} allowed</div></div>
      <div class="stat-card"><div class="wr-k">Avg margin</div><div class="wr-v">{pf - pa:+.1f}</div><div class="wr-s">per game</div></div>
      <div class="stat-card"><div class="wr-k">Pace</div><div class="wr-v">{us_all["poss_pg"]:.0f}</div><div class="wr-s">possessions per game</div></div>
    </div>''')

    def items(lst, cls):
        if not lst:
            return '<div class="wr-none">Nothing crosses the threshold right now.</div>'
        return ''.join(f'''<div class="wr-item"><div class="wr-it">{e(x["title"])}</div>
          <div class="wr-id">{e(x["detail"])}</div><div class="wr-src">{e(x["src"])}</div></div>''' for x in lst)
    h.append(f'''<div class="grid2">
      <div class="card wr-keep"><div class="card-hdr"><span class="wr-icon">&#10003;</span> Keep doing</div><div class="card-body">{items(R["keep"], "keep")}</div></div>
      <div class="card wr-fix"><div class="card-hdr"><span class="wr-icon">!</span> Clean up</div><div class="card-body">{items(R["fix"], "fix")}</div></div>
    </div>''')

    # ---- momentum + minute-by-minute (play-by-play) -------------------------------
    NICK = r'\s+(Golden Hawks|Varsity Blues|Gee-Gees|Thunderwolves|Thunderbirds|Pronghorns|Panthers|Cougars|Gaels|' \
           r'Lancers|Ravens|Gryphons|Lions|Bold|Mustangs|Marauders|Badgers|Lakers|Voyageurs|Paladins|Rams|Warriors)$'
    short = lambda n: {'Western University': 'Western', 'TMU Bold': 'TMU', 'UPEI Panthers': 'UPEI'}.get(
        n, re.sub(NICK, '', n))
    games_js = []
    for g in ATH['games']:
        if g['id'] not in R['PBP']:
            continue
        r = R['PBP'][g['id']]
        games_js.append({'id': g['id'], 'date': mdy(g['date']), 'opp': short(g['opp']), 'ha': g['ha'], 'wl': g['wl'],
                         'us': g['us'], 'them': g['them'], 'ex': g['exhibition'], 'conf': g['conference'],
                         'len': r['length'], 's': [list(x) for x in r['scores']],
                         'a': [[t, sd, round(w, 1), p] for t, sd, w, p in sorted(r['actions'], key=lambda a: a[0])],
                         'm': R['MIN'].get(g['id'])})
    opts = ''.join(f'<option value="{x["id"]}">{x["date"]} {e(x["ha"])} {e(x["opp"])} &middot; {x["wl"]} {x["us"]}-{x["them"]}'
                   f'{" (exhibition)" if x["ex"] else ""}</option>' for x in reversed(games_js))
    h.append(f'''<div class="section-hdr">Game flow <span class="wr-hdr-note">who had the momentum, minute by minute</span></div>
      <div class="card"><div class="card-body">
        <div class="wr-toolbar"><select id="wr-game" aria-label="Game">{opts}</select>
          <div class="wr-legend"><span><i style="background:var(--wr-us)"></i>Waterloo momentum</span><span><i style="background:var(--wr-them)"></i><span id="wr-opp-name">Opponent</span> momentum</span>
          <b id="wr-mom-read" class="wr-mom-read"></b></div></div>
        <div id="wr-mom" class="wr-chart"></div>
        <div class="wr-sub" style="margin-top:6px">Score margin</div>
        <div id="wr-lead" class="wr-chart"></div>
        <div id="wr-game-facts" class="wr-facts"></div>
        <div class="wr-foot">Momentum: every play-by-play action is scored with Hollinger's Game Score weights (a made two +1.7, a
        three +2.7, a miss &minus;0.7, offensive rebound +0.7, defensive +0.3, steal +1, assist +0.7, block +0.7, foul &minus;0.4,
        turnover &minus;1), each team's actions add up with a 60-second fade, and the line is Waterloo's total minus the opponent's.
        So it shows who is playing well right now, not just who is scoring. Same method as the Canada tournament dashboard.
        Checked: the actions' points match the final score in every game, and their Game Score matches the box score's
        (exactly in 11 of 16 games, within 2.3 in the rest). Click a row in the four-factors table to open that game.</div>
      </div></div>''')
    h.append(f'''<div class="section-hdr">When Waterloo wins the game <span class="wr-hdr-note">average margin in each of the 40 minutes</span></div>
      <div class="card"><div class="card-body">
        <div class="wr-toolbar"><div class="toggle-group" id="wr-min-filter">
          <button class="toggle-btn active" data-f="all">All games</button><button class="toggle-btn" data-f="W">Wins</button>
          <button class="toggle-btn" data-f="L">Losses</button><button class="toggle-btn" data-f="conf">OUA only</button></div>
          <span id="wr-min-n" class="wr-muted" style="font-size:11px"></span></div>
        <div id="wr-min" class="wr-chart"></div>
        <div class="wr-foot">Each bar: Waterloo's points minus the opponent's in that minute, averaged over the games selected.
        Gold = Waterloo outscores the opponent in that minute, blue = the opponent does. Regular season only.</div>
      </div></div>''')

    # ---- four factors by game: heatmap + scatter ------------------------------------
    COLS = [  # group, label, key, side, higher-is-good
        ('off', 'eFG%', 'efg', 'us', True), ('off', 'ORB%', 'orb', 'us', True), ('off', 'FTR', 'ftr', 'us', True),
        ('off', 'TOV%', 'tov', 'us', False),
        ('def', 'eFG%', 'efg', 'them', False), ('def', 'ORB%', 'orb', 'them', False), ('def', 'FTR', 'ftr', 'them', False),
        ('def', 'TOV%', 'tov', 'them', True),
        ('net', 'eFG%', 'efg', 'net', True), ('net', 'ORB%', 'orb', 'net', True), ('net', 'FTR', 'ftr', 'net', True),
        ('net', 'TOV%', 'tov', 'net', True)]

    def cell_val(g, k, side):
        if side == 'us' and (k != 'orb' or g.get('opp_box_ok', True)):
            return factors([g], 'us')[k]
        if not g.get('opp_box_ok', True):
            return None
        if side == 'them':
            return factors([g], 'them')[k]
        u, t = factors([g], 'us')[k], factors([g], 'them')[k]
        return t - u if k == 'tov' else u - t                       # net, signed so + is good for Waterloo
    vals = {g['id']: [cell_val(g, k, side) for _, _, k, side, _ in COLS] for g in G}
    stats = []
    for i, c in enumerate(COLS):
        xs = [vals[g['id']][i] for g in G if vals[g['id']][i] is not None]
        mu = sum(xs) / len(xs)
        sd = (sum((x - mu) ** 2 for x in xs) / max(1, len(xs) - 1)) ** .5 or 1
        stats.append((mu, sd))

    def heat(z):
        if z is None:
            return 'wr-h-na'
        b = -3 if z < -1.25 else -2 if z < -.75 else -1 if z < -.25 else 0 if z <= .25 else 1 if z <= .75 else 2 if z <= 1.25 else 3
        return 'wr-h0' if b == 0 else f'wr-h{"p" if b > 0 else "m"}{abs(b)}'
    body = []
    for g in reversed(G):
        tds = []
        for i, (grp, lab, k, side, hib) in enumerate(COLS):
            v = vals[g['id']][i]
            if v is None:
                tds.append(f'<td class="wr-hc wr-h-na wr-g-{grp}" data-tip="Opponent sheet doesn\'t add up for this game">&ndash;</td>')
                continue
            mu, sd = stats[i]
            z = (v - mu) / sd * (1 if hib else -1)
            vs = f'{v:+.1f}' if side == 'net' else f'{v:.1f}'
            tip = (f'{mdy(g["date"])} vs {short(g["opp"])} · {dict(off="Waterloo offense", **{"def": "Opponent (Waterloo defense)"}, net="Net")[grp]} '
                   f'{lab}: {vs} (Waterloo season avg {mu:+.1f})' if side == 'net' else
                   f'{mdy(g["date"])} vs {short(g["opp"])} · {"Waterloo" if side == "us" else "Opponent"} {lab}: {vs} '
                   f'(Waterloo-game avg {mu:.1f}); {abs(z):.1f} SD {"better" if z >= 0 else "worse"} for Waterloo')
            tds.append(f'<td class="wr-hc {heat(z)} wr-g-{grp}" data-v="{vs}" data-z="{z:+.1f}" data-tip="{e(tip)}">{vs}</td>')
        d = g['us'] - g['them']
        body.append(f'''<tr data-game="{g["id"]}" data-wl="{g["wl"]}" data-score="{g["us"]}-{g["them"]}" class="wr-hrow">
          <td class="wr-hteam"><span class="wr-chip wr-{g["wl"].lower()}">{g["wl"]}</span> {mdy(g["date"])} {e(g["ha"])} {e(short(g["opp"]))}{"" if g["conference"] else '<span class="wr-muted"> &middot; nc</span>'}</td>
          {"".join(tds)}<td class="num wr-res">{g["us"]}-{g["them"]} <span class="wr-muted">({d:+d})</span></td></tr>''')
    # season + league rows (uncoloured)
    fs = lambda x, net=False: '&ndash;' if x is None else (f'{x:+.1f}' if net else f'{x:.1f}')
    season_cells, lg_cells = [], []
    for grp, lab, k, side, hib in COLS:
        if side == 'us':
            v = us_all[k] if k != 'orb' else us[k]
        elif side == 'them':
            v = them[k]
        else:
            v = (them[k] - us[k]) if k == 'tov' else (us[k] - them[k])
        season_cells.append(f'<td class="wr-hc wr-g-{grp}">{fs(v, side == "net")}</td>')
        L = lg.get(k) if (lg and k in ('efg', 'ftr') and side != 'net') else None
        lg_cells.append(f'<td class="wr-hc wr-muted wr-g-{grp}">{fs(L)}</td>')
    body.append(f'<tr class="wr-hsum"><td class="wr-hteam">Season</td>{"".join(season_cells)}<td class="num wr-res">{wins}-{len(G) - wins}</td></tr>')
    body.append(f'<tr class="wr-hsum"><td class="wr-hteam wr-muted">U SPORTS avg</td>{"".join(lg_cells)}<td></td></tr>')
    grp_hdr = ''.join(f'<th colspan="4" class="wr-g-{g}">{t}</th>' for g, t in
                      (('off', 'Waterloo offense'), ('def', 'Waterloo defense <span class="wr-hdr-note">(opponent\'s numbers)</span>'), ('net', 'Net')))
    col_hdr = ''.join(f'<th class="wr-hc wr-g-{grp}">{lab}</th>' for grp, lab, *_ in COLS)
    legend = ''.join(f'<i class="wr-h{b}"></i>' for b in ('m3', 'm2', 'm1', '0', 'p1', 'p2', 'p3'))
    bad_note = (f' Blank cells: the official sheets for {", ".join(short(g["opp"]) for g in R["bad"])} don\'t add up.'
                if R['bad'] else '')

    # scatter: extra possessions vs shooting, per game
    pts = []
    for g in G:
        if not g.get('opp_box_ok', True):
            continue
        u, t = g['team']['us'], g['team']['them']
        x = (u['oreb'] + t['tov']) - (t['oreb'] + u['tov'])
        y = factors([g], 'us')['efg'] - factors([g], 'them')['efg']
        pts.append({'x': x, 'y': y, 'wl': g['wl'], 'lab': short(g['opp']), 'id': g['id'],
                    'tip': f'{mdy(g["date"])} {g["ha"]} {short(g["opp"])}: {g["wl"]} {g["us"]}-{g["them"]} · '
                           f'{x:+d} extra possessions · eFG% {y:+.1f}'})
    quad = lambda cond: (sum(1 for p in pts if cond(p) and p['wl'] == 'W'), sum(1 for p in pts if cond(p) and p['wl'] == 'L'))
    more, fewer = quad(lambda p: p['x'] > 0), quad(lambda p: p['x'] <= 0)
    better, worse = quad(lambda p: p['y'] > 0), quad(lambda p: p['y'] <= 0)
    h.append(f'''<div class="section-hdr">Four factors, game by game</div>
      <div class="card"><div class="card-body">
        <div class="wr-toolbar"><div class="toggle-group" id="wr-ff-group">
          <button class="toggle-btn active" data-g="all">All</button><button class="toggle-btn" data-g="off">Offense</button>
          <button class="toggle-btn" data-g="def">Defense</button><button class="toggle-btn" data-g="net">Net</button></div>
          <div class="toggle-group" id="wr-ff-mode"><button class="toggle-btn active" data-m="v">Values</button><button class="toggle-btn" data-m="z">vs Waterloo avg</button></div></div>
        <div class="wr-ff-wrap">
          <div style="overflow-x:auto;min-width:0"><table class="wr-heat" id="wr-heat"><thead>
            <tr class="wr-grp"><th></th>{grp_hdr}<th></th></tr>
            <tr><th class="wr-hteam">Game</th>{col_hdr}<th class="num">Result</th></tr></thead>
            <tbody>{"".join(body)}</tbody></table>
            <div class="wr-heat-legend">Worse {legend} Better <span class="wr-muted">&nbsp;for Waterloo, against Waterloo's own average</span></div></div>
          <div class="wr-scatter-box"><div class="wr-sub">Extra possessions vs shooting</div>
            <div class="wr-scatter-note">Across: offensive rebounds plus turnovers forced, minus the same given up, i.e. how many more
            shots Waterloo got. Up: Waterloo's eFG% minus the opponent's.</div>
            <div id="wr-scatter" class="wr-chart"></div>
            <div class="wr-lead" style="margin-top:6px">More possessions: <b>{more[0]}-{more[1]}</b> &middot; fewer: <b>{fewer[0]}-{fewer[1]}</b><br>
            Out-shot the opponent: <b>{better[0]}-{better[1]}</b> &middot; out-shot by them: <b>{worse[0]}-{worse[1]}</b></div></div>
        </div>
        <div class="wr-foot">Colour = how far that game was from Waterloo's own average for the column, in standard deviations, signed
        so gold is always good for Waterloo (on defense, low opponent shooting is gold). FTR = free-throw attempts per field-goal attempt.
        Net = Waterloo minus opponent (turnovers: opponent minus Waterloo). Season row uses all games for Waterloo's own shooting.{bad_note}
        Click a game to see its flow above.</div>
      </div></div>''')

    # ---- all U SPORTS teams: four factors from Synergy (three of them) ----------------
    if TEAMS:
        import numpy as np
        def tf(o):
            fga = o['shot2Attempt'] + o['shot3Attempt']
            return {'efg': 100 * (o['shot2Made'] + o['shot3Made'] + .5 * o['shot3Made']) / fga,
                    'tov': 100 * o['turnover'] / o['possessions'], 'ftr': 100 * o['ftAttempt'] / fga,
                    'ppp': o['pointMade'] / o['possessions'], 'gp': o['gp']}
        AT = []
        for t in TEAMS:
            o, d = tf(t['overall']['offense']), tf(t['overall']['defense'])
            if o['gp'] < 3:
                continue
            AT.append({'name': t['team']['name'], 'conf': t['team']['conf'], 'gp': o['gp'], 'o': o, 'd': d,
                       'n': {'efg': o['efg'] - d['efg'], 'tov': d['tov'] - o['tov'], 'ftr': o['ftr'] - d['ftr']},
                       'net': o['ppp'] - d['ppp'], 'us': t['team']['name'] == TEAM})
        FK = ['efg', 'tov', 'ftr']
        X = np.array([[a['n'][k] for k in FK] for a in AT]); yv = np.array([a['net'] for a in AT])
        Xs = (X - X.mean(0)) / X.std(0)
        coef = np.linalg.lstsq(np.c_[np.ones(len(yv)), Xs], yv, rcond=None)[0]
        pred = np.c_[np.ones(len(yv)), Xs] @ coef
        r2 = 1 - ((yv - pred) ** 2).sum() / ((yv - yv.mean()) ** 2).sum()
        share = coef[1:] ** 2 / (coef[1:] ** 2).sum()
        order = sorted(range(len(AT)), key=lambda i: -AT[i]['net'])
        prank = {i: r + 1 for r, i in enumerate(sorted(range(len(AT)), key=lambda i: -pred[i]))}
        arank = {i: r + 1 for r, i in enumerate(order)}
        ACOLS = [('off', 'eFG%', lambda a: a['o']['efg'], True), ('off', 'TOV%', lambda a: a['o']['tov'], False),
                 ('off', 'FTR', lambda a: a['o']['ftr'], True),
                 ('def', 'eFG%', lambda a: a['d']['efg'], False), ('def', 'TOV%', lambda a: a['d']['tov'], True),
                 ('def', 'FTR', lambda a: a['d']['ftr'], False),
                 ('net', 'eFG%', lambda a: a['n']['efg'], True), ('net', 'TOV%', lambda a: a['n']['tov'], True),
                 ('net', 'FTR', lambda a: a['n']['ftr'], True)]
        cstats = []
        for _, _, fn, _ in ACOLS:
            xs = [fn(a) for a in AT]; mu = sum(xs) / len(xs)
            cstats.append((mu, (sum((x - mu) ** 2 for x in xs) / (len(xs) - 1)) ** .5 or 1))
        trs = []
        for i in order:
            a = AT[i]
            tds = []
            for ci, (grp, lab, fn, hib) in enumerate(ACOLS):
                v = fn(a); mu, sd = cstats[ci]; z = (v - mu) / sd * (1 if hib else -1)
                vs = f'{v:+.1f}' if grp == 'net' else f'{v:.1f}'
                tds.append(f'<td class="wr-hc {heat(z)} wr-g-{grp}" data-v="{vs}" data-z="{z:+.1f}" '
                           f'data-tip="{e(a["name"])} · {dict(off="offense", net="net", **{"def": "defense (opponents)"})[grp]} {lab}: {vs} '
                           f'(U SPORTS avg {mu:+.1f}); {abs(z):.1f} SD {"better" if z >= 0 else "worse"}">{vs}</td>')
            d = prank[i] - arank[i]
            trs.append(f'''<tr class="wr-arow{' wr-us-row' if a['us'] else ''}" data-conf="{e(a['conf'])}">
              <td class="wr-hteam"><span class="wr-conf">{e(a['conf'])}</span> {e(a['name'])} <span class="wr-muted">{a['gp']}g</span></td>
              {''.join(tds)}<td class="num">{a['net']:+.3f}</td><td class="num">{arank[i]}</td><td class="num">{prank[i]}</td>
              <td class="num wr-muted">{d:+d}</td></tr>''')
        wi = next((i for i, a in enumerate(AT) if a['us']), None)
        # points of efficiency margin (per 100 possessions) that one point of each edge is worth: raw regression
        raw = np.linalg.lstsq(np.c_[np.ones(len(yv)), X], yv * 100, rcond=None)[0][1:]
        # short labels: Synergy's own team abbreviations, from the schedule file
        abbr = {}
        for gm in (load('games.json') or []):
            for side in ('homeTeam', 'awayTeam'):
                abbr[gm[side]['id']] = gm[side].get('abbr')
        ids = {t['team']['name']: t['team']['id'] for t in TEAMS}
        OLIVER = {'efg': 40 / 80, 'tov': 25 / 80, 'ftr': 15 / 80}   # Oliver's 40/25/20/15, rebounding left out
        FAC = [('efg', 'Shooting', 'eFG%'), ('tov', 'Turnovers', 'forced minus committed'), ('ftr', 'Free throws', 'attempts per FGA')]
        top_k = FK[int(np.argmax(share))]
        dec_rows = []
        for key, title, sub in FAC:
            sh = share[FK.index(key)]
            col = 'var(--wr-us)' if key == top_k else '#c3c8d0'
            dec_rows.append(
                f'<div class="wr-drow"><div class="wr-dname"><b>{title}</b><span>{sub}</span></div>'
                f'<div class="wr-dtrack"><i style="width:{100 * sh:.1f}%;background:{col}"></i>'
                f'<em style="left:{100 * OLIVER[key]:.1f}%" data-tip="Oliver\'s weight for {title.lower()}, rescaled without rebounding: {100 * OLIVER[key]:.0f}%"></em></div>'
                f'<div class="wr-dpct">{100 * sh:.0f}%</div></div>')
        worth = ' / '.join(f'{raw[FK.index(k)]:.1f}' for k, *_ in FAC)
        decides = (f'<div class="wr-dtitle">What decides the result</div>'
                   f'<div class="wr-dsub">How much of the gap in efficiency between U SPORTS teams each battle accounts for.</div>'
                   + ''.join(dec_rows) +
                   f'<div class="wr-dfoot"><em></em> Oliver\'s weights (rescaled without rebounding) &middot; 1 point of edge is worth '
                   f'{worth} points per 100 possessions</div>')

        def ordinal(n):
            return f'{n}{"th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")}'

        def strip(key):
            vals = [a['n'][key] for a in AT]
            lo, hi = min(vals), max(vals)
            pad = (hi - lo) * .06 or 1
            lo, hi = lo - pad, hi + pad
            X_ = lambda v: 10 + (v - lo) / (hi - lo) * 280
            parts = ['<svg viewBox="0 0 300 40" class="wr-strip" role="img" aria-label="Every team, Waterloo highlighted">',
                     '<line x1="10" x2="290" y1="16" y2="16" stroke="var(--border2)"/>']
            if lo < 0 < hi:
                parts.append(f'<line x1="{X_(0):.1f}" x2="{X_(0):.1f}" y1="6" y2="26" stroke="var(--text3)" stroke-dasharray="3 3"/>')
            for a in AT:
                if not a['us']:
                    parts.append(f'<circle cx="{X_(a["n"][key]):.1f}" cy="16" r="3.5" fill="var(--wr-them)" opacity=".35"/>')
            if wi is not None:
                parts.append(f'<circle cx="{X_(AT[wi]["n"][key]):.1f}" cy="16" r="7" fill="var(--gold)" stroke="var(--ink)" stroke-width="2"/>')
            parts.append('<text x="10" y="38" font-size="9" fill="var(--text3)">&larr; worse</text>'
                         '<text x="290" y="38" font-size="9" text-anchor="end" fill="var(--text3)">better &rarr;</text></svg>')
            return ''.join(parts)
        cards = []
        if wi is not None:
            W_ = AT[wi]
            det = {'efg': f"shoots {W_['o']['efg']:.1f}%, allows {W_['d']['efg']:.1f}%",
                   'tov': f"commits {W_['o']['tov']:.1f}, forces {W_['d']['tov']:.1f} per 100",
                   'ftr': f"{W_['o']['ftr']:.0f} attempts per 100 shots, allows {W_['d']['ftr']:.0f}"}
            for key, title, sub in FAC:
                rank = 1 + sum(a['n'][key] > W_['n'][key] for a in AT)
                cards.append(f'<div class="wr-fcard"><div class="wr-fhead"><span class="wr-ftitle">{title}</span>'
                             f'<span class="wr-frank">{ordinal(rank)} of {len(AT)}</span></div>'
                             f'<div class="wr-fwat"><b>{W_["n"][key]:+.1f}</b><span>{det[key]}</span></div>{strip(key)}</div>')
            stand = (f'<div class="wr-dtitle">Where Waterloo stands</div>'
                     f'<div class="wr-dsub">Waterloo\'s edge in each battle; the strip is every U SPORTS team. Overall: '
                     f'<b>{ordinal(arank[wi])} of {len(AT)}</b> on points per possession minus points allowed.</div>' + ''.join(cards))
        else:
            stand = ''
        confs = sorted({a['conf'] for a in AT})
        cbtn = '<button class="toggle-btn active" data-c="">All U SPORTS</button>' + ''.join(
            f'<button class="toggle-btn" data-c="{e(c)}">{e(c)}</button>' for c in confs)
        atpts = [{'x': a['n']['tov'], 'y': a['n']['efg'], 'conf': a['conf'], 'us': a['us'], 'name': a['name'],
                  'ab': abbr.get(ids.get(a['name'])) or a['name'][:3].upper(), 'rank': arank[i],
                  'tip': f'{a["name"]} ({a["conf"]}), {ordinal(arank[i])} of {len(AT)}: shooting edge {a["n"]["efg"]:+.1f}, '
                         f'turnover edge {a["n"]["tov"]:+.1f}'}
                 for i, a in enumerate(AT)]
        h.append(f'''<div class="section-hdr">Four factors, all U SPORTS teams <span class="wr-hdr-note">Synergy &middot; to {R["syn_date"]} &middot; {len(AT)} teams with 3+ games</span></div>
          <div class="card"><div class="card-body">
            <div class="wr-dgrid"><div>{decides}</div><div>{stand}</div></div>
            <div class="wr-dtitle" style="margin-top:22px">Every team: turnover battle vs shooting battle</div>
            <div class="wr-dsub">Each dot is a team. Up = out-shoots its opponents; right = wins the turnover battle. Hover for the team.</div>
            <div id="wr-at-scatter" class="wr-chart"></div>
            <div class="wr-foot">"What decides the result": a regression of each team's points per possession minus points allowed on its
            three edges ({len(AT)} teams; together they explain {100 * r2:.0f}%). It says which battle matters most, not who has more of it.
            Rebounding is missing because Synergy doesn't count offensive rebounds.</div>
            <div class="wr-toolbar" style="margin-top:14px"><div class="toggle-group" id="wr-at-conf">{cbtn}</div>
              <div style="display:flex;gap:8px;flex-wrap:wrap"><div class="toggle-group" id="wr-at-group">
                <button class="toggle-btn active" data-g="all">All</button><button class="toggle-btn" data-g="off">Offense</button>
                <button class="toggle-btn" data-g="def">Defense</button><button class="toggle-btn" data-g="net">Net</button></div>
              <div class="toggle-group" id="wr-at-mode"><button class="toggle-btn active" data-m="v">Values</button><button class="toggle-btn" data-m="z">Z-scores</button></div></div></div>
            <div style="overflow-x:auto"><table class="wr-heat" id="wr-at"><thead>
              <tr class="wr-grp"><th></th><th colspan="3" class="wr-g-off">Offense</th><th colspan="3" class="wr-g-def">Defense <span class="wr-hdr-note">(opponents)</span></th>
              <th colspan="3" class="wr-g-net">Net</th><th colspan="4">Ranking</th></tr>
              <tr><th class="wr-hteam">Team</th>{''.join(f'<th class="wr-hc wr-g-{g}">{l}</th>' for g, l, *_ in ACOLS)}
              <th class="num">Net PPP</th><th class="num">Rank</th><th class="num" title="Rank the three factors predict">Proj.</th><th class="num">Diff</th></tr></thead>
              <tbody>{''.join(trs)}</tbody></table></div>
            <div class="wr-heat-legend">Worse {legend} Better <span class="wr-muted">&nbsp;against all U SPORTS teams, in standard deviations</span></div>
            <div class="wr-foot">Three of the four factors: Synergy doesn't count offensive rebounds, so rebounding can't be shown for every team
            (Waterloo's is in the game-by-game table above). Synergy counts a new possession after every offensive rebound, so its turnover
            rates run lower than box-score ones. Rank = net points per possession; Proj. = the rank the three factors predict.
            Conference filters only hide rows; colours and ranks are always against all U SPORTS. Data to {R["syn_date"]} (Synergy login pending refresh).</div>
          </div></div>''')
        # ---- Waterloo vs the best: same stats side by side, like "what winners do differently" ----
        if wi is not None:
            def full(t):
                o, d = t['overall']['offense'], t['overall']['defense']
                g = o['gp']
                fga = o['shot2Attempt'] + o['shot3Attempt']; dfga = d['shot2Attempt'] + d['shot3Attempt']
                return {
                    'ppp': o['pointMade'] / o['possessions'], 'dppp': d['pointMade'] / d['possessions'],
                    'efg': 100 * (o['shot2Made'] + 1.5 * o['shot3Made']) / fga, 'defg': 100 * (d['shot2Made'] + 1.5 * d['shot3Made']) / dfga,
                    'p2': 100 * o['shot2Made'] / o['shot2Attempt'], 'p3': 100 * o['shot3Made'] / o['shot3Attempt'],
                    'tpar': 100 * o['shot3Attempt'] / fga, 'tpa': o['shot3Attempt'] / g, 'tpm': o['shot3Made'] / g,
                    'fta': o['ftAttempt'] / g, 'ft': 100 * o['ftMade'] / o['ftAttempt'],
                    'tov': 100 * o['turnover'] / o['possessions'], 'dtov': 100 * d['turnover'] / d['possessions'],
                    'dp2': 100 * d['shot2Made'] / d['shot2Attempt'], 'dp3': 100 * d['shot3Made'] / d['shot3Attempt'],
                    'pace': o['possessions'] / g}
            byname = {t['team']['name']: t for t in TEAMS}
            FULL = {a['name']: full(byname[a['name']]) for a in AT}
            ROWS = [  # key, label, higher is better (None = style, no better/worse)
                ('tpa', '3-point attempts per game', None), ('tpar', 'Share of shots that are threes', None),
                ('tpm', '3-point makes per game', True), ('p3', '3-point %', True), ('p2', '2-point %', True),
                ('fta', 'Free-throw attempts per game', True), ('ft', 'Free-throw %', True),
                ('tov', 'Turnovers per 100 possessions', False), ('dtov', 'Turnovers forced per 100', True),
                ('defg', 'eFG% allowed', False), ('dp2', 'Opponent 2-point %', False), ('dp3', 'Opponent 3-point %', False),
                ('pace', 'Possessions per game', None)]
            sds = {k: (np.std([FULL[a['name']][k] for a in AT]) or 1) for k, *_ in ROWS}
            pct_keys = {'tpar', 'p3', 'p2', 'ft', 'defg', 'dp2', 'dp3'}
            fmtv = lambda k, v: f'{v:.1f}%' if k in pct_keys else f'{v:.1f}'
            rank_of = lambda k, hib: 1 + sum((FULL[a['name']][k] > FULL[TEAM][k]) if hib else (FULL[a['name']][k] < FULL[TEAM][k]) for a in AT)
            best_all = AT[order[0]]
            best_oua = next((AT[i] for i in order if AT[i]['conf'] == 'OUA' and not AT[i]['us']), None)
            panels, btns = [], []
            for idx, (lab, B) in enumerate([('U SPORTS #1', best_all), ('OUA #1', best_oua)]):
                if B is None or B['us']:
                    continue
                w, b = FULL[TEAM], FULL[B['name']]
                gaps = sorted([(abs(w[k] - b[k]) / sds[k], k) for k, _, hib in ROWS if hib is not None], reverse=True)
                hl = {k for _, k in gaps[:2]}
                lbl = dict((k, l_) for k, l_, _ in ROWS)
                lead_txt = ' and '.join(f'{lbl[k].lower().replace("efg", "eFG")} ({fmtv(k, w[k])} vs {fmtv(k, b[k])})' for _, k in gaps[:2])
                trs = []
                for k, label, hib in ROWS:
                    d = w[k] - b[k]
                    rk = f'{ordinal(rank_of(k, hib))}' if hib is not None else '&ndash;'
                    trs.append(f'<tr{" class=wr-vhl" if k in hl else ""}><td>{label}</td><td class="num">{fmtv(k, w[k])}</td>'
                               f'<td class="num">{fmtv(k, b[k])}</td><td class="num">{d:+.1f}</td><td class="num wr-muted">{rk}</td></tr>')
                # where the efficiency gap comes from (regression weights, per 100 possessions)
                bi = next(i for i, a in enumerate(AT) if a['name'] == B['name'])
                gap100 = 100 * (AT[bi]['net'] - AT[wi]['net'])
                contrib = {k: raw[FK.index(k)] * (AT[bi]['n'][k] - AT[wi]['n'][k]) for k in FK}
                other = gap100 - sum(contrib.values())
                big = max(contrib, key=lambda k: contrib[k])
                names_ = {'efg': 'shooting', 'tov': 'turnovers', 'ftr': 'free throws'}
                split = ' &middot; '.join(f'{names_[k]} {contrib[k]:+.1f}' for k in FK) + f' &middot; other {other:+.1f}'
                short_b = re.sub(r'\s*\(.*?\)', '', B['name'])
                cards_v = [
                    ('Where the gap comes from', f'{gap100:+.1f}',
                     f'points per 100 possessions separate {e(short_b)} from Waterloo (net efficiency). Mostly {names_[big]}: {split}.'),
                    ('Shooting', f'{w["efg"]:.0f}% vs {b["efg"]:.0f}%',
                     f'eFG%, Waterloo vs {e(short_b)}. On twos {w["p2"]:.0f}% vs {b["p2"]:.0f}%, on threes {w["p3"]:.0f}% vs {b["p3"]:.0f}%.'),
                    ('Ball security', f'{w["tov"]:.0f} vs {b["tov"]:.0f}',
                     f'turnovers per 100 possessions. Forced: {w["dtov"]:.0f} vs {b["dtov"]:.0f}.'),
                    ('Defense', f'{w["defg"]:.0f}% vs {b["defg"]:.0f}%',
                     f'eFG% allowed. Opponents shoot {w["dp2"]:.0f}% vs {b["dp2"]:.0f}% on twos, {w["dp3"]:.0f}% vs {b["dp3"]:.0f}% on threes.')]
                cards_h = ''.join(f'<div class="wr-vcard"><div class="wr-vk">{t_}</div><div class="wr-vbig">{v_}</div><div class="wr-vtx">{x_}</div></div>'
                                  for t_, v_, x_ in cards_v)
                panels.append(f'''<div class="wr-vpanel" data-vs="{idx}"{'' if not panels else ' hidden'}>
                  <div class="wr-vgrid"><div class="wr-vbox"><div class="wr-dtitle" style="font-size:17px">Waterloo vs {e(short_b)}</div>
                    <div class="wr-lead" style="font-size:14px;margin:6px 0 4px">The biggest gaps are <b>{lead_txt}</b>.</div>
                    <div class="wr-dsub">{e(B["name"])} ({e(B["conf"])}) is {ordinal(arank[bi])} in U SPORTS; Waterloo is {ordinal(arank[wi])}.
                    Highlighted: the two biggest gaps, measured against how much teams usually differ on that stat.</div>
                    <table class="wr-vtbl"><thead><tr><th></th><th class="num">Waterloo</th><th class="num">{e(short_b)}</th>
                    <th class="num">Gap</th><th class="num">Waterloo rank</th></tr></thead><tbody>{"".join(trs)}</tbody></table>
                    <div class="wr-foot">Synergy, games to {R["syn_date"]} (Waterloo {AT[wi]["gp"]} games, {e(short_b)} {B["gp"]}). Rank is of {len(AT)} teams, 1 = best; style rows (how many threes, pace) aren't ranked.</div></div>
                  <div class="wr-vcards">{cards_h}</div></div></div>''')
                btns.append(f'<button class="toggle-btn{" active" if len(btns) == 0 else ""}" data-vs="{idx}">vs {lab}: {e(short_b)}</button>')
            h.append(f'''<div class="section-hdr">Waterloo vs the best</div>
              <div class="card"><div class="card-body">
                <div class="wr-dtitle">What the best team does differently</div>
                <div class="wr-dsub">The same stats side by side, Waterloo against the top team. Pick the comparison:</div>
                <div class="toggle-group" id="wr-vs" style="margin-bottom:14px;display:inline-flex">{"".join(btns)}</div>{"".join(panels)}
              </div></div>''')
        h.append('<script type="application/json" id="wr-at-data">' + json.dumps(atpts, separators=(',', ':')).replace('</', '<\\/') + '</script>')

    # wins vs losses + where the points come from
    wl_html = ''
    if R['wl_rows']:
        top = sorted(R['wl_rows'], key=lambda r: -r['gap'])[:2]
        lead = ' and '.join(f'{r["label"]} ({r["w"]:.1f} in wins, {r["l"]:.1f} in losses)' for r in top)
        tr = ''.join(f'<tr{" class=wr-hl" if r in top else ""}><td>{r["label"]}</td><td class="num">{r["w"]:.1f}</td>'
                     f'<td class="num">{r["l"]:.1f}</td><td class="num">{r["l"] - r["w"]:+.1f}</td></tr>'
                     for r in R['wl_rows'])
        wl_html = f'''<div><div class="section-hdr">What separates wins from losses</div>
          <div class="card"><div class="card-body"><div class="wr-lead">Biggest gaps: {lead}.</div>
          <div style="overflow-x:auto"><table class="wr-tbl"><thead><tr><th></th><th class="num">Wins ({len(R["W"])})</th>
          <th class="num">Losses ({len(R["L"])})</th><th class="num">Change</th></tr></thead><tbody>{tr}</tbody></table></div>
          </div></div></div>'''
    mrows = []
    for key, label in [('paint', 'Points in the paint'), ('fastbreak', 'Fast-break points'), ('second', 'Second-chance points'),
                       ('pts_off_to', 'Points off turnovers'), ('bench', 'Bench points')]:
        m = misc(G, key)
        if m:
            d = m['us'] - m['them']
            col = 'wr-good' if d >= 1 else 'wr-bad' if d <= -1 else 'wr-even'
            mrows.append(f'<tr><td>{label}{"" if m["n"] == len(G) else f" <span class=wr-muted>({m['n']} games)</span>"}</td>'
                         f'<td class="num">{m["us"]:.1f}</td><td class="num">{m["them"]:.1f}</td>'
                         f'<td class="num"><span class="{col}">{d:+.1f}</span></td></tr>')
    h.append(f'''<div class="grid2">{wl_html}
      <div><div class="section-hdr">Where the points come from</div><div class="card"><div class="card-body" style="overflow-x:auto">
        <table class="wr-tbl"><thead><tr><th>Per game</th><th class="num">Waterloo</th><th class="num">Opp</th><th class="num">Diff</th></tr></thead>
        <tbody>{"".join(mrows)}</tbody></table>
        <div class="wr-foot">Official box scores. Some stat crews don't record fast-break points; those games are left out of that row.</div></div></div></div>
    </div>''')
    h.append('<script type="application/json" id="wr-data">' + json.dumps(
        {'games': games_js, 'scatter': pts}, separators=(',', ':')).replace('</', '<\\/') + '</script>')

    # shot diet
    if R['zones']:
        Z = R['zones']
        top = max(r['share'] for r in Z['rows'])
        zr = ''.join(f'''<tr><td>{e(r["zone"])}</td><td class="num">{r["fga"]}</td>
          <td><div class="wr-sharebar"><div style="width:{100 * r["share"] / top:.0f}%"></div><span>{r["share"]:.0f}%</span></div></td>
          <td class="num">{"&ndash;" if r["fg"] is None else f'{r["fg"]:.0f}%'}</td>
          <td class="num"><span class="{"wr-good" if r["pps"] >= Z["pps"] + .1 else "wr-bad" if r["pps"] <= Z["pps"] - .1 else ""}">{r["pps"]:.2f}</span></td></tr>'''
                     for r in Z['rows'])
        h.append(f'''<div class="section-hdr">Shot diet</div><div class="card"><div class="card-body" style="overflow-x:auto">
          <table class="wr-tbl"><thead><tr><th>Zone</th><th class="num">FGA</th><th>Share of shots</th><th class="num">FG%</th><th class="num">Pts per shot</th></tr></thead>
          <tbody>{zr}</tbody></table>
          <div class="wr-foot">{Z["n"]} charted field-goal attempts from Synergy, {Z["games"]} games to {mdy(SHOTS_AT)} (free throws not included).
          Team average {Z["pps"]:.2f} pts per shot; green/red = at least 0.10 above/below it.</div></div></div>''')

    # play types
    if R['wsyn']:
        def pt_table(side):
            rs = play_types(side)
            body = []
            for r in rs:
                better = (r['ppp'] - r['lg']) * (1 if side == 'offense' else -1)
                cls = 'wr-good' if better >= .05 else 'wr-bad' if better <= -.05 else ''
                body.append(f'<tr><td>{e(PT_NAME.get(r["pt"], r["pt"]))}</td><td class="num">{r["freq"]:.0f}%</td>'
                            f'<td class="num"><span class="{cls}">{r["ppp"]:.2f}</span></td><td class="num wr-muted">{r["lg"]:.2f}</td>'
                            f'<td class="num">{r["oua_rank"]}/{r["oua_of"]}</td><td class="num wr-muted">{r["rank"]}/{r["of"]}</td></tr>')
            return (f'<table class="wr-tbl"><thead><tr><th>{"Offense" if side == "offense" else "Defense"}</th><th class="num">Freq</th>'
                    f'<th class="num">{"PPP" if side == "offense" else "PPP allowed"}</th><th class="num">U SPORTS</th>'
                    f'<th class="num">OUA rank</th><th class="num">U SPORTS rank</th></tr></thead><tbody>{"".join(body)}</tbody></table>')
        h.append(f'''<div class="section-hdr">Play types <span class="wr-hdr-note">Synergy &middot; first {R["syn_gp"]} games, to {R["syn_date"]}</span></div>
          <div class="grid2"><div class="card"><div class="card-body" style="overflow-x:auto">{pt_table("offense")}</div></div>
          <div class="card"><div class="card-body" style="overflow-x:auto">{pt_table("defense")}</div></div></div>
          <div class="wr-foot" style="margin:-8px 0 16px">Rank 1 = best on both sides (most points scored on offense, fewest allowed on defense).
          Green/red = at least 0.05 PPP better/worse than the U SPORTS average. Small samples (under ~30 possessions) swing a lot.</div>''')

    # ---- player roles (archetypes) --------------------------------------------------
    AB = archetypes.build(SEASON)
    qual = [p for p in AB['players'] if p['qualified']]
    if qual:
        names = [a[0] for a in archetypes.ARCHETYPES]
        GRP = {'G': 'Guards', 'GF': 'Guards &amp; forwards', 'F': 'Forwards'}
        runs = []
        for a_ in archetypes.ARCHETYPES:
            if runs and runs[-1][0] == a_[1]:
                runs[-1][1] += 1
            else:
                runs.append([a_[1], 1])
        grp_hdr = ''.join(f'<th colspan="{n}" class="wr-agrp-{k}">{GRP[k]}</th>' for k, n in runs)
        # grey for low fits, then light yellow up to dark yellow; same steps as the legend
        shade = lambda v: 'wr-s0' if v < 30 else 'wr-s1' if v < 45 else 'wr-s2' if v < 60 else 'wr-s3' if v < 75 else 'wr-s4' if v < 90 else 'wr-s5'
        hdr = ''.join(f'<th class="wr-ac" title="{e(n)}">{e(n).replace("-", "&#8209;")}{"&dagger;" if n in archetypes.LOW_CONFIDENCE else ""}</th>' for n in names)
        rows_h = []
        for p in qual:
            ranked = sorted(p['fits'].items(), key=lambda kv: -kv[1]['fit'])
            roles = [(n, f) for n, f in ranked if f['fit'] >= 60]
            if roles:
                best_h = ' '.join(f'<span class="wr-arole {shade(f["fit"])}">{e(n)} {f["fit"]}</span>' for n, f in roles)
            elif ranked[0][1]['fit'] >= 50:
                best_h = f'<span class="wr-arole {shade(ranked[0][1]["fit"])}">{e(ranked[0][0])} {ranked[0][1]["fit"]}</span> <span class="wr-muted" style="font-size:10.5px">partial</span>'
            else:
                best_h = (f'<span class="wr-muted" style="font-size:10.5px">closest</span> <span class="wr-arole wr-arole-dim">{e(ranked[0][0])} '
                          f'{ranked[0][1]["fit"]}</span>')
            top = ranked[0][1]['fit']
            cells = []
            for n in names:
                f = p['fits'][n]
                if f['pos_excluded']:
                    cells.append('<td class="wr-ac wr-a-x" data-tip="Not a position this archetype allows">&middot;</td>')
                else:
                    mx = ' wr-a-max' if f['fit'] == top and top > 0 else ''
                    cells.append(f'<td class="wr-ac {shade(f["fit"])}{mx}" data-p="{e(p["no"])}" data-a="{e(n)}">{f["fit"]}</td>')
            ht = f'{p["height"] // 12}\'{p["height"] % 12}"' if p['height'] else ''
            rows_h.append(f'<tr><td class="wr-aname">#{e(p["no"])} {e(p["name"])}<br><span class="wr-muted" style="font-size:10.5px">{p["pos_full"]} &middot; {ht}</span></td>'
                          f'<td class="wr-arolecell">{best_h}</td>{"".join(cells)}</tr>')
        unq = [p for p in AB['players'] if not p['qualified']]

        def fmt_val(k, v):
            if v is None:
                return None
            if k == 'height':
                return f'{int(v) // 12}\'{int(v) % 12}"'
            if k in ('ast_to', 'def_ppp'):
                return f'{v:.2f}'
            return f'{v:.1f}{"%" if archetypes.STAT[k][1] == "%" else ""}'
        SRC = {'box': f'Box scores · {len(G)} games', 'shots': f'Synergy shots to {mdy(SHOTS_AT)}' if SHOTS_AT else 'Synergy shots',
               'syn': f'Synergy to {R["syn_date"]}, vs {AB["pool"]} U SPORTS players', 'roster': 'Roster'}
        detail = {}
        for p in qual:
            for n in names:
                f = p['fits'][n]
                if f['pos_excluded']:
                    continue
                rr = []
                for r in f['rules']:
                    lab, unit = archetypes.STAT[r['stat']][:2]
                    op = '&ge;' if r['op'] == '>=' else '&le;'
                    thr = (f'{r["v"]:.0f}th percentile' if r['kind'] == 'pct' else fmt_val(r['stat'], r['v']))
                    val = fmt_val(r['stat'], r['value'])
                    if r['kind'] == 'pct' and r['pctile'] is not None:
                        val = f'{r["pctile"]:.0f}th pct ({val})'
                    rr.append({'rule': f'{lab} {op} {thr}', 'val': val or 'no data', 'score': round(r['score'], 4),
                               'req': r['req'], 'w': r['w'], 'src': SRC[archetypes.STAT[r['stat']][3]]})
                detail[f'{p["no"]}|{n}'] = {'player': p['name'], 'arch': n, 'fit': f['fit'], 'label': f['label'],
                                           'capped': f['capped'], 'low': n in archetypes.LOW_CONFIDENCE, 'rules': rr}
        first = next((p for p in qual if max(f['fit'] for f in p['fits'].values()) >= 60), qual[0])
        first_best = max(first['fits'].items(), key=lambda kv: kv[1]['fit'])[0]
        h.append(f'''<div class="section-hdr">Player roles <span class="wr-hdr-note">archetype fit, 0-100</span></div>
          <div class="card"><div class="card-body">
            <div class="wr-lead">Each role is a short list of rules; a player's fit is the share of them she meets, with partial credit
            when she's close. <b>Click any number</b> to see the rules behind it.</div>
            <div style="overflow-x:auto"><table class="wr-arch" id="wr-arch"><thead><tr class="wr-agrp"><th class="wr-aname"></th><th class="wr-arolecol"></th>{grp_hdr}</tr><tr><th class="wr-aname">Player</th><th class="wr-arolecol">Role</th>{hdr}</tr></thead>
            <tbody>{"".join(rows_h)}</tbody></table></div>
            <div class="wr-heat-legend">Fit <i class="wr-s0"></i><i class="wr-s1"></i><i class="wr-s2"></i><i class="wr-s3"></i><i class="wr-s4"></i><i class="wr-s5"></i>
              <span class="wr-muted">&nbsp;0 &rarr; 100 &middot; outlined = her highest &middot; labels: 75+ strong, 60+ fit, 50+ partial &middot; &middot; = position not eligible</span></div>
            <div id="wr-arch-detail" class="wr-arch-detail" data-default="{e(first["no"])}|{e(first_best)}"></div>
            <div class="wr-foot">Same engine as the Canada player tracker: rule met = 1, short of it = partial credit falling to 0
            (12 percentile points, or a set distance for raw values), missing data = 0.5. A required rule under 0.5, or with no data, caps the fit at 49;
            a position the role doesn't allow scores 0. Percentile rules use Synergy play types, which see the actual actions
            (off-screen, post-up, pick-and-roll), compared with {AB["pool"]} U SPORTS players with 4+ games (Synergy data to {R["syn_date"]}).
            Box-score rates (assist %, steal %, rebound %) exist only for Waterloo, so those rules use fixed thresholds.
            Positions are the roster's Guard/Forward; big-player roles allow forwards.
            The last four roles (spot-up shooter, transition attacker, cutter, rebounding guard) are U SPORTS additions built
            on Synergy play types, so every rotation player can be placed; a player under 50 everywhere shows her closest role.
            &dagger; Low confidence: steals and a small Synergy defense sample are weak measures of perimeter defense.
            Qualified: 6.5+ minutes per game, 5+ games{(". Not shown: " + ", ".join(p["name"] for p in unq)) if unq else ""}.</div>
          </div></div>''')
        h.append('<script type="application/json" id="wr-arch-data">' + json.dumps(detail, separators=(',', ':')).replace('</', '<\\/') + '</script>')

    # players
    team_ts = pct(sum(g['team']['us']['pts'] for g in G),
                  2 * sum(g['team']['us']['fga'] + .44 * g['team']['us']['fta'] for g in G))
    pr = []
    for p in R['pl']:
        tcls = '' if p['tsa'] < 25 else 'wr-good' if p['ts'] >= team_ts + 3 else 'wr-bad' if p['ts'] <= team_ts - 3 else ''
        pr.append(f'''<tr><td>#{e(p["no"])} {e(p["name"])}</td><td class="num">{p["gp"]}</td><td class="num">{p["mpg"]:.1f}</td>
          <td class="num">{p["ppg"]:.1f}</td><td class="num">{p["rpg"]:.1f}</td><td class="num">{p["apg"]:.1f}</td>
          <td class="num">{p["tpg"]:.1f}</td><td class="num">{p["usg"]:.0f}%</td>
          <td class="num"><span class="{tcls}">{"&ndash;" if p["ts"] is None else f'{p["ts"]:.1f}'}</span></td></tr>''')
    h.append(f'''<div class="section-hdr">Who's carrying the load</div><div class="card"><div class="card-body" style="overflow-x:auto">
      <table class="wr-tbl"><thead><tr><th>Player</th><th class="num">GP</th><th class="num">MPG</th><th class="num">PPG</th>
      <th class="num">RPG</th><th class="num">APG</th><th class="num">TOV</th><th class="num">Usage</th><th class="num">TS%</th></tr></thead>
      <tbody>{"".join(pr)}</tbody></table>
      <div class="wr-foot">Regular season. Usage = share of team possessions used (shots, trips to the line, turnovers) while on the floor.
      TS% green/red = 3+ points above/below the team ({team_ts:.1f}), players with 25+ shooting possessions.
      Full player cards: <a href="tracker/">Player Cards</a>.</div></div></div>''')
    return '\n'.join(h)


CSS = '''<style id="wr-css">
.wr-intro{font-size:12.5px;color:var(--text2);margin-bottom:14px;line-height:1.5}
.wr-k{font-size:10px;font-weight:700;letter-spacing:.5px;text-transform:uppercase;color:var(--text3)}
.wr-v{font-size:24px;font-weight:800;color:var(--text);margin:4px 0 2px;display:flex;gap:3px;align-items:center}
.wr-s{font-size:11px;color:var(--text2)}
.wr-chip{display:inline-block;width:22px;height:22px;line-height:22px;text-align:center;border-radius:4px;font-size:11px;font-weight:700;color:#fff}
.wr-chip.wr-w{background:var(--green)}.wr-chip.wr-l{background:var(--red)}
.wr-keep .card-hdr{border-top:3px solid var(--green)}.wr-fix .card-hdr{border-top:3px solid var(--gold)}
.wr-icon{display:inline-block;width:18px;height:18px;line-height:18px;text-align:center;border-radius:50%;font-size:11px;font-weight:800;margin-right:4px}
.wr-keep .wr-icon{background:var(--green);color:#fff}.wr-fix .wr-icon{background:var(--gold);color:var(--ink)}
.wr-item{padding:10px 0;border-bottom:1px solid var(--border)}.wr-item:first-child{padding-top:0}.wr-item:last-child{border-bottom:0;padding-bottom:0}
.wr-it{font-weight:700;font-size:13.5px;color:var(--text)}
.wr-id{font-size:12.5px;color:var(--text);margin-top:3px;line-height:1.45}
.wr-src{font-size:10.5px;color:var(--text3);margin-top:4px}
.wr-none{font-size:12.5px;color:var(--text2)}
.wr-tbl td,.wr-tbl th{padding:7px 10px;border-bottom:1px solid var(--border);white-space:nowrap}
.wr-tbl .num{text-align:right;font-variant-numeric:tabular-nums}
.wr-tbl tr.wr-hl td{background:#fff8d6;font-weight:600}
.wr-good{color:var(--green);font-weight:700}.wr-bad{color:var(--red);font-weight:700}.wr-even{color:var(--text3)}
.wr-good,.wr-bad,.wr-even{font-size:inherit}
td .wr-good:only-child,td .wr-bad:only-child{font-size:inherit}
.wr-tbl td span.wr-good:not(:only-child),.wr-tbl td span.wr-bad:not(:only-child),.wr-tbl td span.wr-even{font-size:10.5px;margin-left:4px;font-weight:600}
.wr-muted{color:var(--text3)}
.wr-foot{font-size:11px;color:var(--text3);margin-top:10px;line-height:1.45}
.wr-lead{font-size:12.5px;margin-bottom:10px}
.wr-sub{font-size:10.5px;font-weight:700;text-transform:uppercase;letter-spacing:.4px;color:var(--text2);margin-bottom:6px}
.wr-row{display:flex;align-items:center;gap:8px;padding:3px 0}
.wr-row:hover{background:var(--bg3)}
.wr-lab{width:34px;font-size:12px;color:var(--text2);flex:none}
.wr-lab-wide{width:190px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.wr-track{position:relative;flex:1;height:14px}
.wr-mid{position:absolute;left:50%;top:-2px;bottom:-2px;width:1px;background:var(--border2)}
.wr-bar{position:absolute;top:2px;height:10px;border-radius:3px}
.wr-val{width:40px;text-align:right;font-size:12px;font-variant-numeric:tabular-nums;color:var(--text);flex:none}
.wr-val-wide{width:72px}
.wr-sharebar{position:relative;width:140px;height:14px;background:var(--bg4);border-radius:3px}
.wr-sharebar div{height:100%;background:var(--gold);border-radius:3px}
.wr-sharebar span{position:absolute;left:6px;top:0;font-size:10.5px;line-height:14px;color:var(--ink);font-weight:600}
.wr-hdr-note{font-weight:400;text-transform:none;color:var(--text3);font-size:10px;letter-spacing:0}
@media(max-width:700px){.wr-lab-wide{width:120px}.wr-sharebar{width:80px}}
#tab-waterloo{--wr-us:#b38a00;--wr-us-fill:rgba(224,180,0,.78);--wr-them:#2f5597;--wr-them-fill:rgba(63,107,181,.72);--wr-us-soft:rgba(255,209,0,.45);--wr-them-soft:rgba(63,107,181,.3)}
.wr-mom-read{margin-left:auto;font-weight:700;color:var(--text);font-variant-numeric:tabular-nums;font-size:12.5px}
.wr-toolbar{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:10px;margin-bottom:10px}
.wr-toolbar select{font:inherit;font-size:13px;padding:6px 10px;border:1px solid var(--border2);border-radius:6px;background:var(--bg2);color:var(--text);max-width:100%}
.wr-legend{display:flex;gap:14px;font-size:12px;color:var(--text2);flex:1;align-items:center;flex-wrap:wrap}
.wr-legend i{display:inline-block;width:14px;height:4px;border-radius:2px;margin-right:6px;vertical-align:middle}
.wr-chart{position:relative;width:100%}
.wr-chart svg{display:block;overflow:visible}
.wr-chart text{font-family:var(--font)}
.wr-facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px;margin-top:12px}
.wr-fact{background:var(--bg3);border-radius:6px;padding:8px 10px}
.wr-fact b{display:block;font-size:15px;color:var(--text)}
.wr-fact span{font-size:11px;color:var(--text2)}
.wr-tip{position:fixed;z-index:9999;display:none;pointer-events:none;background:var(--ink);color:#fff;font-size:12px;line-height:1.45;
  padding:7px 10px;border-radius:6px;max-width:300px;box-shadow:0 4px 14px rgba(0,0,0,.2)}
.wr-tip b{color:var(--gold)}
.wr-ff-wrap{display:grid;grid-template-columns:minmax(0,1fr) 340px;gap:20px;align-items:start}
@media(max-width:1100px){.wr-ff-wrap{grid-template-columns:minmax(0,1fr)}}
.wr-heat{border-collapse:separate;border-spacing:0;font-size:12.5px;width:100%}
.wr-heat th{font-size:10.5px;font-weight:700;letter-spacing:.4px;text-transform:uppercase;color:var(--text2);padding:6px 6px;
  background:var(--bg3);text-align:center;white-space:nowrap}
.wr-heat tr.wr-grp th{border-bottom:1px solid var(--border)}
.wr-heat td{padding:7px 6px;border-bottom:1px solid var(--bg2);white-space:nowrap}
.wr-heat .wr-hc{text-align:center;font-variant-numeric:tabular-nums;min-width:46px}
.wr-heat .wr-hteam{text-align:left;padding-right:10px}
.wr-heat th.wr-g-def,.wr-heat td.wr-g-def:nth-child(6),.wr-heat th.wr-g-net,.wr-heat td.wr-g-net:nth-child(10){border-left:2px solid var(--bg2)}
.wr-heat tr.wr-hrow{cursor:pointer}
.wr-heat tr.wr-hrow:hover td.wr-hteam,.wr-heat tr.wr-sel td.wr-hteam{background:#fff3bf}
.wr-heat tr.wr-hsum td{font-weight:700;background:var(--bg3);border-top:2px solid var(--border)}
.wr-heat .wr-res{text-align:right;padding-left:10px}
.wr-heat .wr-chip{width:18px;height:18px;line-height:18px;font-size:10px}
.wr-hm3{background:#3f6bb5;color:#fff}.wr-hm2{background:#7f9fd6}.wr-hm1{background:#c9d6ef}.wr-h0{background:#f1f2f4}
.wr-hp1{background:#fdeeb0}.wr-hp2{background:#f6d35a}.wr-hp3{background:#c99a00;color:#111}.wr-h-na{background:var(--bg3);color:var(--text3)}
.wr-heat.only-off .wr-g-def,.wr-heat.only-off .wr-g-net,.wr-heat.only-def .wr-g-off,.wr-heat.only-def .wr-g-net,
.wr-heat.only-net .wr-g-off,.wr-heat.only-net .wr-g-def{display:none}
.wr-heat-legend{display:flex;align-items:center;gap:3px;font-size:11px;color:var(--text2);margin-top:8px;flex-wrap:wrap}
.wr-heat-legend i{display:inline-block;width:22px;height:10px;border-radius:2px}
.wr-heat-legend i:first-child{margin-left:6px}
.wr-scatter-note{font-size:11.5px;color:var(--text2);line-height:1.45;margin-bottom:6px}
.wr-arch{border-collapse:separate;border-spacing:2px;font-size:12.5px;width:100%}
.wr-arch th{font-size:10px;font-weight:700;color:var(--text2);text-transform:uppercase;letter-spacing:.3px;padding:4px 4px;vertical-align:bottom;text-align:left}
.wr-arch th.wr-ac{text-align:center;white-space:normal;width:52px;min-width:52px;line-height:1.15;font-size:9.5px;letter-spacing:.2px;word-break:keep-all;overflow-wrap:normal;hyphens:none}
.wr-arch td.wr-arolecell{white-space:normal;width:150px;min-width:140px}
.wr-arch td.wr-arolecell .wr-arole{display:inline-block;white-space:nowrap;font-size:10.5px;padding:1px 7px;margin:1px 0}
.wr-arch td.wr-aname{white-space:nowrap;line-height:1.25}
.wr-arch td{padding:6px 4px;white-space:nowrap}
.wr-arch td.wr-ac{text-align:center;border-radius:4px;font-variant-numeric:tabular-nums;cursor:pointer;font-weight:600}
.wr-arch td.wr-ac:hover{outline:2px solid var(--ink)}
.wr-arch td.wr-ac.wr-a-sel{outline:2px solid var(--ink)}
.wr-a-strong{background:#c99a00;color:#111}.wr-a-fit{background:#f6d35a}.wr-a-partial{background:#fdeeb0}
.wr-a-none{background:var(--bg3);color:var(--text3);font-weight:400!important}.wr-a-x{color:var(--text3);cursor:default!important}
.wr-arole{display:inline-block;padding:2px 8px;border-radius:10px;font-size:11.5px;font-weight:600}
.wr-arch-detail{margin-top:14px;border:1px solid var(--border);border-radius:8px;padding:12px 14px;background:var(--bg3)}
.wr-arch-detail h4{margin:0 0 8px;font-size:14px}
.wr-arch-detail table{width:100%;border-collapse:collapse;font-size:12.5px}
.wr-arch-detail td{padding:6px 8px;border-top:1px solid var(--border);vertical-align:middle}
.wr-sbar{display:inline-block;width:70px;height:8px;background:var(--bg4);border-radius:4px;vertical-align:middle;margin-right:6px;overflow:hidden}
.wr-sbar i{display:block;height:100%;background:var(--wr-us)}
.wr-req{font-size:10px;font-weight:700;color:var(--ink);background:var(--gold);border-radius:3px;padding:1px 5px;margin-left:6px}
.wr-heat tr.wr-us-row td{font-weight:800}.wr-heat tr.wr-us-row td.wr-hteam{background:var(--gold);color:var(--ink)}
.wr-conf{display:inline-block;min-width:34px;font-size:9.5px;font-weight:700;color:var(--text2);background:var(--bg4);border-radius:3px;padding:1px 4px;margin-right:4px;text-align:center}
.wr-s0{background:var(--bg3);color:var(--text3)}.wr-s1{background:#faf5e1;color:var(--text2)}.wr-s2{background:#fcebb0}
.wr-s3{background:#f6d35a}.wr-s4{background:#e0b400;color:#111}.wr-s5{background:#c99a00;color:#111}
.wr-arch td.wr-ac.wr-a-max{outline:2px solid var(--ink);outline-offset:-2px;font-weight:800}
.wr-arole-dim{background:var(--bg4);color:var(--text2)}
.wr-dgrid{display:grid;grid-template-columns:minmax(0,1.1fr) minmax(0,1fr);gap:32px}
@media(max-width:900px){.wr-dgrid{grid-template-columns:1fr}}
.wr-dtitle{font-size:20px;font-weight:900;letter-spacing:-.3px;text-transform:uppercase;color:var(--text)}
.wr-dsub{font-size:13px;color:var(--text2);margin:4px 0 12px;line-height:1.45}
.wr-drow{display:grid;grid-template-columns:130px 1fr 64px;align-items:center;gap:14px;padding:12px 0;border-bottom:1px solid var(--border)}
.wr-dname b{display:block;font-size:14.5px;color:var(--text)}.wr-dname span{font-size:11.5px;color:var(--text2)}
.wr-dtrack{position:relative;height:26px;border:1px solid var(--border);border-radius:6px;background:var(--bg2)}
.wr-dtrack i{position:absolute;left:0;top:0;bottom:0;border-radius:5px}
.wr-dtrack em{position:absolute;top:-5px;bottom:-5px;width:2px;background:var(--text2);margin-left:-1px}
.wr-dpct{font-size:26px;font-weight:900;text-align:right;color:var(--text);font-variant-numeric:tabular-nums}
.wr-dfoot{font-size:11.5px;color:var(--text2);margin-top:10px;display:flex;align-items:center;gap:6px}
.wr-dfoot em{display:inline-block;width:2px;height:12px;background:var(--text2)}
.wr-fcard{border:1px solid var(--border);border-radius:8px;padding:10px 12px 6px;margin-bottom:10px;background:var(--bg2)}
.wr-fhead{display:flex;justify-content:space-between;align-items:baseline}
.wr-ftitle{font-size:14px;font-weight:800;color:var(--text)}.wr-frank{font-size:12px;font-weight:700;color:var(--text2)}
.wr-fwat{display:flex;align-items:baseline;gap:10px;margin-top:2px}.wr-fwat>b{font-size:22px;font-weight:900;color:var(--text)}
.wr-fwat span{font-size:12px;color:var(--text2)}
.wr-strip{width:100%;height:auto;display:block;margin-top:4px;max-height:52px}
.wr-vgrid{display:grid;grid-template-columns:minmax(0,1.25fr) minmax(0,1fr);gap:18px;align-items:start}
@media(max-width:1000px){.wr-vgrid{grid-template-columns:1fr}}
.wr-vbox{background:var(--bg3);border-radius:12px;padding:16px 18px}
.wr-vtbl{width:100%;border-collapse:collapse;font-size:13px}
.wr-vtbl th{font-size:11px;font-weight:600;color:var(--text2);padding:6px 8px;text-align:left;vertical-align:bottom}
.wr-vtbl td{padding:8px;border-top:1px solid var(--border);font-variant-numeric:tabular-nums}
.wr-vtbl .num{text-align:right}
.wr-vtbl tr.wr-vhl td{color:#8a6b00;font-weight:800}
.wr-vcards{display:grid;grid-template-columns:1fr 1fr;gap:12px}
@media(max-width:600px){.wr-vcards{grid-template-columns:1fr}}
.wr-vcard{background:var(--bg3);border-radius:12px;padding:14px 16px}
.wr-vk{font-size:11px;font-weight:800;letter-spacing:.6px;text-transform:uppercase;color:var(--text2)}
.wr-vbig{font-size:28px;font-weight:900;color:var(--text);margin:6px 0 4px;letter-spacing:-.5px}
.wr-vtx{font-size:12.5px;color:var(--text2);line-height:1.45}
.wr-arch tr.wr-agrp th{text-align:center;font-size:9.5px;letter-spacing:.6px;color:var(--text2);border-bottom:2px solid var(--border2);padding:2px 4px}
.wr-arch tr.wr-agrp th:empty{border-bottom:0}
/* equal boxes: fixed layout, every archetype cell the same width and every row the same height */
.wr-arch{table-layout:fixed;min-width:1180px}
.wr-arch th.wr-aname,.wr-arch td.wr-aname{width:150px}
.wr-arch th.wr-arolecol,.wr-arch td.wr-arolecell{width:150px}
.wr-arch th.wr-ac,.wr-arch td.wr-ac{width:auto;min-width:0}
.wr-arch tbody td{height:64px;box-sizing:border-box}
.wr-arch th.wr-ac{font-size:8.8px!important;letter-spacing:0!important;padding:4px 1px!important;overflow-wrap:normal}
.wr-arch td.wr-arolecell{vertical-align:middle;overflow:hidden}
.wr-arch td.wr-arolecell .wr-arole{display:block;width:max-content;max-width:100%;overflow:hidden;text-overflow:ellipsis;margin:1px 0;line-height:14px;font-size:10px;padding:1px 6px}
.wr-arch th.wr-aname,.wr-arch td.wr-aname{width:150px}
.wr-arch th.wr-arolecol,.wr-arch td.wr-arolecell{width:140px}
</style>'''

JS = r'''<script id="wr-js">
(function(){
var bar=document.querySelector('.qual-bar'), _st=showTab;
showTab=function(id,btn){_st(id,btn);if(bar)bar.style.display=(id==='waterloo')?'none':'';if(id==='waterloo')drawAll();};
if(bar)bar.style.display='none';
var D=JSON.parse(document.getElementById('wr-data').textContent), NS='http://www.w3.org/2000/svg';
var GAMES={};D.games.forEach(function(g){GAMES[g.id]=g;});
function esc(s){return String(s).replace(/[&<>"]/g,function(c){return{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
function el(tag,a,parent){var n=document.createElementNS(NS,tag);for(var k in a)n.setAttribute(k,a[k]);if(parent)parent.appendChild(n);return n;}
function txt(parent,x,y,s,a){var t=el('text',Object.assign({x:x,y:y,'font-size':11,fill:'var(--text2)'},a||{}),parent);t.textContent=s;return t;}
// tooltip
var tip=document.createElement('div');tip.className='wr-tip';document.body.appendChild(tip);
function showTip(html,x,y){tip.innerHTML=html;tip.style.display='block';var w=tip.offsetWidth,h=tip.offsetHeight,L=x+14;
  if(L+w>window.innerWidth-8)L=x-w-14;if(L<8)L=8;tip.style.left=L+'px';tip.style.top=(y-h-12<8?y+16:y-h-12)+'px';}
function hideTip(){tip.style.display='none';}
var wt=document.getElementById('tab-waterloo');
wt.addEventListener('mousemove',function(ev){var t=ev.target.closest('[data-tip]');if(t)showTip(esc(t.getAttribute('data-tip')),ev.clientX,ev.clientY);});
wt.addEventListener('mouseout',function(ev){if(ev.target.closest('[data-tip]'))hideTip();});
function clock(t,len){var p=t<2400?Math.min(3,Math.floor(t/600)):4+Math.floor((t-2400)/300),st=p<4?p*600:2400+(p-4)*300,pl=p<4?600:300;
  if(t>=st+pl&&t>0){}var left=Math.max(0,pl-(t-st));if(t===len){left=0;}
  return (p<4?'Q'+(p+1):'OT'+(p-3))+' '+Math.floor(left/60)+':'+('0'+Math.round(left%60)).slice(-2);}
function scoreAt(g,t){var u=0,h=0;for(var i=0;i<g.s.length&&g.s[i][0]<=t;i++){u=g.s[i][1];h=g.s[i][2];}return [u,h];}
function periods(len){var p=[0,600,1200,1800,2400];for(var t=2700;t<=len;t+=300)p.push(t);return p;}

// ---- momentum + lead ----
var cur=null, mom=[];
// Hollinger Game Score per action, each team summed with an exponential fade (tau 60 s, sampled every 5 s);
// the line is Waterloo's total less the opponent's. Same method as the tournament dashboard.
var MOM_TAU=60, MOM_STEP=5;
function momentum(g){var a=g.a,lvl=[0,0],i=0,prev=0,out=[];
  for(var t=0;t<=g.len;t+=MOM_STEP){var k=Math.exp(-(t-prev)/MOM_TAU);lvl[0]*=k;lvl[1]*=k;
    while(i<a.length&&a[i][0]<=t){lvl[a[i][1]]+=a[i][2]*Math.exp(-(t-a[i][0])/MOM_TAU);i++;}
    prev=t;out.push([t,lvl[0]-lvl[1]]);}
  return out;}
function readout(g,t){var r=document.getElementById('wr-mom-read');if(!r)return;
  if(t==null){r.textContent='Final · Waterloo '+g.us+'–'+g.them+' '+g.opp;return;}
  var sc=scoreAt(g,t),m=mom[Math.min(mom.length-1,Math.round(t/MOM_STEP))][1],peak=Math.max.apply(null,mom.map(function(p){return Math.abs(p[1]);}));
  r.textContent=clock(t,g.len)+' · Waterloo '+sc[0]+'–'+sc[1]+' '+g.opp+' · '+(Math.abs(m)<0.08*peak?'balanced':(m>0?'Waterloo':g.opp)+' pushing');}
function drawGame(id){
  var g=GAMES[id];if(!g)return;cur=g;mom=momentum(g);
  document.getElementById('wr-opp-name').textContent=g.opp;
  var box=document.getElementById('wr-mom'),W=box.clientWidth||900,H=340,l=78,r=14,top=50,bot=50;box.innerHTML='';
  var svg=el('svg',{width:W,height:H,role:'img','aria-label':'Momentum: above the line Waterloo more active, below it '+g.opp},box);
  var x=function(t){return l+(t/g.len)*(W-l-r);},mid=top+(H-top-bot)/2,half=(H-top-bot)/2;
  var peak=Math.max(1,Math.max.apply(null,mom.map(function(p){return Math.abs(p[1]);})))*1.08;
  var y=function(v){return mid-v/peak*half;};
  var P=periods(g.len);
  for(var i=1;i<P.length-1;i++)el('line',{x1:x(P[i]),x2:x(P[i]),y1:top,y2:H-bot,stroke:'var(--border2)','stroke-dasharray':'4 5'},svg);
  for(i=0;i<P.length-1;i++)txt(svg,(x(P[i])+x(P[i+1]))/2,H-bot+22,i<4?'Q'+(i+1):'OT'+(i-3),{'text-anchor':'middle','font-size':12});
  txt(svg,(x(0)+x(1200))/2,16,'FIRST HALF',{'text-anchor':'middle','font-weight':800,'letter-spacing':'2','font-size':11});
  txt(svg,(x(1200)+x(2400))/2,16,'SECOND HALF',{'text-anchor':'middle','font-weight':800,'letter-spacing':'2','font-size':11});
  txt(svg,l,top-12,'WATERLOO MORE ACTIVE',{'font-weight':800,'letter-spacing':'1','font-size':10,fill:'var(--text2)'});
  txt(svg,l,H-6,g.opp.toUpperCase()+' MORE ACTIVE',{'font-weight':800,'letter-spacing':'1','font-size':10,fill:'var(--text2)'});
  txt(svg,l-8,mid+4,'Balanced',{'text-anchor':'end','font-weight':700,'font-size':10,fill:'var(--text3)'});
  function area(sign){var pts=mom.map(function(p){return x(p[0]).toFixed(1)+','+y(sign>0?Math.max(0,p[1]):Math.min(0,p[1])).toFixed(1);});
    return {fill:'M'+x(0)+','+mid+' L'+pts.join(' L')+' L'+x(g.len)+','+mid+' Z',line:'M'+pts.join(' L')};}
  var up=area(1),dn=area(-1);
  el('path',{d:up.fill,fill:'var(--wr-us-fill)'},svg);el('path',{d:dn.fill,fill:'var(--wr-them-fill)'},svg);
  el('path',{d:up.line,fill:'none',stroke:'var(--wr-us)','stroke-width':2.5,'stroke-linejoin':'round'},svg);
  el('path',{d:dn.line,fill:'none',stroke:'var(--wr-them)','stroke-width':2.5,'stroke-linejoin':'round'},svg);
  el('line',{x1:l,x2:W-r,y1:mid,y2:mid,stroke:'var(--text3)','stroke-width':1},svg);
  readout(g,null);
  // lead chart
  var lb=document.getElementById('wr-lead'),LH=120,lt=10,lbt=20;lb.innerHTML='';
  var ls=el('svg',{width:W,height:LH,role:'img','aria-label':'Score margin through the game'},lb);
  var mx=Math.max(5,Math.max.apply(null,g.s.map(function(s){return Math.abs(s[1]-s[2]);})));
  var ly=function(v){return lt+(LH-lt-lbt)/2-v/mx*(LH-lt-lbt)/2;};
  for(i=1;i<P.length-1;i++)el('line',{x1:x(P[i]),x2:x(P[i]),y1:lt,y2:LH-lbt,stroke:'var(--border2)','stroke-dasharray':'4 4'},ls);
  var step='M'+x(0)+','+ly(0),prev=0;g.s.forEach(function(s,i){if(!i)return;step+='L'+x(s[0]).toFixed(1)+','+ly(prev)+'L'+x(s[0]).toFixed(1)+','+ly(s[1]-s[2]);prev=s[1]-s[2];});
  step+='L'+x(g.len)+','+ly(prev);
  var cid='wrclip'+id;var defs=el('defs',{},ls);
  var c1=el('clipPath',{id:cid+'a'},defs);el('rect',{x:0,y:0,width:W,height:ly(0)},c1);
  var c2=el('clipPath',{id:cid+'b'},defs);el('rect',{x:0,y:ly(0),width:W,height:LH},c2);
  var fillp=step+'L'+x(g.len)+','+ly(0)+'Z';
  el('path',{d:fillp,fill:'var(--wr-us-soft)','clip-path':'url(#'+cid+'a)'},ls);
  el('path',{d:fillp,fill:'var(--wr-them-soft)','clip-path':'url(#'+cid+'b)'},ls);
  el('path',{d:step,fill:'none',stroke:'var(--text)','stroke-width':1.5},ls);
  el('line',{x1:l,x2:W-r,y1:ly(0),y2:ly(0),stroke:'var(--text3)'},ls);
  var tk=mx>=15?10:5;for(var v=-Math.floor(mx/tk)*tk;v<=mx;v+=tk){if(!v)continue;txt(ls,l-8,ly(v)+4,(v>0?'+':'')+v,{'text-anchor':'end','font-size':10,fill:'var(--text3)'});}
  txt(ls,l-8,ly(0)+4,'Tied',{'text-anchor':'end','font-weight':600});
  txt(ls,l+4,lt+8,'Waterloo leads',{'font-size':10,fill:'var(--text3)'});txt(ls,l+4,LH-lbt-4,g.opp+' leads',{'font-size':10,fill:'var(--text3)'});
  // crosshair on both
  [[svg,H,top,H-bot],[ls,LH,lt,LH-lbt]].forEach(function(c){
    var line=el('line',{x1:0,x2:0,y1:c[2],y2:c[3],stroke:'var(--text)','stroke-width':1,opacity:.5,visibility:'hidden'},c[0]);c[0]._line=line;
    var hit=el('rect',{x:l,y:0,width:W-l-r,height:c[1],fill:'transparent'},c[0]);
    hit.addEventListener('mousemove',function(ev){var rc=c[0].getBoundingClientRect(),t=Math.max(0,Math.min(g.len,(ev.clientX-rc.left-l)/(W-l-r)*g.len));
      t=Math.round(t/5)*5;
      [svg,ls].forEach(function(s){s._line.setAttribute('x1',x(t));s._line.setAttribute('x2',x(t));s._line.setAttribute('visibility','visible');});
      readout(g,t);});
    hit.addEventListener('mouseleave',function(){readout(g,null);[svg,ls].forEach(function(s){s._line.setAttribute('visibility','hidden');});});
  });
  // facts
  var maxU=0,tU=0,maxT=0,tT=0,lc=0,leader=0,runU=0,runT=0,bestU=[0],bestT=[0],cu=0,ct=0,lead={u:0,t:0,e:0},pt=0,pm=0;
  g.s.forEach(function(s,i){var m=s[1]-s[2];
    if(i){var du=s[1]-g.s[i-1][1],dt=s[2]-g.s[i-1][2];
      if(du>0){if(ct>0){ct=0;runT=s[0];}if(!cu)runU=g.s[i-1][0];cu+=du;if(cu>bestU[0])bestU=[cu,runU,s[0]];}
      if(dt>0){if(cu>0){cu=0;}if(!ct)runT=g.s[i-1][0];ct+=dt;if(ct>bestT[0])bestT=[ct,runT,s[0]];}
      var dur=s[0]-pt;if(pm>0)lead.u+=dur;else if(pm<0)lead.t+=dur;else lead.e+=dur;}
    if(m>maxU){maxU=m;tU=s[0];}if(-m>maxT){maxT=-m;tT=s[0];}
    var sg=m>0?1:m<0?-1:0;if(sg&&leader&&sg!==leader)lc++;if(sg)leader=sg;pt=s[0];pm=m;});
  var dur=g.len-pt;if(pm>0)lead.u+=dur;else if(pm<0)lead.t+=dur;else lead.e+=dur;
  function fact(v,s){return '<div class="wr-fact"><b>'+v+'</b><span>'+s+'</span></div>';}
  document.getElementById('wr-game-facts').innerHTML=
    fact(g.wl+' '+g.us+'&ndash;'+g.them,g.date+' '+esc(g.ha)+' '+esc(g.opp)+(g.ex?' (exhibition)':''))+
    fact(maxU?'+'+maxU:'never led','Largest Waterloo lead'+(maxU?' ('+clock(tU,g.len)+')':''))+
    fact(maxT?'&minus;'+maxT:'never trailed','Largest deficit'+(maxT?' ('+clock(tT,g.len)+')':''))+
    fact(bestU[0]+'&ndash;0','Best Waterloo run'+(bestU[0]?' (ended '+clock(bestU[2],g.len)+')':''))+
    fact('0&ndash;'+bestT[0],'Best '+esc(g.opp)+' run'+(bestT[0]?' (ended '+clock(bestT[2],g.len)+')':''))+
    fact(Math.round(100*lead.u/g.len)+'%','of the game with Waterloo ahead &middot; '+lc+' lead change'+(lc===1?'':'s'));
  document.querySelectorAll('#wr-heat tr.wr-hrow').forEach(function(tr){tr.classList.toggle('wr-sel',tr.getAttribute('data-game')===id);});
}
var sel=document.getElementById('wr-game');sel.addEventListener('change',function(){drawGame(sel.value);});
// ---- minute by minute ----
var mf='all';
function drawMinutes(){
  var gs=D.games.filter(function(g){return !g.ex&&g.m&&(mf==='all'||(mf==='conf'?g.conf:g.wl===mf));});
  document.getElementById('wr-min-n').textContent=gs.length+' game'+(gs.length===1?'':'s');
  var box=document.getElementById('wr-min'),W=box.clientWidth||900,H=230,l=78,r=12,top=24,bot=40;box.innerHTML='';if(!gs.length)return;
  var svg=el('svg',{width:W,height:H,role:'img','aria-label':'Average margin by minute'},box);
  var u=[],t=[],n=[];for(var m=0;m<40;m++){var a=0,b=0;gs.forEach(function(g){a+=g.m[0][m];b+=g.m[1][m];});u.push(a/gs.length);t.push(b/gs.length);n.push((a-b)/gs.length);}
  var ymax=Math.max(1.5,Math.max.apply(null,n.map(Math.abs))),mid=top+(H-top-bot)/2,half=(H-top-bot)/2,bw=(W-l-r)/40;
  var y=function(v){return mid-v/ymax*half;};
  for(var q=1;q<4;q++)el('line',{x1:l+q*10*bw,x2:l+q*10*bw,y1:top-10,y2:H-bot+4,stroke:'var(--border2)','stroke-dasharray':'4 4'},svg);
  n.forEach(function(v,m){var h=Math.abs(y(v)-mid),yy=v>=0?y(v):mid;
    el('rect',{x:l+m*bw+1,y:yy,width:Math.max(1,bw-2),height:Math.max(h,0.5),rx:Math.min(2,bw/4),fill:v>=0?'var(--wr-us)':'var(--wr-them)'},svg);
    var hit=el('rect',{x:l+m*bw,y:top,width:bw,height:H-top-bot,fill:'transparent'},svg);
    hit.addEventListener('mousemove',function(ev){var qq=Math.floor(m/10),s=10-m%10;
      showTip('<b>Minute '+(m+1)+'</b> &middot; Q'+(qq+1)+' '+s+':00&ndash;'+(s-1)+':00<br>Waterloo '+u[m].toFixed(1)+', opponent '+t[m].toFixed(1)+' per game<br>Margin '+(v>=0?'+':'')+v.toFixed(2),ev.clientX,ev.clientY);});
    hit.addEventListener('mouseleave',hideTip);});
  el('line',{x1:l,x2:W-r,y1:mid,y2:mid,stroke:'var(--text3)'},svg);
  txt(svg,l-8,mid+4,'Even',{'text-anchor':'end','font-weight':600});
  txt(svg,l-8,y(ymax)+4,'+'+ymax.toFixed(1),{'text-anchor':'end','font-size':10,fill:'var(--text3)'});
  txt(svg,l-8,y(-ymax)+4,'−'+ymax.toFixed(1),{'text-anchor':'end','font-size':10,fill:'var(--text3)'});
  txt(svg,l+4,top-8,'WATERLOO OUTSCORES',{'font-weight':700,'letter-spacing':'1','font-size':10,fill:'var(--text3)'});
  for(q=0;q<4;q++){var s=0;for(m=q*10;m<q*10+10;m++)s+=n[m];
    txt(svg,l+(q*10+5)*bw,H-20,'Q'+(q+1),{'text-anchor':'middle','font-size':12});
    txt(svg,l+(q*10+5)*bw,H-5,(s>=0?'+':'−')+Math.abs(s).toFixed(1)+' per game',{'text-anchor':'middle','font-size':11,'font-weight':700,fill:s>=0?'#8a6b00':'var(--wr-them)'});}
}
document.querySelectorAll('#wr-min-filter .toggle-btn').forEach(function(b){b.addEventListener('click',function(){
  document.querySelectorAll('#wr-min-filter .toggle-btn').forEach(function(x){x.classList.remove('active');});b.classList.add('active');mf=b.getAttribute('data-f');drawMinutes();});});
// ---- scatter ----
function drawScatter(){
  var box=document.getElementById('wr-scatter'),W=box.clientWidth||340,H=300,l=40,r=12,top=16,bot=34;box.innerHTML='';
  var svg=el('svg',{width:W,height:H,role:'img','aria-label':'Extra possessions vs shooting by game'},box),P=D.scatter;
  var xm=Math.max(5,Math.max.apply(null,P.map(function(p){return Math.abs(p.x);})))*1.15,ym=Math.max(5,Math.max.apply(null,P.map(function(p){return Math.abs(p.y);})))*1.15;
  var x=function(v){return l+(v+xm)/(2*xm)*(W-l-r);},y=function(v){return top+(ym-v)/(2*ym)*(H-top-bot);};
  el('line',{x1:x(0),x2:x(0),y1:top,y2:H-bot,stroke:'var(--border2)','stroke-dasharray':'4 4'},svg);
  el('line',{x1:l,x2:W-r,y1:y(0),y2:y(0),stroke:'var(--border2)','stroke-dasharray':'4 4'},svg);
  var tx=xm>15?10:5;for(var v=-Math.floor(xm/tx)*tx;v<=xm;v+=tx)txt(svg,x(v),H-bot+14,(v>0?'+':'')+v,{'text-anchor':'middle','font-size':10,fill:'var(--text3)'});
  var ty=ym>25?20:10;for(v=-Math.floor(ym/ty)*ty;v<=ym;v+=ty)txt(svg,l-6,y(v)+3,(v>0?'+':'')+v,{'text-anchor':'end','font-size':10,fill:'var(--text3)'});
  txt(svg,(l+W-r)/2,H-4,'Extra possessions per game',{'text-anchor':'middle','font-size':10.5,'font-weight':600});
  txt(svg,W-r,top+8,'MORE SHOTS, BETTER SHOOTING',{'text-anchor':'end','font-size':9,'font-weight':700,fill:'var(--text3)'});
  txt(svg,l+4,H-bot-6,'FEWER SHOTS, WORSE SHOOTING',{'font-size':9,'font-weight':700,fill:'var(--text3)'});
  var placed=[];
  P.forEach(function(p){var cx=x(p.x),cy=y(p.y),win=p.wl==='W';
    var c=el('circle',{cx:cx,cy:cy,r:6,fill:win?'var(--green)':'var(--bg2)',stroke:win?'var(--bg2)':'var(--red)','stroke-width':win?2:2.5,style:'cursor:pointer'},svg);
    c.addEventListener('mousemove',function(ev){showTip(esc(p.tip),ev.clientX,ev.clientY);});c.addEventListener('mouseleave',hideTip);
    c.addEventListener('click',function(){pick(p.id);});
    placed.push([cx-7,cy-7,cx+7,cy+7]);});
  P.forEach(function(p){var cx=x(p.x),cy=y(p.y),w=p.lab.length*6.1,cand=[[cx+9,cy+4,'start'],[cx-9,cy+4,'end'],[cx,cy-10,'middle'],[cx,cy+17,'middle']];
    for(var i=0;i<cand.length;i++){var c=cand[i],x0=c[2]==='start'?c[0]:c[2]==='end'?c[0]-w:c[0]-w/2,bb=[x0,c[1]-9,x0+w,c[1]+2];
      if(bb[0]<l||bb[2]>W-r)continue;
      if(!placed.some(function(q){return !(bb[2]<q[0]||bb[0]>q[2]||bb[3]<q[1]||bb[1]>q[3]);})){placed.push(bb);
        txt(svg,c[0],c[1],p.lab,{'text-anchor':c[2],'font-size':10.5,fill:'var(--text)'});return;}}});
  var lg=el('g',{},svg);el('circle',{cx:l+8,cy:top+4,r:5,fill:'var(--green)'},lg);txt(lg,l+16,top+8,'Win',{'font-size':10.5});
  el('circle',{cx:l+50,cy:top+4,r:5,fill:'var(--bg2)',stroke:'var(--red)','stroke-width':2.5},lg);txt(lg,l+58,top+8,'Loss',{'font-size':10.5});
}
// ---- archetype detail ----
var AD=JSON.parse((document.getElementById('wr-arch-data')||{textContent:'{}'}).textContent);
function showArch(key){var d=AD[key],box=document.getElementById('wr-arch-detail');if(!d||!box)return;
  document.querySelectorAll('#wr-arch td.wr-ac').forEach(function(td){td.classList.toggle('wr-a-sel',td.getAttribute('data-p')+'|'+td.getAttribute('data-a')===key);});
  var lab=d.label?d.label:(d.fit>=50?'partial':'not a fit');
  var h='<h4>'+esc(d.player)+' &middot; '+esc(d.arch)+': '+d.fit+' <span class="wr-muted" style="font-weight:400">('+esc(lab)+(d.capped?', capped at 49: a required rule is missed or has no data':'')+')</span></h4>';
  h+='<table><tbody>';d.rules.forEach(function(r){var mark=r.score>=1?'\u2713 met':r.score<=0?'\u2717 missed':'partial';
    h+='<tr><td>'+r.rule+(r.req?'<span class="wr-req">required</span>':'')+(r.w<1?' <span class="wr-muted">(half weight)</span>':'')+'</td><td class="num">'+esc(r.val)+'</td>'
      +'<td><span class="wr-sbar"><i style="width:'+Math.round(100*r.score)+'%"></i></span>'+mark+'</td><td class="wr-muted" style="font-size:11px">'+esc(r.src)+'</td></tr>';});
  h+='</tbody></table>'+(d.low?'<div class="wr-foot">Low confidence: steals and a small Synergy defense sample are weak measures of perimeter defense.</div>':'');
  box.innerHTML=h;}
document.querySelectorAll('#wr-arch td.wr-ac[data-p]').forEach(function(td){td.addEventListener('click',function(){showArch(td.getAttribute('data-p')+'|'+td.getAttribute('data-a'));});});
var adb=document.getElementById('wr-arch-detail');if(adb)showArch(adb.getAttribute('data-default'));
// ---- all-teams four factors ----
function tg(groupId,attr,fn){document.querySelectorAll('#'+groupId+' .toggle-btn').forEach(function(b){b.addEventListener('click',function(){
  document.querySelectorAll('#'+groupId+' .toggle-btn').forEach(function(x){x.classList.remove('active');});b.classList.add('active');fn(b.getAttribute(attr));});});}
tg('wr-at-conf','data-c',function(c){document.querySelectorAll('#wr-at tr.wr-arow').forEach(function(tr){tr.style.display=(!c||tr.getAttribute('data-conf')===c)?'':'none';});atConf=c;drawAT();});
tg('wr-at-group','data-g',function(g){var t=document.getElementById('wr-at');t.classList.remove('only-off','only-def','only-net');if(g!=='all')t.classList.add('only-'+g);});
tg('wr-at-mode','data-m',function(m){document.querySelectorAll('#wr-at td[data-v]').forEach(function(td){td.textContent=td.getAttribute(m==='z'?'data-z':'data-v');});});
var atConf='';
function drawAT(){var box=document.getElementById('wr-at-scatter');if(!box)return;
  var P=JSON.parse(document.getElementById('wr-at-data').textContent),W=box.clientWidth||900,H=400,l=58,r=16,top=34,bot=46;box.innerHTML='';
  var svg=el('svg',{width:W,height:H,role:'img','aria-label':'Turnover battle vs shooting battle, every U SPORTS team'},box);
  var xm=Math.max.apply(null,P.map(function(p){return Math.abs(p.x);}))*1.1,ym=Math.max.apply(null,P.map(function(p){return Math.abs(p.y);}))*1.1;
  var x=function(v){return l+(v+xm)/(2*xm)*(W-l-r);},y=function(v){return top+(ym-v)/(2*ym)*(H-top-bot);};
  el('rect',{x:x(0),y:top,width:W-r-x(0),height:y(0)-top,fill:'rgba(255,209,0,.08)'},svg);
  el('line',{x1:x(0),x2:x(0),y1:top,y2:H-bot,stroke:'var(--border2)','stroke-dasharray':'4 4'},svg);
  el('line',{x1:l,x2:W-r,y1:y(0),y2:y(0),stroke:'var(--border2)','stroke-dasharray':'4 4'},svg);
  var tx=xm>12?5:2;for(var v=-Math.floor(xm/tx)*tx;v<=xm;v+=tx)txt(svg,x(v),H-bot+14,(v>0?'+':'')+v,{'text-anchor':'middle','font-size':10,fill:'var(--text3)'});
  var ty=ym>12?5:2;for(v=-Math.floor(ym/ty)*ty;v<=ym;v+=ty)txt(svg,l-8,y(v)+3,(v>0?'+':'')+v,{'text-anchor':'end','font-size':10,fill:'var(--text3)'});
  txt(svg,x(0),H-8,'← loses the turnover battle  ·  wins it →  (per 100 possessions)',{'text-anchor':'middle','font-size':11,'font-weight':700,fill:'var(--text2)'});
  txt(svg,0,0,'← out-shot  ·  out-shoots opponents →  (eFG%)',{'text-anchor':'middle','font-size':11,'font-weight':700,fill:'var(--text2)',transform:'translate(16,'+y(0)+') rotate(-90)'});
  var q={'font-size':10,'font-weight':800,'letter-spacing':'1',fill:'var(--text3)'};
  txt(svg,W-r-6,top+14,'BETTER AT BOTH',Object.assign({'text-anchor':'end'},q));txt(svg,l+6,top+14,'SHOOTS BETTER, LOSES THE BALL',q);
  txt(svg,W-r-6,H-bot-8,'WINS THE BALL, SHOOTS WORSE',Object.assign({'text-anchor':'end'},q));txt(svg,l+6,H-bot-8,'WORSE AT BOTH',q);
  var placed=[];
  P.slice().sort(function(a,b){return (a.us-b.us)||((a.conf==='OUA')-(b.conf==='OUA'));}).forEach(function(p){var on=!atConf||p.conf===atConf,oua=p.conf==='OUA';
    var c=el('circle',{cx:x(p.x),cy:y(p.y),r:p.us?9:5.5,fill:p.us?'var(--gold)':(oua?'var(--wr-them)':'#b8c0cc'),stroke:p.us?'var(--ink)':'var(--bg2)','stroke-width':p.us?2.5:1.5,opacity:on||p.us?1:.25},svg);
    c.addEventListener('mousemove',function(ev){showTip(esc(p.tip),ev.clientX,ev.clientY);});c.addEventListener('mouseleave',hideTip);
    placed.push([x(p.x)-6,y(p.y)-6,x(p.x)+6,y(p.y)+6]);});
  var want=P.filter(function(p){return p.us;}).concat(P.filter(function(p){return !p.us&&(atConf?p.conf===atConf:p.conf==='OUA');}),
    P.filter(function(p){return !p.us&&!atConf&&p.conf!=='OUA'&&p.rank<=5;}));
  want.forEach(function(p){var cx=x(p.x),cy=y(p.y),lab=p.us?'Waterloo':p.ab,w=lab.length*(p.us?7.4:6.3),
    cand=[[cx+(p.us?12:8),cy+4,'start'],[cx-(p.us?12:8),cy+4,'end'],[cx,cy-(p.us?13:9),'middle'],[cx,cy+(p.us?22:17),'middle']];
    for(var i=0;i<cand.length;i++){var c=cand[i],x0=c[2]==='start'?c[0]:c[2]==='end'?c[0]-w:c[0]-w/2,bb=[x0,c[1]-9,x0+w,c[1]+2];
      if(bb[0]<l||bb[2]>W-r)continue;
      if(!placed.some(function(q){return !(bb[2]<q[0]||bb[0]>q[2]||bb[3]<q[1]||bb[1]>q[3]);})){placed.push(bb);
        txt(svg,c[0],c[1],lab,{'text-anchor':c[2],'font-size':p.us?12:10,'font-weight':p.us?800:600,fill:p.us?'var(--text)':'var(--text2)'});return;}}});
  var lg=el('g',{},svg),lx=l+6,ly=12;
  el('circle',{cx:lx+4,cy:ly,r:5,fill:'var(--wr-them)'},lg);txt(lg,lx+13,ly+4,'OUA',{'font-size':10.5});
  el('circle',{cx:lx+52,cy:ly,r:5,fill:'#b8c0cc'},lg);txt(lg,lx+61,ly+4,'other conferences',{'font-size':10.5});
  el('circle',{cx:lx+172,cy:ly,r:6,fill:'var(--gold)',stroke:'var(--ink)','stroke-width':2},lg);txt(lg,lx+182,ly+4,'Waterloo',{'font-size':10.5,'font-weight':700});
}
// ---- vs the best toggle ----
document.querySelectorAll('#wr-vs .toggle-btn').forEach(function(b){b.addEventListener('click',function(){
  document.querySelectorAll('#wr-vs .toggle-btn').forEach(function(x){x.classList.remove('active');});b.classList.add('active');
  document.querySelectorAll('.wr-vpanel').forEach(function(p){p.hidden=p.getAttribute('data-vs')!==b.getAttribute('data-vs');});});});
// ---- heatmap toggles + row click ----
document.querySelectorAll('#wr-ff-group .toggle-btn').forEach(function(b){b.addEventListener('click',function(){
  document.querySelectorAll('#wr-ff-group .toggle-btn').forEach(function(x){x.classList.remove('active');});b.classList.add('active');
  var t=document.getElementById('wr-heat');t.classList.remove('only-off','only-def','only-net');var g=b.getAttribute('data-g');if(g!=='all')t.classList.add('only-'+g);});});
document.querySelectorAll('#wr-ff-mode .toggle-btn').forEach(function(b){b.addEventListener('click',function(){
  document.querySelectorAll('#wr-ff-mode .toggle-btn').forEach(function(x){x.classList.remove('active');});b.classList.add('active');
  var m=b.getAttribute('data-m');document.querySelectorAll('#wr-heat td[data-v]').forEach(function(td){td.textContent=td.getAttribute(m==='z'?'data-z':'data-v');});});});
function pick(id){sel.value=id;drawGame(id);document.getElementById('wr-game').scrollIntoView({behavior:'smooth',block:'center'});}
document.querySelectorAll('#wr-heat tr.wr-hrow').forEach(function(tr){tr.addEventListener('click',function(){pick(tr.getAttribute('data-game'));});});
function drawAll(){if(!wt.classList.contains('active'))return;drawGame(sel.value||D.games[D.games.length-1].id);drawMinutes();drawScatter();drawAT();}
window.WR_draw=drawAll;
var rz;window.addEventListener('resize',function(){clearTimeout(rz);rz=setTimeout(drawAll,150);});
drawAll();
})();
</script>'''


def inject(page, body):
    page = re.sub(r'<link id="wr-icon"[^>]*>|<style id="wr-css">.*?</style>|<script id="wr-js">.*?</script>|'
                  r'<!-- WATERLOO -->.*?<!-- /WATERLOO -->|<button class="nav-btn[^"]*" id="wr-nav".*?</button>',
                  '', page, flags=re.S)                         # idempotent: drop any earlier copy
    nav = '<button class="nav-btn active" id="wr-nav" onclick="showTab(\'waterloo\',this)">&#9733; Waterloo Report</button>\n  '
    page = re.sub(r'<button class="nav-btn(?: active)?" onclick="showTab\(\'overview\',this\)">',
                  lambda m: nav + '<button class="nav-btn" onclick="showTab(\'overview\',this)">', page, count=1)
    page = re.sub(r'<div class="tab(?: active)?" id="tab-overview">', '<div class="tab" id="tab-overview">', page, count=1)
    tab = f'<!-- WATERLOO -->\n<div class="tab active" id="tab-waterloo">\n{body}\n</div>\n<!-- /WATERLOO -->\n\n'
    page = page.replace('<!-- OVERVIEW -->', tab + '<!-- OVERVIEW -->', 1)
    import base64
    icon = base64.b64encode((ROOT / 'assets' / 'warriors_logo.svg').read_bytes()).decode()
    page = page.replace('</head>', f'<link id="wr-icon" rel="icon" type="image/svg+xml" href="data:image/svg+xml;base64,{icon}">\n'
                        + CSS + '\n</head>', 1)
    page = page.replace('</body>', JS + '\n</body>', 1)
    for needle in ('id="wr-nav"', 'id="tab-waterloo"', 'id="wr-css"', 'id="wr-js"'):
        assert page.count(needle) == 1, f'injection failed: {needle}'
    return page


def main():
    R = build()
    PAGE.write_text(inject(PAGE.read_text(), render(R)))
    print(f'Waterloo Report: {len(R["keep"])} keep, {len(R["fix"])} clean up -> {PAGE}')
    for x in R['keep']:
        print('  KEEP ', x['title'], '|', x['detail'])
    for x in R['fix']:
        print('  FIX  ', x['title'], '|', x['detail'])


if __name__ == '__main__':
    main()
