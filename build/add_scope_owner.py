"""Objective ②: make `obj%field` sites say WHICH type owns the field.

Measured starting point (do not re-derive by assumption):
  - 169 of 867 component names are declared by more than one type.
  - var_uses stores them under the BARE name; the dotted path survives only
    inside `text`. So `use q` merges 500 rows from 7 types.
  - Of those 500 rows only 289 (57%) are genuinely `obj%q`; the rest are
    LOCAL variables named q. `nsub` is worse: 12 of 188 (6%).
  => Backfilling scope_owner by bare name would be FALSE PRECISION. Only rows
     whose text really contains `%name` are components at all.

What this adds, and what it deliberately does not:
  + column `field_owner`: the type(s) that DECLARE that component name
    ('type_puff_ctrl' when unique; 'a|b|c' when several -- never a single
    guess).
  + column `is_field`: 1 only when the text shows the dotted form.
  - It cannot say which type the OBJECT is, because that needs the local
    declaration in scope; `jq.py use` says so instead of pretending.
"""
import os, re, sqlite3

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, 'db', 'jorek.db')
db = sqlite3.connect(DB)

cols = [r[1] for r in db.execute('PRAGMA table_info(var_uses)')]
for col, typ in (('is_field', 'INT'), ('field_owner', 'TEXT')):
    if col not in cols:
        db.execute('ALTER TABLE var_uses ADD COLUMN %s %s' % (col, typ))
        print('added column', col)
db.commit()

comp = {}
for tname, cname in db.execute('SELECT type_name,name FROM components'):
    comp.setdefault(cname.lower(), set()).add(tname)
print('component names: %d  ambiguous (>1 type): %d'
      % (len(comp), sum(1 for v in comp.values() if len(v) > 1)))

# Walk every row once; record dotted form per row.
rows = db.execute('SELECT rowid,var,text FROM var_uses').fetchall()
upd, n_field, n_amb = [], 0, 0
for rid, var, text in rows:
    v = (var or '').lower()
    if v not in comp or not text:
        continue
    if not re.search(r'%\s*' + re.escape(v) + r'\b', text, re.I):
        continue
    owners = comp[v]
    owner = next(iter(owners)) if len(owners) == 1 else '|'.join(sorted(owners))
    if len(owners) > 1:
        n_amb += 1
    upd.append((1, owner, rid))
    n_field += 1

db.executemany('UPDATE var_uses SET is_field=?, field_owner=? WHERE rowid=?', upd)
db.commit()
print('rows marked as real %%field: %d  (of which ambiguous owner: %d)' % (n_field, n_amb))

for v in ('q', 'rates', 'nsub', 'xyz', 'initialize'):
    r = db.execute("""SELECT COUNT(*), GROUP_CONCAT(DISTINCT field_owner)
                      FROM var_uses WHERE var=? AND is_field=1""", (v,)).fetchone()
    tot = db.execute('SELECT COUNT(*) FROM var_uses WHERE var=?', (v,)).fetchone()[0]
    print('  %-10s %d/%d rows are %%field   owner=%s'
          % (v, r[0], tot, (r[1] or '-')[:60]))
