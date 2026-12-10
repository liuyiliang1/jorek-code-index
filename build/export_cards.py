"""Export agent-readable cards from jorek.db.

Design goal (per user brief): the output must let an LLM *read* JOREK efficiently.
Raw rows (17k call edges) are useless to an agent; what it needs is one compact
record per procedure/module that answers "what is this, where is it, what does it
touch, who calls it". One JSON object per line => grep-able, head/tail-able, and
importable without a sqlite client.

Outputs (all under jsonl/):
  cards_procs.jsonl    one card per subroutine/function/program
  cards_modules.jsonl  one card per module
  cards_files.jsonl    one card per source file
  edges_calls.jsonl    caller -> callee edges with resolved locations (for path queries)
  edges_uses.jsonl     module dependency edges
  FACTS.md             build stats + the handful of numbers an agent should trust
"""
import sqlite3, json, os, sys, io, collections

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

DB = sys.argv[1] if len(sys.argv) > 1 else r'K:\JOREK_code_data\db\jorek.db'
OUT = sys.argv[2] if len(sys.argv) > 2 else r'K:\JOREK_code_data\jsonl'
os.makedirs(OUT, exist_ok=True)

db = sqlite3.connect(DB)
db.row_factory = sqlite3.Row

# ---------------------------------------------------------------- lookups
sym_by_id = {}
by_id_file = {}
for r in db.execute("SELECT id,name,kind,scope,file,line,args,result,guard,doc FROM symbols"):
    sym_by_id[r['id']] = dict(r)

# calls grouped by caller
calls_out = collections.defaultdict(list)     # (file, caller) -> list
for r in db.execute("""SELECT c.caller, c.caller_file, c.line, c.callee, c.how, c.resolved_id,
                              s.file tfile, s.line tline, s.kind tkind
                       FROM calls c LEFT JOIN symbols s ON s.id=c.resolved_id"""):
    calls_out[(r['caller_file'], r['caller'])].append({
        'line': r['line'], 'callee': r['callee'], 'how': r['how'],
        'at': (f"{r['tfile']}:{r['tline']}" if r['tfile'] else None),
        'kind': r['tkind'],
    })

# called_by: incoming edges
callers_of = collections.defaultdict(list)
for r in db.execute("""SELECT s.file tfile, s.name tname, c.caller_file, c.caller, c.line
                       FROM calls c JOIN symbols s ON s.id=c.resolved_id"""):
    callers_of[(r['tfile'], r['tname'])].append(
        f"{r['caller_file']}:{r['caller']}:{r['line']}")

# uses per file
uses_by_file = collections.defaultdict(list)
for r in db.execute("SELECT file,module,only_list FROM uses"):
    uses_by_file[r['file']].append(r['module'] + (f" (only: {r['only_list'][:80]})" if r['only_list'] else ''))

# module membership: which symbols live in a module
syms_by_mod = collections.defaultdict(list)
for s in sym_by_id.values():
    if s['kind'] in ('subroutine', 'function', 'type'):
        syms_by_mod[s['scope']].append(s['name'])

# per-file info
files_info = {r['path']: dict(r) for r in db.execute(
    "SELECT path,dir,name,model,lines,bytes,modules,header_doc,reach_depth,chg FROM files")}

# params / namelists per scope for cards
params_by_file = collections.defaultdict(list)
for r in db.execute("SELECT name,value,file,line FROM params"):
    params_by_file[r['file']].append({'n': r['name'], 'v': r['value'], 'at': f"{r['file']}:{r['line']}"})
nml_by_file = collections.defaultdict(list)
for r in db.execute("SELECT grp,vars,file,line FROM namelist_groups"):
    nml_by_file[r['file']].append({'grp': r['grp'], 'vars': r['vars'][:300], 'at': f"{r['file']}:{r['line']}"})

# ---------------------------------------------------------------- cards
def w(path, objs):
    with open(path, 'w', encoding='utf-8', newline='\n') as fh:
        for o in objs:
            fh.write(json.dumps(o, ensure_ascii=False) + '\n')

n_proc = n_mod = 0

proc_cards = []
for s in sym_by_id.values():
    if s['kind'] not in ('subroutine', 'function', 'program'):
        continue
    key = (s['file'], s['name'])
    cc = calls_out.get(key, [])
    # keep only resolved, non-MPI calls in the card: the agent wants the real chain
    real = [c for c in cc if c['at']]
    proc_cards.append({
        'name': s['name'], 'kind': s['kind'], 'scope': s['scope'] or '(file)',
        'at': f"{s['file']}:{s['line']}",
        'args': s['args'][:200], 'result': s['result'],
        'guard': s['guard'],
        'doc': (s['doc'] or '')[:400],
        'calls': [f"{c['callee']}->{c['at']}" for c in real][:60],
        'n_calls': len(real), 'n_unresolved': len(cc) - len(real),
        'called_by': callers_of.get(key, [])[:25],
        'n_called_by': len(callers_of.get(key, [])),
        'uses': [u.split(' ')[0] for u in uses_by_file.get(s['file'], [])][:20],
    })
    n_proc += 1
