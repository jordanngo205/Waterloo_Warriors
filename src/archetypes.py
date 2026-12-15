#!/usr/bin/env python3
"""Player archetypes for Waterloo: same engine as the WNT tracker's web/lib/archetypes.ts.

    python3 src/archetypes.py        # print every qualified player's fits

Each archetype is a list of rules (stat, >= or <=, threshold, weight, required).
Rule score: 1 if met; otherwise falls in a straight line to 0 at `dist` short
(12 percentile points for percentile rules; per-stat distance for raw rules).
Missing stat: 0.5, marked "no data".
Fit = 100 x weighted average. A required rule under 0.5 caps the fit at 49, and so does a
required rule with no data (it can't confirm the role).
Position not allowed: fit 0. Labels: 75+ strong, 60+ fit, 50+ partial.
Qualified: 6.5+ minutes per game and 5+ games.

What's different for U SPORTS
  * Percentile rules use Synergy play-type data and compare with every U SPORTS
    player with 4+ games and 25+ possessions (358 players, data to the Synergy
    scrape date). Synergy sees the real actions (off-screen, post-up, P&R), so
    movement shooter, post scorer and creator use them directly instead of stand-ins.
  * Box-score rates (assist %, steal %, block %, rebound %, usage) are only
    available for Waterloo, so those rules use fixed raw thresholds (college
    women's benchmarks), not percentiles.
  * Positions are the roster's Guard / Forward (there is no C listing), so
    big-player archetypes allow forwards.
"""
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))
from config import DEFAULT_SEASON  # noqa: E402

STAT = {  # key: (label, unit, raw partial-credit distance, source)
    'usg': ('Usage', '%', 4, 'box'), 'ast_pct': ('Assist %', '%', 5, 'box'), 'ast_to': ('Assist/turnover', '', .4, 'box'),
    'stl_pct': ('Steal %', '%', 1, 'box'), 'blk_pct': ('Block %', '%', 1.5, 'box'), 'orb_pct': ('Off. rebound %', '%', 3, 'box'),
    'drb_pct': ('Def. rebound %', '%', 4, 'box'), 'ftr': ('FT attempts per 100 FGA', '', 10, 'box'),
    'three_share': ('Shots from three', '%', 10, 'box'), 'p3': ('3P%', '%', 3, 'box'), 'pts40': ('Points per 40', '', 3, 'box'),
    'pf40': ('Fouls per 40', '', 1, 'box'), 'tpa40': ('3PA per 40', '', 2, 'box'), 'height': ('Height', 'in', 2, 'roster'),
    'rim_share': ('Shots at the rim', '%', 10, 'shots'), 'rim_fg': ('FG% at the rim', '%', 6, 'shots'),
    'creation': ('P&R ball-handler + isolation share', '%', None, 'syn'),
    'self_made': ('Self-created makes per game', '', None, 'syn'),
    'off_screen': ('Off-screen + handoff share', '%', None, 'syn'),
    'post': ('Post-up share', '%', None, 'syn'), 'finisher': ('Cut + roll + putback share', '%', None, 'syn'),
    'putback': ('Putback share', '%', 10, 'syn'), 'def_ppp': ('PPP allowed (Synergy defense)', '', None, 'syn'),
    'spot_up': ('Spot-up share', '%', None, 'syn'), 'transition': ('Transition share', '%', None, 'syn'),
    'cut': ('Cut share', '%', None, 'syn'),
}

