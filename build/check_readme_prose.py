"""Check the README numbers that live in PROSE, not in the synced block.

`sync_readme_numbers.py` owns the block between BEGIN/END. Everything else a
reader is told to trust is hand-written: "212 of 1,114 component names are owned
by more than one type", "for `q` only 289 of 500 rows are real `obj%q`", the
largest types in §4. Those went stale silently when the components table was
fixed (the prose still said 169 of 862), because no gate looked at them.

This re-derives them from the DB and FAILS when the prose disagrees. It does not
rewrite anything: a wrong number here is a wrong CLAIM, and the fix is to think
about the sentence, not to paste a new figure.
"""
import io
import os
import re
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, 'db', 'jorek.db')
# Overridable so the gate itself can be tested: a check that can never fail is
# worth nothing, and the only way to prove this one fails is to point it at a
# doctored copy of the README.
README = os.environ.get('JOREK_README_PROSE') or os.path.join(ROOT, 'README.md')

con = sqlite3.connect(DB)
readme = open(README, encoding='utf-8').read()


def truth():
    d = {}
    # ★★ Audit r13 defect 4: `components` holds data FIELDS and type-bound
    # procedure BINDINGS in one table. Counting both made the README sentence
    # "212 of 1,114 component names are owned by more than one type" describe a
    # set that mixes fields (`q`, `nsub`) with procedure names (`do`, `run`,
    # `copy_to`). The honest numbers are fields only: 986 distinct names,
    # 160 owned by more than one type. Restrict every component count here.
    d['names'] = con.execute(
        "SELECT COUNT(DISTINCT lower(name)) FROM components "
        "WHERE kind='field'").fetchone()[0]
    d['ulti'] = con.execute(
        """SELECT COUNT(*) FROM (SELECT lower(name) FROM components
           WHERE kind='field'
           GROUP BY lower(name) HAVING COUNT(DISTINCT type_name)>1)"""
    ).fetchone()[0]
    for key in ('q', 'nsub'):
        d[key + '_total'] = con.execute(
            'SELECT COUNT(*) FROM var_uses WHERE lower(var)=?', (key,)).fetchone()[0]
        d[key + '_field'] = con.execute(
            'SELECT COUNT(*) FROM var_uses WHERE lower(var)=? AND is_field=1',
            (key,)).fetchone()[0]
        d[key + '_owners'] = con.execute(
            "SELECT COUNT(DISTINCT type_name) FROM components "
            "WHERE lower(name)=? AND kind='field'",
            (key,)).fetchone()[0]
    return d


t = truth()
bad = []


def expect(pattern, actual, what, group=1):
    """The README must contain `pattern`; report when the hit's number is wrong.

    ★ Two regex traps here, both hit for real:
      (1) `re.S` is required — the sentences wrap across lines in the README
          (line 54 ends with "and the"), and a bare `.*` stops at the newline,
          so the first version reported "sentence not found" for three
          sentences that were right there.
      (2) the large numbers carry thousands separators ("1,114"), so `(\\d+)`
          alone never matches them — the count must be `([0-9,]+)`.
    """
    m = re.search(pattern, readme, re.S)
    if not m:
        bad.append('%s: sentence not found in README (pattern %r)' % (what, pattern))
        return None
    got = int(m.group(group).replace(',', ''))
    if got != actual:
        bad.append('%s: README says %d, DB says %d' % (what, got, actual))
    return m


# One sentence carries both numbers: "167 of 975 FIELD names are owned by more
# than one type". ★ The word went from `component` to `FIELD` when the
# components table was split into fields and procedure bindings (audit r13
# defect 4) -- the pattern must track the wording, or the check silently stops
# looking at the sentence it is supposed to guard.
m = expect(r'(\d+) of ([0-9,]+) (?:component|FIELD) names are owned by more than one type',
           t['ulti'], 'multi-owner count', group=1)
if m:
    if int(m.group(2).replace(',', '')) != t['names']:
        bad.append('distinct component names: README says %s, DB says %d'
                   % (m.group(2), t['names']))
expect(r'for `q` only (\d+) of', t['q_field'], 'q real obj%q rows')
# ★ `(\d+) rows` required a literal SPACE, but the sentence wraps:
#     ... for `q` only 289 of 500
#     rows are real `obj%q` ...
# so the regex skipped past the real number and captured something later in
# the file ("README says 5, DB says 500"). `\s+` is the correct separator.
expect(r'for `q` only .*? of (\d+)\s+rows', t['q_total'], 'q total rows')
expect(r'\(for `nsub`, (\d+) of (\d+)\)', t['nsub_field'], 'nsub real obj%nsub rows')
expect(r'`q` belongs to (\d+)', t['q_owners'], 'q owner count')

