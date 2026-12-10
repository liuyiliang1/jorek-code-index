"""Rebuild var_docs / var_defaults / var_uses with SCOPE-CORRECT doc sourcing.

WHY THIS REPLACES v1 (the P0 defect a cold auditor caught):

v1 sourced a namelist key's doc by taking *any* declaration of that name
anywhere in the tree.  `tol` therefore showed

    &find_axis_params%tol  meaning: tolerance in the error of j_hat_par
                                    (diagnostics/jorek2_SOLcurrent.f90:615)

which is the doc of a LOCAL variable `tol` inside `subroutine Newton_solver` --
a completely unrelated variable that happens to share a name.  Measured on
7998 namelist declarations: 545 of 550 documented keys had their doc taken from
a file OTHER than the declaring one, and 34 of those are provably wrong
(they point at subroutine dummy arguments).

THE RULE (tiers, best first; lower tiers are recorded with their confidence):

  A  same FILE and same SCOPE as the namelist statement   -> the real decl
  B  same FILE, different scope                           -> almost certainly it
  C  module-level in models/phys_module.f90                -> reached via `use`
                                                             (JOREK's shared
                                                             config module)
  X  nothing trustworthy                                  -> emit NO doc

Tier X must stay empty of guesses.  A stranger reading `(no doc found)` knows to
go look; a stranger reading a WRONG sentence does not, and will trust it.  That
asymmetry is the whole point of this file.

Writes only into jorek.db; the source tree is read-only here.
"""
import os
import re
import sqlite3

DB = r"K:\JOREK_code_data\db\jorek.db"
SRC = r"K:\JOREK_code_data\source\JOREK_sputoff_bc53cc561"
PRESET = 'preset_parameters'

RE_DOC = re.compile(r'!<\s*(.*)')


def blank_str_literals(code):
    """Same length, but every character INSIDE a '...' or "..." run becomes a
    space. Used for the word scan only -- `RE_ASSIGN` still needs the real text.

    Why: `strip_code` deliberately keeps literal contents (the doc reader needs
    them), so the tokenizer saw `' grid_to_wall        = .t.'` inside a
    `write(21,*)` in communication/eqdsk2jorek.f90:605 and recorded a READ of
    grid_to_wall. Measured across the whole tree: 11,829 of 264,815 var_uses
    rows (4.5%) existed only inside a string literal -- `use stop_now` reported
    `open(42, file='STOP_NOW')` as a consumption site, and format strings like
    `'(A,I5,2A)'` invented `a`/`e`/`id`/`rank` uses. Those rows turn a
    "where is this read" answer into noise.
    """
    out = list(code)
    q = None
    for i, c in enumerate(code):
        if q:
            if c == q:
                q = None
            else:
                out[i] = ' '
        elif c in "'\"":
            q = c
    return ''.join(out)


def strip_code(line):
    out, q, i, n = [], None, 0, len(line)
    while i < n:
        c = line[i]
        if q:
            if c == q:
                q = None
            out.append(c)
        elif c in "'\"":
            q = c
            out.append(c)
        elif c == '!':
            break
        else:
            out.append(c)
        i += 1
    return ''.join(out)


def read_doc(raw, ln):
    """Join the `!<` doc starting on declaration line `ln` (1-based) plus any
    immediately following pure `!<` continuation lines."""
    pieces = []
    if ln > len(raw):
        return ''
    m = RE_DOC.search(raw[ln - 1])
    if not m:
        return ''
    pieces.append(m.group(1).strip())
    j = ln
    while j < len(raw):
        s = raw[j].strip()
        if not s.startswith('!<'):
            break
        pieces.append(s.lstrip('!<').strip())
        j += 1
    return ' '.join(x for x in pieces if x).strip()