# rule: (stat, op, value, kind 'pct'|'raw', weight, required)
R = lambda s, op, v, kind='raw', w=1, req=False: {'stat': s, 'op': op, 'v': v, 'kind': kind, 'w': w, 'req': req}
ARCHETYPES = [  # ordered guard -> post: guard-only roles first, forward-only last, so blanks sit at the edges
    # Rebounding guard, Spot-up shooter, Transition attacker and Cutter are U SPORTS additions built on Synergy play types
    ('Primary creator', 'G', [R('ast_pct', '>=', 25, req=True), R('usg', '>=', 22), R('creation', '>=', 75, 'pct')]),
    ('Rebounding guard', 'G', [R('drb_pct', '>=', 13, req=True), R('orb_pct', '>=', 5), R('height', '>=', 69, w=.5)]),
    ('Shot creator', 'GF', [R('self_made', '>=', 85, 'pct', req=True), R('usg', '>=', 25, req=True), R('pts40', '>=', 18)]),
    ('Connector', 'GF', [R('ast_pct', '>=', 18, req=True), R('ast_to', '>=', 1.5, req=True), R('usg', '<=', 20)]),
    ('Movement shooter', 'GF', [R('three_share', '>=', 55, req=True), R('p3', '>=', 31, req=True),
                                R('off_screen', '>=', 80, 'pct'), R('tpa40', '>=', 7, w=.5)]),
    ('Spot-up shooter', 'GF', [R('spot_up', '>=', 70, 'pct', req=True), R('three_share', '>=', 45, req=True), R('p3', '>=', 28),
                               R('usg', '<=', 20, w=.5)]),
    ('Perimeter disruptor', 'GF', [R('stl_pct', '>=', 4, req=True), R('pf40', '<=', 4, w=.5), R('def_ppp', '<=', 40, 'pct')]),
    ('3-and-D wing', 'GF', [R('three_share', '>=', 45, req=True), R('p3', '>=', 29.5, req=True), R('height', '>=', 70, req=True),
                            R('usg', '<=', 20, w=.5), R('stl_pct', '>=', 3), R('def_ppp', '<=', 40, 'pct')]),
    ('Transition attacker', 'GF', [R('transition', '>=', 75, 'pct', req=True), R('usg', '>=', 15), R('rim_share', '>=', 30, w=.5)]),
    ('Slashing wing', 'GF', [R('rim_share', '>=', 45, req=True), R('self_made', '>=', 70, 'pct', req=True), R('ftr', '>=', 40),
                             R('putback', '<=', 10, w=.5)]),
    ('Cutter', 'GF', [R('cut', '>=', 80, 'pct', req=True), R('rim_fg', '>=', 50), R('usg', '<=', 20, w=.5)]),
    ('Glass cleaner', 'GF', [R('orb_pct', '>=', 10, req=True), R('drb_pct', '>=', 20, req=True)]),
    ('Stretch forward', 'F', [R('three_share', '>=', 33, req=True), R('p3', '>=', 28.5, req=True), R('height', '>=', 72)]),
    ('Post scorer', 'F', [R('post', '>=', 75, 'pct', req=True), R('usg', '>=', 22, req=True), R('three_share', '<=', 10),
                          R('ftr', '>=', 40)]),
    ('Rim runner', 'F', [R('rim_share', '>=', 60, req=True), R('rim_fg', '>=', 55, req=True), R('finisher', '>=', 75, 'pct'),
                         R('orb_pct', '>=', 9)]),
    ('Rim protector', 'F', [R('blk_pct', '>=', 5, req=True), R('drb_pct', '>=', 18), R('height', '>=', 73)]),
]
LOW_CONFIDENCE = {'3-and-D wing', 'Perimeter disruptor'}   # steals are a weak proxy; Synergy defense sample is small


def label(fit):
    return 'strong' if fit >= 75 else 'fit' if fit >= 60 else 'partial' if fit >= 50 else ''


def score_rule(rule, val, pct):
    """-> (score 0..1, shown value). pct = her percentile for percentile rules."""
    x = pct if rule['kind'] == 'pct' else val
    if x is None:
        return .5, None
    dist = 12 if rule['kind'] == 'pct' else STAT[rule['stat']][2]
    short = (rule['v'] - x) if rule['op'] == '>=' else (x - rule['v'])
    return (1.0 if short <= 0 else max(0.0, 1 - short / dist)), x