# ── The scale line and the ancestor-stack count (audit r13 found both stale) ──
t['lines'] = con.execute("SELECT SUM(lines) FROM files").fetchone()[0]
t['subr'] = con.execute(
    "SELECT COUNT(*) FROM symbols WHERE kind='subroutine'").fetchone()[0]
t['func'] = con.execute(
    "SELECT COUNT(*) FROM symbols WHERE kind='function'").fetchone()[0]
# ★ 2026-12-10 (audit r13): count ALL rows, not just in_scope. The README
# sentence (§0.B) describes the `inside if @NNN:` lines that `use` PRINTS,
# and `use` prints them for every row it shows -- including the "out of scope"
# block, which carries the same annotation. Filtering to in_scope=1 halved the
# number (25,623 -> 15,008) and made the check disagree with the sentence it
# is supposed to guard. The tool's own output is the right thing to measure.
t['anc'] = con.execute(
    "SELECT COUNT(*) FROM var_uses WHERE ancestor_gates IS NOT NULL").fetchone()[0]
t['files'] = con.execute('SELECT COUNT(*) FROM files').fetchone()[0]
# ★ `modules` is NOT in `symbols` (its kinds are function/interface/program/
# subroutine/type -- no module row at all), so counting from the DB gives 0 and
# the check reported "README says 448, DB says 0". The number is right; the
# source of truth is the source tree.
#
# ★★ 2026-12-10: the same pass now also re-derives the two preprocessor-guard
# tables (§4 = `#ifdef` only, §6c = any preprocessor mention, compiled dirs) and
# the file-extension split of the scale line. Both tables are hand-written prose
# and the audit found them mixed: §4 was right but undocumented, §6c had four
# stale counts AND was being read as if it used the same definition as §4. A
# gate that recomputes both, with the definition each one states, is the only
# way to keep them from drifting apart again.
_SRC = os.path.join(ROOT, 'source', 'JOREK_sputoff_02e54861')
_MOD = re.compile(r'^\s*module\s+\w+\s*$', re.I)
_PP = re.compile(r'^#\s*(if|elif|ifdef|ifndef)\b(.*)$', re.I)
_PP_KW = {'if', 'elif', 'ifdef', 'ifndef', 'defined', 'else', 'endif'}
t['mods'] = 0
t['n_f90'] = t['n_f'] = 0
_compiled = {r[0] for r in con.execute('SELECT path FROM build_files WHERE compiled=1')}
t['guards_ifdef'] = {}      # symbol -> #ifdef lines, whole tree
t['guards_any_c'] = {}      # symbol -> any preprocessor line, compiled dirs
_sym_any_tree, _sym_ifd_tree = set(), set()
for _dp, _dn, _fs in os.walk(_SRC):
    for _f in _fs:
        _low = _f.lower()
        if _low.endswith('.f90'):
            t['n_f90'] += 1
        elif _low.endswith('.f'):
            t['n_f'] += 1
        if not _low.endswith(('.f90', '.f')):
            continue
        _rel = os.path.relpath(os.path.join(_dp, _f), _SRC).replace(os.sep, '/')
        _is_c = _rel in _compiled
        try:
            _txt = io.open(os.path.join(_dp, _f), encoding='utf-8',
                           errors='replace').read()
        except OSError:
            continue
        for _ln in _txt.split('\n'):
            _s = _ln.strip()
            if _MOD.match(_s) and not _s.lower().startswith('module procedure'):
                t['mods'] += 1
            _m = _PP.match(_s.split('!')[0].strip())
            if not _m:
                continue
            _code = _m.group(2)
            if _m.group(1).lower() == 'ifdef':
                _mm = re.match(r'\s*(\w+)', _code)
                if _mm:
                    _sym_ifd_tree.add(_mm.group(1))
                    t['guards_ifdef'][_mm.group(1)] = \
                        t['guards_ifdef'].get(_mm.group(1), 0) + 1
            for _tok in re.findall(r'[A-Za-z_]\w*', _code):
                if _tok.lower() in _PP_KW:
                    continue
                _sym_any_tree.add(_tok)
                if _is_c:
                    t['guards_any_c'][_tok] = t['guards_any_c'].get(_tok, 0) + 1
t['guards_any_c_distinct'] = len(t['guards_any_c'])
t['guards_any_tree_distinct'] = len(_sym_any_tree)
t['build_compiled'] = con.execute(
    'SELECT COUNT(*) FROM build_files WHERE compiled=1').fetchone()[0]
t['build_dead_model'] = con.execute(
    "SELECT COUNT(*) FROM build_files WHERE compiled=0 AND path LIKE 'models/%'"
).fetchone()[0]
t['build_dead_other'] = con.execute(
    'SELECT COUNT(*) FROM build_files WHERE compiled=0').fetchone()[0] \
    - t['build_dead_model']