def _create_var_tables(db):
    """Drop and recreate the var_* triad (var_docs / var_defaults / var_uses).

    ★ This used to be an ORPHANED `def main()` -- the file had TWO of them and
    Python kept only the second, so the DDL never ran. The whole rebuild
    therefore died at step 06/17 with `sqlite3.OperationalError: no such table:
    var_docs`, and the only reason the old DB worked was that those tables had
    been created by some earlier run. Keep exactly ONE `main()` per script; use
    regress_all.py to catch this class of failure.
    """
    db.executescript("""
        DROP TABLE IF EXISTS var_docs;
        DROP TABLE IF EXISTS var_defaults;
        DROP TABLE IF EXISTS var_uses;
        CREATE TABLE var_docs(var TEXT, doc TEXT, file TEXT, line INT, grp TEXT,
                              tier TEXT);
        CREATE TABLE var_defaults(var TEXT, value TEXT, file TEXT, line INT);
        CREATE TABLE var_uses(var TEXT, file TEXT, line INT, scope TEXT,
                              kind TEXT, text TEXT,
                              in_scope INT DEFAULT 1, dummy_in TEXT,
                              noise TEXT, gate TEXT, gate_keys TEXT);
        CREATE INDEX i_vdoc ON var_docs(var);
        CREATE INDEX i_vdef ON var_defaults(var);
        CREATE INDEX i_vuse ON var_uses(var);
    """)


def ensure_annot_columns(db, table='var_uses'):
    """Every annotation column the later steps write must exist BEFORE those
    steps run.

    Measured failure: mark_dummies.py (step 07) died with
    `no such column: in_scope` because in_scope used to be added by
    scope_var_uses.py (step 10). Each script only knew how to ADD its own
    column, so the pipeline was silently order-dependent in a way nothing
    declared. Creating all columns up front makes the annotation steps pure
    UPDATEs and removes the ordering trap entirely.
    """
    for col, typ in (('in_scope', 'INT DEFAULT 1'), ('dummy_in', 'TEXT'),
                     ('noise', 'TEXT'), ('gate', 'TEXT'), ('gate_keys', 'TEXT')):
        have = db.execute("SELECT name FROM pragma_table_info(?) WHERE name=?",
                          (table, col)).fetchone()
        if not have:
            db.execute('ALTER TABLE %s ADD COLUMN %s %s' % (table, col, typ))
    db.commit()