def fit(player, arch):
    name, pos, rules = arch
    if player['pos'] not in pos:
        return {'fit': 0, 'label': '', 'pos_excluded': True, 'rules': []}
    out, tot, wsum, capped = [], 0, 0, False
    for r in rules:
        v = player['stats'].get(r['stat'])
        p = player['pct'].get(r['stat'])
        sc, shown = score_rule(r, v, p)
        if r['req'] and (sc < .5 or shown is None):   # a required rule with no data can't confirm the role either
            capped = True
        tot += sc * r['w']; wsum += r['w']
        out.append({**r, 'score': sc, 'value': v, 'pctile': p, 'nodata': shown is None})
    f = round(100 * tot / wsum)
    if capped:
        f = min(f, 49)
    return {'fit': f, 'label': label(f), 'pos_excluded': False, 'capped': capped, 'rules': out}


# ---- stats ---------------------------------------------------------------------
def synergy_shares(p):
    pt = p['play_types']['offense']
    poss = p['overall']['offense']['possessions'] or 0
    P = lambda *ks: sum(pt.get(k, {}).get('possessions', 0) for k in ks)
    made = lambda *ks: sum(pt.get(k, {}).get('shot2Made', 0) + pt.get(k, {}).get('shot3Made', 0) for k in ks)
    d = p['overall']['defense']
    return {'creation': 100 * P('P&R Ball Handler', 'Isolation') / poss,
            'self_made': made('P&R Ball Handler', 'Isolation', 'Post-Up') / max(1, p['gp']),
            'off_screen': 100 * P('Off Screen', 'Handoffs') / poss, 'post': 100 * P('Post-Up') / poss,
            'finisher': 100 * P('Cut', 'P&R Roll Man', 'Offensive Rebounds') / poss,
            'putback': 100 * P('Offensive Rebounds') / poss,
            'spot_up': 100 * P('Spot Up') / poss, 'transition': 100 * P('Transition') / poss, 'cut': 100 * P('Cut') / poss,
            'def_ppp': d['pointMade'] / d['possessions'] if d.get('possessions', 0) >= 20 else None}


def percentile(pool, v, lower_better=False):
    """Share of the pool she beats (ties count half), 0-100. For lower-is-better stats the
    percentile is still of the raw value, so a '<= 40th' rule means 'among the lowest 40%'."""
    if v is None or not pool:
        return None
    below = sum(x < v for x in pool) + .5 * sum(x == v for x in pool)
    return 100 * below / len(pool)


