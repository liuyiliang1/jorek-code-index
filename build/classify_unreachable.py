"""For the 161 files the BFS could not reach from any `program`, decide WHY.

`reach_depth IS NULL` was being read as "dead code", which is wrong. There are
three distinct causes and they need different handling:

  A. the file is only pulled in via a Fortran `include` or the C preprocessor
  B. the file's only entry is a `program` the index did not seed  (index bug)
  C. the file genuinely belongs to no executable (test fixture, example data,
     or a module nobody imports)

This prints the classification so the README can state it instead of guessing.
"""
import sqlite3, re, os, sys, io, collections

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
SRC = r'K:\JOREK_code_data\source\JOREK_sputoff_bc53cc561'
DB  = r'K:\JOREK_code_data\db\jorek.db'

db = sqlite3.connect(DB)
unreach = [r[0] for r in db.execute("SELECT path FROM files WHERE reach_depth IS NULL")]
print(f'{len(unreach)} unreachable files\n')

classes = collections.Counter()
detail = collections.defaultdict(list)

# every module that IS imported by some file
imported = {r[0].lower() for r in db.execute("SELECT DISTINCT module FROM uses")}

for p in unreach:
    full = os.path.join(SRC, p)
    txt = ''
    try:
        txt = open(full, encoding='utf-8', errors='replace').read()
    except OSError:
        classes['missing'] += 1; detail['missing'].append(p); continue
    has_prog = bool(re.search(r'^\s*program\s+\w+', txt, re.I | re.M))
    # p is a path string; sqlite would iterate it as 29 separate bindings unless
    # wrapped in a tuple -- the classic sqlite3 one-element-parameter trap.
    mods = [r[0].lower() for r in db.execute("SELECT name FROM modules WHERE file=?", (p,))]
    imported_here = [m for m in mods if m in imported]
    # a file whose declared modules nobody imports
    if has_prog:
        classes['B: has program but not seeded'] += 1; detail['B'].append(p)
    elif mods and not imported_here:
        classes['C1: declares module nobody imports'] += 1; detail['C1'].append(p)
    elif not mods:
        classes['C2: no module, no program (include/utility'] += 1; detail['C2'].append(p)
    else:
        classes['C3: module imported but file unreached'] += 1; detail['C3'].append(p)

for k, v in classes.most_common():
    print(f'{v:4d}  {k}')
    for p in detail[k.split(':')[0] if ':' in k else k][:8]:
        print(f'        {p}')
    print()

print('=== C2 detail (no module, no program) ===')
for p in detail['C2'][:25]:
    print('  ', p)