t['build_dead_util'] = con.execute(
    "SELECT COUNT(*) FROM build_files WHERE compiled=0 AND path LIKE 'util/%'"
).fetchone()[0]
t['build_dead_part'] = con.execute(
    "SELECT COUNT(*) FROM build_files WHERE compiled=0 AND path LIKE 'particles/%'"
).fetchone()[0]
t['m600_lines'] = con.execute(
    "SELECT COALESCE(SUM(lines),0) FROM files WHERE path LIKE 'models/model600/%'"
).fetchone()[0]
t['n_iface'] = con.execute(
    "SELECT COUNT(*) FROM symbols WHERE kind='interface'").fetchone()[0]
t['n_typerows'] = con.execute(
    "SELECT COUNT(*) FROM symbols WHERE kind='type'").fetchone()[0]
t['n_typenames'] = con.execute(
    "SELECT COUNT(DISTINCT lower(name)) FROM symbols WHERE kind='type'").fetchone()[0]
t['n_guarded'] = con.execute(
    "SELECT COUNT(*) FROM symbols WHERE guard IS NOT NULL AND guard<>''").fetchone()[0]
t['n_guarded_sub'] = con.execute(
    "SELECT COUNT(*) FROM symbols WHERE guard IS NOT NULL AND guard<>'' "
    "AND kind IN ('subroutine','function')").fetchone()[0] + con.execute(
    "SELECT COUNT(*) FROM symbols WHERE guard IS NOT NULL AND guard<>'' "
    "AND kind='type'").fetchone()[0]
t['n_syms'] = con.execute('SELECT COUNT(*) FROM symbols').fetchone()[0]
_mods_guarded = con.execute(
    "SELECT COUNT(*) FROM modules WHERE guard IS NOT NULL AND guard<>''").fetchone()[0]
t['n_guarded_mods'] = _mods_guarded
t['loc_rows'] = con.execute('SELECT COUNT(*) FROM locals_vars').fetchone()[0]
t['loc_arrays'] = con.execute(
    'SELECT COUNT(*) FROM locals_vars WHERE is_array=1').fetchone()[0]
expect(r'(\d+) Fortran files', t['files'], 'file count', group=1)
expect(r'([0-9,]+) lines', t['lines'], 'line count', group=1)
expect(r'(\d+) modules', t['mods'], 'module count', group=1)
expect(r'([0-9,]+) procedures', t['subr'] + t['func'], 'procedure count', group=1)
expect(r'~(\d+)k sites have these', t['anc'] // 1000 + (
    1 if t['anc'] % 1000 >= 500 else 0), 'ancestor site count (in k)')
# --- scale line: extension split, interfaces, type rows --------------------
_m = re.search(r'\((\d+) free-form `\.f90` \+ (\d+) fixed-form `\.f`', readme)
if not _m:
    bad.append('scale line: the "(751 free-form .f90 + 2 fixed-form .f)" clause is gone')
else:
    if int(_m.group(1)) != t['n_f90']:
        bad.append('.f90 count: README says %s, tree says %d' % (_m.group(1), t['n_f90']))
    if int(_m.group(2)) != t['n_f']:
        bad.append('.f count: README says %s, tree says %d' % (_m.group(2), t['n_f']))
expect(r'(\d+) programs, (\d+) interfaces', t['n_iface'], 'interface rows', group=2)
expect(r'and (\d+) derived-type declaration rows', t['n_typerows'], 'type rows')
expect(r'(\d+) distinct type names', t['n_typenames'], 'distinct type names')
# --- §4: #ifdef-only, whole tree -------------------------------------------
for _sym, _want in (('USE_FFTW', 131), ('WITH_TiTe', 83), ('fullmhd', 67),
                    ('WITH_Impurities', 40), ('USE_HDF5', 40)):
    _got = t['guards_ifdef'].get(_sym, 0)
    if _got != _want:
        bad.append('§4 #ifdef count for %s: README says %d, tree says %d'
                   % (_sym, _want, _got))
    _pat = r'\| `%s` \| (\d+) \|' % re.escape(_sym)
    expect(_pat, _got, '§4 table row for ' + _sym)
# --- §6c: any preprocessor mention, compiled dirs --------------------------
for _sym, _want in (('STELLARATOR_MODEL', 86), ('WITH_Impurities', 87),
                    ('WITH_TiTe', 83), ('fullmhd', 76), ('USE_HDF5', 41),
                    ('_OPENMP', 39), ('__GFORTRAN__', 33), ('JECCD', 27),
                    ('UNIT_TESTS', 24)):
    _got = t['guards_any_c'].get(_sym, 0)
    if _got != _want:
        bad.append('§6c any-form count for %s: README says %d, tree says %d'
                   % (_sym, _want, _got))
    _pat = r'`%s` (\d+)' % re.escape(_sym)
    expect(_pat, _got, '§6c table row for ' + _sym)
