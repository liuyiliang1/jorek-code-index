"""Index type-bound procedure bindings so the main loop stops looking dead.

`procedure :: do => do_jorek_timestep` (core/mod_jorek_timestepping.f90:66) is
the ONLY way into `do_jorek_timestep` (:264) -- and that routine is the time
loop the production `kinetic_main` binary actually runs. The call sites are
written `call wall_act_groups(i)%do(sim,.false.)` etc., so the parser records a
callee literally named `do`, never the implementation. Result: `jq.py who
do_jorek_timestep` returns **0 call sites**, which reads as dead code.

That is the worst class of error this index can produce: a confident zero on the
main loop. This script builds the missing edge:

    type_bindings(type, binding, impl, file, line)

and records, for every `%name(...)` / `%name` call site, which binding it hits,
so `who` can report "reached via type-bound binding `do` from N sites".
"""
import os
import re
import sqlite3

DB = r'K:\JOREK_code_data\db\jorek.db'
SRC = r'K:\JOREK_code_data\source\JOREK_sputoff_bc53cc561'

# ★ `procedure, public, pass(sim) :: initialize` -- attributes sit BETWEEN
# `procedure` and `::`. The old pattern allowed only a parenthesised list, so
# every binding that spelled out its attributes was silently dropped:
# `type_bindings` held 52 rows for 83 `procedure ::` lines in the tree, and
# `who initialize` could not see the four bindings that actually exist.
# Tolerate any attribute run, and tolerate a trailing `!< doc` comment.
_ATTRS = r'(?:\s*(?:\([^)]*\)|[^:!]*?))'
RE_PROC_DEF = re.compile(r'\s*procedure' + _ATTRS + r'::\s*(\w+)\s*=>\s*(\w+)', re.I)
RE_PROC_DECL = re.compile(r'\s*procedure' + _ATTRS + r'::\s*(\w+)\s*$', re.I)
RE_TYPE_OPEN = re.compile(r'\s*type\s*(?:,\s*[^:]*)?::\s*(\w+)', re.I)
RE_TYPE_EXT = re.compile(r'\s*type\s*,?\s*extends\s*\(\s*(\w+)\s*\)\s*::\s*(\w+)', re.I)
RE_TYPE_END = re.compile(r'\s*end\s*type', re.I)
# instance call: `recv%name(` -- capture BOTH the receiver and the binding name.
# ⚠ The receiver matters: `%do(` appears on objects of ~19 different types in
# this tree, and without knowing which object it is, `who do_jorek_timestep`
# listed kinetic_main:306 (a `wall_act_group`) as a caller of the TIME LOOP.
RE_INST_CALL = re.compile(r'(\w+)\s*(?:\([^()]*\))?\s*%\s*(\w+)\s*\(', re.I)
# `type(foo), dimension(:), allocatable :: bar` -- a receiver declaration.
# locals_vars does NOT carry these (it only recorded 39 of kinetic_main's local
# declarations, none of the derived-type ones), so scan the raw lines here.
# ⚠ `dimension(:)` holds a COLON, so an attribute run must be allowed to contain
# anything (a comment has already been stripped by the caller). Two earlier
# attempts used `[^:]*` / `[^:()]`-based runs and dropped EVERY array receiver.
RE_DECL = re.compile(
    r'\s*(?:type|class)\s*\(\s*(\w+)\s*\)\s*(.*?)::\s*(\w+)', re.I)


