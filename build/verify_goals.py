"""End-to-end check of everything goal-55517d04 claims, run after the rebuild.

Each check prints PASS/FAIL with the measured number, so a reader can see the
claim and the evidence side by side instead of trusting a summary line.
"""
import os, re, sqlite3, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, 'db', 'jorek.db')
PY = sys.executable
JQ = os.path.join(ROOT, 'jq.py')

fails = []

PROBE = {
    'find': ['flux_grid'], 'who': ['flux_grid'], 'nml': ['n_ext'],
    'use': ['n_ext'], 'knife': ['grid'], 'chain': ['flux_grid', 'grid_xpoint'],
    'mod': ['phys_module'], 'file': ['mod_flux_grid'], 'hot': ['3'],
    'entry': ['grid'], 'dead': [], 'changed': [], 'effective': ['n_ext'],
    'builddirs': [], 'call': ['flux_grid'], 'comp': ['rates'],
    'search': ['xpoint'], 'param': ['pi'],
}


def run(*args):
    r = subprocess.run([PY, '-X', 'utf8', JQ] + list(args),
                       capture_output=True, text=True, encoding='utf-8')
    return r.returncode, (r.stdout or '') + (r.stderr or '')


def check(name, ok, detail=''):
    print(('PASS  ' if ok else 'FAIL  ') + name)
    if detail:
        print('      ' + detail.replace('\n', '\n      '))
    if not ok:
        fails.append(name)


def verb_table():
    src = open(JQ, encoding='utf-8', errors='replace').read()
    m = re.search(r'VERBS\s*=\s*\{', src)
    if not m:
        return set()
    depth, i = 1, m.end()
    while i < len(src) and depth:
        if src[i] == '{':
            depth += 1
        elif src[i] == '}':
            depth -= 1
        i += 1
    return set(re.findall(r"'(\w+)'", src[m.end():i]))


con = sqlite3.connect(DB)

verbs = verb_table()
unstamped = []
for v in sorted(verbs):
    rc, out = run(v, *PROBE.get(v, []))
    if 'index:' not in out:
        unstamped.append('%s exit=%d %r' % (v, rc, out.split('\n')[0][:45]))
check('all %d verbs stamp the index' % len(verbs), not unstamped,
      '\n'.join(unstamped))

r = subprocess.run([PY, '-X', 'utf8',
                    os.path.join(ROOT, 'build', 'verify_stamp.py')],
                   capture_output=True, text=True, encoding='utf-8')
check('stamp verifies against the file', r.returncode == 0,
      '\n'.join(l for l in r.stdout.split('\n')
                if 'md5' in l.lower() or 'STAMP' in l))

nparams = con.execute('SELECT COUNT(*) FROM params').fetchone()[0]
check('params table populated (%d rows)' % nparams, nparams > 2000)
for key in ('pi', 'cos', 'n_tor'):
    rc, out = run('param', key)
    check('  param %s' % key, rc == 0, 'exit=%d' % rc)

cols = [c[1] for c in con.execute('PRAGMA table_info(var_uses)')]
nfield = con.execute('SELECT COUNT(*) FROM var_uses WHERE is_field=1').fetchone()[0]
check('is_field/field_owner/qual survived the rebuild',
      all(c in cols for c in ('is_field', 'field_owner', 'qual')) and nfield > 30000,
      'present=%s is_field=%d' %
      ([c for c in ('is_field', 'field_owner', 'qual') if c in cols], nfield))

ncomp = con.execute('SELECT COUNT(*) FROM components').fetchone()[0]
# ★ NOT `decl LIKE '%dimension%'` alone. Measured 2026-12-10: the `(:)` shape is
# kept in the decl text (`real*8, dimension(:), allocatable`) only when it was
# written that way; `real*8 :: a(:)` and `real*8, allocatable :: a(:)` keep the
# shape in the NAME column instead.
#
# ★ 2026-12-10 (audit r13): this comment used to say "228 array fields exist in
# derived-type bodies, and 227 are in the table". Both numbers were wrong --
# an independent recount of the source through `extract_components.parse_file`
# gives 394 array rows / 389 distinct (type,name) / 331 distinct array names.
# The old 228 came from a def that could not be reproduced. Assert the REAL
# number with real headroom instead of a 200 floor that a wrong table would pass.
narr = sum(1 for _ in con.execute(
    "SELECT 1 FROM components WHERE name LIKE '%(%' OR decl LIKE '%dimension%'"
))
check('components cover array fields (source recount: 394)',
      ncomp >= 1500 and narr >= 380,
      '%d rows, %d shaped' % (ncomp, narr))
for name in ('rates', 'puff_ctrl', 'val_Z', 'times'):
    n = con.execute('SELECT COUNT(*) FROM components WHERE lower(name)=?',
                    (name.lower(),)).fetchone()[0]
    check('  comp %s (%d)' % (name, n), n >= 1)
ulti = con.execute("""SELECT COUNT(*) FROM (SELECT name FROM components
                      GROUP BY lower(name) HAVING COUNT(DISTINCT type_name)>1)"""
                   ).fetchone()[0]
check('multi-owner names exist (%d)' % ulti, ulti > 100)

rc, out = run('use', 'rates')
check('use names the declaring type', 'declared by' in out,
      '\n'.join(l for l in out.split('\n') if 'declared by' in l)[:200])

gate_pipe = con.execute("SELECT COUNT(*) FROM var_uses WHERE gate LIKE '% | %'"
                        ).fetchone()[0]
anc = con.execute("""SELECT COUNT(*) FROM var_uses
                     WHERE ancestor_gates IS NOT NULL AND ancestor_gates NOT IN ('','[]')"""
                  ).fetchone()[0]
check('gate stores ONE condition, ancestors in JSON',
      gate_pipe == 0 and anc > 10000,
      'pipes=%d (must be 0), ancestor stacks=%d' % (gate_pipe, anc))

rc1, o1 = run('knife', 'grid wall')
rc2, _ = run('knife', 'grid zzzznotaroutine')
check('knife multi-word is AND', rc1 == 0 and rc2 == 1,
      'two words exit %d, impossible pair exit %d' % (rc1, rc2))
check('knife reports fan-in', 'callers=' in o1,
      '\n'.join(l.strip() for l in o1.split('\n') if 'callers=' in l)[:220])

bad = []
MISS = [('find', 'zzzznotathing'), ('who', 'zzzznotathing'),
        ('nml', 'zzzznotathing'), ('use', 'zzzznotathing'),
        ('knife', 'zzzznotathing'), ('param', 'zzzznotathing'),
        ('search', 'zzzznotathing'), ('comp', 'zzzznotathing'),
        ('mod', 'zzzznotathing'), ('file', 'zzzznotathing'),
        ('effective', 'zzzznotathing')]
for v, a in MISS:
    rc, _ = run(v, a)
    if rc != 1:
        bad.append('%s->%d' % (v, rc))
check('every miss exits 1 (%d verbs)' % len(MISS), not bad,
      'violations: %s' % (bad or 'none'))

print()
print('=' * 64)
print('ALL CHECKS PASS' if not fails else 'FAILURES: ' + ' | '.join(fails))
con.close()
sys.exit(0 if not fails else 1)
