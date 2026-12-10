"""Stop counting same-name locals from unrelated programs as uses of a key.

`r2-param` found the concrete damage:

    communication/eqdsk2jorek.f90:398   n_ext = n_psi + n_sol   <- program eqdsk's
                                                                    own variable
    diagnostics/export_helena.f90:187   n_flux = 201            <- export_helena's
    tools/generate_input_files_for_SOFT.f90:47  n_flux = 100

None of those files `use phys_module`, so none of them touches the namelist key.
Yet `jq.py use n_ext` reported them and drove `used at : 119 sites`, and `n_flux`
showed "20 assign" of which most were somebody else's scratch variable. A
stranger reading that concludes the parameter is reassigned in 20 places.

The fix is a scope test, not a heuristic: a file can only be talking about the
namelist variable if it imports the module that hosts it, or is itself that
module. `symbols` gives the host module of every namelist key; `uses` gives the
`use <module>` statements per file.
"""
import sqlite3
import re

DB = r'K:\JOREK_code_data\db\jorek.db'


def main():
    db = sqlite3.connect(DB)

    # Where does each name live? Two sources:
    #   nml_vars -> namelist keys, hosted by the module of the declaring file
    #   params   -> `integer, parameter ::` constants (added 2026-12-10), whose
    #               own `scope` column already names the module.
    # ★ Without the params source, constants such as n_tor/grid_to_wall were
    # lumped in with "same-named locals": `param n_tor` reported 1751 lines but
    # `use n_tor` only 1044, and the gap held the real consumers
    # (communication/broadcast_nodes.f90 reaches n_tor through
    # mod_parameters -> mod_settings).
    host = {}                      # var -> set(modules)
    for var, f in db.execute("SELECT DISTINCT var,file FROM nml_vars").fetchall():
        for (mod,) in db.execute("""SELECT name FROM modules
                                    WHERE file=? AND name IS NOT NULL""",
                                 (f,)).fetchall():
            host.setdefault(var.lower(), set()).add(mod.lower())
    # ★★★ Audit r14 defect 0 (the most damaging one): `setdefault` is not a
    # fallback here, because the nml_vars pass runs FIRST and only fills `host`
    # when the declaring file IS a module. A namelist key declared in
    # `models/model600/initialise_parameters.f90` -- which is NOT a module --
    # leaves `host[key]` EMPTY, so the params pass then adds whatever same-named
    # `parameter` constant exists. For `z_end` those are three MPI TEST helpers
    # (core/tests/mod_grid_generation_mpi_test.f90,
    #  diagnostics/tests/mod_find_limiter_psi_minmax_mpi_test.f90,
    #  grids/tests/mod_neighbours_mpi_test.f90), so
    #     host['z_end'] = {those three test modules}
    # and the `or {physm}` fallback in in_scope() never fires. Every real
    # consumer (core/mod_initial_grid.f90:50/54/59, broadcast_phys.f90:486/:1522)
    # was then labelled "out of scope", and `jq.py effective z_end` printed
    #     INERT by absence: ... Setting it changes nothing -- nothing consumes it.
    # about the key that sets the upper Z bound of the rectangular grid.
    # 24 of 784 keys collide with a `parameter` name; 8 lost EVERY in-scope site.
    #
    # Fix: a name that IS a namelist key gets its host from nml_vars ONLY. If
    # nml_vars yields nothing (the declaring file is not a module, e.g.
    # models/model600/initialise_parameters.f90), it falls through to the
    # `or {physm}` branch in in_scope() -- which is exactly where those keys live.
    # params may only host names that are NOT namelist keys (`n_tor`,
    # `grid_to_wall`, the `n_*_max` caps). A `parameter` constant that merely
    # shares a spelling with a namelist key can never consume that key, so it
    # must never decide the key's scope.
    nmlkeys = {v.lower() for (v,) in db.execute(
        "SELECT DISTINCT var FROM nml_vars").fetchall()}
    for var, sc in db.execute("SELECT DISTINCT name,scope FROM params "
                              "WHERE scope IS NOT NULL AND scope<>''"):
        v = var.lower()
        if v in nmlkeys:
            continue                     # namelist key: nml_vars owns the host
        if not host.get(v):
            host[v] = {sc.lower()}
    # phys_module hosts the overwhelming majority; make that explicit because
    # many declaring files are models/modelXXX/initialise_parameters.f90 which
    # are NOT modules -- the variable itself lives in phys_module.
    for (mod,) in db.execute("SELECT name FROM modules WHERE lower(name)='phys_module'"):
        physm = mod.lower()
    else:
        physm = 'phys_module'
    print('phys_module host:', physm)
    unhosted = [v for v in host if not host[v]]
    print('keys with no module host (inherit phys_module):', len(unhosted))

    imports = {}                   # file -> set(module)
    for f, mod in db.execute("SELECT file,module FROM uses").fetchall():
        if mod:
            imports.setdefault(f, set()).add(mod.lower())
    # A `use phys_module, only: a, b` does NOT import every key in the module.
    # Judging scope by "this file imports the module" alone pulled in files whose
    # only-lists do not name the key at all (grid_xpoint_wall.f90 imports
    # n_limiter/R_limiter/... but not n_ext), so a genuine local shadow got
    # counted as a namelist read. `only_list` holds the exact text, so parse it.
    only_names = {}                # (file, module) -> set(imported names) or None
    for f, mod, only in db.execute(
            "SELECT file,module,only_list FROM uses").fetchall():
        if not mod:
            continue
        m = mod.lower()
        if not only or not only.strip():
            only_names.setdefault((f, m), set()).add(None)   # bare use: everything
        else:
            for nm in re.findall(r'[A-Za-z_]\w*', only):
                if nm.lower() != 'only':
                    only_names.setdefault((f, m), set()).add(nm.lower())
    print('files with recorded `use` statements:', len(imports))

    # module -> set(modules it uses)   (for the transitive-scope BFS below)
    file_of_module = {}
    for (nm, fl) in db.execute("SELECT name,file FROM modules WHERE name IS NOT NULL"):
        file_of_module[nm.lower()] = fl
    mod_uses = {}
    for fl, mod in db.execute("SELECT file,module FROM uses").fetchall():
        if not mod:
            continue
        for (mn,) in db.execute("SELECT name FROM modules WHERE file=?", (fl,)):
            if mn:
                mod_uses.setdefault(mn.lower(), set()).add(mod.lower())

    def in_scope(f, var):
        mods = host.get(var) or {physm}
        if f.lower().endswith(('.f90', '.f')) and f in host_files:
            return True            # the declaring file itself
        # ★ Direct import.
        im = imports.get(f, set())
        cands = im & mods
        if cands:
            for m in cands:
                names = only_names.get((f, m))
                if names is None or None in names:
                    return True    # bare `use <m>` imports the whole module
                if var in names:
                    return True
        # ★ 2026-12-10: Fortran `use` is TRANSITIVE and the previous version
        # only looked one hop, so it classified genuine consumers as
        # "same-named locals". Measured on `n_tor` (a compile-time constant in
        # mod_settings.f90, not a namelist key): `use` reported 1044 sites while
        # `param` found 1751 lines, and the 326-line gap contained
        # communication/broadcast_nodes.f90:34-62 -- which reaches n_tor via
        #   broadcast_nodes -> data_structure -> mod_parameters -> mod_settings
        # none of which appears in that file's own `use` list. A reader was
        # then told these were "locals", i.e. the opposite of the truth: this
        # is how the CONFIGURED value reaches the solver.
        # BFS over the module graph: a module re-exports whatever it uses
        # (unless `private`), which is enough to decide reachability here.
        if not reexport_ok(f, var, mods):
            return False
        return True

    def reexport_ok(f, var, mods):
        """Can `var` reach file `f` through a chain of `use` statements?"""
        seen = set([m for m in imports.get(f, set())])
        frontier = list(seen)
        while frontier:
            m = frontier.pop()
            if m in mods:
                names = only_names.get((f, m))
                if names is None or None in names or var in names:
                    return True
            # modules this module uses, via its own file
            for nxt in mod_uses.get(m, ()):
                if nxt not in seen:
                    seen.add(nxt)
                    frontier.append(nxt)
        return False

    host_files = {f.lower() for (_v, f) in db.execute("SELECT DISTINCT var,file FROM nml_vars")}

    db.execute("CREATE INDEX IF NOT EXISTS i_vuse_f ON var_uses(file)")
    # Conditionally, because extract_var_semantics_v2.py now creates in_scope up
    # front (the annotation steps were silently order-dependent: mark_dummies ran
    # before this script and died with "no such column: in_scope"). This step must
    # therefore tolerate the column already existing.
    have = db.execute("SELECT name FROM pragma_table_info('var_uses') "
                      "WHERE name='in_scope'").fetchone()
    if not have:
        db.execute("ALTER TABLE var_uses ADD COLUMN in_scope INT")
    rows_ = db.execute("SELECT rowid,var,file,kind FROM var_uses").fetchall()
    upd = []
    for rid, var, f, kind in rows_:
        upd.append((1 if in_scope(f, var.lower()) else 0, rid))
    db.executemany("UPDATE var_uses SET in_scope=? WHERE rowid=?", upd)
    db.commit()

    tot = db.execute("SELECT COUNT(*) FROM var_uses").fetchone()[0]
    ins = db.execute("SELECT COUNT(*) FROM var_uses WHERE in_scope=1").fetchone()[0]
    print()
    print('var_uses total    :', tot)
    print('in namelist scope :', ins)
    print('out of scope (shadowed locals):', tot - ins)

    print()
    print('--- the cases r2-param caught ---')
    for var, f, ln, txt in db.execute(
            "SELECT var,file,line,text FROM var_uses WHERE in_scope=0 "
            "AND var IN ('n_ext','n_flux') ORDER BY var,file LIMIT 8"):
        print('  [shadow] %-10s %s:%d  %s' % (var, f, ln, txt[:80]))

    print()
    print('--- and that the real ones survived ---')
    for var in ('n_ext', 'n_flux', 'grid_to_wall'):
        a = db.execute("SELECT COUNT(*) FROM var_uses WHERE var=? AND in_scope=1", (var,)).fetchone()[0]
        b = db.execute("SELECT COUNT(*) FROM var_uses WHERE var=?", (var,)).fetchone()[0]
        print('  %-14s %d in-scope / %d raw' % (var, a, b))


if __name__ == '__main__':
    main()
