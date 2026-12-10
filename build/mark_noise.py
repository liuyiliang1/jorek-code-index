"""Mark the two false-positive classes as in_scope=0, with the reason recorded
in a new `noise` column so `v_use` can say WHY a row was dropped.

  import  : the row is a `use phys_module, only: ..., key, ...` statement.
            An import is not a read; counting it inflates every headline.
  quoted  : the name appears ONLY inside a string literal on that line,
            e.g.  write(21,*) '   n_wall_blocks =0'
            No variable is touched.

Evidence (build/_probe_noise.py): 853 import rows, 1193 quoted-only rows out
of 53599 total. `use n_wall_blocks` reported "67 sites" before this; the real
consumer count is what the user actually wants.

Writes `noise` column: NULL for clean rows, 'import'/'quoted' otherwise.
Idempotent: safe to re-run.
"""
import collections
import os
import re
import sqlite3

DB = r'K:\JOREK_code_data\db\jorek.db'
SRC = r'K:\JOREK_code_data\source\JOREK_sputoff_bc53cc561'

db = sqlite3.connect(DB)
cur = db.cursor()
cols = [r[1] for r in cur.execute("PRAGMA table_info(var_uses)")]
if 'noise' not in cols:
    cur.execute("ALTER TABLE var_uses ADD COLUMN noise TEXT")
    print('added column noise')
db.commit()

# ---- pass 1: import statements -------------------------------------------------
# NOTE: the previous version did `for vid, txt in cur.execute(SELECT)` and then
# issued `cur.execute(UPDATE ...)` on the SAME cursor.  SQLite invalidates the
# open iteration when the statement is reused, so the loop terminated after the
# first row and only 1 of 853 imports was marked.  Correct shape: fetch the whole
# result set first, then update through a second cursor.
IMPORT_RE = re.compile(r"^\s*use\s+(\w+|'[^']*'|\"[^\"]\")\s*(?:,|$)", re.I)
IMPORT_RE = re.compile(r"^\s*use\s+(?:\w+|'[^']*')\s*(?:,|$)", re.I)
pending = [r[0] for r in cur.execute(
    "SELECT rowid FROM var_uses WHERE text LIKE 'use %'").fetchall()]
todo = [rid for rid in pending
        if IMPORT_RE.match((cur.execute(
            "SELECT text FROM var_uses WHERE rowid=?", (rid,)).fetchone()[0] or ''))]
del cur
cur = db.cursor()
for rid in todo:
    cur.execute("UPDATE var_uses SET noise='import', in_scope=0 WHERE rowid=?",
                (rid,))
n_imp = len(todo)
print('import rows marked  :', n_imp)
db.commit()


# ---- pass 2: name only inside a string literal --------------------------------
def quote_spans(s):
    """Yield (start,end) spans that are inside a '...' or "..." literal."""
    spans, i, q = [], 0, None
    start = 0
    while i < len(s):
        ch = s[i]
        if q is None:
            if ch in "'\"":
                q, start = ch, i
        elif ch == q:
            if i + 1 < len(s) and s[i + 1] == q:   # doubled = escaped
                i += 2
                continue
            spans.append((start, i + 1))
            q = None
        i += 1
    return spans


byfile = collections.defaultdict(list)
for rid, var, f, ln in cur.execute(
        "SELECT rowid, var, file, line FROM var_uses WHERE noise IS NULL"):
    byfile[f].append((rid, var, ln))

n_q = 0
for f, items in byfile.items():
    path = os.path.join(SRC, f)
    if not os.path.exists(path):
        continue
    with open(path, encoding='utf-8', errors='replace') as fh:
        lines = fh.read().split('\n')
    for rid, var, ln in items:
        if ln < 1 or ln > len(lines):
            continue
        s = lines[ln - 1]
        occ = [m.start() for m in re.finditer(re.escape(var), s, re.I)]
        if not occ:
            continue
        spans = quote_spans(s)
        inside = all(any(a <= p < b for a, b in spans) for p in occ)
        if inside:
            cur.execute("UPDATE var_uses SET noise='quoted', in_scope=0 WHERE rowid=?",
                        (rid,))
            n_q += 1
print('quoted-only rows    :', n_q)
db.commit()

tot = cur.execute("SELECT COUNT(*) FROM var_uses").fetchone()[0]
in_s = cur.execute("SELECT COUNT(*) FROM var_uses WHERE in_scope=1").fetchone()[0]
print(f'total {tot}  in_scope {in_s}  dropped {tot-in_s}')
for reason, n in cur.execute(
        "SELECT COALESCE(noise,'clean'), COUNT(*) FROM var_uses "
        "GROUP BY 1 ORDER BY 2 DESC"):
    print(f'   {reason:8s} {n}')
for k in ('n_wall_blocks', 'n_ext', 'n_leg_out', 'tokamak_device'):
    a = cur.execute("SELECT COUNT(*) FROM var_uses WHERE var=? AND in_scope=1",
                    (k,)).fetchone()[0]
    b = cur.execute("SELECT COUNT(*) FROM var_uses WHERE var=? AND in_scope=0",
                    (k,)).fetchone()[0]
    print(f'   {k:16s} in-scope {a:4d}   dropped {b}')
