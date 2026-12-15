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

    # four factors
    f = lambda x: '&ndash;' if x is None else f'{x:.1f}'
    rows = [('eFG%', 'efg', True, 2, True), ('Turnover %', 'tov', False, 2, False), ('Off. rebound %', 'orb', True, 3, False),
            ('FT attempts per FGA', 'ftr', True, 3, True), ('3P%', 'p3', True, 3, True), ('2P%', 'p2', True, 2, True),
            ('3PA share of shots', 'tpar', None, 0, True), ('FT%', 'ft', True, 3, True)]
    tr = []
    for label, k, hib, th, has_lg in rows:
        L = lg[k] if (lg and has_lg) else None
        mine = us[k] if k in ('tov', 'orb') else us_all[k]   # head-to-head rates: same games as the opponent column
        o_edge = edge(mine, L if L is not None else them[k], hib, th) if hib is not None else ''
        d_edge = edge(them[k], L if L is not None else us[k], not hib, th) if hib is not None and k != 'ft' else ''
        tr.append(f'<tr><td>{label}</td><td class="num">{f(mine)} {o_edge}</td>'
                  f'<td class="num">{f(them[k])} {d_edge}</td><td class="num wr-muted">{f(L)}</td></tr>')
    note = ''
    if R['bad']:
        note = (f'<div class="wr-foot">Waterloo shooting uses all {len(G)} games. Turnover and rebound rates, and the '
                f'opponent column, leave out '
                + ', '.join(f'{mdy(g["date"])} {e(g["opp"])}' for g in R['bad'])
                + '. The official sheets for those opponents don\'t add up (their shooting doesn\'t match their points), '
                  'so those games are dropped from the head-to-head numbers.</div>')
    h.append(f'''<div class="section-hdr">The four factors</div>
      <div class="card"><div class="card-body" style="overflow-x:auto"><table class="wr-tbl">
      <thead><tr><th></th><th class="num">Waterloo offense</th><th class="num">Opponents (Waterloo defense)</th><th class="num">U SPORTS avg</th></tr></thead>
      <tbody>{"".join(tr)}</tbody></table>
      <div class="wr-foot">"better/worse" compares with the U SPORTS average (Synergy, to {R["syn_date"]}); for turnovers and
      rebounding, which Synergy counts differently, Waterloo is compared with its own opponents. Defense column: lower opponent
      shooting is better. Possessions = FGA &minus; OREB + TOV + 0.44&times;FTA.</div>{note}</div></div>''')

    # wins vs losses
    if R['wl_rows']:
        top = sorted(R['wl_rows'], key=lambda r: -r['gap'])[:2]
        lead = ' and '.join(f'{r["label"]} ({r["w"]:.1f} in wins, {r["l"]:.1f} in losses)' for r in top)
        tr = ''.join(f'<tr{" class=wr-hl" if r in top else ""}><td>{r["label"]}</td><td class="num">{r["w"]:.1f}</td>'
                     f'<td class="num">{r["l"]:.1f}</td><td class="num">{r["l"] - r["w"]:+.1f}</td></tr>'
                     for r in R['wl_rows'])
        h.append(f'''<div class="section-hdr">What separates wins from losses</div>
          <div class="card"><div class="card-body"><div class="wr-lead">Biggest gaps: {lead}.</div>
          <div style="overflow-x:auto"><table class="wr-tbl"><thead><tr><th></th><th class="num">Wins ({len(R["W"])})</th>
          <th class="num">Losses ({len(R["L"])})</th><th class="num">Change in losses</th></tr></thead><tbody>{tr}</tbody></table></div>
          <div class="wr-foot">Losses: {", ".join(f'{mdy(g["date"])} {e(g["opp"])} {g["us"]}-{g["them"]}' for g in G if g["wl"] == "L")}.</div>
          </div></div>''')

    # quarters + hidden points
    mx = max(4, max(abs(q) for q in R['quarters'] + R['q_loss']))

    def dbar(v, label, title):
        w = 50 * abs(v) / mx
        side = f'left:50%;width:{w:.1f}%' if v >= 0 else f'left:{50 - w:.1f}%;width:{w:.1f}%'
        return (f'<div class="wr-row" title="{e(title)}"><div class="wr-lab">{label}</div><div class="wr-track">'
                f'<div class="wr-mid"></div><div class="wr-bar" style="{side};background:{GOOD if v >= 0 else BAD}"></div>'
                f'</div><div class="wr-val">{v:+.1f}</div></div>')
    qh = ''.join(dbar(R['quarters'][i], R['qn'][i], f'{R["qn"][i]} quarter: average margin {R["quarters"][i]:+.1f} '
                      f'(losses {R["q_loss"][i]:+.1f})') for i in range(4))
    ql = ''.join(dbar(R['q_loss'][i], R['qn'][i], f'{R["qn"][i]} quarter in losses: {R["q_loss"][i]:+.1f}') for i in range(4))
    mrows = []
    for key, label in [('paint', 'Points in the paint'), ('fastbreak', 'Fast-break points'), ('second', 'Second-chance points'),
                       ('pts_off_to', 'Points off turnovers'), ('bench', 'Bench points')]:
        m = misc(G, key)
        if m:
            d = m['us'] - m['them']
            col = 'wr-good' if d >= 1 else 'wr-bad' if d <= -1 else 'wr-even'
            mrows.append(f'<tr><td>{label}{"" if m["n"] == len(G) else f" <span class=wr-muted>({m['n']} games recorded)</span>"}</td>'
                         f'<td class="num">{m["us"]:.1f}</td><td class="num">{m["them"]:.1f}</td>'
                         f'<td class="num"><span class="{col}">{d:+.1f}</span></td></tr>')
    h.append(f'''<div class="grid2">
      <div><div class="section-hdr">Margin by quarter</div><div class="card"><div class="card-body">
        <div class="wr-sub">All {len(G)} games</div>{qh}<div class="wr-sub" style="margin-top:12px">Losses only</div>{ql}
        <div class="wr-foot">Average points scored minus allowed in that quarter. Green = Waterloo outscored the opponent.</div></div></div></div>
      <div><div class="section-hdr">Where the points come from</div><div class="card"><div class="card-body" style="overflow-x:auto">
        <table class="wr-tbl"><thead><tr><th>Per game</th><th class="num">Waterloo</th><th class="num">Opp</th><th class="num">Diff</th></tr></thead>
        <tbody>{"".join(mrows)}</tbody></table>
        <div class="wr-foot">From the official box scores. Some stat crews don't record fast-break points; those games are left out of that row.</div></div></div></div>
    </div>''')

    # game log
    mm = max(abs(g['us'] - g['them']) for g in G)
    gl = []
    for g in G:
        d = g['us'] - g['them']
        w = 50 * abs(d) / mm
        side = f'left:50%;width:{w:.1f}%' if d >= 0 else f'left:{50 - w:.1f}%;width:{w:.1f}%'
        opp = re.sub(r'\s+\S+$', '', g['opp']) if ' ' in g['opp'] else g['opp']
        gl.append(f'''<div class="wr-row" title="{mdy(g["date"])} {e(g["ha"])} {e(g["opp"])}: {g["wl"]} {g["us"]}-{g["them"]}">
          <div class="wr-lab wr-lab-wide">{mdy(g["date"])} {e(g["ha"])} {e(opp)}{"" if g["conference"] else " <span class=wr-muted>(non-conf)</span>"}</div>
          <div class="wr-track"><div class="wr-mid"></div><div class="wr-bar" style="{side};background:{GOOD if d > 0 else BAD}"></div></div>
          <div class="wr-val wr-val-wide">{g["wl"]} {g["us"]}-{g["them"]}</div></div>''')
    h.append(f'''<div class="section-hdr">Game by game</div><div class="card"><div class="card-body">{"".join(gl)}
      <div class="wr-foot">Bar = final margin. Exhibitions not shown.</div></div></div>''')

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
</style>'''

JS = '''<script id="wr-js">
(function(){var bar=document.querySelector('.qual-bar');var _st=showTab;
showTab=function(id,btn){_st(id,btn);if(bar)bar.style.display=(id==='waterloo')?'none':'';};
if(bar)bar.style.display='none';})();
</script>'''


def inject(page, body):
    page = re.sub(r'<style id="wr-css">.*?</style>|<script id="wr-js">.*?</script>|'
                  r'<!-- WATERLOO -->.*?<!-- /WATERLOO -->|<button class="nav-btn[^"]*" id="wr-nav".*?</button>',
                  '', page, flags=re.S)                         # idempotent: drop any earlier copy
    nav = '<button class="nav-btn active" id="wr-nav" onclick="showTab(\'waterloo\',this)">&#9733; Waterloo Report</button>\n  '
    page = re.sub(r'<button class="nav-btn(?: active)?" onclick="showTab\(\'overview\',this\)">',
                  lambda m: nav + '<button class="nav-btn" onclick="showTab(\'overview\',this)">', page, count=1)
    page = re.sub(r'<div class="tab(?: active)?" id="tab-overview">', '<div class="tab" id="tab-overview">', page, count=1)
    tab = f'<!-- WATERLOO -->\n<div class="tab active" id="tab-waterloo">\n{body}\n</div>\n<!-- /WATERLOO -->\n\n'
    page = page.replace('<!-- OVERVIEW -->', tab + '<!-- OVERVIEW -->', 1)
    page = page.replace('</head>', CSS + '\n</head>', 1)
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
