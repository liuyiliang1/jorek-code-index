"""Post-build assertions. Separate file on purpose: PowerShell 5.1 here-strings
mangle embedded Python (backslash escapes are bash-style, not PS-style), and a
half-parsed assertion that fails with SyntaxError is worse than no assertion --
you cannot tell "the build is broken" from "my post-check is broken".
"""
import sqlite3, os, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, 'db', 'jorek.db')
JSONL = os.path.join(ROOT, 'jsonl')

MUST = ['files', 'modules', 'symbols', 'calls', 'uses', 'nml_vars', 'components',
        'docs_fts', 'entries', 'build_files', 'build_dirs', 'build_meta']
JSONL_FILES = ['cards_procs.jsonl', 'cards_modules.jsonl', 'cards_files.jsonl',
               'edges_calls.jsonl', 'edges_uses.jsonl']

ok = True
db = sqlite3.connect(DB)
have = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
missing = [t for t in MUST if t not in have]
if missing:
    print('FAIL missing tables:', missing)
    print('     (nml_vars comes from extract_nml_vars.py -- run it AFTER build_index.py)')
    ok = False
for t in MUST:
    if t in have:
        n = db.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
        print('  %-12s %8d rows' % (t, n))
        if n == 0:
            print('FAIL empty table:', t); ok = False
unreach = db.execute('SELECT COUNT(*) FROM files WHERE reach_depth IS NULL').fetchone()[0]
print('  %-12s %8d files' % ('unreachable', unreach))
total = db.execute('SELECT COUNT(*) FROM files').fetchone()[0]
print('  %-12s %8d files' % ('total', total))

for f in JSONL_FILES:
    p = os.path.join(JSONL, f)
    if not os.path.exists(p) or os.path.getsize(p) == 0:
        print('FAIL missing/empty:', f); ok = False
    else:
        n = sum(1 for _ in open(p, encoding='utf-8'))
        print('  %-20s %6d lines' % (f, n))

# --- function-declaration coverage regression -------------------------------
# Four parser bugs each silently hid real functions: (1) no type prefix allowed,
# (2) prefix attributes had to precede the type, (3) `character(len=N)` rejected,
# (4) `#ifndef` desyncing the macro stack.  A count alone never caught them, so
# assert the named cases directly.  If any of these vanish from `symbols`, the
# regex regressed again.
NAMED = [
    'wall_actions_from_config',   # untyped `function ... result(...)`
    'det_row_col',                # `integer pure function` (attr before type)
    'mode_to_str',                # `character(len=12) function`
    'real2str',                   # `character(len=15) function ... result(s)`
    'step_range_string',          # `character(len=64) function`
    'debye_potential_drop',       # `pure function` inside a wall-interaction module
]
for n in NAMED:
    got = db.execute("SELECT COUNT(*) FROM symbols WHERE lower(name)=lower(?) "
                     "AND kind IN ('subroutine','function')", (n,)).fetchone()[0]
    print('  %-26s %s' % (n, 'in symbols' if got else 'MISSING <- parser regression'))
    if not got:
        ok = False

# macro column must actually carry preprocessing gates; an all-empty column means
# the `#if` stack is no longer being recorded and `builddirs`-style questions die.
n_gated = db.execute("SELECT COUNT(*) FROM calls WHERE macro IS NOT NULL AND macro != ''").fetchone()[0]
n_calls = db.execute('SELECT COUNT(*) FROM calls').fetchone()[0]
print('  %-26s %d of %d call rows sit under a #if gate' % ('macro column', n_gated, n_calls))
if n_gated == 0:
    print('FAIL macro column is empty -- #if stack not recorded'); ok = False

# --- expression-position call regression -----------------------------------
# `RE_CALL` only matches `call NAME(...)`.  Fortran writes most function calls as
# `x = f(y)`, so the ONLY call site of wall_actions_from_config
# (particles/kinetic_main.f90:210) used to be invisible and `jq.py who` said 0.
# Assert the edge by file:line -- a count cannot see a single missing edge.
EXPECT_EDGES = [
    ('particles/kinetic_main.f90', 210, 'wall_actions_from_config'),
]
for f, ln, callee in EXPECT_EDGES:
    got = db.execute('SELECT COUNT(*) FROM calls WHERE caller_file=? AND line=? '
                     'AND lower(callee)=lower(?)', (f, ln, callee)).fetchone()[0]
    print('  %-26s %s' % ('expr-call %s:%d' % (f.split('/')[-1], ln),
                          'indexed' if got else 'MISSING <- expr-call regression'))
    if not got:
        ok = False

# The veto table must exist and be populated; without it every array index whose
# name collides with a function becomes a phantom edge (f(i) -> f()).
n_locals = db.execute('SELECT COUNT(*) FROM locals_vars').fetchone()[0]
print('  %-26s %d declarations' % ('locals_vars', n_locals))
if n_locals < 10000:
    print('FAIL locals_vars empty -- array-index veto is gone'); ok = False