def main():
    db = sqlite3.connect(DB)
    db.executescript("""
        DROP TABLE IF EXISTS type_bindings;
        CREATE TABLE type_bindings(type TEXT, binding TEXT, impl TEXT,
                                   file TEXT, line INT);
        CREATE INDEX i_tb_impl ON type_bindings(impl);
        CREATE INDEX i_tb_bind ON type_bindings(binding);
        DROP TABLE IF EXISTS tb_calls;
        CREATE TABLE tb_calls(file TEXT, line INT, binding TEXT, scope TEXT,
                              recv TEXT, obj_type TEXT);
        CREATE INDEX i_tbc ON tb_calls(binding);
    """)

    bindings = []
    tb_calls = []
    proc_of = {}
    for name, f, ln in db.execute(
            "SELECT name,file,line FROM symbols WHERE kind IN "
            "('subroutine','function','program')").fetchall():
        proc_of.setdefault(f, []).append((ln, name))
    for f in proc_of:
        proc_of[f].sort()

    def owner(rel, line):
        lst = proc_of.get(rel)
        if not lst:
            return ''
        best = ''
        for start, name in lst:
            if start <= line:
                best = name
            else:
                break
        return best

    for dirpath, _d, names in os.walk(SRC):
        for nm in names:
            if not nm.lower().endswith(('.f90', '.f')):
                continue
            p = os.path.join(dirpath, nm)
            rel = os.path.relpath(p, SRC).replace(os.sep, '/')
            try:
                raw = open(p, encoding='utf-8', errors='replace').read().split('\n')
            except OSError:
                continue
            cur_type = None
            in_type = False
            # Receiver -> declared derived type, scanned over the WHOLE file
            # first (a declaration may follow its first use in the source order,
            # and module-level objects live above the first executable line).
            var_ty = {}
            for _ln in raw:
                _s = _ln
                if '!' in _s:
                    _s = _s.split('!', 1)[0]
                md = RE_DECL.match(_s)
                if md:
                    # group2 is the attribute run, group3 is the declared NAME
                    var_ty.setdefault(md.group(3).lower(), md.group(1))
            for i, line in enumerate(raw, 1):
                s = line.strip()
                if not s or s.startswith('!'):
                    continue
                # `procedure, public :: initialize !< Initialize direction
                # numbers` -- the doc comment defeated the anchored `$`.
                if '!' in s:
                    s = s.split('!', 1)[0].rstrip()
                mt = RE_TYPE_EXT.match(s)
                if mt:
                    cur_type, in_type = mt.group(2), True
                    continue
                mt2 = RE_TYPE_OPEN.match(s)
                if mt2 and not s.lower().startswith('type ('):
                    cur_type, in_type = mt2.group(1), True
                    continue
                if RE_TYPE_END.match(s):
                    cur_type, in_type = None, False
                    continue
                if in_type:
                    m = RE_PROC_DEF.match(s)
                    if m:
                        bindings.append((cur_type, m.group(1), m.group(2), rel, i))
                        continue
                    m2 = RE_PROC_DECL.match(s)
                    if m2:
                        # `procedure :: name` -- the impl has the same name
                        bindings.append((cur_type, m2.group(1), m2.group(1), rel, i))
                    continue
                # any instance call in executable code: obj%binding(
                # Record the RECEIVER too, and resolve it against type(...)
                # declarations in the same file. Without the type, every `%do(`
                # in the tree looked like a call into `do_jorek_timestep`.
                for mb in RE_INST_CALL.finditer(line):
                    recv = mb.group(1)
                    tb_calls.append((rel, i, mb.group(2).lower(), owner(rel, i),
                                     recv.lower(), var_ty.get(recv.lower(), '')))
            # `var_ty` is filled per file, BEFORE the statement loop, so a
            # declaration after the call site still resolves.

    db.executemany("INSERT INTO type_bindings VALUES (?,?,?,?,?)", bindings)
    db.executemany("INSERT INTO tb_calls VALUES (?,?,?,?,?,?)", tb_calls)
    db.commit()

    print('type_bindings :', len(bindings))
    print('tb_calls      :', len(tb_calls))
    print()
    print('--- how do_jorek_timestep is reached ---')
    for r in db.execute("""SELECT type,binding,impl,file,line FROM type_bindings
                           WHERE impl='do_jorek_timestep'"""):
        print('   %s :: %s => %s   (%s:%d)' % r)
    n = db.execute("SELECT COUNT(*) FROM tb_calls WHERE binding='do'").fetchone()[0]
    print('   `%%do(...)` call sites:', n)
    for r in db.execute("""SELECT file,line,scope FROM tb_calls
                           WHERE binding='do' LIMIT 6"""):
        print('      %s:%d  in %s' % r)
    print()
    print('--- top bindings ---')
    for r in db.execute("""SELECT binding,COUNT(*) FROM tb_calls
                           GROUP BY binding ORDER BY 2 DESC LIMIT 10"""):
        print('   %-28s %d' % r)


if __name__ == '__main__':
    main()
