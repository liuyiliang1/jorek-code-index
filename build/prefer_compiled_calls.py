#!/usr/bin/env python
"""Re-resolve call edges onto the COMPILED copy of a same-named routine.

Why this exists
---------------
`build_index.py` resolves `call NAME(...)` to a single definition.  JOREK ships
21 model directories, each with its own copy of `boundary_conditions`,
`initial_conditions`, ... and only ONE of them is compiled for the active
MODEL.  The resolver's fallback order is

    same_scope -> same_file -> global_unique -> ambiguous:N (takes cands[0])

so when the name is *not* unique it hands the edge to whichever copy happens to
sort first.  For `boundary_conditions` that copy is `models/model001/`, and the
consequence is visible in the user-facing verbs:

    $ jq.py who boundary_conditions
    == boundary_conditions  (models/model001/mod_boundary_conditions.f90:24)
       1 resolved call sites from 1 files
         matrix/construct_matrix_mod.f90   (1) : construct_matrix:775

The only real call site in the tree is `matrix/construct_matrix_mod.f90:775`,
and the routine it actually reaches is `models/model600/mod_boundary_conditions.f90:26`
(the file `jq.py build boundary_conditions` marks [COMPILED]).  So `knife
boundary_conditions` ranked the LIVE routine third, labelled it `[model-copy]`
with `fan_in=0`, and pointed the reader at 20 dead siblings instead.

This pass runs after `extract_build.py` (which owns `build_files.compiled`)
and rewrites exactly those edges: target file not compiled + a same-name,
same-kind candidate IS compiled -> move the edge.  Everything else is left
alone, including genuinely ambiguous calls with no compiled candidate.

Idempotent: running it twice changes nothing the second time.
"""
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, 'db', 'jorek.db')


def main(dry=False):
    db = sqlite3.connect(DB)
    compiled = {p for (p,) in db.execute(
        "SELECT path FROM build_files WHERE compiled=1")}
    if not compiled:
        print('!! build_files has no compiled rows -- run extract_build.py first')
        return 1
    active = db.execute(
        "SELECT value FROM build_meta WHERE key='active_model'").fetchone()
    print('compiled files: %d      active MODEL: %s'
          % (len(compiled), active[0] if active else '?'))

    rows = db.execute(
        "SELECT c.rowid, c.callee, c.resolved_id, s.file, s.kind, c.caller_file "
        "FROM calls c JOIN symbols s ON s.id=c.resolved_id").fetchall()

    moved, cand_missing, no_compiled, deadcaller = 0, 0, 0, 0
    for rid, callee, sid, tfile, kind, caller_file in rows:
        if tfile in compiled:
            continue
        # A call INSIDE a dead model copy must stay pointed at that copy: re-homing
        # it would invent an edge that the compiled tree never takes (the dead
        # file is never reached, so neither is the edge).  Only re-home calls
        # made from compiled code.
        if caller_file not in compiled:
            deadcaller += 1
            continue
        # a same-named, same-kind definition that IS compiled
        alt = db.execute(
            "SELECT id FROM symbols WHERE lower(name)=lower(?) AND kind=? AND file<>? "
            "ORDER BY file", (callee, kind, tfile)).fetchall()
        pick = None
        for (aid,) in alt:
            af = db.execute("SELECT file FROM symbols WHERE id=?", (aid,)).fetchone()[0]
            if af in compiled:
                pick = aid
                break
        if pick is None:
            if alt:
                cand_missing += 1
            else:
                no_compiled += 1
            continue
        if not dry:
            db.execute("UPDATE calls SET resolved_id=?, how='compiled_copy' "
                       "WHERE rowid=?", (pick, rid))
        moved += 1

    if not dry:
        # fan_in / called_by are stored columns (build_index.py fills them right
        # after resolving); re-homing an edge without recomputing them leaves
        # `who` and `knife` still reporting fan_in=0 for the live routine.
        for sql in ('UPDATE symbols SET called_by=0',
                    'UPDATE symbols SET called_by=(SELECT COUNT(*) FROM calls '
                    'WHERE calls.resolved_id=symbols.id)',
                    'UPDATE symbols SET fan_in=(SELECT COUNT(*) FROM calls '
                    'WHERE calls.resolved_id=symbols.id)'):
            db.execute(sql)
        # name_calls is name-based and so is unaffected by re-homing; refresh it
        # anyway so the table can never disagree with the calls table.
        db.execute('DELETE FROM name_calls')
        db.execute('INSERT INTO name_calls SELECT lower(callee), COUNT(*), '
                   'COUNT(DISTINCT caller_file) FROM calls GROUP BY lower(callee)')
        db.commit()
        print('fan_in / called_by recomputed')
    print('edges moved onto the compiled copy: %d' % moved)
    print('left alone -- no compiled sibling exists : %d' % no_compiled)
    print('left alone -- siblings exist, none compiled: %d' % cand_missing)
    print('left alone -- the CALLER itself is a dead copy    : %d' % deadcaller)
    if dry:
        print('(dry run -- nothing written)')

    # spot-check the case that motivated this pass
    for (f,) in db.execute(
            "SELECT file FROM symbols WHERE lower(name)='boundary_conditions' "
            "AND kind='subroutine' AND file IN (SELECT path FROM build_files "
            "WHERE compiled=1)"):
        print('boundary_conditions compiled at: %s' % f)
    n = db.execute(
        "SELECT COUNT(*) FROM calls WHERE callee='boundary_conditions' "
        "AND resolved_id IS NOT NULL").fetchone()[0]
    how = db.execute(
        "SELECT how, COUNT(*) FROM calls WHERE callee='boundary_conditions' "
        "GROUP BY how").fetchall()
    print('boundary_conditions edges now: %d  %s' % (n, how))
    fi = db.execute(
        "SELECT file, fan_in FROM symbols WHERE lower(name)='boundary_conditions' "
        "AND kind='subroutine' AND file IN (SELECT path FROM build_files "
        "WHERE compiled=1)").fetchone()
    if fi:
        print('  -> fan_in of the compiled copy: %s' % (fi[1],))
    db.close()
    return 0


if __name__ == '__main__':
    sys.exit(main(dry='--dry-run' in sys.argv))