def build(season=DEFAULT_SEASON):
    D = ROOT / 'data' / season
    ath = json.loads((D / 'athletics.json').read_text())
    syn = json.loads((D / 'players_all.json').read_text()) if (D / 'players_all.json').exists() else []
    shots = json.loads((D / 'shots.json').read_text())['shots'] if (D / 'shots.json').exists() else []
    meta = json.loads((D / 'meta.json').read_text()) if (D / 'meta.json').exists() else {}

    pool = [p for p in syn if p['gp'] >= 4 and p['overall']['offense']['possessions'] >= 25]
    pool_vals = {}
    for p in pool:
        for k, v in synergy_shares(p).items():
            if v is not None:
                pool_vals.setdefault(k, []).append(v)

    G = [g for g in ath['games'] if not g['exhibition']]
    ok = [g for g in G if g.get('opp_box_ok', True)]
    T = lambda games, k, s='us': sum(g['team'][s][k] for g in games)
    tm_min = lambda games: sum(p['min'] for g in games for p in g['players'])
    opp_poss = lambda games: sum(g['team']['them']['fga'] - g['team']['them']['oreb'] + g['team']['them']['tov']
                                 + .44 * g['team']['them']['fta'] for g in games)
    out = []
    for r in ath['roster']:
        rows = lambda games: [(g, p) for g in games for p in g['players'] if p['no'] == r['jersey'] and p['min'] > 0]
        allr, okr = rows(G), rows(ok)
        if not allr:
            continue
        S = lambda rr, k: sum(p[k] for _, p in rr)
        mins, gp = S(allr, 'min'), len(allr)
        games_played = [g for g, _ in allr]
        st = {}
        use = S(allr, 'fga') + .44 * S(allr, 'fta') + S(allr, 'tov')
        team_use = T(games_played, 'fga') + .44 * T(games_played, 'fta') + T(games_played, 'tov')
        tmm = tm_min(games_played)
        st['usg'] = 100 * use * (tmm / 5) / (mins * team_use)
        team_fgm = T(games_played, 'fgm')
        st['ast_pct'] = 100 * S(allr, 'ast') / ((mins / (tmm / 5)) * team_fgm - S(allr, 'fgm'))
        st['ast_to'] = S(allr, 'ast') / S(allr, 'tov') if S(allr, 'tov') else None
        st['ftr'] = 100 * S(allr, 'fta') / S(allr, 'fga') if S(allr, 'fga') else None
        st['three_share'] = 100 * S(allr, 'tpa') / S(allr, 'fga') if S(allr, 'fga') else None
        st['p3'] = 100 * S(allr, 'tpm') / S(allr, 'tpa') if S(allr, 'tpa') >= 10 else None
        st['pts40'] = 40 * S(allr, 'pts') / mins
        st['pf40'] = 40 * S(allr, 'pf') / mins
        st['tpa40'] = 40 * S(allr, 'tpa') / mins
        if okr:                                                   # need the opponent's sheet
            m2, gs = S(okr, 'min'), [g for g, _ in okr]
            f = (tm_min(gs) / 5) / m2
            st['stl_pct'] = 100 * S(okr, 'stl') * f / opp_poss(gs)
            st['blk_pct'] = 100 * S(okr, 'blk') * f / (T(gs, 'fga', 'them') - T(gs, 'tpa', 'them'))
            st['orb_pct'] = 100 * S(okr, 'oreb') * f / (T(gs, 'oreb') + T(gs, 'dreb', 'them'))
            st['drb_pct'] = 100 * (S(okr, 'reb') - S(okr, 'oreb')) * f / (T(gs, 'dreb') + T(gs, 'oreb', 'them'))
        st['height'] = r.get('height_in')
        mine = [s for s in shots if s['no'] == r['jersey']]
        if len(mine) >= 15:
            rim = [s for s in mine if s['pts'] == 2 and math.hypot(s['x'] - 25, s['y']) < 4]
            st['rim_share'] = 100 * len(rim) / len(mine)
            st['rim_fg'] = 100 * sum(s['made'] for s in rim) / len(rim) if len(rim) >= 10 else None
        sp = next((p for p in pool if p['player']['name'] == r['name'] and p['team']['name'] == 'Waterloo Warriors'), None)
        pct = {}
        if sp:
            for k, v in synergy_shares(sp).items():
                st[k] = v
                if STAT[k][2] is None:                            # percentile-only stats
                    pct[k] = percentile(pool_vals.get(k, []), v)
        out.append({'name': r['name'], 'no': r['jersey'], 'pos': 'F' if r['pos'].startswith('F') else 'G',
                    'pos_full': r['pos'], 'height': r.get('height_in'), 'gp': gp, 'mpg': mins / gp,
                    'qualified': mins / gp >= 6.5 and gp >= 5, 'synergy': bool(sp), 'stats': st, 'pct': pct})
    for p in out:
        p['fits'] = {a[0]: fit(p, a) for a in ARCHETYPES}
    return {'players': sorted(out, key=lambda p: -p['mpg']), 'pool': len(pool),
            'syn_date': meta.get('scraped_at', '')[:10], 'shots_n': len(shots)}


if __name__ == '__main__':
    B = build()
    print(f'pool {B["pool"]} U SPORTS players')
    for p in B['players']:
        if not p['qualified']:
            continue
        best = sorted(p['fits'].items(), key=lambda kv: -kv[1]['fit'])[:3]
        print(f"{p['name']:18} {p['pos']} {p['height']}in", ' | '.join(f"{k} {v['fit']}{' ' + v['label'] if v['label'] else ''}" for k, v in best))
        print('    ', {k: (round(v, 1) if isinstance(v, float) else v) for k, v in p['stats'].items()})
        print('     pct', {k: round(v) for k, v in p['pct'].items()})