# Fixed-form comment lines must not leak: plots/ppplib.f declares
# `DIMENSION R(*),TH(*),F(NDIM,*)` at :2591, so no call to `f` may come from it.
n_phantom = db.execute("SELECT COUNT(*) FROM calls WHERE caller_file LIKE '%ppplib%' "
                       "AND lower(callee)='f'").fetchone()[0]
print('  %-26s %d phantom (must be 0)' % ('ppplib f-edges', n_phantom))
if n_phantom:
    print('FAIL fixed-form comment lines leaked into the statement stream'); ok = False

# --- `changed` provenance regression ---------------------------------------
# `changed` ("files that differ from github/develop") is NOT derived from the
# tree: build_index.py reads build/_sput_vs_develop.txt, the 211 entries of
#   git -C ~/projects/gitee_JOREK/jorek_dlut diff --name-status --no-renames \
#       github/develop bc53cc561
# A truncated or stale copy of that file silently under-reports what the branch
# adds, and nothing else in the build would notice.  So assert three things:
# the list still parses to 211 rows, every M/A row inside the index is flagged
# in files.chg, and no D row claims to delete a file the index contains.
import re as _re
CHG_FILE = os.path.join(ROOT, 'build', '_sput_vs_develop.txt')
# The expected row count travels WITH the list (`===COUNT 215 ...`), so a new
# branch head updates one file instead of two, while a truncated copy is still
# caught (the header and the rows can only disagree if the file was edited by
# hand or cut short).
CHG_EXPECT = None
chg_rows = []
if os.path.exists(CHG_FILE):
    for _ln in open(CHG_FILE, encoding='utf-8-sig'):
        _c = _re.match(r'^===COUNT\s+(\d+)', _ln)
        if _c:
            CHG_EXPECT = int(_c.group(1))
            continue
        _m = _re.match(r'^([MDA])\s+(\S+)$', _ln.rstrip())
        if _m:
            chg_rows.append((_m.group(1), _m.group(2)))
if CHG_EXPECT is None:
    CHG_EXPECT = 211   # legacy file, written before the header existed
idx_paths = {r[0] for r in db.execute('SELECT path FROM files')}
chg_flagged = {r[0] for r in db.execute("SELECT path FROM files WHERE chg<>''")}
chg_in_index = {p for s, p in chg_rows if s in 'MA' and p in idx_paths}
chg_d_in_index = [p for s, p in chg_rows if s == 'D' and p in idx_paths]
print('  %-26s %d entries vs %d expected' % ('_sput_vs_develop', len(chg_rows), CHG_EXPECT))
if len(chg_rows) != CHG_EXPECT:
    print('FAIL changes list is truncated or stale -- regenerate it (see the file header)')
    ok = False
if chg_in_index != chg_flagged:
    print('FAIL files.chg (%d) != M/A rows inside the index (%d)'
          % (len(chg_flagged), len(chg_in_index)))
    ok = False
print('  %-26s %d flagged (must be 0)' % ('D rows inside index', len(chg_d_in_index)))
if chg_d_in_index:
    print('FAIL a branch-deleted file is still indexed:', chg_d_in_index[:3]); ok = False

# --- pipeline order: every `var_uses` ALTERer must be wired and ordered ------
# README bug 30. `add_field_qual.py` and `add_scope_owner.py` were both absent
# from rebuild.ps1 once, and the next rebuild silently dropped their columns with
# no error anywhere. `_q_pipeline_audit.py` derives the expected set from the SQL
# in build/*.py (not from a hand-copied list) and checks the order.
_aud = os.path.join(ROOT, 'build', '_q_pipeline_audit.py')
if os.path.exists(_aud):
    _r = subprocess.run([sys.executable, _aud], capture_output=True, text=True)
    for _l in _r.stdout.strip().splitlines():
        print('  %s' % _l)
    if _r.returncode != 0:
        ok = False
else:
    print('FAIL build/_q_pipeline_audit.py is missing -- README bug 30 cites it')
    ok = False

# --- the stamp must still match the rows --------------------------------------
# 2026-12-11: a partial table rebuild (extract_nml_vars.py alone) left the DB with
# 11 new rows and a STALE stamp, and this gate still said POSTCHECK OK. `jq.py`
# only warns in that case, so an agent reading `--json` would never see it. Run
# the verifier instead of trusting the presence of build_meta.
_st = os.path.join(ROOT, 'build', 'verify_stamp.py')
if os.path.exists(_st):
    _r = subprocess.run([sys.executable, _st], capture_output=True, text=True)
    for _l in _r.stdout.strip().splitlines()[:6]:
        print('  %s' % _l)
    if _r.returncode != 0:
        print('FAIL the index was modified after it was stamped -- re-run '
              'build/stamp_index.py (last step of rebuild.ps1)'); ok = False
else:
    print('FAIL build/verify_stamp.py is missing -- README bug 32 cites it')
    ok = False

print('POSTCHECK', 'OK' if ok else 'FAILED')
sys.exit(0 if ok else 1)