"""Post-process the card export to remove noise that makes cards unreadable.

Three concrete problems seen on the first export:
 1. `called_by` was dominated by model001..model750 duplicates of the SAME routine
    (21 near-identical model dirs), so a card showed 25 entries all saying the same
    thing. Collapse per (caller, file) and keep the most informative few.
 2. `args` still carried the continuation `&` characters from the Fortran source.
 3. `calls` listed only the first resolved target, hiding genuine ambiguity.

Also adds `copies`: for a procedure that exists in many model dirs, list the other
files defining the same name -- that IS the useful fact about this codebase.
"""
import json, os, sys, io, collections, re

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
OUT = sys.argv[1] if len(sys.argv) > 1 else r'K:\JOREK_code_data\jsonl'

def load(p):
    with open(p, encoding='utf-8') as fh:
        return [json.loads(l) for l in fh if l.strip()]

procs = load(os.path.join(OUT, 'cards_procs.jsonl'))

def clean_args(a):
    a = re.sub(r'&\s*', '', a)            # continuation markers
    a = re.sub(r'\s+', ' ', a).strip()
    return a.strip(',').strip()

# name -> every file that defines it (the duplicate-model fact)
defs = collections.defaultdict(set)
for c in procs:
    defs[c['name'].lower()].add(c['at'].split(':')[0])

for c in procs:
    c['args'] = clean_args(c['args'])
    # collapse model-duplicate callers: keep the file, drop the repeated model copies
    seen, out_cb = set(), []
    for e in c['called_by']:
        f = e.split(':')[0]
        if f in seen:
            continue
        seen.add(f)
        out_cb.append(e)
    c['called_by'] = out_cb[:15]
    copies = sorted(defs[c['name'].lower()] - {c['at'].split(':')[0]})
    c['copies'] = copies[:20] if copies else []
    c['n_copies'] = len(copies)

procs.sort(key=lambda c: (-c['n_called_by'], c['at']))
with open(os.path.join(OUT, 'cards_procs.jsonl'), 'w', encoding='utf-8', newline='\n') as fh:
    for c in procs:
        fh.write(json.dumps(c, ensure_ascii=False) + '\n')

# report the worst duplicate clusters -- an agent must know these exist
clusters = sorted(((len(v), n) for n, v in defs.items() if len(v) > 3), reverse=True)
print('name -> how many distinct files define it (top 15):')
for n, name in clusters[:15]:
    print(f'  {n:3d}  {name}')
print()
print('cards_procs written:', len(procs))