def main():
    db = sqlite3.connect(DB)
    _create_var_tables(db)      # ★ must precede every INSERT below
    nml = db.execute('SELECT var, grp, file, line FROM nml_vars').fetchall()
    lv = db.execute('SELECT name, file, line, scope FROM locals_vars').fetchall()
    keys = {var for var, _g, _f, _l in nml}
    keys = {k.lower() for k in keys}

    # TWO key families were missing from the scan set, and both are load-bearing:
    #
    # (1) `integer, parameter ::` constants. `n_wall_blocks_max` = 30 is the hard
    #     cap that dimensions six arrays in models/phys_module.f90:238-249.
    #     `jq.py param` can read the declaration, but "where is this cap felt"
    #     had no answer, because var_uses never scanned for these names.
    #
    # (2) derived-type COMPONENTS written as `obj%field`. `type_puff_ctrl%rates`
    #     is declared at phys_module.f90:1061 and every real consumption site is
    #     in %field form (broadcast_phys.f90:969-975 MPI_PACK,
    #     mod_log_params.f90:1148-1154 `count(...%rates /= -1)`), which the
    #     bare-word scan could never match. That is the "value lands here" layer
    #     between "the key exists" and "change this line".
    #
    # Components are matched under the bare name (what people type) and recorded
    # with the owning type in `scope_owner`, so `use rates` says which type it
    # came from instead of pretending there is one global `rates`.
    par = db.execute("SELECT name FROM params").fetchall()
    keys |= {n.lower() for (n,) in par}
    comp_names = {}
    short_comp = set()
    try:
        for tname, cname in db.execute(
                "SELECT type_name,name FROM components"):
            cl = cname.lower()
            comp_names.setdefault(cl, set()).add(tname)
            # ★ Bare-word scanning a 1-3 char component name is hopeless: `do`
            # is a Fortran keyword, so `count_action%do` dragged every `do i=1,n`
            # loop into var_uses (9,594 rows for `do`, 13,785 for `i`, 6,858 for
            # `v`, 5,016 for `x`). Those rows are pure noise AND they make
            # `use do` look like the busiest name in the tree. Short components
            # are matched only in their real form, `%field`, further below.
            if len(cl) <= 3:
                short_comp.add(cl)
            else:
                keys.add(cl)
    except sqlite3.Error:
        pass
    # A keyword can never be a global name; if one leaked in through a
    # component or a param it would smear across every block in the tree.
    #
    # ★★ Audit r13 problem 5: `type` was in this list and it is ALSO a real
    # component name -- `type_valve%type`, `type_wall_act_config%type`,
    # `type_part_group_config%type` (models/phys_module.f90:1034/1074/1123) and
    # `wall_action%type` (particles/mod_particle_wall_interaction.f90:85), all
    # `character(len=...)`. Measured 2026-12-10: 48 real `%type` accesses in the
    # source, and `var_uses` held 0 rows for it, so `use type` could not say who
    # declares it and the SAME-NAME warning for it could never fire. The
    # keyword worry is handled by the rule already used for 1-3 char names:
    # match it in its real form `%type` only (short_comp below), never bare.
    keys -= {'do', 'if', 'then', 'else', 'end', 'and', 'or', 'not', 'int',
             'dim', 'use', 'call', 'ray', 'real', 'reg', 'out'}
    keys.discard('')
    # `type` is 4 chars, so bump it into the `%field`-only bucket explicitly.
    keys.discard('type')
    short_comp.add('type')
    grp_of = {}
    for var, grp, _f, _l in nml:
        grp_of.setdefault(var.lower(), grp)
    syms = db.execute("""SELECT file, line, scope FROM symbols
                         WHERE kind IN ('subroutine','function','program')""")
    scope_at = {}
    for f, ln, sc in syms.fetchall():
        scope_at.setdefault(f, []).append((ln, sc))
    for f in scope_at:
        scope_at[f].sort()

    def enclosing(f, line):
        best = ''
        for start, sc in scope_at.get(f, []):
            if start <= line:
                best = sc
            else:
                break
        return best

    byfile = {}
    phys_module = {}
    for name, f, ln, sc in lv:
        k = name.lower()
        byfile.setdefault((f, k), []).append((ln, sc))
        if f == 'models/phys_module.f90' and sc == '':
            phys_module.setdefault(k, []).append(ln)

    cache = {}

    def lines_of(f):
        if f not in cache:
            p = os.path.join(SRC, f.replace('/', os.sep))
            try:
                cache[f] = open(p, encoding='utf-8', errors='replace').read().split('\n')
            except OSError:
                cache[f] = None
        return cache[f]

    # ---------- tiered doc resolution ----------
    docs = []
    stats = {'A': 0, 'B': 0, 'C': 0, 'X': 0}
    for var, grp, f, ln in nml:
        k = var.lower()
        want_scope = enclosing(f, ln)
        tier = None
        hitline = None

        # A: same file, same scope
        for cand_ln, cand_sc in byfile.get((f, k), []):
            if cand_sc == want_scope:
                tier, hitline = 'A', cand_ln
                break
        # B: same file, any scope
        if hitline is None:
            cand = byfile.get((f, k), [])
            if cand:
                tier, hitline = 'B', cand[0][0]
        # C: phys_module (reached through `use`)
        if hitline is None and k in phys_module:
            tier = 'C'
            f, hitline = 'models/phys_module.f90', phys_module[k][0]
        if hitline is None:
            stats['X'] += 1
            continue

        raw = lines_of(f)
        if not raw or hitline > len(raw):
            stats['X'] += 1
            continue
        doc = read_doc(raw, hitline)
        if not doc:
            # a declaration with no `!<` is not the same as a wrong doc: keep
            # the LOCATION (so a reader can go read the code) but no sentence.
            docs.append((k, '', f, hitline, grp, tier + '-nocomment'))
            stats[tier] += 1
            continue
        docs.append((k, doc[:500], f, hitline, grp, tier))
        stats[tier] += 1

    db.executemany("INSERT INTO var_docs(var,doc,file,line,grp,tier) "
                   "VALUES (?,?,?,?,?,?)", docs)
    db.commit()

    # ---- var_defaults / var_uses -------------------------------------------
    # These two tables come from v1 and MUST be rebuilt here too. v2 originally
    # dropped var_docs only, so the next pipeline step (mark_dummies.py) died on
    # "no such table: var_uses" -- the whole rebuild aborted at step 7/16.
    # A step that recreates one table of a triad has to recreate all three.
    proc_of = {}
    for name, f, ln in db.execute(
            "SELECT name,file,line FROM symbols WHERE kind IN "
            "('subroutine','function','program')").fetchall():
        proc_of.setdefault(f, []).append((ln, name))
    for f in proc_of:
        proc_of[f].sort()
    decl_lines = {(f, ln) for (f, ln) in
                  db.execute("SELECT file,line FROM locals_vars").fetchall()}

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

    def _mpi_writes(code, key):
        """True when an MPI call in `code` WRITES `key`.

        Fortran gives no syntax to tell a library call's argument direction, so
        the direction has to come from the API. In the JOREK tree the broadcasts
        are all `MPI_PACK(... key ...)` on the sender (key is READ) paired with
        `MPI_UNPACK(... key ...)` on the receiver (key is WRITTEN). Only
        UNPACK writes; PACK does not.

        Without this, `communication/broadcast_phys.f90:1609` -- the single line
        that overwrites a namelist key at run time -- appeared in the *consumer*
        list, and `use n_ext_block` reported "1 assign, 8 read" instead of the
        truth "2 assign, 7 read".
        """
        low = code.lower()
        if 'mpi_unpack' not in low:
            return False
        i = low.index('mpi_unpack')
        # the key must appear in the argument list of that call, not after it
        return re.search(r'\b%s\b' % re.escape(key.lower()), low[i:]) is not None

    RE_ASSIGN = re.compile(r'^(?:if\s*\([^)]*\)\s*)?\s*(\w+)\s*=\s*([^=].*)$', re.I)
    defaults, uses = [], []
    for dirpath, _dirs, fnames in os.walk(SRC):
        for nm in fnames:
            if not nm.lower().endswith(('.f90', '.f')):
                continue
            p = os.path.join(dirpath, nm)
            rel = os.path.relpath(p, SRC).replace(os.sep, '/')
            try:
                raw = open(p, encoding='utf-8', errors='replace').read().split('\n')
            except OSError:
                continue
            fixed = nm.lower().endswith(('.f', '.for'))
            is_preset = PRESET in rel.lower()
            nml_block = 0
            use_block = 0
            for i, line in enumerate(raw, 1):
                if fixed and line[:1] in ('c', 'C', '*', 'd', 'D'):
                    continue
                code = strip_code(line).strip()
                if not code:
                    continue
                # A namelist group declaration spans continuation lines:
                #     namelist /in1/ a, b, &
                #                   c, d
                # Those comma lists are NOT reads of each key -- recording them
                # inflated `use <key>` by 12527 rows (10 of dPSI_open's 41 sites
                # were these header lines, including the active model600 copy).
                if nml_block:
                    nml_block = 1 if code.endswith('&') else 0
                    continue
                if code.lower().startswith('namelist'):
                    nml_block = 1 if code.endswith('&') else 0
                    continue
                # ★ Same disease, `use ... only:` flavour, and it was left
                # untreated while the namelist case was fixed. An import is not
                # a consumption site: the line only says "this name is visible
                # here". Sixteen mod_boundary_conditions.f90 copies listed the
                # import as their ONLY grid_to_wall row, and the continuation
                # line (`Number_RMP_harmonics, ..., grid_to_wall, ...` at :38)
                # was recorded as a read too -- one import statement produced
                # two fake sites. `use <key>` then read like a consumption
                # layer, which is exactly the "value lands here" lie the tool
                # exists to prevent.
                if use_block:
                    use_block = 1 if code.endswith('&') else 0
                    continue
                low = code.lower()
                if low.startswith('use ') or low == 'use':
                    use_block = 1 if code.endswith('&') else 0
                    continue
                words = {w.lower() for w in re.findall(r'\w+', blank_str_literals(code))}
                hit = words & keys
                # Short components (<=3 chars) are recovered in their real
                # form only: `%do`, `%i`, `%x`, `%v`. The bare word is a
                # keyword or a loop index and cannot identify the type.
                if short_comp:
                    for w in re.findall(r'%\s*(\w+)',
                                        ''.join(ch if ch not in "'\"" else ' '
                                                for ch in code)):
                        wl = w.lower()
                        if wl in short_comp:
                            hit.add(wl)
                if not hit:
                    continue
                if (rel, i) in decl_lines:
                    continue
                a = RE_ASSIGN.match(code)
                for k in hit:
                    is_assign = bool(a) and a.group(1).lower() == k
                    # ★ A library call can WRITE the key and the `=` detector is
                    # blind to it. `communication/broadcast_phys.f90:1609`
                    #     call MPI_UNPACK(buffer, n_tmp, MPI_INTEGER, n_ext_block, n_tmp, MPI_INTEGER, ...)
                    # overwrites n_ext_block with the value broadcast from rank 0
                    # -- it is the only run-time write of that key in the tree --
                    # yet it was filed as a *consumer*, so `use n_ext_block`
                    # claimed "1 assign, 8 read" when the truth is 2 assign,
                    # 7 read. An assign is what a reader must see, because it
                    # means "the namelist value you typed is not necessarily what
                    # the solver runs with".
                    if not is_assign:
                        is_assign = _mpi_writes(code, k)
                    if is_assign and is_preset:
                        val = a.group(2).strip().rstrip(',').strip()
                        if len(val) < 120:
                            defaults.append((k, val, rel, i))
                            # These ARE the assignments a cold reader hunts for
                            # ("who decides the default?"). Dropping them made
                            # `use dpsi_open` report "(0 assign, N read)" while
                            # preset_parameters.f90:160 sets it to 0.11.
                            uses.append((k, rel, i, owner(rel, i),
                                         'default', code[:180]))
                            continue
                    uses.append((k, rel, i, owner(rel, i),
                                 'assign' if is_assign else 'read', code[:180]))

    db.executemany("INSERT INTO var_defaults(var,value,file,line) VALUES (?,?,?,?)",
                   defaults)
    db.executemany("INSERT INTO var_uses(var,file,line,scope,kind,text) "
                   "VALUES (?,?,?,?,?,?)", uses)
    db.commit()

    print('var_defaults              :', len(defaults))
    print('var_uses                  :', len(uses))
    ensure_annot_columns(db)

    withdoc = sum(1 for d in docs if d[1])
    print('namelist declaration rows :', len(nml))
    print('docs written              :', len(docs))
    print('  with a real sentence    :', withdoc)
    print('  location only (no !<)   :', len(docs) - withdoc)
    print('  tier A (same file+scope):', stats['A'])
    print('  tier B (same file)      :', stats['B'])
    print('  tier C (phys_module)    :', stats['C'])
    print('  tier X (no source, doc omitted):', stats['X'])
    print('distinct keys documented  :', len({d[0] for d in docs}))

    # ---- the falsifiable regression this rebuild exists to fix ----
    print()
    print('=== regressions that MUST now hold ===')
    for key, must_not in (('tol', 'j_hat_par'), ):
        row = db.execute("SELECT doc,file,line,tier FROM var_docs "
                         "WHERE var=?", (key,)).fetchone()
        print('  %-8s -> %s' % (key, row))
        if row and row[0] and must_not in row[0]:
            print('  ** STILL WRONG: picked up the Newton_solver local **')
        else:
            print('  OK: no longer the unrelated local variable')


if __name__ == '__main__':
    main()
