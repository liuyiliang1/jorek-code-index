"""Mark var_uses rows whose name is really a DUMMY ARGUMENT, not the namelist knob.

Why: grid_upper_xpoint_wall.f90:1 takes `n_ext` as a dummy argument, so every
`n_ext` inside that routine is the local dummy, not the phys_module namelist
entry.  The scope check in scope_var_uses.py only asks "does this file `use`
the host module" -- which is true here -- so 96 sites for n_ext included bogus
ones from inside routines that shadow the name.

Recorded resolution: in_scope=0 + dummy_in=<routine>, so `jq.py use n_ext` can
say "and N of these are dummy arguments of routine X -- the value arrives from
the call site, not from the namelist".
"""
import os
import sqlite3
import re

DB = r'K:\JOREK_code_data\db\jorek.db'


def main():
    db = sqlite3.connect(DB)
    cols = [r[1] for r in db.execute('PRAGMA table_info(var_uses)')]
    if 'dummy_in' not in cols:
        db.execute('ALTER TABLE var_uses ADD COLUMN dummy_in TEXT')

    # routine line ranges, per file
    rows = db.execute("""SELECT file,name,line,args FROM symbols
                          WHERE kind IN ('subroutine','function')
                          ORDER BY file,line""").fetchall()
    per_file = {}
    for f, nm, ln, args in rows:
        per_file.setdefault(f, []).append((ln, nm, args or ''))
    ranges = {}
    for f, lst in per_file.items():
        lst.sort()
        out = []
        for i, (ln, nm, args) in enumerate(lst):
            end = lst[i + 1][0] - 1 if i + 1 < len(lst) else 10 ** 9
            out.append((ln, end, nm, args))
        ranges[f] = out

    dummyset = {}
    for f, lst in ranges.items():
        s = set()
        for _st, _en, nm, args in lst:
            for a in re.split(r',', args):
                a = a.strip().lower()
                a = re.sub(r'^\w+\s*::\s*', '', a)      # strip a type qualifier
                a = re.sub(r'\s*\(\s*.*$', '', a)        # strip dimensions
                if a and re.match(r'^[a-z_][a-z0-9_]*$', a):
                    s.add(a)
        dummyset[f] = s

    work = db.execute("""SELECT rowid,var,file,line FROM var_uses
                          WHERE in_scope=1""").fetchall()
    upd, marked = [], 0
    detail = {}
    for rid, var, f, ln in work:
        v = var.lower()
        if f not in dummyset or v not in dummyset[f]:
            continue
        # which routine encloses it?
        nm = None
        for st, en, name_, _a in ranges.get(f, ()):
            if st <= ln <= en:
                nm = name_
                break
        if nm is None:
            continue
        upd.append((nm, rid))
        marked += 1
        detail.setdefault((v, nm), 0)
        detail[(v, nm)] += 1

    db.executemany("UPDATE var_uses SET in_scope=0, dummy_in=? WHERE rowid=?", upd)
    db.commit()
    print('var_uses rows demoted to dummy-argument shadow:', marked)
    print()
    for var in ('n_ext', 'n_tht', 'n_flux', 'dpsi_outer'):
        live = db.execute("""SELECT COUNT(*) FROM var_uses
                              WHERE var=? AND in_scope=1""", (var,)).fetchone()[0]
        dum = db.execute("""SELECT COUNT(*) FROM var_uses
                             WHERE var=? AND in_scope=0""", (var,)).fetchone()[0]
        print('  %-14s in-scope %-6d shadowed %d' % (var, live, dum))
    print()
    print('--- top shadowed (var, routine) pairs ---')
    for (v, nm), n in sorted(detail.items(), key=lambda x: -x[1])[:12]:
        print('  %-22s %-34s %d' % (v, nm, n))


if __name__ == '__main__':
    main()
