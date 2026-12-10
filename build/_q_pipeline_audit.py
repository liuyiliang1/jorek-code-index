"""Derive the `var_uses` pipeline from the scripts and check rebuild.ps1's order.

README bug 30 states the rule: every column-adding pass over `var_uses` must run
AFTER the step that DROPs and recreates the table, and BEFORE the step that reads
those columns. The step list in `rebuild.ps1` is hand-written, so a new ALTERer
that nobody adds to it disappears on the next rebuild with no error anywhere --
exactly what happened to `add_field_qual.py` and `add_scope_owner.py`.

So the expected set is derived from the SQL itself, not from a list a human
maintains: scan `build/*.py` for CREATE/DROP/ALTER on `var_uses`, then place each
script on the `rebuild.ps1` timeline and assert

  1. every recreator and every ALTERer actually appears in that timeline,
  2. the last recreator runs before the first ALTERer,
  3. `scope_var_uses.py` (which CONSUMES the added columns) runs after them,
  4. the four post-build gates are still invoked.

Exit 0 = consistent, 1 = a step is missing or out of order.
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.path.join(ROOT, 'build')
PS1 = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'rebuild.ps1')

RE_DROP = re.compile(r'DROP\s+TABLE\s+(?:IF\s+EXISTS\s+)?["\]\[]?var_uses\b', re.I)
RE_CREATE = re.compile(r'CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?["\]\[]?var_uses\b', re.I)
RE_ALTER = re.compile(
    r'ALTER\s+TABLE\s+["\]\[]?var_uses["\]\[]?\s+ADD\s+(?:COLUMN\s+)?["\]\[]?(\w+)', re.I)

recreators, alterers = {}, {}
for fn in sorted(os.listdir(BUILD)):
    if not fn.endswith('.py') or fn.startswith('_'):
        continue
    try:
        txt = open(os.path.join(BUILD, fn), encoding='utf-8', errors='replace').read()
    except OSError:
        continue
    if RE_DROP.search(txt) or RE_CREATE.search(txt):
        recreators[fn] = 'DROP' if RE_DROP.search(txt) else 'CREATE'
    cols = []
    for m in RE_ALTER.finditer(txt):
        col = m.group(1).lower()
        # `ALTER TABLE var_uses ADD COLUMN %s` -- the SQL is assembled at run
        # time, and the regex backtracks onto the literal word COLUMN. Report
        # that as `?` rather than inventing a column called "column".
        cols.append('?' if col == 'column' else col)
    if cols:
        alterers[fn] = cols

# --- the rebuild.ps1 timeline ------------------------------------------------
#   @{n='10b/19 field-use ownership'; a=@("$root\build\add_scope_owner.py")},
RE_STEP = re.compile(r"@\{n='([^']+)';\s*a=@\(\"\$root\\([^\"]+)\"")
steps = []
if os.path.exists(PS1):
    for i, line in enumerate(open(PS1, encoding='utf-8', errors='replace'), 1):
        m = RE_STEP.search(line)
        if m:
            steps.append((m.group(1), m.group(2).replace('\\\\', '\\'), i))
pos = {}
for idx, (label, path, line) in enumerate(steps):
    pos[os.path.basename(path).lower()] = idx

ok = True
print('  %-26s %d recreator(s), %d ALTERer(s), %d ordered step(s)'
      % ('var_uses pipeline', len(recreators), len(alterers), len(steps)))
print('    recreate: %s' % ', '.join('%s (%s)' % (k, v) for k, v in sorted(recreators.items())))
print('    ALTER   : %s'
      % ', '.join('%s (%s)' % (k, ','.join(v)) for k, v in sorted(alterers.items())))

missing = [fn for fn in list(recreators) + list(alterers)
           if fn.lower() not in pos]
if missing:
    print('FAIL not wired into rebuild.ps1 (their columns/table vanish on rebuild):',
          missing)
    ok = False
else:
    rec_idx = [pos[fn.lower()] for fn in recreators]
    alt_idx = [pos[fn.lower()] for fn in alterers]
    print('    last recreator at step %d, first ALTERer at step %d'
          % (max(rec_idx), min(alt_idx)))
    if max(rec_idx) >= min(alt_idx):
        print('FAIL an ALTERer runs BEFORE the table is recreated: its column is '
              'dropped by the next rebuild')
        ok = False
    consumer = pos.get('scope_var_uses.py')
    if consumer is not None and alt_idx and consumer < max(alt_idx):
        print('FAIL scope_var_uses.py runs before an ALTERer that adds the column '
              'it reads: %s' % [fn for fn in alterers
                                if pos.get(fn.lower(), 0) > consumer])
        ok = False

# --- the post-build gates must still be invoked -------------------------------
GATES = ['postcheck.py', 'verify_stamp.py', 'check_readme_prose.py',
         'check_readme_lists.py']
if os.path.exists(PS1):
    ps = open(PS1, encoding='utf-8', errors='replace').read()
    gone = [g for g in GATES if g not in ps]
    print('  %-26s %d/%d invoked' % ('post-build gates', len(GATES) - len(gone), len(GATES)))
    if gone:
        print('FAIL rebuild.ps1 no longer invokes:', gone)
        ok = False

print('PIPELINE', 'OK' if ok else 'FAILED')
sys.exit(0 if ok else 1)