proc_cards.sort(key=lambda c: (-c['n_called_by'], c['at']))
w(os.path.join(OUT, 'cards_procs.jsonl'), proc_cards)

mod_cards = []
for r in db.execute("SELECT name,file,line,doc,guard,n_syms FROM modules"):
    mod_cards.append({
        'module': r['name'], 'at': f"{r['file']}:{r['line']}",
        'doc': (r['doc'] or '')[:400],
        'n_symbols': r['n_syms'],
        'members': syms_by_mod.get(r['name'], [])[:40],
        'guard': r['guard'],
        'imported_by_files': db.execute(
            "SELECT COUNT(DISTINCT file) FROM uses WHERE lower(module)=lower(?)", (r['name'],)
        ).fetchone()[0],
    })
    n_mod += 1
mod_cards.sort(key=lambda c: -c['imported_by_files'])
w(os.path.join(OUT, 'cards_modules.jsonl'), mod_cards)

file_cards = []
for p, f in files_info.items():
    file_cards.append({
        'path': p, 'dir': f['dir'], 'lines': f['lines'], 'model': f['model'],
        'modules': f['modules'], 'reach_depth': f['reach_depth'],
        'changed_vs_develop': f['chg'] or '',
        'header': (f['header_doc'] or '')[:400],
        'uses': [u.split(' ')[0] for u in uses_by_file.get(p, [])],
        'procs_defined': [s['name'] for s in sym_by_id.values() if s['file'] == p and
                          s['kind'] in ('subroutine', 'function', 'program')][:30],
        'params': params_by_file.get(p, [])[:20],
        'namelists': nml_by_file.get(p, [])[:10],
    })
file_cards.sort(key=lambda c: c['path'])
w(os.path.join(OUT, 'cards_files.jsonl'), file_cards)

edge_calls = []
for r in db.execute("""SELECT c.caller_file, c.caller, c.line, c.callee, c.how, c.resolved_id,
                              s.file tfile, s.line tline
                       FROM calls c LEFT JOIN symbols s ON s.id=c.resolved_id
                       WHERE c.resolved_id IS NOT NULL"""):
    edge_calls.append({'from': f"{r['caller_file']}:{r['caller']}", 'at': r['line'],
                       'to': f"{r['tfile']}:{r['tline']}", 'call': r['callee'], 'how': r['how']})
w(os.path.join(OUT, 'edges_calls.jsonl'), edge_calls)

mod_file = {}
for r in db.execute("SELECT name,file FROM modules"):
    mod_file[r['name'].lower()] = r['file']
edge_uses = []
for r in db.execute("SELECT file,module,only_list FROM uses"):
    tgt = mod_file.get(r['module'].lower())
    if tgt and tgt != r['file']:
        edge_uses.append({'from': r['file'], 'to': tgt, 'module': r['module'],
                          'only': (r['only_list'] or '')[:100]})
w(os.path.join(OUT, 'edges_uses.jsonl'), edge_uses)

# ---------------------------------------------------------------- FACTS.md
st = dict(
    files=db.execute("SELECT COUNT(*) FROM files").fetchone()[0],
    lines=db.execute("SELECT COALESCE(SUM(lines),0) FROM files").fetchone()[0],
    modules=len(mod_cards), procs=n_proc,
    call_edges=db.execute("SELECT COUNT(*) FROM calls").fetchone()[0],
    resolved=db.execute("SELECT COUNT(*) FROM calls WHERE resolved_id IS NOT NULL").fetchone()[0],
    unresolved=db.execute("SELECT COUNT(*) FROM calls WHERE how='unresolved'").fetchone()[0],
    external=db.execute("SELECT COUNT(*) FROM calls WHERE how='external'").fetchone()[0],
    entries=db.execute("SELECT COUNT(*) FROM entries").fetchone()[0],
    changed=db.execute("SELECT COUNT(*) FROM files WHERE chg<>''").fetchone()[0],
)
# fan-in must come from the calls table, not from symbols.called_by: interface
# dispatch used to credit the first candidate of each member name, so with 21 model
# copies sharing those names `interp_RZ_0` reported 408 callers and had 0 call sites.
# ★ 2026-12-10: aggregated per NAME from `name_calls` (the same table `jq.py hot`
# reads). Counting per symbol row made the generic's total vanish: a call written
# `call interp_RZ(...)` resolves to one member, so the row named `interp_RZ` showed
# 12 while the name-level count is 420 -- FACTS and `hot` disagreed on the same
# question. The representative file:line is the COMPILED definition when one exists
# (otherwise the first copy, flagged DEAD), so the table no longer points at a
# model copy that never reaches a binary.
top_names = db.execute("""SELECT nc.name, nc.n
                            FROM name_calls nc
                           WHERE nc.n > 30
                             AND EXISTS (SELECT 1 FROM symbols s
                                          WHERE lower(s.name)=nc.name
                                            AND s.kind IN ('subroutine','function','interface')
                                            AND s.file NOT LIKE 'tools/fruit/%'
                                            AND s.file NOT LIKE '%/tests/%'
                                            AND s.file <> 'tools/tr_module.f90')
                           ORDER BY nc.n DESC LIMIT 25""").fetchall()
