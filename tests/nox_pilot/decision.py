"""Offline toets voor het proefverslag. Geen koppeling met productie."""
import json
from pathlib import Path
from statistics import median

ROOT = Path(__file__).parent
PLAN = json.loads((ROOT/'plan.json').read_text())
MODES = ('hand', 'tekst', 'spraak')


def decision(events, *, reviewed=False, privacy=False, supplier=False, consent=False,
             matched=False, benefit=False, authorized=False):
    if set(events).intersection(PLAN['stop']):
        return 'STOP'
    if not all((reviewed, privacy, supplier, consent, matched, benefit, authorized)):
        return 'GEEN VRIJGAVE'
    return 'VOORLEGGEN AAN PROJECTEIGENAAR'


def compare(case, row):
    kind, source, start, end, quote, order = case
    a, b = row.get('start'), row.get('end')
    hit = row.get('block_match') and a is not None and b is not None and 0 <= a < b <= len(source)
    selected = source[a:b] if hit else ''
    exact = bool(hit and (a,b)==(start,end) and row['exact'] and row['role']=='core' and row['type']==kind)
    return dict(correct=exact, missed=a is None or b is None, wrong=not exact and a is not None and b is not None,
                short=bool(hit and (a>start or b<end)), long=bool(hit and (a<start or b>end)),
                negation='geen' in quote.split() and 'geen' not in selected.split(),
                uncertainty='mogelijk' in quote.split() and 'mogelijk' not in selected.split(),
                navigation=row.get('nav_match') is True)


def summary(rows):
    result = {}
    for mode in MODES:
        items = [r for r in rows if r['mode']==mode]
        outcomes = [compare(next(c for c in PLAN['cases'] if c[0]==r['kind']),r) for r in items]
        correct = sum(o['correct'] and o['navigation'] for o in outcomes)
        result[mode] = dict(n=len(items), correct_tasks=correct,
            median_ms={k:median(r[k] for r in items) if items else None for k in ('nav_ms','select_ms','total_ms')},
            counts={k:sum(o[k] for o in outcomes) for k in outcomes[0]} if items else {},
            usd_per_correct=0 if correct else None, human_time=None, distraction=None, real_recognition=None)
    return result


if __name__ == '__main__':
    rows = json.loads((ROOT/'final.json').read_text())
    print(json.dumps(summary(rows), indent=2))