expect(r'\*\*(\d+) distinct symbols\*\* appear in the preprocessor',
       t['guards_any_c_distinct'], 'distinct guard symbols in compiled dirs')
expect(r'\(\*\*(\d+) tree-wide\*\*\)', t['guards_any_tree_distinct'],
       'distinct guard symbols tree-wide')
# --- §6c: guard column coverage -------------------------------------------
_m = re.search(r'\((\d+) of ([\d,]+) symbols,\s*(\d+) of (\d+) modules\)', readme)
if not _m:
    bad.append('§6c: the "(N of M symbols, N of M modules)" clause is gone')
else:
    if int(_m.group(1)) != t['n_guarded']:
        bad.append('guarded symbols: README says %s, DB says %d'
                   % (_m.group(1), t['n_guarded']))
    if int(_m.group(2).replace(',', '')) != t['n_syms']:
        bad.append('guarded-symbol denominator: README says %s, DB says %d'
                   % (_m.group(2), t['n_syms']))
    if int(_m.group(3)) != t['n_guarded_mods']:
        bad.append('guarded modules: README says %s, DB says %d'
                   % (_m.group(3), t['n_guarded_mods']))
    if int(_m.group(4)) != t['mods']:
        bad.append('guarded-module denominator: README says %s, tree says %d'
                   % (_m.group(4), t['mods']))
# --- §6a: build table ------------------------------------------------------
expect(r'directory -> object goes into the binary \| \*\*(\d+)\*\*',
       t['build_compiled'], 'compiled file count')
expect(r'only because of the selected model \| \*\*(\d+)\*\*',
       t['build_dead_model'], 'model-only dead files')
expect(r'dead for another reason \| (\d+)', t['build_dead_other'],
       'dead for another reason')
_m = re.search(r'`util/` \((\d+)\) and `particles/` \((\d+)\)', readme)
if not _m:
    bad.append('§6a: the "`util/` (N) and `particles/` (N)" clause is gone')
else:
    if int(_m.group(1)) != t['build_dead_util']:
        bad.append('dead util/ files: README says %s, DB says %d'
                   % (_m.group(1), t['build_dead_util']))
    if int(_m.group(2)) != t['build_dead_part']:
        bad.append('dead particles/ files: README says %s, DB says %d'
                   % (_m.group(2), t['build_dead_part']))
expect(r'model600` itself \| 9 files / ([\d,]+) lines', t['m600_lines'],
       'model600 lines')
# --- locals_vars veto table ------------------------------------------------
expect(r'`locals_vars` \(([\d,]+) rows, ([\d,]+) of them array',
       t['loc_rows'], 'locals_vars rows', group=1)
_m = re.search(r'`locals_vars` \(([\d,]+) rows, ([\d,]+) of them array', readme)
if _m and int(_m.group(2).replace(',', '')) != t['loc_arrays']:
    bad.append('locals_vars array rows: README says %s, DB says %d'
               % (_m.group(2), t['loc_arrays']))

# --- the regression-gate case count -----------------------------------------
# ★ 2026-12-12 (subagent audit, tauIC): the gate printed "45/45 cases" while
# this sentence still said 42 -- a stale number that no check owned, because
# `sync_readme_numbers.py` only covers the generated block. Derive it from
# `regress_all.py`'s CASES table (parsed, not hand-copied) so the two cannot
# drift again.
try:
    import ast
    _rg = io.open(os.path.join(ROOT, 'build', 'regress_all.py'),
                  encoding='utf-8').read()
    _n_cases = None
    for _node in ast.parse(_rg).body:
        if (isinstance(_node, ast.Assign)
                and getattr(_node.targets[0], 'id', '') == 'CASES'):
            _n_cases = len(_node.value.elts)
    if _n_cases is None:
        bad.append('regress_all.py: no CASES table to count')
    else:
        expect(r'\*\*(\d+) verb×argument cases\*\*', _n_cases,
               'regress_all CASES count')
except Exception as _e:                                  # noqa: BLE001
    bad.append('regress_all.py: could not parse CASES (%s)' % _e)

print('distinct component names : %d' % t['names'])
print('names owned by >1 type  : %d' % t['ulti'])
for key in ('q', 'nsub'):
    print('  %-5s %d/%d field rows, %d type(s)'
          % (key, t[key + '_field'], t[key + '_total'], t[key + '_owners']))
print()
if bad:
    print('PROSE NUMBERS OUT OF DATE (%d):' % len(bad))
    for b in bad:
        print('  ' + b)
    sys.exit(1)
print('README prose numbers agree with the DB')
con.close()