top = []
for _nm, _n in top_names:
    cand = db.execute("""SELECT s.name, s.file, s.line, COALESCE(bf.compiled,0)
                           FROM symbols s LEFT JOIN build_files bf ON bf.path=s.file
                          WHERE lower(s.name)=? AND s.kind IN ('subroutine','function','interface')
                            AND s.file NOT LIKE 'tools/fruit/%' AND s.file NOT LIKE '%/tests/%'
                            AND s.file <> 'tools/tr_module.f90'
                          ORDER BY COALESCE(bf.compiled,0) DESC, s.file, s.line
                          LIMIT 1""", (_nm,)).fetchone()
    if cand:
        top.append((cand[0], cand[1], cand[2], _n, cand[3]))

# The branch head and the size of the changed-vs-develop list live in ONE place:
# the header of build/_sput_vs_develop.txt. Re-exporting after a new snapshot
# export must not require editing this file (it used to hardcode both).
_hdr = os.path.join(os.path.dirname(os.path.abspath(DB)), '..', 'build',
                    '_sput_vs_develop.txt')
_head = _base = 'unknown'
_nchg = 0
if os.path.exists(_hdr):
    with io.open(_hdr, encoding='utf-8') as _f:
        for _ln in _f:
            if _ln.startswith('===HEAD '):
                _head = _ln.split()[1][:9]
            elif _ln.startswith('===BASE '):
                _base = _ln.split()[1][:9]
            elif _ln.startswith('===COUNT '):
                _nchg = int(_ln.split()[1])
# The export directory is named after the SHORT sha of the branch head, and the
# short length is not derivable from the sha itself (bc53cc561 was 9 chars,
# 02e54861 is 8) -- read the directory that actually exists.
_srcdir = os.path.join(os.path.dirname(os.path.abspath(DB)), '..', 'source')
_srcs = sorted(d for d in os.listdir(_srcdir)
               if d.startswith('JOREK_sputoff_')
               and os.path.isdir(os.path.join(_srcdir, d)))
# Prefer the export that belongs to this branch head (the old snapshot stays on
# disk as an archive; alphabetical order would pick it because 'b' > '0').
_matching = [d for d in _srcs if _head[:8] in d]
_srcname = (_matching or _srcs or ['JOREK_sputoff_unknown'])[-1]

lines = ["# JOREK source index — FACTS", "",
         f"**Source tree** `K:\\JOREK_code_data\\source\\{_srcname}` = "
         f"branch `feature/sputtering_official_lyl` @ `{_head}` (github `liuyiliang1/develop_lyl`).", "",
         "| quantity | value |", "|---|---|",
         f"| Fortran files | {st['files']} |",
         f"| Fortran lines | {st['lines']:,} |",
         f"| modules | {st['modules']} |",
         f"| procedures (sub/function/program) | {st['procs']} |",
         f"| call sites | {st['call_edges']:,} |",
         f"| call sites resolved to a file:line | {st['resolved']:,} |",
         f"| call sites to external libs (MPI/HDF5/FFTW/MUMPS/...) | {st['external']:,} |",
         f"| call sites still unresolved | {st['unresolved']:,} |",
         f"| entry points (programs) | {st['entries']} |",
         f"| files changed vs `github/develop` (`{_head}` vs `{_base}`) | {st['changed']} indexed of {_nchg} in the diff |", "",
         "## Most-called procedures (fan-in)", "",
         "Counted per NAME from the `calls` table (`name_calls`), exactly like `jq.py hot`:",
         "unit-test framework (`tools/fruit/`), `*/tests/`, and the `tr_module` memory",
         "wrappers are excluded as noise. **A generic interface reports the calls WRITTEN",
         "against it**, which is why `interp_RZ` leads with 420 while its concrete members",
         "individually read far less -- the source says `call interp_RZ(...)` and Fortran",
         "picks the member. The `at` column is the compiled definition when one exists;",
         "otherwise it is the first copy and is marked `[dead copy]`.", "",
         "| procedure | at | call sites |", "|---|---|---|"]
for n, f, l, c, comp in top:
    dead = "" if comp else " `[dead copy]`"
    lines.append(f"| `{n}` | `{f}:{l}`{dead} | {c} |")
lines += ["", "## How to read this next", "",
          "See `README.md` in this folder: it lists the files, the exact query recipes,",
          "and the startup / time-loop / grid chain so you can jump straight in.", ""]
with open(os.path.join(OUT, '..', 'FACTS.md'), 'w', encoding='utf-8', newline='\n') as fh:
    fh.write('\n'.join(lines))

print(json.dumps({'cards_procs': len(proc_cards), 'cards_modules': len(mod_cards),
                  'cards_files': len(file_cards), 'edges_calls': len(edge_calls),
                  'edges_uses': len(edge_uses)}, indent=2))
