#!/usr/bin/env python3
"""jq.py -- one query tool for the JOREK source index.

Answers the questions you actually ask about a 335k-line Fortran tree without
making you grep JSONL or write SQL. Every verb prints a short human-readable
answer with file:line coordinates.

=========================== THE THREE WORKFLOWS ===========================

(A) "What does this INPUT parameter do, and where does it flow?"
        jq.py nml <key>        # groups, declaration count, default, enum hints
        jq.py use <key>        # every read/write site, with the `when:` gate
                               #   and which sibling keys it is gated WITH
    Reading `use` output: `=` marks an assignment, ` ` a read. The top block is
    usually initialise_parameters / the namelist read; the ones below are the
    consumers. The `when:` line under each site is the enclosing `if` -- that is
    how you learn "this only matters when grid_to_wall is on". The trailing
    "gated together with:" line lists keys that always appear in the same
    conditions, i.e. the knobs that move as a bundle.
    Sites whose value arrives from the CALL SITE rather than the namelist are
    labelled DUMMY ARGUMENTS and excluded from the counts (see FACTS.md).

(B) "What does this FUNCTION do, and who calls it?"
        jq.py find <name>      # definitions (+ same-name copies in model dirs)
        jq.py who  <name>      # call sites, grouped by caller file
        jq.py call <name>      # what it calls (resolved edges)
        jq.py chain <A> <B>    # shortest path, each hop gated
        jq.py knife <keyword>  # MODIFICATION entry points (see workflow C)
    `find` prints the extracted doc-comment. `who` prints 0 callers only if
    there really are none -- type-bound procedures are reported separately as
    `%binding(...)` sites, because their call text never names the routine.

(C) "I want to CHANGE behaviour X -- where do I cut?"
        jq.py knife <keyword>  # ranked candidates: few callers + has a doc
                               #   + production tier + gated call sites shown
    The ranking favours `fan_in` 1-2 (one call site = a clean seam), penalises
    heavily-called utilities (changing them breaks everyone) and test files.
    Each candidate also lists `also defined in:` -- the model dirs carry
    per-model copies, so a fix in one model does nothing for another.

=============================== ALL VERBS ================================

    find  <name>          definitions of a procedure/type/name
    who   <name>          call sites -> which files call it (+ type-bound)
    call  <name>          resolved callees of a procedure
    mod   <module>        module card: doc, members, importers
    comp  <keyword>       TYPE COMPONENTS (derived-type fields + their docs)
                            e.g. comp xpoint -> t_equil_state%R_xpoint, %Z_xpoint
    file  <substr>        file card: header, uses, defined procs
    chain <A> <B> [maxd]  shortest resolved call path A -> B (--live optional)
    entry                 all programs (separate executables)
    dead                  call sites sitting under a "DOES NOT WORK" comment
                            -- a shortest-path search will route through these!
    hot   [n]             most-called procedures (noise collapsed)
    nml   [keyword]       namelist KEYS; `nml group [kw]` lists groups
    param [keyword]       `integer, parameter ::` CONSTANTS and where they
                            bound array dimensions ([ARRAY BOUND])
    use   <keyword>       read/write sites of a name (+ gate + coupling)
    effective <keyword>   did my namelist change DO anything? -- separates keys
    path  <keyword>       the ROUTE: where it is set -> who reads it ->
                            which calls it gates -> which routines receive it
                            that reach the binary from keys nothing consumes
    knife <keyword>       ranked MODIFICATION entry points
    changed [keyword]     files differing from github/develop
    search <text>         FTS over file headers / module / proc docs
    build [--meta]        which MODEL is compiled, and from where
    builddirs             per-model build-directory layout

============================= GLOBAL SWITCHES ============================

Every verb accepts these; they are stripped before the verb sees its query:

    --compiled-only       keep only rows whose file is in the ACTIVE MODEL's
                            build -- drops the 19 other models' stale copies
                            (measured: `use neo` 96 sites -> 26)
    --limit N             per-scope row cap (default 14; `use` prints up to N
                            rows per scope instead)
    --json                one JSON document on stdout instead of prose:
                            {tool, index{version,content_md5,built,files,
                             call_sites,active_model}, verb, query, flags,
                             exit, rows[], text[]}
                            `rows` is structured for nml / use / path / find;
                            every other verb answers through `text`.
                            `exit` mirrors the shell status (a wrapper that
                            pipes through `jq` would otherwise lose it).
    --quiet-stamp         suppress the `index: ...` line (machine parsing)

Output goes to stdout; the one-line `loading index ...` progress note and a
`took N s` note (only when > 2 s, i.e. cold disk) go to STDERR.

Worked examples against this tree:

    jq.py find initialise_equilibrium
        -> models/model180/initialise_equilibrium.f90:5      (only 1 definition)

    jq.py who  grid_double_xpoint
        -> jorek2_main.f90:465  and  core/mod_flux_grid.f90:52

    jq.py mod mod_interp
        -> elements/mod_interp.f90:2, doc, 28 members (interp_PRZ_0..2,
           interp_PRZP_0..2, interp_RZ_0..2, interp_2, ...), imported by N files

    jq.py chain JOREK2 grid_flux_surface 3
        -> 1 hop: jorek2_main.f90:472  ->  grids/grid_flux_surface.f90:1

    jq.py nml n_leg_out
        -> 1 key, &in1, 17 declarations, e.g. models/model600/initialise_parameters.f90:31
           (17 = once per model dir; the `e.g.` line is the COMPILED copy unless
           none of them compile -- it never points at a [DEAD] model)

    jq.py changed grid
        -> 10 changed files, incl. grids/grid_utils/find_strategic_points.f90 (1530 lines)
           and grids/grid_xpoint_wall.f90 (2031 lines)

Traps this tool already handles for you:
  * name defined in many model dirs -> `find` says so and tells you to resolve the
    model first (Makefile.inc MODEL= / models/mod_settings.f90). `build --meta`
    prints the resolved MODEL.
  * `tr_allocate1d_*` wrappers and tools/fruit unit-test assertions have 600-860
    callers each and would swamp `hot`; they are collapsed/excluded.
  * `who` groups call sites by file and caps the listing per file.
  * type-bound procedures (`x%do(...)`) have ZERO entries in `calls`; `who`
    prints the binding and its `%do(...)` sites explicitly.
  * `calls` counts are RAW occurrences, not distinct callers -- `who` re-groups.
    Use it for "is it called at all", not for a fan-in number you quote.
"""

def _doc():
    return __doc__

import json, os, re, sys, io, sqlite3, collections, difflib, time

# jq.py sits AT the root of the data folder, so ROOT is HERE -- not its parent.
# (os.path.dirname('K:\JOREK_code_data') is 'K:\', i.e. the drive root, which made
# every DB path wrong and crashed all three verbs with a bare connect error.)
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = HERE
DB   = os.path.join(ROOT, 'db', 'jorek.db')
JL   = os.path.join(ROOT, 'jsonl')
SRC  = os.path.join(ROOT, 'source', 'JOREK_sputoff_02e54861')
assert os.path.exists(DB), f'index database not found at {DB}'

def conn():
    return sqlite3.connect(DB)

def one(sql, *a):
    return conn().execute(sql, a).fetchone()

def rows(sql, *a):
    return conn().execute(sql, a).fetchall()

def p(*x):
    """Print a line -- or BUFFER it when `--json` is on.

    ★★ 2026-12-11 (agent feedback): the caller here is an LLM agent, not a
    human (user: "我只需要让 agent 调用，我本人是不会调用这个的"). Two
    consequences: the answer must be machine-readable on request, and the
    caller must be able to CUT it before it costs context.
    """
    s = ' '.join(str(v) for v in x)
    if _FLAGS['json']:
        _JSON_LINES.append(s)
        return
    print(s)


# Output-mode switches, set once in main() from the command line.
#   json           one JSON document on stdout instead of prose
#   compiled_only  drop every row whose file is not in the active MODEL's build
#   limit          per-scope row cap (`--limit N`)
_FLAGS = {'json': False, 'compiled_only': False, 'limit': None,
          'nml_group_kw': ''}
_JSON_LINES = []          # every p() line, for verbs without structured rows
_JSON_ROWS = []           # structured rows from verbs that fill them
_JSON_TOTAL = None        # sites matched BEFORE the per-scope cap (None = no cap)


def _emit(**kw):
    """Register one structured row for --json. Verbs that never call this
    still answer under --json, but only through the `text` array -- documented
    in README §7 rather than silently pretending every verb is structured."""
    if _FLAGS['json']:
        _JSON_ROWS.append(kw)


def _json_out(verb, query, code):
    """Emit the one JSON document for this invocation (after verb work, before
    exit). Exit code is carried INSIDE the document as well, because a wrapper
    that pipes `| jq` loses the shell status."""
    try:
        meta = dict(rows("SELECT key,value FROM build_meta"))
    except sqlite3.Error:
        meta = {}
    doc = {
        'tool': 'jq.py',
        'index': {'version': meta.get('build_version'),
                  'content_md5': meta.get('index_content_md5'),
                  'built': meta.get('index_built'),
                  'files': meta.get('n_files'),
                  'call_sites': meta.get('n_calls'),
                  'active_model': meta.get('active_model')},
        'verb': verb,
        'query': query,
        'flags': {'compiled_only': _FLAGS['compiled_only'],
                  'limit': _FLAGS['limit']},
        'exit': code,
        # ★ Audit r17 (subagent, tauIC): `rows` is capped PER SCOPE by --limit
        # (default 14), and the cap was invisible in JSON -- `use tauIC --json`
        # returned 99 rows for a key with 794 sites, so an agent that counted
        # rows under-reported by 8x and had no way to notice. `total` is the
        # uncapped match count; `truncated` says whether rows is a subset.
        'total': _JSON_TOTAL,
        'truncated': (_JSON_TOTAL is not None and _JSON_TOTAL > len(_JSON_ROWS)),
        'rows': _JSON_ROWS,
        'text': _JSON_LINES,
    }
    sys.stdout.write(json.dumps(doc, ensure_ascii=False, indent=1) + '\n')


# Sentinel returned by `_require_tables` consumers: "I cannot answer because
# the index is unfinished -- NOT 'the thing is not here'."
INCOMPLETE = object()


_STAMP_SHOWN = [False]
# ★ Capture the WAL state BEFORE any query opens the database. `rows()` uses
# mode=ro&immutable=1, but SQLite still creates jorek.db-wal / -shm next to a
# WAL-mode database on open, so checking AFTER the query reported
# "INDEX MAY BE REBUILDING" on every single run -- a warning that fires always
# is a warning nobody reads.
_WAL_AT_START = [None]


def _record_wal_state():
    if _WAL_AT_START[0] is None:
        _WAL_AT_START[0] = [s for s in ('-wal', '-shm')
                            if os.path.exists(DB + s)]
    return _WAL_AT_START[0]


def _index_stamp():
    """One line saying exactly which build of the index just answered you.

    Measured problem this fixes: during the 2026-12-09 rebuild the DB went
    44.9 MB -> 4 KB (empty) -> 41.8 MB while four audit agents queried it. The
    SAME command returned 66, then 65, then 64 use sites, and nothing in the
    output said the index was being rewritten underneath them. A stale answer
    that looks authoritative is worse than no answer.
    """
    if _STAMP_SHOWN[0]:
        return
    _STAMP_SHOWN[0] = True
    try:
        fields = {}
        wal = _record_wal_state()   # sampled before the first query opened the DB
        for k, v in rows("SELECT key,value FROM build_meta WHERE key IN "
                         "('index_content_md5','index_built','build_version',"
                         "'n_files','n_calls')"):
            fields[k] = v
        # The md5 of the file cannot live inside the file (writing it would change
        # it), so the DURABLE stamp is `index_content_md5`: a hash of every row
        # except build_meta. Old builds wrote a self-referential `index_md5`; if
        # only that is present the index is stale and must be rebuilt.
        csum = fields.get('index_content_md5')
        if not csum:
            p('⚠ INDEX IS NOT STAMPED -- rebuild it (rebuild.ps1) so answers '
              'can be dated')
            return
        warn = ''
        if wal:
            warn = ('  \u26a0 INDEX MAY BE REBUILDING (%s present) -- numbers '
                    'can drift mid-run' % wal[0].lstrip('-'))
        p('index: %s  %s  built %s  files=%s call_sites=%s%s'
          % (fields.get('build_version', '?'), csum[:8],
             fields.get('index_built', '?'), fields.get('n_files', '?'),
             fields.get('n_calls', '?'), warn))
    except sqlite3.Error as e:
        p('⚠ could not read build_meta -- index stamp unavailable (%s)' % e)


def _require_tables(what, tables):
    """Refuse to answer when the tables a verb needs do not exist.

    ★★ Audit r13, reported live: while `rebuild.ps1` was rewriting the DB, the
    per-step scripts DROP and re-CREATE their tables, so for ~40 seconds
    `build_files` simply does not exist. `who <name>` then raised
    `sqlite3.OperationalError: no such table: build_files` and EXITED 1 --
    the same exit code `who` uses for "no such routine". A caller cannot tell
    "the routine is not in this tree" from "the index was mid-rebuild", and
    the first of those is a WRONG ANSWER while the second is merely "ask
    again". Distinguish them: a missing table means the index is incomplete,
    which is exit 2, and the message says so.
    """
    missing = []
    for t in tables:
        if not one("SELECT name FROM sqlite_master WHERE type='table' AND name=?", t):
            missing.append(t)
    if not missing:
        return False
    p('⚠ INDEX IS INCOMPLETE -- %s needs table(s) %s, which do not exist.'
      % (what, ', '.join(missing)))
    p('  This is what a half-finished rebuild looks like. Wait for '
      'rebuild.ps1 to finish (or rerun it); this is NOT "the name does not '
      'exist".')
    p('  Tables present: ' + ', '.join(
        x for (x,) in rows("SELECT name FROM sqlite_master WHERE type='table' "
                           "AND name NOT LIKE 'sqlite_%' ORDER BY name")))
    return True


def _scan_decl(name):
    """Find `function name` / `subroutine name` declarations in the raw tree.

    Used only when the index says "no definition": an anonymous
    `interface ... end interface` block declares external procedures whose bodies
    live in a C library, and build_index.py deliberately skips that block (its
    `subroutine` lines look exactly like bodies but are not).  Reporting a bare
    "no definition" for such a name is a false negative the reader cannot check.
    """
    pat = re.compile(r'^\s*(?:pure\s+|elemental\s+|recursive\s+|impure\s+|'
                     r'(?:integer|real|logical|character|complex|double\s+precision)'
                     r'\s*(?:\([^)]*\))?\s*)?((?:function|subroutine)\s+' + re.escape(name) + r'\b)',
                     re.I)
    hits = []
    for dirpath, _s, fnames in os.walk(SRC):
        for fn in fnames:
            if not fn.lower().endswith('.f90'):
                continue
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, SRC).replace(os.sep, '/')
            try:
                with open(full, encoding='utf-8', errors='replace') as fh:
                    for i, line in enumerate(fh, 1):
                        m = pat.match(line)
                        if m:
                            hits.append((rel, i, m.group(1).split()[0].lower()))
                            break
            except OSError:
                continue
            if len(hits) >= 5:
                return hits
    return hits

# ------------------------------------------------------------------ verbs
def _no_def(name):
    """Explain a miss instead of asserting a bare negative.

    ★ RETURNS True for a miss and False when some OTHER answer was found (an
    interface member, an external decl, or a same-named FILE). The first
    version returned None in every branch, so `find zzzznotathing` printed one
    line and exited 0 -- a script could not tell "absent" from "here it is".
    r10 measured it: `find`, `who`, `use`, `search`, `param` all exited 0 on a
    miss while `nml` and `knife` exited 1.

    Two real shapes produce "no definition", and both are worth telling apart
    because the reader's next action differs completely:

      A. an NAMED interface (`interface foo ... end interface`): recorded in
         `interfaces`, so the declaration is somewhere and `who` can still work.
      B. an ANONYMOUS interface body (`interface` on its own line, followed by
         `function f(...)`): build_index.py skips the whole block on purpose --
         those lines look exactly like procedure bodies but are declarations of
         external (C/Fortran library) routines. Nothing indexes them, so a bare
         "no definition" would be indistinguishable from a typo.
    """
    iface = rows("""SELECT name,file,line FROM interfaces
                    WHERE members LIKE ? ORDER BY file,line""",
                 '%' + name.lower() + '%')
    if iface:
        p(f'{name}: no body in this tree; declared as a member of '
          f'{len(iface)} interface(s):')
        for inm, f, l in iface[:6]:
            p(f'   interface {inm}   {f}:{l}')
        p('   -> interface member (bind(C) or an external body): no source here.')
        return False
    decl = _scan_decl(name)
    if decl:
        p(f'{name}: declared as an EXTERNAL {decl[0][2]} but has no body here:')
        for f, l, kind in decl[:5]:
            p(f'   {kind} {name}   {f}:{l}')
        p('   -> anonymous `interface` block. The body lives outside this tree')
        p('      (C or Fortran library); it is a declaration, not a definition.')
        return False
    # BEFORE giving up: the caller may have passed a FILE name, not a unit name.
    # Measured: someone asks about `jorek2_main` (the file) but the unit is
    # `program JOREK2` at jorek2_main.f90:24. Without this branch, find/call/
    # who/chain all answered "no definition" for the single most important
    # entry point in the tree while `file jorek2_main` happily printed
    # "defines: JOREK2(:24)" -- the index knew the answer, the verb didn't.
    stem = name[:-4] if name.lower().endswith(('.f90', '.f')) else name
    # files.path is RELATIVE, sometimes with no directory part at all
    # ('jorek2_main.f90'), so match on basename, not on '/<stem>.f90'.
    fm = rows("""SELECT f.path, f.lines FROM files f
                  WHERE lower(f.path) LIKE ?
                  ORDER BY LENGTH(f.path), f.path LIMIT 3""",
              '%'+stem.lower()+'.f90')
    if fm:
        p(f'{name}: no PROCEDURE by that name -- but it IS a file.')
        for path, nl in fm:
            p(f'   file  {path}  ({nl} lines)')
            procs = rows("""SELECT name,kind,line FROM symbols WHERE file=?
                             AND kind IN ('program','subroutine','function')
                             ORDER BY line""", path)
            if procs:
                p('   defines: ' + ', '.join(f'{nm}({k[:4]})'
                                             for nm, k, _l in procs[:8]))
        p('   -> `name` is a FILE, not a unit. Ask about the procedure name above,')
        p('      or run `jq.py file <that file>` to see its contents.')
        return False
    p(f'{name}: no definition, and no interface declares it')
    # A miss and a wrong KIND look identical. `find weight_factor` is not a
    # typo -- it is a derived-type component, and README sends people to
    # `comp` for exactly this case. Ask the DB before saying "not found".
    comps = rows("""SELECT type_name,name FROM components WHERE lower(name)=lower(?) LIMIT 4""", name)
    if comps:
        p('   BUT this name IS a derived-type component:')
        for t_, n_ in comps:
            p(f'     {t_}%{n_}   ->  jq.py comp {n_}')
        p('   (change it in the type, not in a procedure -- see `jq.py comp`)')
        return False
    keys = rows("""SELECT var,grp,file,line FROM nml_vars
                    WHERE lower(var)=lower(?) ORDER BY file,line""", name)
    if keys:
        # ★ Audit r17 (subagent, tauIC): this branch used to print one hint line
        # and fall through to `return True` -- exit 1 -- so `find tauIC` said
        # "no definition" about a variable that IS declared, and a wrapper read
        # the status as "the tree has no such name". A namelist key is a module
        # variable, not a routine: answer WHERE it is declared, then return
        # "answered" so the exit code stops contradicting the message.
        #
        # The declaration list spans every MODEL (21 copies of tauIC); show the
        # ACTIVE model's copy, because that is the one the run reads. Listing
        # model002:79 first would send the reader to a dead copy.
        _am = (_active_model_upper() or '').lower()
        _pref = [k for k in keys
                 if _am and k[2].lower().startswith('models/%s/' % _am)]
        _v, _g, _f, _l = (_pref or keys)[0]
        p(f'   BUT it IS a NAMELIST KEY (&{_g}) -- a module variable, not a '
          f'procedure:')
        p(f'     declared in the namelist at {_f}:{_l}'
          + ('   [active MODEL]' if _pref else ''))
        if len(keys) > 1:
            p(f'     ({len(keys)} declaration(s) across MODELs -- only the active '
              f'MODEL\'s copy is read at run time)')
        p(f'   -> jq.py nml {name}   (meaning, default, every consumer)')
        return False
    return True

def v_find(name):
    """Where is `name` defined? Shows every definition + duplicate-model warning."""
    pat = name.lower()
    try:
        compiled = {x for (x,) in rows("SELECT path FROM build_files WHERE compiled=1")}
    except sqlite3.OperationalError:
        compiled = set()
    exact = rows("""SELECT name,kind,scope,file,line,args,doc,
                       (SELECT COUNT(*) FROM symbols s2 WHERE lower(s2.name)=lower(s.name)
                          AND s2.kind IN ('subroutine','function')) copies
                    FROM symbols s WHERE lower(name)=?""", pat)
    if exact:
        # compiled definitions first: `find interp_RZ` listed the data_extractor
        # copy above the real interface, and a reader stops at the first line.
        r = sorted(exact, key=lambda x: (x[3] not in compiled, x[3], x[4]))
    else:
        # ★ Substring fallback was silent, and that is a wrong-answer generator.
        # `find build_variables` there is NO such routine -- but `ELM_build_variables`
        # contains the string, so the tool printed "1 definition(s)" with a
        # confident file:line for a name the user never asked about. A cold
        # reader takes that as "the routine exists, here it is". Say out loud
        # that this is a guess, and that the exact name has no definition.
        r = rows("""SELECT name,kind,scope,file,line,args,doc,
                           (SELECT COUNT(*) FROM symbols s2 WHERE lower(s2.name)=lower(s.name)
                              AND s2.kind IN ('subroutine','function')) copies
                    FROM symbols s WHERE lower(name) LIKE ?""", '%'+pat+'%')
        if r:
            p(f'NO routine is named exactly `{name}`. Nothing below IS that name --')
            p('these are the names that merely CONTAIN it:')
            p('')
    if not r:
        return _no_def(name)          # True = genuine miss (exit 1)
    if exact:
        p(f'{len(r)} definition(s):')
    # Audit r16 (semantic): the label said "(model copies)" for every duplicate,
    # but a name can also be duplicated OUTSIDE models/ (data_extractor tools,
    # other modules).  Saying "model copies" for those is a false story about
    # the tree; classify by path and say which copy the build can actually run.
    dupe_line = None
    if exact and len(r) > 1:
        _files = [x for (x,) in rows(
            """SELECT file FROM symbols WHERE lower(name)=lower(?)
               AND kind IN ('subroutine','function') ORDER BY file""", name)]
        if len(_files) > 1:
            _m = [x for x in _files if x.startswith('models/')]
            _o = [x for x in _files if not x.startswith('models/')]
            _c = [x for x in _files if x in compiled]
            dupe_line = ('              [!] defined in %d files: %d under models/ '
                         '(only the one compiled for the active MODEL can run), '
                         '%d elsewhere; compiled copies: %d'
                         % (len(_files), len(_m), len(_o), len(_c)))
    _dupe_shown = False
    for nm, kind, scope, f, l, args, doc, copies in r:
        _emit(name=nm, kind=kind, file=f, line=l, scope=(scope or None),
              args=(args or None), doc=(doc or None), copies=copies,
              compiled=(f in compiled), exact=bool(exact))
        p(f'  {kind:11s} {nm:34s} {f}:{l}   scope={scope or "(file)"}')
        # Silence and "no doc" look identical to a stranger, and this tree has
        # plenty of both: says so rather than letting the gap read as a truncation.
        if doc:
            p(f'              doc: {doc[:110]}')
        else:
            p('              doc: (none -- this routine has no !> comment at its '
              'definition)')
        if len(r) > 1 and dupe_line and not _dupe_shown:
            p(dupe_line)
            _dupe_shown = True
    if len(r) > 1 and any(x[3].startswith('models/') for x in r):
        p('\n  => resolve the model FIRST (Makefile.inc MODEL= / models/mod_settings.f90),')
        p('     then read only models/model<N>/.')

_COMPILED_CACHE = {}
_ACTIVE_MODEL_CACHE = None


def _ancestors(blob):
    """Decode the stored outer-if chain into [(line, kind, cond)].

    A site only printing its innermost `when:` hides the big picture: a read
    inside `if (restart) then` -> `if (ierr /= 0) then` looks unconditional
    without the outer layer. Stored as JSON so the renderer stays dumb.
    """
    if not blob:
        return []
    try:
        return [(d.get('line'), d.get('kind') or 'if', d.get('cond') or '')
                for d in json.loads(blob) if isinstance(d, dict)]
    except Exception:
        return []


def _word_hit(text, word):
    """Does `word` appear in `text` as a WHOLE token?

    ★ Fortran is case-insensitive, so compare lowered, but the boundary test
    must be real: `eta` is a substring of `beta_p_t`, `n_theta`, `theta_mag`
    and `getattr`. Substring matching made `knife eta` print 189 "branch
    headers that SELECT on eta", of which the first ten were
    `if (allocated(beta_p_t)) call tr_deallocate(...)` -- a block whose title
    claims "this is where behaviour changes" while citing lines that do not
    contain the keyword at all. Require non-word characters on both sides.
    """
    if not word:
        return False
    return re.search(r'[\W_]%s[\W_]' % re.escape(word.lower()),
                     ' ' + (text or '').lower() + ' ') is not None


def _short_when(txt, limit=300):
    """Trim a gate chain at a token boundary, never mid-identifier.

    Truncating at a fixed byte offset printed `NOT (.not. grid_t` -- a
    half-word that reads like a bug in the index itself. Cut at the last
    separator instead, and say so.

    ★ A dangling `(` was worse than a half word: `when: ... if ( (xcase .eq.
    UPPER_XPOINT) .and. (n_wall_blocks .eq. ...` printed the CONDITION WITHOUT
    ITS CLOSING PAREN, so a reader could not tell whether the guard was
    `(A .and. B)` or `(A .and. (B .or. C))` -- and both matter enormously.
    Now the cut always closes whatever it opened and says so explicitly.
    """
    t = ' '.join((txt or '').split())
    if len(t) <= limit:
        return t
    cut = t[:limit]
    body = cut
    k = max(body.rfind(' | '), body.rfind(') '), body.rfind(', '), body.rfind(' '))
    if k > limit * 0.5:
        body = body[:k]
    # ★ Dropping the trailing word is not enough: `.eq. 0` cut at the last
    # space leaves `... .eq.` with the VALUE gone, so `.eq. 0` and `.eq. 1`
    # (opposite branches) print identically. Strip whole dangling operators
    # until the tail is a real token.
    _ops = ('.eq.', '.ne.', '.gt.', '.lt.', '.ge.', '.le.', '.and.', '.or.', 'if', 'then', 'not')
    while True:
        w = body.rstrip().split(' ')
        if w and w[-1].lower() in _ops:
            body = ' '.join(w[:-1])
        else:
            break
    depth = body.count('(') - body.count(')')
    if depth > 0:
        body = body.rstrip() + ')' * depth
    return body.rstrip() + '   \u2026 [truncated -- see the file]'


def _external_decls(nm, limit_files=2200):
    """Every source line declaring `nm` as `external`, found by reading the tree.

    `locals_vars` is an index-side record and is incomplete for this purpose
    (`spwert` had 5 declarations there, the index knew 3). Returns a list of
    (file, line, type_text) with paths relative to SRC, same shape as the
    `locals_vars` query it replaces.
    """
    out = []
    pat = re.compile(r'(?<![A-Za-z0-9_])' + re.escape(nm) + r'(?![A-Za-z0-9_])', re.I)
    seen = 0
    try:
        for root, _dirs, files in os.walk(SRC):
            for f in files:
                if not f.lower().endswith(('.f90', '.f', '.f95', '.f03', '.fypp')):
                    continue
                seen += 1
                if seen > limit_files:
                    return out
                p = os.path.join(root, f)
                rel = os.path.relpath(p, SRC).replace(os.sep, '/')
                try:
                    with open(p, 'r', encoding='utf-8', errors='replace') as fh:
                        for i, raw in enumerate(fh, 1):
                            code = raw.split('!')[0]
                            if 'external' not in code.lower():
                                continue
                            if not pat.search(code):
                                continue
                            # `real*8, external :: root, spwert` -- keep the
                            # declaration so the reader sees the sibling names
                            out.append((rel, i, raw.strip()[:120]))
                except Exception:
                    continue
    except Exception:
        return out
    return out


def _find_name_line(vf, start_line, name, limit=40):
    """Given a USE statement's FIRST line, return the line holding `name`.

    Fortran `use m, only: a, b, &` continues for as many `&`-joined lines as it
    likes, so `uses.line` (the statement line) is frequently the wrong place to
    tell a reader to look. Returns None when the file cannot be read, and
    start_line itself when the name is on it.
    """
    try:
        path = os.path.join(SRC, vf)
        with open(path, 'r', encoding='utf-8', errors='replace') as fh:
            lines = fh.readlines()
    except Exception:
        return None
    pat = re.compile(r'(?<![A-Za-z0-9_])' + re.escape(name) + r'(?![A-Za-z0-9_])', re.I)
    cont = False
    for i in range(max(0, start_line - 1), min(len(lines), start_line - 1 + limit)):
        raw = lines[i]
        code = raw.split('!')[0]
        if pat.search(code):
            return i + 1
        # a continuation line must end with `&`; once it doesn't, the statement
        # is over and the name (if present) was not in this `only:` list.
        cont = code.rstrip().endswith('&')
        if i > start_line - 1 and not cont:
            break
    return start_line


def _macro_label(m):
    """Turn a `calls.macro` string into something a reader can act on.

    ★ The raw column is a `+`-joined chain of preprocessor tags, and a leading
    `!` means the code sits in the ELSE branch of that condition. Printed
    verbatim as `#if:  !IF(JOREK_MODEL == 180)` it reads like a corrupt string
    -- and worse, it reads like the line is EXCLUDED for model 180 when it is
    the opposite: `!IF(X)` is exactly the branch compiled when X is FALSE.

    Examples:
        IF(JOREK_MODEL == 180)   -> #if  JOREK_MODEL == 180
        !IF(JOREK_MODEL == 180)  -> #else of  JOREK_MODEL == 180
    """
    if not m:
        return None
    parts = [x for x in m.split('+') if x.strip()]
    out = []
    for part in parts:
        pt = part.strip()
        if pt.startswith('!IF(') and pt.endswith(')'):
            out.append('#else of  ' + pt[4:-1].strip())
        elif pt.startswith('IF(') and pt.endswith(')'):
            out.append('#if  ' + pt[3:-1].strip())
        else:
            out.append(pt)
    return ' + '.join(out)


def _suggest(term, pools=('key', 'const', 'routine'), n=3, cutoff=0.55):
    """Plausible things the reader may have meant, for a failed lookup.

    ★ A refusal that only says "nothing matched" leaves the reader stuck:
    `knife rzgrid` / `knife rz-grid` refused (exit 1, correctly) but never
    suggested `rz_grid_inside_wall`, which exists and is exactly what they
    wanted. `knife RZ` was worse -- 38 hits made it believe it had succeeded.
    Also `nml weight_factor` exited **0** while `knife` exited 1 for the same
    class of miss; a script cannot tell the two apart.

    Candidates come from the three places a name can live, so the suggestion is
    meaningful whichever verb failed.
    """
    out = []
    if 'key' in pools:
        out += [x[0] for x in rows("SELECT DISTINCT var FROM nml_vars")]
    if 'const' in pools:
        out += [x[0] for x in rows("SELECT DISTINCT name FROM params")]
    if 'routine' in pools:
        out += [x[0] for x in rows(
            "SELECT DISTINCT name FROM symbols WHERE kind IN "
            "('subroutine','function')")]
    low = {x.lower(): x for x in out if x}
    # normalise the query the way a reader thinks: `rz-grid` and `rzgrid` both
    # mean `rz_grid`. Compare on a punctuation-free form FIRST, then fall back
    # to plain difflib over the raw names.
    norm = re.sub(r'[^a-z0-9_]', '', term.lower())
    exact = [v for k, v in low.items() if re.sub(r'[^a-z0-9_]', '', k) == norm]
    # ★★ Audit r16: `nml n_seg_max` printed "no namelist variable matching
    # 'n_seg_max'" and then "did you mean: n_seg_max" -- it suggested the query
    # itself, because `n_seg_max` IS in the tree, just as a `parameter`
    # constant rather than a namelist key. Never suggest the query back; the
    # caller explains the pool instead (see v_nml's params hint).
    exact = [v for v in exact if re.sub(r'[^a-z0-9_]', '', v.lower()) != norm]
    if exact:
        return sorted(exact)[:n], 'exact-modulo-punctuation'
    # ★ underscore-insensitive containment, tried BEFORE difflib.
    # `rzgrid` vs `rz_grid_inside_wall` scores badly on character-level ratio
    # (difflib offered `grid` / `n_grid` / `regrid` instead), yet it is obvious
    # once the separators are dropped: `rzgrid` is a prefix of `rzgridinsidewall`.
    # Same for `rz-grid` and `RZGridInsideWall`.
    #
    # ★★ FORWARD only, and never a candidate shorter than the query. The
    # symmetric test (`k in _u`) made every one-character routine name a hit:
    # `rzgrid` suggested `R`, `Z`, `grid` -- three parse artifacts that exist
    # only because `function R(...)` appears somewhere. A suggestion list that
    # sends the reader to `knife R` is worse than no suggestion at all.
    _u = norm.replace('_', '')
    if len(_u) >= 3:
        fwd = [v for k, v in low.items()
               if _u in k.replace('_', '') and len(k.replace('_', '')) >= len(_u)]
        if fwd:
            return sorted(fwd, key=lambda s: (len(s), s))[:n], 'substring'
    hits = difflib.get_close_matches(term.lower(), list(low), n=n, cutoff=cutoff)
    if not hits:
        hits = [k for k in low if norm and (norm in k or k in norm)][:n]
    return sorted(low[h] for h in hits), 'fuzzy'


def _tested_cond(txt):
    """Return the part of a source line that is actually TESTED, or ''.

    ★ `knife eqdsk` printed exactly one "branch header":

        grids/grid_utils/finish_grid.f90:614
        if (RZ_grid_inside_wall .and. include_psi) deallocate(R_eqdsk, Z_eqdsk, psi_eqdsk)

    and called it "where behaviour changes". Both halves of that are wrong:

      1. `eqdsk` appears ONLY in the deallocated variable names; the condition
         tests `RZ_grid_inside_wall` and `include_psi`. Nothing about eqdsk
         selects on it.
      2. It is a SINGLE-LINE if (`if (...) stmt`, no `then`): it does not open
         a block and cannot be swapped for another behaviour by editing a
         condition -- you would have to move the statement.

    The real decision (`core/mod_initial_grid.f90:48`,
    `if ((n_R > 0) .and. (n_Z > 0) .and. RZ_grid_inside_wall) then`) has no
    `eqdsk` on it either -- so for a STEP-level keyword the honest answer is
    "no branch selects on this word", not a nearby deallocate.

    Returns (cond_text, is_block) where cond_text is the balanced text inside
    the first `if (` / `elseif (` / `where (` / `case (` ... and is_block says
    whether the statement opens a block.
    """
    t = txt or ''
    m = re.match(r'\s*(else\s*if|elseif|if|where|select\s*case|case)\s*\(', t, re.I)
    if not m:
        m = re.match(r'\s*(do|select\s+case)\b', t, re.I)
        if m:
            return '', True
        return '', False
    i = m.end() - 1
    depth = 0
    j = i
    while j < len(t):
        if t[j] == '(':
            depth += 1
        elif t[j] == ')':
            depth -= 1
            if depth == 0:
                break
        j += 1
    cond = t[i + 1:j] if j < len(t) else t[i + 1:]
    tail = t[j + 1:] if j < len(t) else ''
    is_block = bool(re.match(r'\s*then\b', tail, re.I)) or bool(
        re.match(r'\s*(else\s*if|elseif|if|where|case)\b', t, re.I)
        and not tail.strip()) or bool(re.match(r'\s*(select\s+case)\b', t, re.I))
    return cond.strip(), is_block


def _print_gate_chain(ctx, indent='        when: '):
    """Print a guard chain ONE LEVEL PER LINE, never truncated.

    ★ The audit's single biggest complaint was that a cut guard reads exactly
    like a complete one: `knife grid_to_wall` printed
    `if ( (xcase .eq. UPPER_XPOINT) .and. (n_wall_blocks .eq. ...` and the
    reader could not tell whether the guard was `(A .and. B)` or
    `(A .and. (B .or. C))`. Joining five levels into one 240-char string was
    the cause, so stop joining: one `if` per line, full text, no ellipsis.
    """
    if not ctx:
        return
    parts = [x.strip() for x in str(ctx).split(' | ') if x.strip()]
    if not parts:
        return
    if len(parts) == 1:
        p(f'{indent}{parts[0]}')
        return
    for i, level in enumerate(parts):
        lab = indent if i == 0 else ' ' * (len(indent) - 6) + '|     '
        p(f'{lab}{level}')


def _is_compiled(f):
    """True when this path belongs to the active MODEL's compile set."""
    if not _COMPILED_CACHE:
        try:
            for (p,) in rows("SELECT path FROM build_files WHERE compiled=1"):
                _COMPILED_CACHE[p] = True
        except sqlite3.Error:
            _COMPILED_CACHE['__err__'] = True
    return bool(_COMPILED_CACHE.get(f))


def _active_model_upper():
    """Active MODEL as 'MODEL600' (empty when build_meta is missing)."""
    global _ACTIVE_MODEL_CACHE
    if _ACTIVE_MODEL_CACHE is None:
        try:
            _ACTIVE_MODEL_CACHE = (one("""SELECT value FROM build_meta
                                          WHERE key='active_model'""") or ('',))[0] or ''
        except sqlite3.Error:
            _ACTIVE_MODEL_CACHE = ''
    return _ACTIVE_MODEL_CACHE.upper()


def _other_model_copy(fp, amdir=None):
    """True only for a file inside models/modelNNN/ where NNN != the active model.

    ★ The first version tested `fp.split('/')[0].startswith('model')` for ANY
    file under `models/`. That directory is spelled `models`, which starts with
    `model`, so the SHARED files -- models/preset_parameters.f90,
    models/mod_log_params.f90, models/phys_module.f90 -- were all branded
    `[other MODEL copy -- not compiled]`. Consequences were visible in the
    shipped output: `use grid_to_wall` never printed the model600 boundary
    conditions (the only compiled copy), and the *default* value of
    grid_to_wall (preset_parameters.f90:697) was marked dead -- i.e. the tool
    told a reader the default came from a file that is not built, when in fact
    it is THE file that is built.
    """
    if amdir is None:
        amdir = _active_model_upper().lower()
    if not amdir:
        return False
    parts = fp.split('/')
    if len(parts) < 2:
        return False
    top, sub = parts[0], parts[1]
    if top != 'models':
        return False
    return sub.startswith('model') and amdir not in sub


def _tier(f):
    """Classify a caller file so `who` can separate production from scaffolding.

    `who initial_grid` returned 4 sites, 3 of them under `particles/tests/`.
    A stranger counting evenly concludes the grid builder has 4 production
    callers. The three tiers below are the distinction that matters.
    """
    low = (f or '').lower()
    if any(d in low for d in ('/tests/', 'tests/', '/examples/', 'examples/',
                              '/benchmarks/', 'benchmarks/', 'testcases')):
        return 'test'
    if (low.startswith('diagnostics/') or '/diagnostics/' in low
            or low.startswith('tools/') or '/tools/' in low
            or low.startswith('benchmarks/')):
        return 'tool'
    if low.startswith('models/model') and '.f90' in low:
        # A model directory that is COMPILED for the active MODEL is not a dead
        # copy -- it is the live implementation.  The old version tagged
        # `models/model600/...` as 'model-copy', so `knife` hid the routine the
        # binary actually runs behind its 20 dead siblings.
        if _is_compiled(f):
            return 'production'
        return 'model-copy'
    return 'production'


def v_who(name):
    """Who calls it. Handles generics, which the old version got wrong.

    Three cases that used to produce a confident wrong answer:
      1. the name is a GENERIC interface -> concrete implementations have zero
         resolved call sites, the generic owns them. Must say so, not "0 callers".
      2. the same name is defined in several files (model copies, and standalone
         copies like util/data_extractor) -> must show them all, not pick cands[0].
      3. the name exists only in another module -> say "no definition here".
    """
    # JOREK ships 21 model dirs with the SAME routine name; only the one compiled
    # for the active MODEL can actually be called.  Listing them alphabetically
    # put `models/model001/...` first and buried the live `models/model600/...`
    # behind 20 dead siblings -- a reader who stops at the first `==` block gets
    # "0 callers" for the routine the binary really runs.  Rank compiled first.
    if _require_tables('who', ['symbols', 'build_files']):
        return INCOMPLETE
    tid = rows("""SELECT s.id, s.name, s.file, s.line, s.kind,
                        CASE WHEN b.compiled=1 THEN 0 ELSE 1 END AS dead
                  FROM symbols s LEFT JOIN build_files b ON b.path=s.file
                  WHERE lower(s.name)=lower(?) AND s.kind IN ('subroutine','function','interface')
                  ORDER BY CASE s.kind WHEN 'interface' THEN 0 ELSE 1 END,
                           dead, s.file""", name)
    if not tid:
        # A procedure declared inside an `interface` block has no `symbols` row:
        # its body lives in a C library or another module.  Saying "no definition"
        # for a name that is plainly written in the source is a lie the user
        # cannot check, so fall back to the interface that declares it.
        iface = rows("""SELECT name,file,line FROM interfaces
                        WHERE members LIKE ? ORDER BY file,line""",
                     '%' + name.lower() + '%')
        if iface:
            p(f'{name}: no body in this tree, but DECLARED as a member of '
              f'{len(iface)} interface(s):')
            for inm, f, l in iface:
                p(f'   interface {inm}   {f}:{l}')
            p('   -> interface member (bind(C) or external body): no source here.')
            return
        # Anonymous `interface ... end interface` bodies are deliberately NOT
        # indexed (build_index.py skips the whole block, because its `subroutine`
        # lines are declarations, not bodies).  They are still in the source, so
        # confirm by scanning the tree rather than asserting a negative.
        decl = _scan_decl(name)
        if decl:
            for f, l, kind in decl[:5]:
                p(f'{name}: declared as an EXTERNAL {kind} at {f}:{l}')
            p('   -> anonymous `interface` block: the body is outside this tree')
            p('      (C/Fortran library). It is a declaration, not a definition.')
            return
        # An EXTERNAL name (MPI_PACK, HDF5, ...) has no body in this tree but can
        # have hundreds of call sites.  Saying only "no definition" reads as
        # "the tree never uses it", which is false -- exactly what happened for
        # MPI_PACK: 922 call sites, and zero bytes of output about them.
        nraw = (one("SELECT COUNT(*) FROM calls WHERE lower(callee)=lower(?)",
                    name) or (0,))[0]
        if nraw:
            p(f'{name}: no definition IN THIS TREE, but it IS CALLED -- '
              f'{nraw} call site(s):')
            for cf, cl in rows("""SELECT caller_file, line FROM calls
                                  WHERE lower(callee)=lower(?)
                                  ORDER BY caller_file,line LIMIT 8""", name):
                p(f'   {cf}:{cl}')
            if nraw > 8:
                p(f'   ... {nraw - 8} more')
            p('   -> external routine (library / MPI / HDF5), or a name this '
              'index could not resolve to a definition')
            return
        # r16: `who n_ext` said "no definition" with no way forward -- but n_ext
        # is a NAMELIST variable, not a routine, and `use` answers exactly the
        # question the reader meant.  Point at the verb that can answer.
        _nv = one("""SELECT n.file, n.line FROM nml_vars n
                     LEFT JOIN build_files b ON b.path = n.file
                     WHERE lower(n.var)=lower(?)
                     ORDER BY COALESCE(b.compiled,0) DESC, n.file LIMIT 1""",
                  name)
        if _nv:
            p(f'{name}: no DEFINITION -- it is a namelist variable '
              f'({_nv[0]}:{_nv[1]}), not a routine')
            p(f'  try: jq.py use {name}')
            return True
        _pa = one("SELECT file,line FROM params WHERE lower(name)=lower(?)",
                  name)
        if _pa:
            p(f'{name}: no DEFINITION -- it is a `parameter` constant '
              f'({_pa[0]}:{_pa[1]})')
            p(f'  try: jq.py param {name}')
            return True
        p(f'{name}: no definition'); return True
    # one() returns a ROW (a tuple), not a scalar -- unwrap explicitly, or every
    # f-string prints "(420,)" and .split() dies on a tuple.
    total = (one("SELECT COUNT(*) FROM calls WHERE lower(callee)=lower(?)", name) or (0,))[0]
    p(f'{total} call site(s) name this routine (raw count, regardless of resolution)')
    # More than one definition of the same name means the raw count cannot be
    # split: 78 callers for `initialize` vs 20+1+27+1 resolved looked like the
    # index had lost 29 sites. It had not -- the caller's module decides which
    # copy it reaches, and only some of them are in the compiled set.
    if len(tid) > 1:
        p(f'   ({len(tid)} definitions share this name, so "{total}" cannot be '
          f'split per definition; the resolved counts below are per copy)')
    dead_n = 0
    for sid, nm, sf, sl, kind, is_dead in tid:
        if kind == 'interface':
            # Two very different things land in `interfaces`: a genuine
            # `interface foo / module procedure a, b / end interface`, and a
            # type-bound BINDING line (`procedure :: initialize`), which
            # build_index.py stores with proc='%<type>'. Printing the second
            # as "GENERIC interface" was flatly wrong: `mod_particle_sim.f90:73`
            # is `procedure,pass(sim) :: initialize`, and the same 113
            # `%initialize(...)` sites were then duplicated under all four
            # same-named implementations -- including ones in grids/ and
            # tools/ that the caller can never reach.
            proc = (one("""SELECT proc FROM interfaces
                            WHERE lower(name)=lower(?) AND file=?""", name, sf) or ('',))[0] or ''
            if proc.startswith('%'):
                if len(tid) > 1:
                    p(f'== {nm}  TYPE-BOUND BINDING  (type {proc[1:]} @{sf}:{sl})')
                    p(f'   `procedure :: {nm}` inside type {proc[1:]} -- not a generic')
                    p('   interface. Call sites above were counted under the binding')
                    p(f'   name, so `jq.py who <concrete routine>` is where the bodies')
                    p('   of this type get their real callers.')
                else:
                    p(f'== {nm}  TYPE-BOUND BINDING  (type {proc[1:]} @{sf}:{sl})')
                    p(f'   this is a `procedure :: {nm}` line inside type {proc[1:]}')
                    p(f'   -- NOT a generic interface. Call sites are written '
                      f'`obj%{nm}(...)`,')
                    p(f'   so the `calls` table records the callee as just `{nm}`.')
                    p('   Ask for the concrete routine by name to see its callers.')
                continue
            mems = (one("""SELECT members FROM interfaces
                           WHERE lower(name)=lower(?) AND file=?""", name, sf) or ('',))[0] or ''
            p(f'== {nm}  GENERIC interface  ({sf}:{sl})')
            p(f'   {total} call sites dispatch through this generic; the concrete')
            p('   implementations below therefore show 0 resolved callers.')
            for m in [x.strip() for x in mems.split(',') if x.strip()]:
                loc = rows("""SELECT file,line FROM symbols WHERE lower(name)=lower(?)
                              AND kind IN ('subroutine','function') ORDER BY file""", m)
                for mf, ml in loc[:4]:
                    p(f'     -> {m}  {mf}:{ml}')
                if not loc:
                    p(f'     -> {m}  (declared in the interface, body not found)')
            continue
        if is_dead:
            dead_n += 1
            # ★ When the name has exactly ONE definition and that one is not
            # compiled, the "same-named copies" header is a lie -- there are no
            # other copies. `who ELM_build_variables` printed
            #     -- same-named copies that are NOT compiled for this MODEL ...
            #     == ELM_build_variables ... [DEAD model copy]
            # directly under "1 call site(s) name this routine", with the real
            # call site at mod_elt_matrix_fft.f90:140 never shown. The reader is
            # told both "there is a caller" and "this is only a reference copy",
            # and gets no coordinates at all.
            if len(tid) == 1:
                p(f'== {nm}  ({sf}:{sl})   [DEAD -- the ONLY definition of this '
                  f'name is not compiled]')
                p(f'   active MODEL is {_active_model_upper()}; {sf} belongs to '
                  f'model {sf.split("/")[1] if "/" in sf else "?"}')
                p('   -> this routine is NOT in the binary. Its call sites below '
                  'are real')
                p('      source, but they do not reach this body at run time.')
            else:
                if dead_n == 1:
                    p('   -- same-named copies that are NOT compiled for this MODEL '
                      '(listed for reference only):')
                p(f'== {nm}  ({sf}:{sl})   [DEAD model copy]')
            # Still show the sites: a reader asking "who calls X" needs the
            # coordinates even when the body is dead -- that IS the code they
            # would have to edit if they ever enable this model.
            sites = rows("""SELECT caller_file, caller, line, ctx FROM calls
                             WHERE resolved_id=? ORDER BY caller_file, line""",
                         sid)
            if sites:
                p(f'   {len(sites)} recorded call site(s) for this copy:')
                for cf, cr, cl, ctx in sites[:8]:
                    p(f'      {cf}:{cl}   in {cr}')
                if len(sites) > 8:
                    p(f'      ... {len(sites)-8} more')
            continue
        p(f'== {nm}  ({sf}:{sl})   [COMPILED]')
        # ★ `ctx` says "does this run now?"; `macro` says "was this line even
        # COMPILED for the active MODEL?". `chain` showed both, `who` showed
        # only `ctx`, so a call site under `!IF(JOREK_MODEL==180)` looked
        # identical to an unconditional one -- the reader could not tell that
        # the edge only exists for a model they are not building.
        r = rows("""SELECT caller_file, caller, line, ctx, macro FROM calls
                    WHERE resolved_id=? ORDER BY caller_file,line""", sid)
        r_ctx = [(x[0], x[1], x[2], x[3]) for x in r]
        _mac = {(x[0], x[2]): x[4] for x in r}
        r = r_ctx
        # A concrete implementation of a generic interface has ZERO edges of its
        # own: the parser stores the call under the GENERIC name.  Reporting a
        # bare "0 resolved call sites" then reads as "dead code" -- it happened
        # for `new_particle_puffing`, which `kinetic_main.f90:228` calls on every
        # puff. `knife` already knew this; `who` did not.
        giface = rows("""SELECT name, file, line FROM interfaces
                         WHERE members LIKE ? AND COALESCE(proc,'')=''""",
                      '%' + nm.lower() + '%')
        # A type-bound implementation has ZERO normal edges: call sites are written
        # `obj%do(...)`, so the parser records a callee literally named `do`. Before
        # this check, `do_jorek_timestep` -- the time loop the production binary runs
        # -- reported 0 call sites, i.e. looked dead. A confident zero on the main
        # loop is worse than a missing edge, so bindings are consulted FIRST.
        # `type_bindings WHERE impl=nm` matched every binding whose TARGET is
        # named `initialize` -- including `sobol_state :: initialize` -- and
        # then printed that binding under all four same-named bodies. Pair the
        # binding with the body through the MODULE that declares it, which is
        # the same key the resolver uses.
        mod_body = (one("SELECT scope FROM symbols WHERE id=?", sid) or ('',))[0] or ''
        tb = rows("""SELECT type,binding,file,line FROM type_bindings
                     WHERE lower(impl)=lower(?)""", nm)
        if mod_body:
            keep = []
            for t, bind, bf, bl in tb:
                bmod = (one("""SELECT scope FROM interfaces
                                WHERE lower(name)=lower(?) AND file=?""",
                            bind, bf) or ('',))[0] or ''
                if bf == sf or bmod == mod_body:
                    keep.append((t, bind, bf, bl))
            # Unconditional: when NO binding belongs to this body's module the
            # right answer is the empty list. `if keep:` left the full list in
            # place and re-attributed another type's binding to the grid body.
            tb = keep
        # `%initialize` typed calls are recorded once per (file,line), without
        # any link to WHICH type's binding was invoked. Naively copying all 113
        # of them under each of the 4 implementations printed the same list four
        # times and attached `rng%initialize` (a pcg32_rng!) to the grid
        # utilities' `initialize`. Use the declaring module instead: a call can
        # only reach the binding if the caller's file imports that module.
        # ★ AND use the RECEIVER's declared type when the index has it: `%do(`
        # is declared by ~19 types, so importing mod_event is not enough --
        # kinetic_main:306 is `wall_act_groups(i)%do(...)` (type wall_act_group).
        # Reporting it as a caller of do_jorek_timestep was a wrong edge into the
        # main time loop, the single worst edge this index can draw.
        _has_recv = bool(one("SELECT name FROM pragma_table_info('tb_calls') "
                             "WHERE name='obj_type'"))
        tbc, seen_cs = [], set()
        for _t, bind, _f, _l in tb:
            mod = (one("""SELECT scope FROM interfaces
                           WHERE lower(name)=lower(?) AND file=?""", bind, _f) or ('',))[0] or ''
            if _has_recv:
                cand = rows("""SELECT t.file, t.line, t.binding, t.scope, t.recv,
                                      t.obj_type FROM tb_calls t
                                WHERE lower(t.binding)=lower(?)
                                  AND ( t.file=? OR EXISTS(SELECT 1 FROM uses u
                                         WHERE u.file=t.file AND u.module=?) )
                                ORDER BY t.file, t.line""", bind, _f, mod)
            else:
                cand = [tuple(x) + ('', '') for x in rows(
                    """SELECT t.file, t.line, t.binding, t.scope FROM tb_calls t
                        WHERE lower(t.binding)=lower(?)
                          AND ( t.file=? OR EXISTS(SELECT 1 FROM uses u
                                 WHERE u.file=t.file AND u.module=?) )
                        ORDER BY t.file, t.line""", bind, _f, mod)]
            for cs in cand:
                ot = (cs[5] or '').lower()
                if ot and _t and ot != str(_t).lower():
                    continue        # receiver is another type -- not this binding
                if (cs[0], cs[1]) not in seen_cs:
                    seen_cs.add((cs[0], cs[1]))
                    tbc.append(cs)
        if tb:
            p('   reached through TYPE-BOUND binding(s):')
            for t, bind, bf, bl in tb:
                p(f'     type {t} :: {bind} => {nm}   ({bf}:{bl})')
            # ★ A `deferred` binding has no implementation of its own: the
            # dispatch happens where the BASE type's binding is invoked, i.e.
            # `call this%do(sim)` inside mod_event.run. Without this hop, every
            # deferred binding in the tree reports 0 reachable sites, and the
            # time loop -- which IS a deferred action -- looks unreachable again.
            # Follow: this type -> its parent's `deferred` row -> the sites that
            # call the binding on that base type.
            _defer = []
            for t, bind, bf, bl in tb:
                par = rows("""SELECT type, binding, file, line FROM type_bindings
                               WHERE lower(binding)=lower(?) AND lower(impl)=lower(binding)
                                 AND type<>?""", bind, t)
                for pt, pb, pf, pl in par:
                    sites = rows("""SELECT file, line, scope, recv FROM tb_calls
                                     WHERE lower(binding)=lower(?) AND lower(obj_type)=lower(?)""",
                                 bind, pt)
                    if sites:
                        _defer.append((pt, pb, pf, pl, sites))
            if _defer:
                for pt, pb, pf, pl, sites in _defer:
                    p(f'   DEFERRED through type {pt} :: {pb}   ({pf}:{pl})')
                    p(f'   -> {len(sites)} site(s) call `%{pb}` on a `{pt}` object, '
                      f'and {t} extends it:')
                    for f, l, sc, rv in sites[:6]:
                        p(f'     {f}:{l}  in {sc}   ({rv}%{pb})')
            if tbc:
                p(f'   {len(tbc)} `%{tb[0][1]}(...)` call site(s) in files that '
                  f'import the')
                p('   declaring module, which the `calls` table cannot see (the callee')
                p('   there is just the binding name):')
                for cs in tbc[:8]:
                    f, l, bind, sc = cs[0], cs[1], cs[2], cs[3]
                    rv = cs[4] or '?'
                    ot = cs[5] or ''
                    p(f'     {f}:{l}  in {sc}   ({rv}%{bind}'
                      + (f': {ot})' if ot else ')'))
                if len(tbc) > 8:
                    p(f'     ... {len(tbc)-8} more')
                rv, ot = (cs[4] or '', cs[5] or '') if len(cs) > 5 else ('', '')
                tag = f'   ({rv}: {ot})' if ot else ''
                p(f'     {f}:{l}  in {sc}{tag}')
        if giface and not r:
            for gname, gf, gl in giface:
                gn = (one("SELECT COUNT(*) FROM calls WHERE lower(callee)=lower(?)",
                          gname) or (0,))[0]
                if not gn:
                    continue
                p(f'   NOT dead: this is a concrete implementation of the generic '
                  f'interface `{gname}` ({gf}:{gl})')
                p(f'   {gn} call site(s) name the generic, i.e. they reach this '
                  f'implementation at run time:')
                for cf, cl, cx in rows("""SELECT caller_file, line, ctx FROM calls
                                           WHERE lower(callee)=lower(?)
                                           ORDER BY caller_file,line""", gname)[:8]:
                    p(f'     {cf}:{cl}' + ('  when: ' + cx[:150] if cx else ''))
                p(f'   (see also: jq.py who {gname})')
        # ★ An `external` function is never called with `call`: it appears INSIDE
        # an expression (`sign(dlength(xx_p,xx_0), ddot(...))`). The resolver only
        # records `call` statements, so `calls` is empty by construction and the
        # "no edges of its own" line below read as DEAD CODE for a function with
        # 22 real call sites (`who dlength` / `who spwert` both did this).
        # var_uses already stored every source line that mentions the name, so
        # scan those for `name(` and report them as expression call sites.
        _ext_sites = []
        if not r:
            _is_ext = rows("""SELECT file, line, type FROM locals_vars
                              WHERE lower(name)=lower(?)""", nm)
            _ext = [x for x in _is_ext if 'external' in (x[2] or '').lower()]
            # ★ `locals_vars` missed 2 of the 5 real `external :: spwert`
            # declarations (grids/grid_xpoint_wall.f90:74 and
            # tools/mod_interp_splinear.f90:205). The printed list therefore
            # claimed "declared external at A, B, C" while D and E existed --
            # and one of the three it DID name (grid_upper_xpoint_wall.f90:74)
            # contains no `spwert(` call at all, so the list mixed
            # "declares it" with "uses it" and got both wrong. Read the
            # declarations out of the source and say which of them actually
            # evaluate the function.
            _ext = _external_decls(nm) or _ext
            if _ext:
                _rx = re.compile(r'(?<![A-Za-z0-9_])' + re.escape(nm) + r'\s*\(',
                                 re.I)
                # ★ This used to scan `var_uses.text`, which is NOT a complete
                # record of source lines: the variable extractor drops every line
                # whose LHS it did not record. `si = spwert(...)` at
                # grids/grid_polar_bezier.f90:120 produced NO var_uses row, so
                # `who spwert` listed 4 of its 5 real expression sites and the
                # missing one was invisible -- exactly the "answer disagrees with
                # the source" failure this tool exists to prevent.
                # `var_uses` stays useful as a cheap index of WHICH files to look
                # in; each candidate file is then read in full instead of
                # trusted row by row.
                _cand_files = [f for (f,) in rows("""SELECT DISTINCT file FROM var_uses
                                                     WHERE text LIKE ?""",
                                                 '%' + nm + '%')]
                for (df,) in rows("""SELECT DISTINCT file FROM locals_vars
                                     WHERE lower(name)=lower(?)""", nm):
                    if df not in _cand_files:
                        _cand_files.append(df)
                _seen = set()
                _gaps = []
                for vf in _cand_files:
                    fp = os.path.join(SRC, vf)
                    if not os.path.isfile(fp):
                        continue
                    try:
                        with io.open(fp, encoding='utf-8', errors='replace') as fh:
                            _flines = fh.read().split('\n')
                    except Exception:
                        continue
                    _known = set(l for (l,) in rows("""SELECT line FROM var_uses
                                                       WHERE file=? AND text LIKE ?""",
                                                  vf, '%' + nm + '%'))
                    for _i, _ln in enumerate(_flines, 1):
                        if not _rx.search(_ln):
                            continue
                        # The defining line is itself a match (`FUNCTION SPWERT(..)`).
                        if vf == sf and _i == sl:
                            continue
                        if (vf, _i) in _seen:
                            continue
                        _seen.add((vf, _i))
                        _ext_sites.append((vf, _i, _ln))
                        if _i not in _known:
                            _gaps.append((vf, _i))
                if _gaps:
                    p(f'   (index gap: {len(_gaps)} site(s) below have no var_uses')
                    p('    row -- found by reading the source, not the index)')
                if _ext_sites:
                    _used_files = set(f for f, _l, _t in _ext_sites)
                    _decl_all = ', '.join(f'{f}:{l}' for f, l, _ in _ext)
                    _never = [f'{f}:{l}' for f, l, _ in _ext
                              if f not in _used_files]
                    p(f'   EXTERNAL function -- its call sites are EXPRESSIONS, not '
                      f'`call` statements')
                    p(f'   (declared `external` at {_decl_all}); the `calls` table only '
                      f'records `call`,')
                    p(f'   so 0 edges above is a parser LIMIT, not dead code. '
                      f'{len(_ext_sites)} expression site(s):')
                    for vf, vl, vt in _ext_sites[:8]:
                        p(f'     {vf}:{vl}   {vt.strip()[:110]}')
                    if len(_ext_sites) > 8:
                        p(f'     ... {len(_ext_sites)-8} more '
                          f'(`jq.py grep {nm}` for the full list)')
                    if _never:
                        # ★ `spwert` was declared `external` in 5 files but is
                        # EVALUATED in only 3 of them (grid_upper_xpoint_wall
                        # and grid_xpoint_wall declare it next to `root` and
                        # never call it). Listing a declaration as if it were a
                        # use sent the reader to a file that does not exercise
                        # the function.
                        p(f'   ({len(_never)} declaration(s) only, no `{nm}(` in that '
                          f'file: ' + ', '.join(_never[:4]) + ')')
                    return
        if not r and tb:
            return
        # ★★ Audit r16 WRONG: the COMPILED block counted a call site inside
        # `models/model750/mod_elt_matrix_fft.f90` as one of model600's
        # "2 resolved call sites from 2 files". The resolver matched the name
        # across model copies, but a call compiled into a DIFFERENT model's
        # object file cannot reach this body. Split by whether the CALLER's file
        # is compiled for the active MODEL (the caller decides, not the callee).
        _comp = {x for (x,) in rows("SELECT path FROM build_files WHERE compiled=1")}
        _reach = [x for x in r if (not _comp or x[0] in _comp)]
        _unreach = [x for x in r if _comp and x[0] not in _comp]
        r = _reach
        byf = collections.defaultdict(list)
        for f, c, l, ctx in r:
            byf[f].append((c, l, ctx))
        tiers = collections.Counter(_tier(f) for f in byf)
        prod = sum(v for k, v in tiers.items() if k == 'production')
        note = ''
        if prod and (tiers.get('test') or tiers.get('tool')):
            note = '  <- %d production, %d test, %d tool' % (
                prod, tiers.get('test', 0), tiers.get('tool', 0))
        p(f'   {len(r)} resolved call sites from {len(byf)} files{note}' if r
          else '   (no edges of its own -- see the generic-interface note above)')
        for f in sorted(byf, key=lambda x: ('production' != _tier(x), x)):
            sites = byf[f]
            tag = '' if _tier(f) == 'production' else '  [%s]' % _tier(f)
            p(f'     {f}{tag}   ({len(sites)}) : '
              + ', '.join(f'{c}:{l}' for c, l, _ in sites[:4])
              + (' ...' if len(sites) > 4 else ''))
            for c, l, ctx in sites[:2]:
                if ctx:
                    p(f'         {c}:{l} when: ' + _short_when(ctx, 300))
                m_ = _mac.get((f, l))
                if m_:
                    # ★ Prefixed with `#if:` so it matches what README §0 promises
                    # (`when:` for runtime conditions, `#if:` for compile gates).
                    # Printed bare, the two guards were indistinguishable strokes
                    # of text and the reader could not tell a runtime `if` from a
                    # preprocessor one.
                    p(f'         {c}:{l} #if: ' + _macro_label(m_))
        if _unreach:
            p(f'   (+{len(_unreach)} more edge(s) recorded from files this MODEL does '
              f'NOT compile -- they cannot reach this body: '
              + ', '.join(sorted({x[0] for x in _unreach}))[:160] + ')')

def v_call(name):
    """What does it call (only resolved targets, with file:line).

    ★★ Audit r16 WRONG: `call interp_RZ` opened on
    `util/data_extractor/fortran_process_jorek.f90:2283` -- a copy in a data
    extraction tool that the MODEL600 build never compiles -- and every
    reported target was labelled identically either way. `who` already tags
    dead copies; `call` must too, and it must pick the compiled definition
    first (`effective`-style ordering), or the reader follows the wrong file.
    """
    compiled = set()
    try:
        compiled = {x for (x,) in rows("SELECT path FROM build_files WHERE compiled=1")}
    except sqlite3.OperationalError:
        pass
    d = rows("""SELECT file,line FROM symbols WHERE lower(name)=lower(?)
                AND kind IN ('subroutine','function','program') LIMIT 12""", name)
    ifc = rows("""SELECT name, scope, file, line, members FROM interfaces
                  WHERE lower(name)=lower(?) ORDER BY file""", name)
    if not d and not ifc:
        p(f'no symbol {name}')
        p(f'  try: jq.py find {name}')
        return True
    if ifc:
        # ★★ Audit r16 BLOCKER: `call interp_RZ` answered with a *different*
        # ordinary subroutine of the same name inside util/data_extractor --
        # while the name the build uses is a GENERIC in mod_interp whose members
        # are interp_RZ_0/1/2 (elements/mod_interp.f90:1012/1045/1080). Printing
        # a body for a generic is answering a question nobody asked.
        p(f'{name}: GENERIC interface -- a call does not go to one body:')
        for nm_, sc_, f_, l_, mem_ in ifc:
            tag = '' if (not compiled or f_ in compiled) else \
                '   [interface file NOT compiled in this MODEL]'
            p(f'  in {sc_}   {f_}:{l_}{tag}')
            for m in [x.strip() for x in (mem_ or '').split(',') if x.strip()]:
                got = rows("""SELECT kind,file,line FROM symbols
                              WHERE lower(name)=lower(?) AND kind IN
                              ('subroutine','function') LIMIT 3""", m)
                if not got:
                    p(f'     {m:26s} (no body row -- external/abstract)')
                for kd, f2, l2 in got:
                    t2 = '' if (not compiled or f2 in compiled) else '  [NOT compiled]'
                    p(f'     {m:26s} {kd:10s} {f2}:{l2}{t2}')
        p('')
        p('  => the generic dispatches on the dummy arguments; ask for one body '
          f'by name (e.g. `jq.py call {name}_1`), or use `jq.py chain`.')
        if d:
            p('  same-named plain subroutines elsewhere (NOT this generic):')
            for f, l in d:
                t3 = '' if (not compiled or f in compiled) else '  [NOT compiled]'
                p(f'     {f}:{l}{t3}')
        return
    # compiled definitions first, then declaration order -- the first block a
    # reader sees must be the one the active MODEL actually builds.
    d.sort(key=lambda x: (x[0] not in compiled, x[0], x[1]))
    for f, l in d[:3]:
        tag = '' if (not compiled or f in compiled) else '   [NOT compiled in this MODEL]'
        p(f'== {name}  ({f}:{l}){tag}')
        r = rows("""SELECT c.line, c.callee, s.file, s.line, c.how FROM calls c
                    LEFT JOIN symbols s ON s.id=c.resolved_id
                    WHERE c.caller_file=? AND lower(c.caller)=lower(?)
                    ORDER BY c.line""", f, name)
        res = [x for x in r if x[2]]
        p(f'   {len(r)} call site(s), {len(res)} resolved')
        for ln, cal, tf, tl, how in res:
            dead = '   [target NOT compiled]' if (compiled and tf not in compiled) else ''
            p(f'     L{ln:<6d} {cal:30s} -> {tf}:{tl}   [{how}]{dead}')
        un = [x for x in r if not x[2]]
        if un:
            p(f'   unresolved ({len(un)}): ' + ', '.join(sorted({x[1] for x in un}))[:200])
        if len(d) > 3:
            p(f'   (and {len(d) - 3} more definition(s); narrow with `jq.py find {name}`)')

def v_mod(m):
    r = one("""SELECT name,file,line,doc,n_syms FROM modules WHERE lower(name)=lower(?)""", m)
    if not r:
        p(f'no module {m}'); return True
    nm, f, l, doc, n = r
    p(f'{nm}   {f}:{l}')
    if doc: p(f'  doc: {doc[:300]}')
    p(f'  declares {n} symbols')
    mem = rows("SELECT name,kind,line FROM symbols WHERE lower(scope)=lower(?) AND kind IN ('subroutine','function','type') ORDER BY line", nm)
    for mn, k, ml in mem[:40]:
        p(f'    {k:11s} {mn}  (:{ml})')
    imp = rows("SELECT DISTINCT file FROM uses WHERE lower(module)=lower(?)", nm)
    p(f'  imported by {len(imp)} files:')
    for f2, in imp[:15]:
        p(f'    {f2}')
    if len(imp) > 15: p(f'    ... +{len(imp)-15} more')

def _src_lines(path, line, before=2, after=4, width=104):
    """Print the real source around a line.

    README workflow step 5 was `jq.py file`, which describes a file but shows
    no source at all -- three reviewers walked to the door and found it shut.
    This is the missing half: raw text, with the target line marked.
    """
    fp = os.path.join(SRC, path)
    if not os.path.isfile(fp):
        p(f'   (source not on disk: {fp})')
        return False
    try:
        with io.open(fp, encoding='utf-8', errors='replace') as fh:
            lines = fh.read().split('\n')
    except Exception as e:
        p(f'   (could not read: {e})')
        return False
    hi = min(len(lines), line + after)
    lo = max(1, line - before)
    for i in range(lo, hi + 1):
        mark = '>>' if i == line else '  '
        p(f'   {mark}{i:5d}  {lines[i-1].rstrip()[:width]}')
    return True


def v_file(sub):
    r = rows("""SELECT path,lines,reach_depth,modules,header_doc,chg FROM files
                WHERE lower(path) LIKE ? ORDER BY lines DESC LIMIT 8""", '%'+sub.lower()+'%')
    if not r:
        # ★ 2026-12-10: this was the one verb that returned nothing AND exit 0,
        # so a script could not tell "no such file" from "here it is". Every
        # other verb already refuses with exit 1 on a miss.
        p(f'no file matching {sub!r}'); return True
    show = 3 if len(sub) >= 12 else 1   # a precise path is worth showing at
    for path, ln, depth, mods, hdr, chg in r[:show]:
        p(f'== {path}   {ln} lines   reach_depth={depth}   changed={chg or "-"}')
        if mods: p(f'   modules: {mods}')
        if hdr:  p(f'   header: {hdr[:260]}')
        pr = rows("SELECT name,kind,line FROM symbols WHERE file=? AND kind IN ('subroutine','function','program') ORDER BY line", path)
        if pr: p('   defines: ' + ', '.join(f'{n}(:{l})' for n, k, l in pr[:25]))
        us = rows("SELECT module,only_list FROM uses WHERE file=?", path)
        if us:
            # one `use` per procedure means the same module repeats once per
            # subroutine -- phys_module appeared 7 times for this file, which
            # reads like 7 distinct dependencies. Collapse to a count.
            seen = collections.Counter(u[0] for u in us)
            p('   uses: ' + ', '.join(m + (f'(x{c})' if c > 1 else '')
                                     for m, c in sorted(seen.items())))
        # The header of the FIRST definition, verbatim, so the card answers
        # "what is this file for" without a second command.
        if pr:
            p(f'   head of {pr[0][0]} (line {pr[0][2]}):')
            _src_lines(path, pr[0][2], before=0, after=6)

def _deadmark(f, line, look=12):
    """Warn when a call site sits just under a comment saying it does not work.

    The highest-value trap in this tree: `jorek2_main.f90:458` says
    `! DOES NOT WORK CURRENTLY` and the very next call at `:465`
    (`grid_double_xpoint`) is the one a shortest-path search walks through.
    `probe-entry` proved a stranger follows it and concludes the grid is built
    on that line. A marker is invisible unless printed AT the hop.
    """
    r = rows("""SELECT line,text FROM comments
                WHERE file=? AND line BETWEEN ? AND ?""", f, line - look, line)
    for ln, txt in r:
        low = txt.lower()
        if ('does not work' in low or 'doesnt work' in low
                or 'not work' in low or 'broken' in low or 'deprecated' in low):
            return txt.strip()[:100]
    return ''


def _namefile(sid):
    r = one("SELECT name, file, line FROM symbols WHERE id=?", sid)
    return f'{r[1]}:{r[2]}' if r else '?'


_DEFERRED_CACHE = None


def _deferred_out(sid):
    """Edges that `calls` cannot see: `this%do(...)` where `do` is DEFERRED.

    `calls` stores the callee as the binding name, so a body reached only through
    a deferred binding has ZERO incoming edges in the graph, and `chain` reports
    "no path" for the production time loop. Resolve here: routines that invoke
    `<recv>%<bind>(...)` where the receiver's type declares `<bind>` as
    deferred become callers of every subclass implementation of that binding.
    """
    global _DEFERRED_CACHE
    if _DEFERRED_CACHE is None:
        base = {}
        for t, b in rows("""SELECT DISTINCT type, binding FROM type_bindings
                             WHERE lower(impl)=lower(binding)"""):
            base[(t or '').lower()] = (b or '').lower()
        impls = {}
        for t, b, i in rows("""SELECT type, binding, impl FROM type_bindings
                                WHERE lower(impl)<>lower(binding)"""):
            impls.setdefault((t or '').lower(), []).append((b or '').lower(), )
        _DEFERRED_CACHE = (base, impls)
    base, impls = _DEFERRED_CACHE
    if not base:
        return []
    sf = one("SELECT name, file FROM symbols WHERE id=?", sid)
    if not sf:
        return []
    out = []
    for bf, bl, bind, oty in rows("""SELECT file, line, binding, COALESCE(obj_type,'')
                                       FROM tb_calls WHERE file=?""", sf[1]):
        if base.get((oty or '').lower()) != (bind or '').lower():
            continue                    # not a deferred dispatch
        for pid in rows("""SELECT id, impl FROM symbols s JOIN
                             (SELECT impl FROM type_bindings
                               WHERE lower(binding)=? AND lower(impl)<>lower(binding)) x
                              ON lower(s.name)=lower(x.impl)
                            WHERE s.kind IN ('subroutine','function')""" , bind):
            out.append((bind, pid[0], f'{bf}:{bl}  ({bind} deferred)'))
    return out


def _iface_out(sid):
    """Members of a GENERIC interface, as extra `chain` hops.

    ★ A call to a generic (`call interp_RZ(x, ni, Ri, Zi, ...)`) records
    `resolved_id` = the INTERFACE row, so BFS stopped there and
    `chain update_equil_state interp_RZ_1` answered "no path <= 6 hops" even
    though the real body is the very next hop. `who` already refuses to
    conflate a generic with its members; `chain` must expand it too. Which
    member runs is decided at runtime from the actuals' types, so every member
    is a candidate -- same treatment as `_deferred_out` below.
    """
    r = one("SELECT kind, name, file FROM symbols WHERE id=?", sid)
    if not r or r[0] != 'interface':
        return []
    ir = one("""SELECT members FROM interfaces
                 WHERE COALESCE(proc,'')='' AND lower(name)=lower(?) AND file=?""",
             r[1], r[2])
    if not ir or not ir[0]:
        return []
    out, seen_m = [], set()
    for m in re.split(r'[,\s]+', ir[0]):
        m = m.strip()
        if not m or m.lower() in seen_m:
            continue
        seen_m.add(m.lower())
        # Same-file members first (that is where the generic's module lives),
        # then anything else that defines the name.
        for pid, in rows("""SELECT id FROM symbols
                             WHERE lower(name)=lower(?) AND kind IN ('subroutine','function')
                             ORDER BY (file=?) DESC, (file LIKE 'models/%') ASC, file, line""",
                         m, r[2]):
            out.append((m, pid))
            break
        if len(out) >= 40:
            break
    return out


def _alt_paths(starts, gids, want_len, exclude_key):
    """All OTHER shortest paths of length `want_len`.

    ★ `exclude_key` is the label-tuple of the path already printed. The old
    version accepted `first_hit` (an id) and NEVER USED IT, so the "more paths"
    block re-printed the very path above it: `chain a b` (1 hop) said
    "(1 more path(s) ...): X (unconditional)" and then showed the identical hop.
    A reader counting "are there really two ways to reach this?" was told yes
    when there was one. Comparing label-tuples is what the dedupe below already
    does, so the exclusion belongs there, not in an unused parameter.
    """
    out, seen_paths = [], set()
    if exclude_key:
        seen_paths.add(tuple(exclude_key))
    frontier = [(s, []) for s in starts]
    for _depth in range(want_len):
        nxt = []
        for sid, path in frontier:
            for cid, cal, f, l, ctx, mac in rows("""SELECT c.resolved_id, c.callee,
                                                      c.caller_file, c.line, c.ctx, c.macro
                                               FROM calls c WHERE c.resolved_id IS NOT NULL
                                               AND c.caller_file=(SELECT file FROM symbols WHERE id=?)
                                               AND lower(c.caller)=lower((SELECT name FROM symbols WHERE id=?))""",
                                      sid, sid):
                nxt.append((cid, path + [(f'{cal:28s} {f}:{l}', ctx, mac, '',
                                          '%s@%s:%s' % (cal.lower(), f, l))]))
            for dimpl, dtgt, dctx in _deferred_out(sid):
                nxt.append((dtgt, path + [(f'%{dimpl:26s} DEFERRED', dctx,
                                           'deferred', '',
                                           'deferred@%s' % dimpl.lower())]))
            for mem, mid in _iface_out(sid):
                nxt.append((mid, path + [(f'%{mem:26s} GENERIC member', '',
                                          'generic', '',
                                          'generic@%s' % mem.lower())]))
        if _depth == want_len - 1:
            for sid2, path in nxt:
                if sid2 not in gids or not path:
                    continue
                # 5th element is the stable hop identity (see the note where it
                # is built): callee name + caller coordinates.
                key = tuple(x[4] for x in path)
                if key in seen_paths:
                    continue
                seen_paths.add(key)
                if len(out) < 8:
                    out.append(path)
            break
        frontier = nxt
    return out


def _avoid_path(starts, gids, maxd):
    """Shortest route that does NOT cross a block marked "does not work".

    `v_chain` prints whichever shortest path BFS dequeued first, and for
    `chain JOREK2 define_extension_patch` that was the
    grid_double_xpoint_inside_wall route -- whose source comment literally says
    "DOES NOT WORK CURRENTLY". A reader following that answer edits dead code
    while the live route (`initial_grid:74` -> grid_patches_on_existing_grid:105,
    gated by `extend_existing_grid .and. (n_flux .le. 0)`) is never mentioned.
    Returns the hop list (as built by the BFS) or None.
    """
    seen, frontier = set(starts), [(s, []) for s in starts]
    depth = 0
    while frontier and depth <= maxd:
        nxt = []
        for sid, path in frontier:
            if sid in gids and path:
                return path
            for cid, cal, f, l, ctx, mac in rows("""SELECT c.resolved_id, c.callee,
                                                      c.caller_file, c.line, c.ctx, c.macro
                                               FROM calls c WHERE c.resolved_id IS NOT NULL
                                               AND c.caller_file=(SELECT file FROM symbols WHERE id=?)
                                               AND lower(c.caller)=lower((SELECT name FROM symbols WHERE id=?))""",
                                      sid, sid):
                if cid in seen:
                    continue
                # Skip the hop if the CALL SITE sits under a dead comment.
                if _deadmark(f, l):
                    continue
                seen.add(cid)
                tgt = one("SELECT name,file,line FROM symbols WHERE id=?", cid)
                nxt.append((cid, path + [(f'{cal:28s} at {f}:{l}  ->  {tgt[1]}:{tgt[2]}',
                                         ctx, mac, '')]))
            for dimpl, dtgt, dctx in _deferred_out(sid):
                if dtgt in seen:
                    continue
                seen.add(dtgt)
                nxt.append((dtgt, path + [(f'%{dimpl:26s} DEFERRED dispatch  ->  '
                                           f'{_namefile(dtgt)}', dctx, 'deferred', '')]))
            for mem, mid in _iface_out(sid):
                if mid in seen:
                    continue
                seen.add(mid)
                nxt.append((mid, path + [(f'%{mem:26s} GENERIC member  ->  '
                                          f'{_namefile(mid)}', '', 'generic', '')]))
        frontier = nxt
        depth += 1
    return None


def _string_at(line, pos):
    """The complete quoted literal containing character index `pos`, or None.

    Needed to tell a fabricated namelist (`write(21,*) ' n_radial = 0'`, the
    literal carries the value) from an ordinary log (`write(*,"(A)") 'n_radial= ',
    n_radial`, the value is a separate argument). Scanning the raw line for the
    enclosing quotes is the only way to separate them.
    """
    for q in ("'", '"'):
        n = line.count(q)
        if n < 2:
            continue
        idx = -1
        for _k in range(n):
            idx = line.find(q, idx + 1)
            if idx < 0:
                break
            if idx > pos:
                break
            # is this an opening quote? count preceding quotes of this type
            if line[:idx].count(q) % 2 == 0:
                end = line.find(q, idx + 1)
                if end > pos:
                    return line[idx + 1:end]
    return None


def v_chain(a, b, maxd=6, avoid_dead=False):
    """Shortest call path A -> B over resolved edges (file-level AND name-level).

    Every edge prints the `if (...)` conditions that enclose it (`ctx`) and the
    `#if` gates it sits under (`macro`) -- two orthogonal death mechanisms:
    `ctx` says "does this run now?", `macro` says "was it compiled at all?".
    A path that is shortest is not automatically a path that RUNS:
    `jorek2_main.f90:465` sits under `if (restart .and. my_id==0)` + `if (regrid)`,
    and that block's own comment says DOES NOT WORK CURRENTLY. Read both columns
    before believing the hop. Pass --live to forbid edges under
    `if (regrid)`-style restart-only guards AND edges inside a NEGATED `#if`
    (`#ifndef` / `#else`), which is where code is most likely compiled out.
    """
    starts = [x[0] for x in rows("""SELECT id FROM symbols WHERE lower(name)=lower(?)
                                   AND kind IN ('subroutine','function','program')""", a)]
    if not starts:
        p(f'{a}: no definition'); return True
    goals = rows("""SELECT id,name,file,line FROM symbols WHERE lower(name)=lower(?)
                    AND kind IN ('subroutine','function','program')""", b)
    if not goals:
        p(f'{b}: no definition'); return True
    gids = {g[0] for g in goals}
    # BFS over resolved ids, carrying the textual path
    seen, frontier = set(starts), [(s, []) for s in starts]
    depth = 0
    while frontier and depth <= maxd:
        nxt = []
        for sid, path in frontier:
            if sid in gids:
                p(f'path in {len(path)} hop(s):')
                for step, ctx, mac, dead, _hk in path:
                    p('   ' + step)
                    if ctx:
                        p('       when: ' + _short_when(ctx, 300))
                    if mac:
                        # `!IF(X)` means "compiled with X UNDEFINED", i.e. the
                        # negation of `#if X`. Unmarked, it reads like a typo.
                        g = mac[:120]
                        if g.startswith('!'):
                            g = 'NOT (' + g[1:] + ')  [#else branch of this #if]'
                        p('       gate: ' + g)
                    if dead:
                        p('       \u26a0 DEAD: source comment says "%s"' % dead)
                if any(x[3] for x in path):
                    p('  \u26a0 this path crosses a block marked as not working -- `jq.py dead` lists them')
                # ★ BFS returns the FIRST shortest path, and that path can go
                # through the DEAD branch while a live branch of the SAME length
                # also exists. `chain JOREK2 define_extension_patch` answered
                # with the `grid_double_xpoint_inside_wall` route whose source
                # comment says "DOES NOT WORK CURRENTLY", and never mentioned
                # that `initial_grid:74 -> grid_patches_on_existing_grid:105`
                # reaches the same function in 2 hops and IS the route the code
                # actually takes (`if (extend_existing_grid .and. (n_flux .le. 0))`).
                # Say which path is live when the answer crosses a known-dead
                # block, so the reader is not sent to edit dead code.
                if any(x[3] for x in path):
                    _live = _avoid_path(starts, gids, maxd)
                    if _live:
                        p(f'  \u2714 A LIVE ROUTE OF THE SAME OR SHORTER LENGTH EXISTS '
                          f'({len(_live)-1} hop(s)):')
                        for _ln, (_step, _ctx, _mac, _dk) in enumerate(_live):
                            p(f'     {_step}')
                            if _ctx:
                                p('         when: ' + _short_when(_ctx, 260))
                # ★ There is usually more than one shortest path, and BFS returns
                # whichever it dequeued first. For the time loop that was
                # `kinetic_main.f90:117  when: if (restart) then`, which reads as
                # "the loop only runs on restart" -- the opposite of the truth.
                # Show every other path of the same length, so the reader sees the
                # unconditional one too.
                alts = _alt_paths(starts, gids, len(path),
                                  [x[4] for x in path])
                if alts:
                    p(f'  ({len(alts)} more path(s) of the same length -- read the `when:` before believing one):')
                    for ap in alts[:6]:
                        hops = '  '.join(x[0].strip().split()[0]
                                         for x in ap)
                        # show the LAST guard ON THE EDGE, not the dispatch note:
                        # the deferred hop's ctx is just "file:line (x deferred)",
                        # and printing that as the condition reads like a fact.
                        wh = [x[1] for x in ap if x[1] and 'deferred' not in x[1].lower()]
                        p('    ' + hops + ('   when: ' + _short_when(wh[-1], 160) if wh else '   (unconditional)'))
                return
            for cid, cal, f, l, ctx, mac in rows("""SELECT c.resolved_id, c.callee,
                                                      c.caller_file, c.line, c.ctx, c.macro
                                               FROM calls c WHERE c.resolved_id IS NOT NULL
                                               AND c.caller_file=(SELECT file FROM symbols WHERE id=?)
                                               AND lower(c.caller)=lower((SELECT name FROM symbols WHERE id=?))""",
                                      sid, sid):
                if cid in seen: continue
                if avoid_dead and ctx and 'regrid' in ctx.lower() and 'restart' in ctx.lower():
                    continue
                # ★ `--live` used to also drop every edge under `!IF(...)`, i.e.
                # every #else branch. That is backwards for the ACTIVE model:
                # `!IF(JOREK_MODEL == 180)` is the branch model600 COMPILES, so
                # excluding it made `chain JOREK2 flux_grid --live` answer
                # "no path <= 6 hops" while the plain query shows a clean
                # 1-hop path at jorek2_main.f90:570. A negated #if is only
                # suspect when it negates the model we are indexing.
                if avoid_dead and mac and mac.startswith('!'):
                    inner = mac[1:].upper()
                    act = _active_model_upper()
                    if act and act in inner:
                        continue        # e.g. `!IF(JOREK_MODEL==600)` while 600 is active
                seen.add(cid)
                tgt = one("SELECT name,file,line FROM symbols WHERE id=?", cid)
                # ★ Tag a hop whose target body is not compiled. Without it
                # `chain element_matrix_fft ELM_build_variables` printed
                #     ELM_build_variables  mod_elt_matrix_fft.f90:140 -> construct_variables.f90:86
                # which reads as "ELM_build_variables is defined at :140" (it is
                # a `call` inside element_matrix_fft), and neither endpoint was
                # marked dead although `who`/`knife` do mark them. The left
                # column is the CALLEE NAME plus the CALLER's coordinates -- a
                # reader having to reverse-engineer that is a formatting bug.
                deadtag = '   [DEAD target: not compiled]' if _other_model_copy(
                    tgt[1]) else ''
                # The 5th element is a STABLE identity for the hop: callee name
                # plus caller coordinates. `_alt_paths` builds the same string, so
                # the "already printed" exclusion actually matches -- comparing
                # the human-readable label did not, because the two producers
                # format it differently.
                hopkey = '%s@%s:%s' % (cal.lower(), f, l)
                nxt.append((cid, path + [(f'{cal:28s} at {f}:{l}  ->  {tgt[1]}:{tgt[2]}'
                                          f'{deadtag}',
                                          ctx, mac, _deadmark(f, l), hopkey)]))
            # ★ A deferred binding is a REAL edge and the ONLY one into a body like
            # `do_jorek_timestep`: `call this%do(sim)` in mod_event.run dispatches
            # to whichever subclass `this` points at. The `calls` table cannot see
            # it (the callee there is literally `do`), so `chain kinetic_main
            # do_jorek_timestep` used to answer "no path <= 6 hops" for the
            # production time loop -- which reads as "unreachable". Add those hops.
            for dimpl, dtgt, dctx in _deferred_out(sid):
                if dtgt in seen:
                    continue
                seen.add(dtgt)
                nxt.append((dtgt, path + [(f'%{dimpl:26s} DEFERRED dispatch  ->  '
                                           f'{_namefile(dtgt)}', dctx, 'deferred', '',
                                           'deferred@%s' % dimpl.lower())]))
            for mem, mid in _iface_out(sid):
                if mid in seen:
                    continue
                seen.add(mid)
                nxt.append((mid, path + [(f'%{mem:26s} GENERIC member  ->  '
                                          f'{_namefile(mid)}', '', 'generic', '',
                                          'generic@%s' % mem.lower())]))
        frontier = nxt; depth += 1
    p(f'no path <= {maxd} hops from {a} to {b}'
      + (' (restart-only and negated-#if edges excluded)' if avoid_dead else ''))
    # ★ Say WHICH model this answer holds for. Edges are model-scoped (the
    # `compiled_copy` redirect follows the active MODEL), so a compiled caller
    # can be paired with a callee whose only body lives in an uncompiled model
    # -- and the pair is then genuinely unreachable, while the source has a
    # clean 3-hop path through that model. Printing a bare "no path" hid this:
    # `chain construct_matrix ELM_build_variables` denied
    #   construct_matrix:556 -> elementary_matrix_build:66 ->
    #   element_matrix_fft -> :140 -> :86
    # which is real in model333 and unreachable only because model600's
    # element_matrix_fft is the one on the path.
    am = _active_model_upper()
    p(f'   this answer is for the ACTIVE MODEL ({am}); a hop whose target body '
      f'is only in another model is unreachable BY CONSTRUCTION')
    for label, sids in ((a, starts), (b, [g[0] for g in goals])):
        for sid in sids:
            fl = one("SELECT file FROM symbols WHERE id=?", sid)
            if fl and _other_model_copy(fl[0]):
                p(f'   note: `{label}` is defined only in {fl[0]} '
                  f'[NOT compiled] -- try `jq.py build {fl[0]}` to see which '
                  f'model is live')


def v_dead(sub=None):
    """Call sites that sit under a comment saying the code does not work.

    Optional FILE filter. It used to accept the argument and ignore it: the
    audit ran `dead jorek2_main.f90` and got the same 19 tree-wide rows, with
    nothing saying the filter had been dropped (silent wrong scope).
    """
    hits = []
    _filter = (sub or '').lower()
    for f, line, text in rows("""SELECT file,line,text FROM comments
                                 WHERE text LIKE '%does not work%'
                                    OR text LIKE '%doesnt work%'
                                    OR text LIKE '%not working%'
                                    OR text LIKE '%deprecated%'"""):
        if _filter and _filter not in f.lower():
            continue
        for cal, cl, ctx, mac in rows("""SELECT callee,line,ctx,macro FROM calls
                                          WHERE caller_file=? AND line BETWEEN ? AND ?
                                          AND resolved_id IS NOT NULL""",
                                      f, line, line + 8):
            hits.append((f, line, text.strip()[:90], cal, cl))
    if _filter:
        p(f'(filtered to files matching {sub!r})')
    if not hits:
        p('no call sites found under "does not work" comments'
          + (f' in files matching {sub!r}' if _filter else ''))
        return True
    p(f'{len(hits)} call site(s) under a "does not work / not working / deprecated" comment:')
    p('  (a shortest-path search will happily route through these)')
    for f, line, text, cal, cl in hits:
        p('  %s:%d  "%s"' % (f, line, text))
        p('      -> calls %s at :%d' % (cal, cl))

def v_entry():
    """The 96 programs in this tree, split by what they actually are.

    Bare listing was useless to a stranger: 96 names, no way to tell the solver
    from a benchmark. `entries.program`/`depth` were always empty; the `programs`
    table (build/fix_entries_and_lines.py) adds the split and the build flag.
    """
    have = one("SELECT name FROM sqlite_master WHERE type='table' AND name='programs'")
    if have:
        r = rows("""SELECT name,file,line,kind FROM programs
                     ORDER BY CASE kind WHEN 'main' THEN 0 WHEN 'tool' THEN 1
                              WHEN 'diagnostic' THEN 2 WHEN 'other' THEN 3 ELSE 4 END,
                              name""")
        kinds = {}
        for _n, _f, _l, k in r:
            kinds[k] = kinds.get(k, 0) + 1
        kindsum = '  '.join('%s=%d' % (k, v) for k, v in sorted(kinds.items()))
        p('%d programs: %s' % (len(r), kindsum))
        cur = None
        for n, f, l, k in r:
            if k != cur:
                cur = k
                label = {'main': 'MAIN EXECUTABLES (make targets)',
                         'diagnostic': 'DIAGNOSTIC / POST-PROCESSING TOOLS',
                         'test': 'TESTS, EXAMPLES, BENCHMARKS (not deliverables)',
                         'tool': 'BUILD / SCRIPT TOOLS',
                         'other': 'OTHER PROGRAMS'}.get(k, k.upper())
                p('')
                p('  --- %s' % label)
            p('  %-36s %s:%d' % (n, f, l))
        return
    r = rows("""SELECT name,file,line FROM symbols WHERE kind='program' ORDER BY file""")
    p('%d programs (separate executables / entry points):' % len(r))
    for n, f, l in r:
        p('  %-30s %s:%d' % (n, f, l))

def v_knife(*kw):
    """Where do I cut to change behaviour X?  Ranked modification entry points."""
    if not kw or all(w == '--all' for w in kw):
        p('usage: jq.py knife <keyword>   e.g. knife xpoint | knife puff | knife regrid')
        p('       knife --all <keyword>    print the whole ranked list, not the top 18')
        return
    want_all = '--all' in kw
    q = ' '.join(w for w in kw if w != '--all').lower()
    # ★ Several words = ALL of them must match, not the whole string as one
    # substring. `knife "grid rebuild"` used to answer `no routine name/doc
    # matches 'grid rebuild'` even though dozens of routines mention either
    # word -- the query was literally LIKE '%grid rebuild%'.
    words = [w for w in q.split() if w and w != '--all']
    if not words:
        p('usage: jq.py knife <keyword...>')
        return

    def _cands(word_list):
        conds = ' OR '.join(["(lower(s.name) LIKE ? OR "
                             "lower(COALESCE(s.doc,'')) LIKE ?)"] * len(word_list))
        args = []
        for w in word_list:
            args.extend(['%' + w + '%', '%' + w + '%'])
        sql = ("""SELECT s.id, s.name, s.file, s.line, s.kind, s.fan_in, s.doc,
                         COALESCE(bf.compiled, 0) AS compiled
                  FROM symbols s LEFT JOIN build_files bf ON bf.path = s.file
                  WHERE (""" + conds + """)
                    AND s.kind IN ('subroutine','function')
                  ORDER BY s.file, s.line""")
        hit = rows(sql, *args)
        # AND semantics: keep only rows that match EVERY word somewhere
        #
        # ★ Substring matching turned `knife eta` (a real namelist key with 145
        # read sites) into 52 routines, ALL of them false positives: `eta` is
        # three characters and sits inside `theta`/`beta`/`getattr`. The
        # ranked list then had `transform_qttys` first (matched `theta_mag`)
        # and `binary_elastic_collision` ("scattering angle Theta") second --
        # a stranger follows that ranking, greps for `eta`, finds only `theta_mag`,
        # and concludes the knob does not exist. Require a WHOLE WORD.
        keep = []
        for row in hit:
            blob = (row[1] + ' ' + (row[6] or '')).lower()
            if all(re.search(r'[\W_]%s[\W_]' % re.escape(w.lower()), ' ' + blob + ' ')
                   for w in word_list):
                keep.append(row)
        return keep

    # Candidates: name OR doc mentions the keyword(s).
    #
    # ★ Dead model copies used to swamp this list. `knife boundary_conditions`
    # printed 14 candidates and EVERY one was a models/modelXXX copy; the single
    # COMPILED implementation (model600) never appeared. `build_files.compiled`
    # already holds the answer and the `build` verb already uses it -- knife
    # simply did not join it. Prefer the compiled copy, drop the dead duplicates
    # to a footnote, and never let a duplicate outrank a live one.
    # (Both branches were `_cands(words)` -- the conditional was a no-op left
    # over from an experiment where a multi-word query was meant to take a
    # different path. Removed 2026-12-10: the AND semantics live inside
    # `_cands`, so there is only one call to make.)
    r = _cands(words)
    # ★ PRECEDENCE. If the query is EXACTLY a namelist key, the key answer must
    # come first, even when routines also match. `knife eta` returned 52
    # substring routines and never reached the key branch below, so the reader
    # never saw `eta = 1.d-5` (preset_parameters.f90:41), `eta_t_dependent
    # = .true.` (:27), or the three real guards -- i.e. the answer to "how do I
    # change resistivity" was 18 innocent routines and 192 fake branch headers.
    # Same for `psi`, `vi`, `T`: short names always lose to substring noise.
    _exact_key = one("""SELECT var FROM nml_vars WHERE lower(var)=?""",
                     (words[0].lower() if len(words) == 1 else q.strip().lower()))
    # `one()` returns a ROW TUPLE, not a string. Failing to unwrap it made
    # `_exact_key.lower()` raise AttributeError on every key query.
    _exact_key = _exact_key[0] if _exact_key else None
    if not r and len(words) > 1:
        # ★ Relaxing to ANY and then ranking 96 routines is not a degraded
        # answer, it is a wrong one: `knife "grid rebuild"` printed 18 hits
        # including `neutral_outer_domain_build`, `L2Dinterp`, `initialize`,
        # with the real target (define_extension_patch) seventh. A stranger
        # cannot tell which of 18 is the seam, so the answer reads as
        # "everything is a candidate". Refuse instead, and say what to try.
        anyhit = []
        seen_any = set()
        for w in words:
            for row in _cands([w]):
                if row[0] not in seen_any:
                    seen_any.add(row[0])
                    anyhit.append(row)
        p(f'no routine matches ALL of {words}'
          + (f' ({len(anyhit)} match at least one word -- too many to rank).'
             if len(anyhit) > 3 else '.'))
        p('')
        p('  Two words joined by a space is an AND here, not a fuzzy search.')
        p('  Try ONE word, or the exact namelist key / routine name:')
        for w in words[:4]:
            n = len(_cands([w]))
            # ★ `(no routine)` was appended to EVERY word, including words that
            # ARE namelist keys. `knife "n_radial n_pol"` therefore advised
            # `jq.py knife n_radial   (no routine)` -- and running it answers
            # "'n_radial' is an EXACT namelist key" straight away. The hint
            # contradicted the tool's own output, so the reader concludes the
            # key does not exist. Say which kind of miss it is.
            if n:
                _tag = f'   ({n} routine(s))'
            elif one("""SELECT 1 FROM nml_vars WHERE lower(var)=?
                          UNION SELECT 1 FROM params WHERE lower(name)=?""",
                     w.lower(), w.lower()):
                _tag = '   (not a routine, but IS a namelist key/constant -- use `jq.py nml` / `param`)'
            else:
                _tag = '   (no routine and no such namelist key)'
            p(f'    jq.py knife {w}{_tag}')
        p('')
        p('  Words that co-occur in a DOC sentence are not a seam -- a seam is a')
        p('  line that TESTS a key. `jq.py knife <key>` prints exactly those.')
        # Same rule as the single-word miss above: a refusal is not a success.
        sys.exit(1)
    if _exact_key:
        p(f'{q.strip()!r} is an EXACT namelist key -- answering that first '
          f'(routine matches, if any, are listed after):')
        # because the verb only looked at routine names and doc sentences.
        # The user's actual question ("I want the RZ grid not to rebuild from
        # eqdsk, where do I cut?") is about a KEY, so resolve the key first and
        # then show which routines consume it.
        keyrows = rows("""SELECT DISTINCT var FROM nml_vars
                          WHERE lower(var) LIKE ? ORDER BY var""",
                       '%' + q.strip() + '%')
        # ★ An exact hit must LEAD. `eta` LIKE-matches 22 keys
        # (eta, eta_araz_*, eta_coul_log_dep, ..., pellet_theta, sig_theta,
        # t_max_eta, time_evol_theta, xtheta); printing 8 of them alphabetically
        # put `eta_araz_const` first and buried the key the user actually typed.
        # Move the exact match to the front and keep the rest as context.
        keyrows = [(k,) for (k,) in keyrows if k.lower() != q.strip().lower()]
        _exact_key_list = [(_exact_key,)]
        if _exact_key:
            keyrows = _exact_key_list + keyrows
        if keyrows or _exact_key:
            if not _exact_key:
                p(f'no routine name matches {q!r}, but it IS a namelist key:')
            for (k,) in keyrows[:8]:
                p('')
                p(f'  {k}   (namelist key -- see `jq.py nml {k}`)')
            p('')
            p('  where it is consumed:  jq.py use <key>')
            # Named after a routine argument, a key reaches its consumers as a
            # module variable, so this list is usually EMPTY -- printing the
            # heading alone read like a rendering bug ('regrid' showed nothing).
            # ★ Only the EXACT key gets the full analysis block. `eta`
            # LIKE-matches 22 keys and the old code ran the whole
            # GATED/DECIDES/CHEAPEST/fan_in analysis for FOUR of them -- ~120
            # lines of output where the user asked one question about `eta`.
            # The near-matches are context ("did you mean eta_t_dependent?"),
            # not four separate answers.
            for (k,) in keyrows[:4]:
                if _exact_key and k.lower() != _exact_key.lower():
                    p(f'  -- {k}: (near match, not the key you typed) '
                      f'-> jq.py knife {k}')
                    continue
                got = rows("""SELECT name, file, line FROM symbols
                              WHERE kind IN ('subroutine','function')
                                AND lower(COALESCE(args,'')) LIKE ?
                              ORDER BY file, line LIMIT 12""",
                           '%' + k.lower() + '%')
                if got:
                    p(f'  -- {k}: {len(got)} routine(s) receive it as an argument')
                    for nm, f_, ln_ in got[:6]:
                        p(f'       {nm}   {f_}:{ln_}')
                else:
                    p(f'  -- {k}: no routine takes it as an argument; it is read '
                      f'from the module -- use `jq.py use {k}`')
                # ★ The heading alone was useless: `knife grid_to_wall` -- the
                # most natural keyword for "make the grid reach the wall" --
                # matched no ROUTINE and then only said "it is a namelist key".
                # What the reader actually wants is the CALL the key switches
                # on: `if (grid_to_wall) then call grid_double_xpoint_inside_
                # wall(...)`. Pull those out of calls.ctx -- that is the seam.
                gated = rows("""SELECT c.callee, c.caller_file, c.caller, c.line, c.ctx
                                  FROM calls c
                                 WHERE COALESCE(c.ctx,'')<>''
                                 ORDER BY c.caller_file, c.line""")
                # ★ Filter in Python with a whole-token test. The SQL was
                # `lower(ctx) LIKE '%eta%'` and `eta` matches `beta`, `theta`
                # and `psitheta_plot`: `knife eta` claimed `find_RZ`, `interp`,
                # `neo_coef`, `interp_RZ` and `SOLVP3` are "GATED BY eta" -- five
                # guards named a keyword that is not in their condition.
                gated = [g for g in gated if _word_hit(g[4], k)]
                seen_cal = set()
                shown = 0
                for cal, cf, cr, cl, ctx in gated:
                    if cal in seen_cal or shown >= 6:
                        continue
                    seen_cal.add(cal)
                    shown += 1
                    p(f'     GATED BY {k}: call {cal}   {cf}:{cl}  in {cr}')
                    if ctx:
                        # Never truncate a guard: one level per line, full text.
                        _print_gate_chain(ctx, '        when: ')
                # ★ SAY WHAT WAS HIDDEN. The cap is 6 callees (a 17-site key
                # used to print six and stop), and dedupe-by-callee hides
                # SECOND sites of an already-shown routine -- jorek2_main:463/
                # :465/:468 (the restart+regrid path) vanished behind their
                # same-named twins in mod_flux_grid. Silent omission is the
                # exact failure this index exists to prevent, so count both
                # losses and name the verb that shows the rest.
                # Counts come straight from the SITE list, not from set
                # arithmetic (the first version subtracted the wrong sets and
                # printed "0 extra site(s)" when three were hidden).
                _hidden_cap = len(set(g[0] for g in gated) - seen_cal)
                _hidden_same = len([g for g in gated
                                    if g[0] in seen_cal]) - shown
                if _hidden_cap or _hidden_same > 0:
                    p('     ... %d more callee(s) gated by this key, and %d '
                      'extra site(s)' % (_hidden_cap, max(_hidden_same, 0)))
                    p('         of already-shown callees -- `jq.py use %s` '
                      'lists every site' % k)
                if not shown:
                    p(f'     (no recorded call is guarded by {k} in the index)')
                # ★ BRANCH HEADERS. `GATED BY` above lists the CALLS the key
                # switches on; what a user cutting behaviour needs first is the
                # line that DECIDES, i.e. `if (corner_block(i_ext) .eq. 1) then`
                # (define_extension_patch.f90:581, :1216, :1284). Those lines
                # carry no call, so `calls.ctx` never surfaces them on their own
                # -- `jq.py use corner_block` printed all three while `knife`
                # printed none, and the two answers disagreed at the exact seam.
                _BR = re.compile(r'if\s*\(|else\s*if\s*\(|select\s*case|where\s*\('
                                 r'|\.eq\.|\.ne\.|\.gt\.|\.lt\.|\.ge\.|\.le\.', re.I)
                brs = []
                _brs_sl = []
                for bf_, bl_, bt_ in rows("""SELECT file, line, text FROM var_uses
                                             WHERE in_scope=1
                                             GROUP BY file, line
                                             ORDER BY file, line"""):
                    s_ = (bt_ or '').split('!')[0]
                    # whole-token test, not `instr` substring
                    if not _word_hit(s_, k):
                        continue
                    if _BR.search(s_):
                        # ★ Same rule as the `branch headers` block below: a
                        # single-line `if (cond) stmt` is NOT a branch header.
                        # `jorek2_main.f90:545  if (.not. RZ_grid_inside_wall)
                        # call check_grid(...)` was listed under "DECIDES ON",
                        # where a reader expects "edit the condition to change
                        # the behaviour" -- but that line has one branch and
                        # nothing to switch to.
                        _c2, _b2 = _tested_cond(s_)
                        if _c2 and _word_hit(_c2, k) and not _b2:
                            _brs_sl.append((bf_, bl_, s_.strip(), _c2))
                            continue
                        brs.append((bf_, bl_, s_.strip()))
                if brs:
                    p(f'     DECIDES ON {k} -- {len(brs)} branch header(s):')
                    for bf_, bl_, bt_ in brs[:10]:
                        p(f'       {bf_}:{bl_}   {_short_when(bt_, 150)}')
                    if len(brs) > 10:
                        p(f'       ... {len(brs)-10} more (jq.py use {k})')
                if _brs_sl:
                    p(f'     ALSO CONDITIONAL on {k} ({len(_brs_sl)} single-line '
                      f'if, no `then` -- a one-off action, not a switch):')
                    for bf_, bl_, bt_, _c2 in _brs_sl[:4]:
                        p(f'       {bf_}:{bl_}   {_short_when(bt_, 150)}')

                # ★ Also rank the routines that CONSUME the key: they are in
                # var_uses.scope. Least-called = the cleanest place to cut.
                # GROUP BY scope alone merged the per-MODEL copies: models/model001
                # and models/model600 both declare `boundary_conditions`, so one
                # file got credited with the whole tree's 21 reads while the
                # COMPILED copy (model600) showed 0. Group by (scope, file) and
                # resolve each row to its own file, then rank compiled copies
                # first -- `fan_in=0` in a non-compiled model dir means "this
                # model is not built", not "nobody calls it".
                cons = rows("""SELECT scope, file, COUNT(*) AS n FROM var_uses
                               WHERE var=? AND in_scope=1 AND COALESCE(scope,'')<>''
                               GROUP BY scope, file ORDER BY n DESC""", k.lower())
                _am = _active_model_upper()
                _amdir = _am.lower()   # build_meta already stores 'model600'
                cand = []
                dropped = []
                for sc, cf, n_ in cons:
                    # ★ `program` must be included, and any miss must be SAID.
                    #
                    # This query used to filter to subroutine/function only and
                    # then `if not d: continue` -- silent. The diagnostics tool
                    # `jorek2_get_new_extension_patch_connections` is a
                    # `program`, and it is a real consumer
                    # (jorek2_get_new_extension_patch_connections.f90:71), so it
                    # vanished without a word. The totals still looked right
                    # because one genuine read was lost while a write
                    # (preset_parameters.f90:766, the default) was miscounted as
                    # a read -- two errors cancelling. Both are fixed now, so the
                    # filter must be widened AND a miss must be reported.
                    d = one("""SELECT file, line, fan_in FROM symbols
                                WHERE lower(name)=lower(?) AND kind IN
                                  ('subroutine','function','program')
                                  AND file=? 
                                ORDER BY file LIMIT 1""", sc, cf)
                    if not d:
                        dropped.append((sc, cf, n_))
                        continue
                    dead = _other_model_copy(cf)
                    cand.append((1 if dead else 0, d[2] or 0, sc, d[0], d[1], n_))
                if cand:
                    # ★ "least-called = cleanest cut" is BACKWARDS for a knob.
                    # `preset_parameters` has fan_in=29 and was therefore ranked
                    # LAST -- yet preset_parameters.f90:765 (`corner_block = 0`)
                    # is the single cheapest place to change the default, and
                    # `jq.py use` already marks that line `D`. What fan_in
                    # actually predicts here is "how many call sites you would
                    # have to touch if you edited the BODY", not "how cheap the
                    # edit is". Two different edits, two different orders, and
                    # the reader must be told which list they are looking at.
                    #
                    # Keep both, but lead with the two that are genuinely
                    # cheapest: the DEFAULT (one line, `D`) and the DECIDER
                    # (a branch header). Then list the rest by fan_in.
                    cand.sort(key=lambda x: (x[0], x[1], -x[5]))
                    _defscope = None
                    for sc, cf, _n_ in cons:
                        # "the default lives here" = the file is the preset/init
                        # module AND it assigns the key (a `D` row in `use`).
                        if ('preset' not in cf.lower()
                                and 'initialise' not in cf.lower()):
                            continue
                        # `LIKE '%key =%'` failed on `corner_block         = 0`
                        # -- the tree aligns defaults with runs of spaces, so an
                        # exact-whitespace pattern matched nothing and the
                        # CHEAPEST-CUT line silently never printed. Compare
                        # after collapsing whitespace instead.
                        _asm = [r_ for r_ in rows(
                            """SELECT line, text FROM var_uses
                               WHERE var=? AND file=? AND in_scope=1
                               ORDER BY line""", k.lower(), cf)
                            if re.match(r'%s\s*=' % re.escape(k.lower()),
                                        ' '.join(r_[1].split()).lower())]
                        if _asm:
                            _defscope = (sc, cf, _asm[0][0])
                            break
                    if _defscope:
                        p(f'     CHEAPEST CUT: the default is set in '
                          f'{_defscope[0]} ({_defscope[1]}:{_defscope[2]}) -- '
                          f'one line, no call site involved')
                    p('     rank these by fan_in -- fan_in counts call sites of the '
                      'BODY,')
                    p('     so a high number here means "editing this body touches '
                      'many callers",')
                    p('     NOT "expensive to cut"')
                    # `--all` was a no-op on this path: the slice was hard-coded to
                    # 8, so `knife grid_to_wall --all` printed byte-identical
                    # output and silently hid the rest of the shortlist.
                    lim = len(cand) if want_all else 8
                    for dead, fi_, sc, f_, l_, n_ in cand[:lim]:
                        p(f'       fan_in={fi_:3d}  {sc:34s} {f_}:{l_}   '
                          f'({n_} site(s) reading {k})'
                          + ('   [not compiled]' if dead else ''))
                    if len(cand) > lim:
                        p(f'       ... {len(cand)-lim} more candidate(s) -- '
                          f'`jq.py knife --all {k}` prints them')
                if dropped:
                    # A consumer that is not a subroutine/function/program is
                    # usually a module-level initialiser or an interface body.
                    # Never let it disappear silently: the reader was about to
                    # use this list as "the complete set of places to cut".
                    p(f'     {len(dropped)} consumer scope(s) could not be '
                      f'resolved to a routine definition:')
                    for sc, cf, n_ in dropped[:6]:
                        p(f'       {sc:34s} {cf}   ({n_} site(s))')
                        p(f'         -> `jq.py use {k}` shows the lines')
            p('')
            p(f'  To find the KEY itself:    jq.py nml {keyrows[0][0]}')
            p(f'  To see every consumer:     jq.py use {keyrows[0][0]}')
            return
        p(f'no routine name/doc matches {q!r}')
        return
    # group by name; if ANY copy of a name is compiled, keep only those copies
    byname = {}
    for row in r:
        byname.setdefault(row[1].lower(), []).append(row)
    live, dead = [], []
    for lst in byname.values():
        comp = [x for x in lst if x[7]]
        if comp:
            live.extend(comp)
            dead.extend([x for x in lst if not x[7]])
        else:
            live.extend(lst)
    r = live
    n_dead = len(dead)

    # file-level "who is reachable from production": a routine defined in a file
    # that some other file calls into is more likely to be live than a test helper.
    live_files = {f for (f,) in rows(
        """SELECT DISTINCT caller_file FROM calls""")}

    # ★ fan_in must NOT select. It used to put `verify_nearest_position` (a
    # self-check helper with one caller) ABOVE `find_xpoint` (the only routine
    # in the whole tree that computes where the X-point is, 21 callers). In
    # JOREK "few callers" is systematically anti-correlated with "the knob":
    # geometry utilities are called everywhere, and the knobs sit at fan_in 5-30.
    # So: fan_in only DEMOTES the very widely called (they are shared plumbing),
    # and a doc sentence is what actually marks a knob.
    # ★ A routine reachable only through a generic interface has fan_in == 0 by
    # name, yet it is very much alive: `new_particle_puffing` is declared as a
    # module procedure of `particle_puffing` (interfaces row at
    # particles/mod_particle_puffing.f90:57) and is called as
    # `particle_puffing(...)` at particles/kinetic_main.f90:228. Reporting it as
    # dead is a hard error, so resolve the dispatch count before scoring.
    iface_calls = {}
    try:
        # ⚠ `COALESCE(proc,'')=''` is essential: the `interfaces` table ALSO holds
        # type-bound binding rows (`proc='%<type>'`). Counting them as generic
        # interfaces made every `do_*` implementation inherit the tree-wide
        # `callee='do'` count -- six unrelated bindings all printed
        # "callers=N + 14 via generic do", where 14 was just how many `%do(`
        # sites exist in the whole tree. A constant presented as a per-routine
        # number is worse than no number.
        for (gname, members) in rows("""SELECT name, members FROM interfaces
                                        WHERE members IS NOT NULL
                                          AND COALESCE(proc,'')=''"""):
            n = one("""SELECT COUNT(*) FROM calls WHERE callee=?""", gname)
            cnt = (n[0] if n else 0)
            for m in re.split(r'[,\s]+', members or ''):
                if m.strip():
                    iface_calls.setdefault(m.strip().lower(), []).append(
                        (gname, cnt))
    except Exception:
        iface_calls = {}

    def effective_fan_in(fi, name):
        """name-based fan_in, but a generic-interface member inherits the
        dispatch count of the interface that exposes it."""
        hit = iface_calls.get(name.lower())
        if hit:
            return max([cnt for _g, cnt in hit] + [fi or 0]), hit[0][0]
        return (fi or 0), None

    def score(fi, doc, f, compiled, name):
        s = 0.0
        if doc and len(doc) >= 12:
            s -= 12.0                                   # documented = a real knob
        else:
            s += 3.0
        if fi is None or fi == 0:
            # maybe type-bound or generic-dispatched: jq.py who explains it,
            # call it neutral-and-flagged rather than dead.
            s += 9.0
        elif name.lower() in iface_calls:
            s += 1.0                                    # live, via a generic
        elif fi >= 40:
            s += 8.0                                    # shared plumbing
        elif fi >= 12:
            s += 3.0
        # ★★ Audit r13: this was `+7.0` -- a POSITIVE bonus for living in a
        # test file. The intent was "mark it", the effect was "promote it":
        # `knife flux_grid` ranked `default_flux_grid`
        # (particles/benchmarks/projection/projection_helpers.f90:134, 9 callers,
        # every one of them a benchmark) ABOVE the real production routine
        # `flux_grid` (core/mod_flux_grid.f90:14, 2 callers) -- so the top
        # ranked "modification entry point" was a test fixture. A test helper
        # is where you VERIFY a change, never where you make one. Penalise it,
        # and penalise harder than a negatable bonus so it can never outrank
        # live production code with the same documentation.
        if 'test' in _tier(f):
            s += 26.0
        if not compiled:
            s += 12.0                                   # not in the compiled set
        # ★ Post-processing / plotting code is not a modification entry point
        # for physics behaviour. `knife "grid rebuild"` answered with
        # `prepare_vtk_grid` (writes a VTK file) and `grid_diagnostics` (a
        # postproc printer) ranked above the actual grid builders.
        fl = f.lower()
        if ('/plots/' in fl or fl.startswith('plots/') or 'postproc' in fl
                or 'jorek2vtk' in fl or 'jorek2_postproc' in fl
                or '/tests/' in fl or '/diagnostics/' in fl):
            s += 14.0
        # ... and the same for routines whose NAME says they are an output
        # product. `prepare_vtk_grid` lives in communication/mod_vtk.f90, which
        # the path check above cannot see. It writes a VTK file; you cannot
        # change grid-building physics there.
        nl = name.lower()
        for bad in ('_vtk', 'vtk_', '_plot', 'plot_', '_diagnostic',
                    '_write', 'write_', 'postproc', '_export_'):
            if bad in nl:
                s += 14.0
                break
        return s

    # ★ A single misspelt word fell all the way through to the ranking printout:
    # `knife zzzznotathing` printed "0 routine(s) mention 'zzzznotathing'; ranked
    # modification entry points:" with NOTHING under it, and exited 0. Empty
    # output under a confident heading is the worst possible answer -- a script
    # or a cold reader takes exit 0 + a heading as "there is nothing to change".
    # Refuse explicitly, say which of the three things it might have meant, and
    # exit non-zero so a pipeline fails loudly.
    if not r:
        p(f'no routine name or doc sentence matches {q!r}.')
        if len(words) == 1:
            _n = one("""SELECT 1 FROM nml_vars WHERE lower(var)=?
                          UNION SELECT 1 FROM params WHERE lower(name)=?
                          UNION SELECT 1 FROM components WHERE lower(name)=?""",
                     words[0], words[0], words[0])
            if _n:
                p(f'  but {words[0]!r} IS a namelist key / constant / component name --')
                p(f'  try:  jq.py nml {words[0]}   |   jq.py param {words[0]}   |   '
                  f'jq.py use {words[0]}')
            else:
                p(f'  {words[0]!r} is neither a routine name, a doc word, nor a')
                p('  namelist key in this index -- check the spelling, or use')
                p('  `jq.py search` for a free-text scan.')
                # ★ `knife rzgrid` and `knife rz-grid` both refused cold while
                # `rz_grid_inside_wall` existed and was exactly what the reader
                # meant. Name the near misses rather than making them guess.
                _sg, _why = _suggest(words[0])
                if _sg:
                    p(f'  did you mean{"" if _why == "exact-modulo-punctuation" else " (fuzzy)"}? '
                      + ', '.join(_sg))
                    for _x in _sg[:2]:
                        p(f'    jq.py knife {_x}')
        else:
            p('  (multi-word queries are ANDed; try each word alone)')
        sys.exit(1)

    # 18 is a screenful, not a limit -- but with no way to widen it, a 96-match
    # answer was unreadable: you could not tell whether the label you wanted was
    # ranked 19th or absent. `knife --all <kw>` prints the whole shortlist.
    n_show = len(r) if want_all else 18
    r2 = sorted(r, key=lambda x: (score(x[5], x[6], x[2], x[7], x[1]), x[5]))[:n_show]
    n_trunc = len(r) - len(r2)
    p(f'{len(r)} routine(s) mention {q!r}; ranked modification entry points:')
    if n_dead:
        p(f'  ({n_dead} dead model-copy duplicate(s) hidden -- they are not compiled)')
    if n_trunc:
        p(f'  (showing {len(r2)} of {len(r)} -- refine the keyword to narrow)')

    for sid, nm, f, ln, kind, fi, doc, compiled in r2:
        tier = _tier(f)        # fan_in counts EVERY caller, including 21 dead model copies. For
        # boundary_conditions_add_RHS that inflated 9 real callers to 95 --
        # a 10x phantom that makes a live seam look like shared plumbing.
        # One guard per call site, and it must be the SAME guard `who` shows.
        # The var_uses.gate column is per-variable and renders `else` branches
        # with their positive condition, so using it here made knife print
        # `when: grid_to_wall` for jorek2_main.f90:465 while `who` correctly
        # printed `NOT (grid_to_wall)` -- two verbs contradicting each other
        # at the exact seam a user is about to cut. Prefer calls.ctx.
        gs = rows("""SELECT c.caller_file, c.caller, c.line, COALESCE(c.ctx,''),
                            ''
                       FROM calls c
                      WHERE c.resolved_id=?
                      GROUP BY c.caller_file, c.line
                      ORDER BY c.caller_file, c.line""", sid)
        live = [g for g in gs if _is_compiled(g[0])]
        dead = len(gs) - len(live)
        eff, via = effective_fan_in(len(live) if gs else (fi or 0), nm)
        # `eff` can be a GENERIC dispatch count, not a caller count. Printing it
        # bare as `fan_in=14` contradicted `who do_particle_puffing`, which
        # correctly reports 0 callers by name + 1 resolved `%do` edge. Name which
        # number is which instead of labelling both "fan_in".
        if via:
            tag = f'callers={len(live) if gs else (fi or 0)} + {eff} via generic {via}'
        else:
            tag = f'callers={len(live) if gs else (fi or 0)}'
        if dead:
            tag += f'  ({len(gs)} raw, {dead} from dead model copies)'
        if via and (fi or 0) == 0:
            tag += f' (via generic {via})'
        p('')
        p(f'  {nm}   {f}:{ln}   [{kind}]  {tag}  [{tier}]' +
          ('' if compiled else '  [NOT COMPILED]'))
        if doc:
            d = ' '.join((doc or '').split())
            p(f'      {d[:170]}')
        # what fires it: the call context on its resolved call edges, plus the
        # gate recorded on that call line when the same line was also a var use.
        # DISTINCT + GROUP BY keep one row per call site: var_uses holds several
        # rows per line (one per variable mentioned), so a plain JOIN fans out
        # and printed mod_flux_grid.f90:45 four times.
        if live:
            for cf, ca, cl, ctx, g in live[:4]:
                p(f'      <- {cf}:{cl}  in {ca}')
                if ctx:
                    p(f'         when: {_short_when(ctx, 300)}')
            if len(live) > 4:
                p(f'      <- ... {len(live)-4} more live call site(s): '
                  + 'jq.py who %s' % nm)
        else:
            c = rows("""SELECT caller_file, caller, line FROM calls
                         WHERE resolved_id=? LIMIT 3""", sid)
            if c:
                p('      <- ' + '; '.join('%s:%d in %s' % (a, b, cc) for a, cc, b in c))
            else:
                tb = rows("""SELECT type,binding FROM type_bindings
                              WHERE lower(impl)=lower(?)""", nm)
                if tb:
                    p('      <- type-bound only: ' + ', '.join('%s%%%s' % (t, b) for t, b in tb))
                # Distinguish "dead" from "reachable only through a generic
                # interface": the latter has fan_in 0 by name yet is alive, and
                # calling it dead is a hard error (new_particle_puffing).
                elif via:
                    n = one("""SELECT COUNT(*) FROM calls WHERE callee=?""", via)
                    p('      <- nothing calls this BY NAME; %d call site(s) reach '
                      'it through the generic interface %s'
                      % (n[0] if n else 0, via))
                    p('         (see also: jq.py who %s)' % via)
                else:
                    p('      <- nothing calls this by name (dead or callback-only)')
        # same-named siblings: pick the right copy (JOREK keeps modelXXX copies)
        tw = rows("""SELECT file,line,fan_in FROM symbols
                      WHERE name=? AND (file<>? OR line<>?)""", nm, f, ln)
        if tw:
            p('      also defined in: '
              + ', '.join('%s:%d(fan_in=%s)' % (a, b_, c_) for a, b_, c_ in tw[:4]))

    # ★ BRANCH HEADERS -- the lines that actually SWITCH behaviour on this
    # keyword, which `knife` used to omit entirely.
    #
    # The routine list answers "which function is about it". A user asking "I
    # want behaviour X, where do I cut" needs the `if (<key> == value) then`
    # that selects between the two behaviours: for `corner_block` those are
    # define_extension_patch.f90:581, :1216 and :1284, and not one of them
    # appeared in the answer -- only leaf call sites did. `use` prints them,
    # `knife` did not, and the two contradicted each other.
    branches = []
    seen_b = set()
    _nontested = []
    _slif = []
    _BR = re.compile(r'(?:^|\s)(?:if\s*\(|else\s*if\s*\(|select\s+case|where\s*\(|do\s+'
                     r'|\.eq\.|\.ne\.|\.gt\.|\.lt\.|\.ge\.|\.le\.)', re.I)
    # ★ The old loop queried each word SEPARATELY (`instr(text, w)` inside
    # `for w in words`), so a multi-word query was an implicit OR: `knife
    # "grid rebuild"` listed `jorek2_IDS.f90:283  if (export_1d_profiles)` --
    # a file containing ZERO occurrences of "rebuild". A block titled "this is
    # where behaviour changes" that cites lines without the keyword is worse
    # than no block: it points the reader at a wrong seam. Require ALL words
    # on the same line, and require the keyword to sit in the tested
    # condition rather than in some unrelated text on the line.
    for bf_, bl_, bt_ in rows("""SELECT file, line, text FROM var_uses
                                 WHERE in_scope=1
                                 GROUP BY file, line
                                 ORDER BY file, line"""):
        low = (bt_ or '').lower()
        if not all(w in low for w in words):
            continue
        if (bf_, bl_) in seen_b:
            continue
        # a branch header must TEST the keyword, not merely mention it: the
        # line has to open a block or compare.  ★ ...and the keyword must be
        # inside the TESTED condition, which the first version did not check:
        # `finish_grid.f90:614` deallocates `R_eqdsk` inside a single-line
        # `if (RZ_grid_inside_wall .and. include_psi)` and was printed as the
        # one place "behaviour changes" on `eqdsk`.
        cond, is_block = _tested_cond(bt_)
        if not cond:
            continue
        if not all(w in cond.lower() for w in words):
            # the word is on the line but NOT tested here -- remember it so the
            # "none" branch below can say WHERE it is tested instead of leaving
            # the reader with a misleading one-liner.
            _nontested.append((bf_, bl_, cond))
            continue
        if not is_block:
            # single-line `if (...) stmt` cannot be repointed by editing a
            # condition -- record it separately, never as a branch header.
            _slif.append((bf_, bl_, bt_, cond))
            continue
        seen_b.add((bf_, bl_))
        branches.append((bf_, bl_, bt_))
    if branches:
        p('')
        p(f'  branch headers that SELECT on {q!r} '
          f'({len(branches)} line(s) -- this is where behaviour changes):')
        for bf_, bl_, bt_ in branches[:12]:
            p(f'    {bf_}:{bl_}   {_short_when(bt_, 150)}')
        if len(branches) > 12:
            p(f'    ... {len(branches)-12} more')
    else:
        # ★ Silence was the worst answer here: the old code printed the block
        # header only when it had rows, so `knife eqdsk` for a keyword that has
        # no selecting branch fell through to nothing at all, while a nearby
        # deallocate got printed as the seam. Say which of the three cases it
        # is, and name the key that DOES select.
        if _nontested or _slif:
            p('')
            p(f'  no block branch TESTS {q!r} -- the word appears near a test '
              f'but is not part of it:')
            _hint = []
            for bf_, bl_, cond in _nontested[:4]:
                p(f'    {bf_}:{bl_}')
                p(f'      tested here instead: {_short_when(cond, 120)}')
                for _m in re.finditer(r'(?<![A-Za-z0-9_])([A-Za-z_][A-Za-z0-9_]{2,})',
                                      cond):
                    _hint.append(_m.group(1))
            for bf_, bl_, bt_, cond in _slif[:2]:
                p(f'    {bf_}:{bl_}   single-line if (no `then`) -- tests '
                  f'{_short_when(cond, 100)}, acts on {q!r}')
            _keys = [x for x in dict.fromkeys(_hint)
                     if one("""SELECT 1 FROM nml_vars WHERE lower(var)=?
                              UNION SELECT 1 FROM params WHERE lower(name)=?""",
                            x.lower(), x.lower())]
            if _keys:
                p('')
                p(f'  The condition variables above include namelist keys -- try:')
                for _k in _keys[:4]:
                    p(f'    jq.py knife {_k}')
        else:
            p('')
            p(f'  no branch anywhere TESTS {q!r}. It is used as a VALUE, not as '
              f'a switch.')
            p('  For a seam, ask about the KEY that gates the block instead, '
              'e.g. `jq.py knife <namelist key>`.')

    # ★★ THE TWO HALVES USE DIFFERENT MATCHERS, AND SILENTLY.
    #
    # The routine list matches a routine's NAME or its doc sentence; the branch
    # list matches condition TEXT. For a STEP-level word the two halves describe
    # completely different things with no warning:
    #
    #     jq.py knife RZ  ->  "38 routine(s) mention 'rz'" -- ranked
    #     modification entry points, top hit `rect_grid2ggd` in the IMAS writer.
    #     NOT ONE of the four real RZ-grid entry points (initial_grid,
    #     flux_grid, grid_polar_bezier, grid_bezier_square_polar) appeared,
    #     because none of their NAMES contain "rz" -- the word only names the
    #     grid KIND. Meanwhile `knife RZ` did find 6 branch headers, so the
    #     answer looked complete and correct.
    #
    # A stranger asking "how do I change RZ grid behaviour" therefore reads 18
    # routines about IMAS/pdfs and concludes the index has nothing. Say when the
    # routine half is name/doc noise and point at the keys the branch half DID
    # use -- those are the real seams.
    _words_in_names = [nm for (_sid, nm, _f, _l, _k, _fi, _d, _c)
                       in (r2 or [])]
    if branches:
        _nm_hits = sum(1 for nm in _words_in_names
                       if any(w in (nm or '').lower() for w in words))
        _bk = []
        for _bf, _bl, _bt in branches:
            _c3, _b3 = _tested_cond(_bt)
            for _m in re.finditer(r'(?<![A-Za-z0-9_])([A-Za-z_][A-Za-z0-9_]{2,})',
                                  _c3 or ''):
                _bk.append(_m.group(1))
        _keys_b = [x for x in dict.fromkeys(_bk)
                   if one("""SELECT 1 FROM nml_vars WHERE lower(var)=?
                             UNION SELECT 1 FROM params WHERE lower(name)=?""",
                         x.lower(), x.lower())]
        if _keys_b:
            p('')
            if _nm_hits == 0:
                p(f'  NOTE: not one of the {len(_words_in_names)} routines above '
                  f'has {q!r} in its NAME --')
                p('  they matched on documentation text only, so the routine half '
                  'is noise for')
                p(f'  "how do I change {q} behaviour". The seams are the branch '
                  'headers, and')
                p('  the KEYS they test are the actual knobs:')
            else:
                # ★ Even when some names matched, the branch half tests a DIFFERENT
                # set of words than the routine half matched. `knife RZ` finds
                # `interp_RZ_0` / `RZ_pdf` by NAME (unrelated helpers) and
                # `RZ_grid_inside_wall` / `xcase` / `n_wall_blocks` by CONDITION
                # (the real seams). Printing the two lists with no bridge left the
                # reader to guess which half answers their question.
                p(f'  name-matched routines and the conditions above are two '
                  f'different sets:')
            for _k in _keys_b[:6]:
                p(f'    jq.py knife {_k}')





def v_hot(n=20, exclude=None, kw=None):
    """Top fan-in, counted from the `calls` table -- NOT from symbols.called_by.

    `called_by` was inflated by interface dispatch (the credit went to the first
    candidate of each member name, and 21 model dirs share member names, so
    `interp_RZ_0` showed 408 "callers" while having zero call sites). Two
    different numbers are reported because they answer different questions:

      n_calls  rows in `calls` whose callee name matches  -> how often it is WRITTEN
      n_res    rows that resolved to this exact symbol     -> how often it is TARGETED

    For a generic interface the first is the honest number (the generic is what
    the source says; the concrete implementation is picked by Fortran). For a
    concrete implementation the second is the honest number.

    ★ A non-numeric argument used to raise `ValueError: invalid literal for
    int() with base 10: 'n_ext'` (a raw traceback on the user's screen). It now
    filters the ranking by name substring, which is what a user typing a name
    into `hot` actually wants.
    """
    sql = """SELECT s.name, s.file, s.line, s.kind,
                    COALESCE(nc.n, 0) AS n_calls,
                    COALESCE(nc.n_files, 0) AS n_files,
                    (SELECT COUNT(*) FROM calls c WHERE c.resolved_id = s.id) AS n_res,
                    (SELECT compiled FROM build_files bf WHERE bf.path = s.file) AS comp
             FROM symbols s
             LEFT JOIN name_calls nc ON nc.name = lower(s.name)
             WHERE s.kind IN ('subroutine','function','interface')"""
    if kw:
        # Unanchored on purpose: `hot inter` should find `interp_RZ` and `interp`.
        sql += " AND lower(s.name) LIKE ?"
    if exclude != 'all':
        # tools/tr_module.f90 is the memory-tracking layer (every allocate funnels
        # through ~40 wrappers with identical fan-in); tools/fruit is the unit-test
        # framework. Neither carries structural information.
        sql += (" AND s.file NOT LIKE 'tools/fruit/%' AND s.file NOT LIKE '%/tests/%'"
                " AND s.file <> 'tools/tr_module.f90'")
    sql += " ORDER BY n_calls DESC, comp DESC, s.file, s.line LIMIT ?"
    params = ([f'%{kw.lower()}%'] if kw else []) + [int(n)]
    raw = [x for x in rows(sql, *params) if x[4] and x[4] > 30]
    # One line per NAME, not per symbol row. `interp_RZ` exists twice (the
    # interface in elements/mod_interp.f90 and a per-model subroutine copy in
    # util/data_extractor/...); both carry the same name-level call count, and
    # before this dedupe the DEAD copy was printed first because the scan order
    # of `symbols` put it there. The compiled representative wins (ORDER BY
    # comp DESC), and the number of other definitions is reported instead of
    # hidden.
    r, _others = [], {}
    _seen = set()
    for row in raw:
        _k = row[0].lower()
        if _k in _seen:
            _others[_k] = _others.get(_k, 0) + 1
            continue
        _seen.add(_k)
        r.append(row)
    label = f'matching {kw!r}' if kw else 'by call-count'
    scope = ('including test-framework and tr_module wrappers' if exclude == 'all'
             else 'test framework + tr_module wrappers excluded')
    p(f'top {len(r)} {label} ({scope}):')
    if r:
        p('   n_calls n_files n_res  symbol / where')
        for nm, f, l, k, nc, nf, nr, comp in r:
            # ★ 2026-12-10: `hot` ranked by call count and never looked at
            # whether the file is even compiled. `interp_RZ` came out on top
            # with 420 "calls" from util/data_extractor/fortran_process_jorek.f90,
            # which build_files marks compiled=0 -- a copy that never reaches a
            # binary. `who interp_RZ` already said "[DEAD model copy]"; `hot`
            # promoted it to first place. Mark it here too.
            dead = '' if comp else '   [DEAD model copy -- not compiled]'
            more = _others.get(nm.lower(), 0)
            dup = ('   [+%d other definition(s)]' % more) if more else ''
            p(f'  {nc:8d} {nf:7d} {nr:6d}  {nm} ({k})  {f}:{l}{dead}{dup}')
    elif kw:
        # Zero hits on a name is the single most misleading output this tool can
        # produce, because it reads exactly like "no such name". Point at the
        # verb that would actually answer for a variable rather than a routine.
        p('')
        p(f'  No routine whose NAME contains {kw!r}. If you meant a namelist key or '
          f'a module variable, `hot` cannot help (it ranks call targets):')
        p(f'    jq.py use {kw}      <- who reads/writes it, and under which gate')
        p(f'    jq.py nml {kw}      <- does it exist in a namelist, what is the default')
        p(f'    jq.py knife {kw}    <- where would you cut to change its behaviour')
    if r:
        fam = rows("""SELECT COUNT(*), MAX(called_by) FROM symbols
                      WHERE name LIKE 'tr_allocate1d_%'""")[0]
        if fam[0]:
            p(f'\n  (+ {fam[0]} collapsed `tr_allocate1d_*` wrappers, {fam[1]} callers each, '
              f'all in tools/tr_module.f90)')

_SIGCACHE = {}

_PLUMBING = re.compile(
    r'MPI_(PACK|UNPACK|BCAST|SEND|RECV|ALLREDUCE|REDUCE|GATHER|SCATTER)'
    r'|LOGI_FMT|LOGR_FMT|^\s*write\s*\(|^\s*print\b', re.I)


def _commented_refs(name, cap=5):
    """Lines where `name` appears ONLY inside a comment -- i.e. code that would
    read it, if someone uncommented it.

    ★ 2026-12-10 (audit-param): `effective adaptive_time` said "LIVE -- every site
    sits in a compiled file, so setting this key reaches the binary", while the
    one real use is commented out (`jorek2_main.f90:989  !if (gmres .and.
    adaptive_time)`) and `models/phys_module.f90:97` says "(presently not
    useful)". "Compiled" answers "is the file built", NOT "does the value change
    a decision". Print the commented evidence instead of letting the reader
    discover it in the run.
    """
    pat = re.compile(r'\b%s\b' % re.escape(name), re.I)
    out = []
    for dirpath, _d, fns in os.walk(SRC):
        for fn in fns:
            if not fn.lower().endswith(('.f90', '.f')):
                continue
            full = os.path.join(dirpath, fn)
            try:
                with open(full, encoding='utf-8', errors='replace') as fh:
                    for i, line in enumerate(fh, 1):
                        code, bang, cmt = line.partition('!')
                        if bang and pat.search(cmt) and not pat.search(code):
                            rel = os.path.relpath(full, SRC).replace(os.sep, '/')
                            out.append((rel, i, cmt.strip()))
            except OSError:
                continue
    out.sort()
    return out[:cap] if cap else out


def v_effective(kw=None):
    """Does setting this key actually change the COMPILED binary?

    The gap this closes: `use <key>` lists every site in the tree, but 21
    `models/modelNNN/` directories hold one copy of each file and the Makefile
    compiles exactly one of them. A key read only in `models/model303/` is a
    real, documented, namelist-exposed knob that does NOTHING in this build --
    and nothing in the index said so. Reading `use` and finding five sites
    looks like "it is wired up".

    Verdicts:
      LIVE        every in-scope read/write is in a file the build compiles
      PARTIAL     some sites live, some are in uncompiled copies
      INERT       no read/write site is compiled -- setting it does nothing
    """
    if not kw:
        p('usage: jq.py effective <namelist key>'); return
    key = kw.lower()
    have = one("SELECT name FROM sqlite_master WHERE type='table' AND name='var_uses'")
    if not have:
        p('var_uses table is missing -- rebuild order was not followed.'); return
    compiled = {x for (x,) in rows("SELECT path FROM build_files WHERE compiled=1")}
    in_scope = one("SELECT name FROM pragma_table_info('var_uses') WHERE name='in_scope'")
    cond = 'AND in_scope=1' if in_scope else ''
    r = rows("""SELECT file, line, scope, kind, text, gate FROM var_uses
                WHERE var=? %s ORDER BY file, line""" % cond, key)
    # A declaration is not a use (same test as v_use).
    _isdecl = lambda t: ('::' in (t or '')) or ('intent(' in (t or '').lower())
    r = [x for x in r if not _isdecl(x[4])]

    p(f'effective {kw!r} -- is it wired into THIS build '
      f'({_active_model_upper() or "MODEL unknown"}):')
    if not r:
        # Distinguish a typo from a real-but-unused key: saying "INERT" about a
        # name that does not exist sends the reader to look for a knob that was
        # never there. nml_vars is the authority on existence.
        known = one("SELECT COUNT(*) FROM nml_vars WHERE var=?", key)
        exists = bool(known and known[0])
        p('')
        if not exists:
            p(f'  {kw!r} is not a namelist key in this tree at all -- check the '
              f'spelling:')
            p(f'    jq.py nml {kw}      <- does any namelist declare it')
            p(f'    find / who          <- routine names only, not knobs')
            # ★ "key does not exist" must not exit 0: in a script it is
            # indistinguishable from "yes, fully wired up".
            return True
        else:
            # ★★ Audit r14 defect 0, second half: "INERT by absence" was printed
            # even when the key HAD uses that the scope classifier threw away.
            # `z_end`, `r_end`, `r_begin`, `z_begin`, `n_iter`, `phimax`,
            # `r_init`, `z_init` all got that verdict while being live in the
            # compiled build -- and the reader had no way to see it. Before
            # calling a key inert, check whether ANY raw row exists and how many
            # of them the classifier filed out of scope. If the answer is "many",
            # the honest verdict is "the classifier disagrees with the source",
            # not "nothing consumes it".
            raw = one("SELECT COUNT(*) FROM var_uses WHERE var=?", key)
            nraw = raw[0] if raw else 0
            if nraw:
                p(f'  ★ NOT PROVEN INERT: {nraw} raw use(s) of this name exist and')
                p('  ALL of them were filed OUT OF SCOPE by the scope classifier.')
                p('  That is a claim about the classifier, not about the code.')
                p('  Verify against the source before acting:')
                p(f'    jq.py use {kw}')
                p(f'    jq.py param {kw}   <- a same-named `parameter` constant')
                p('    grep -n "%s" source/<file>   (or: jq.py use --all)' % key)
                # ★ Distinct exit code: 3 = "index cannot decide". 1 = "not here",
                # 0 = "here". A script must be able to tell "the tool says this
                # knob does nothing" from "the tool does not know".
                return INCOMPLETE
            p('  INERT by absence: the key IS declared in a namelist, but no in-scope')
            p('  read or write site exists anywhere in the tree. Setting it changes')
            p('  nothing -- nothing consumes it.')
        return

    live = [x for x in r if x[0] in compiled]
    dead = [x for x in r if x[0] not in compiled]
    reads = sum(1 for x in live if x[3] not in ('assign', 'default'))
    writes = len(live) - reads
    p('')
    p(f'  {len(r)} in-scope site(s):  {len(live)} COMPILED  /  {len(dead)} not compiled')
    if live:
        p(f'    live: {writes} assign, {reads} read')
        _progcache = {}

        def _progof(path):
            """Which PROGRAM contains this line? "" if none.

            ★★ Audit r16 WRONG: `compiled` only means "the file is in DIRS".
            `effective angle_hor` / `active_coil_geo_file` verdict LIVE cited
            `diagnostics/jorek2_fast_camera.f90:125` and
            `communication/IMAS/jorek2_IDS.f90:67` -- both compiled, both in
            SEPARATE executables, neither linked into the JOREK binary. A
            reader acting on "LIVE" expects a run to behave differently.
            """
            if path not in _progcache:
                _progcache[path] = [x[0] for x in rows(
                    "SELECT name FROM symbols WHERE kind='program' AND file=?", path)]
            return ','.join(_progcache[path])

        for f, ln, sc, kd, txt, gate in live[:10]:
            mk = '=' if kd == 'assign' else ('D' if kd == 'default' else ' ')
            plumb = ('' if kd in ('assign', 'default') or not _PLUMBING.search(txt or '')
                     else '   [plumbing: broadcast/log, not a decision]')
            # ★★ Audit r13: this limit was 96, and 96 chars cuts
            # core/mod_flux_grid.f90:42 right before its LAST clause
            #     if ( (xcase .ge. UPPER_XPOINT) .or. (grid_to_wall .and.
            #          (n_wall_blocks .gt. 0)) .or. RZ_grid_inside_wall ) then
            # so the printed guard read
            #     ... (n_wall_blocks .gt. 0)))
            # with `or RZ_grid_inside_wall` GONE -- and that is the only term
            # that matters for an RZ-inside-wall grid, i.e. exactly the case
            # the reader asking `effective n_wall_blocks` is in. A guard that
            # silently loses a disjunct is worse than no guard.
            p(f'      {mk} {f}:{ln}   {_short_when(txt, 240)}{plumb}')
            # ★ Audit r16: the live list showed WHERE but never WHEN, so
            # `effective ZK_perp` listed 22 read sites without saying that all
            # of them sit under `if (.not. num_zk_perp)`. Same trap as the
            # `n_wall_blocks` guard: a value that is only read under a branch is
            # not a value that always acts.
            if kd not in ('assign', 'default') and gate:
                p(f'        when: {_short_when(gate, 160)}')
            _pr = _progof(f)
            if _pr and 'jorek2_main' not in _pr:
                p(f'        NOTE: this line lives in program {_pr} -- a SEPARATE '
                  f'executable, not the JOREK binary.')
        if len(live) > 10:
            # ★ Audit r16: `live[:10]` cut the list silently -- for ZK_perp the
            # 11th..22nd read sites existed and the reader saw no sign of them.
            p(f'    ... {len(live) - 10} more live site(s);  jq.py use {kw} --all '
              f'lists the raw rows.')
    if dead:
        p(f'    inert ({len(dead)}):')
        for f, ln, sc, kd, txt, _g in dead[:10]:
            why = ('other MODEL copy' if _other_model_copy(f)
                   else 'not in the build')
            p(f'      ~ {f}:{ln}   [{why}]   {_short_when(txt, 84)}')
        if len(dead) > 10:
            p(f'      ... {len(dead) - 10} more inert site(s).')
    p('')
    # ★★ 2026-12-10 (audit-param): "LIVE" used to mean only "every site's FILE is
    # compiled". `adaptive_time` has 4 compiled sites -- default write, MPI
    # pack/unpack, log echo -- and its one real consumer is commented out. A
    # reader planning a run on that VERDICT burns hours. Separate the two claims:
    # reaches-the-binary (compile scope) vs changes-a-decision (a site that is
    # not plumbing).
    phys = [x for x in live
            if x[3] not in ('assign', 'default') and not _PLUMBING.search(x[4] or '')]
    if live and not dead and not phys:
        p('  VERDICT: PLUMBING-ONLY -- every compiled READ site is a broadcast, an')
        p('  MPI pack/unpack or a log echo, so NO executable branch depends on the')
        p('  value. Setting it changes what the log prints, not what the run does.')
        refs = _commented_refs(kw)
        if refs:
            p('  The references that would consume it are COMMENTED OUT:')
            for f, ln, t in refs:
                p(f'    ! {f}:{ln}   {_short_when(t, 140)}')
        p(f'  (Check before planning a run:  jq.py use {kw} --all  lists the raw '
          f'hits.)')
    elif live and not dead:
        # ★★ Audit r16: `angle_hor` (both sites in jorek2_fast_camera) and
        # `active_coil_geo_file` (jorek2_IDS) were reported "VERDICT: LIVE ...
        # setting this key reaches the binary" while neither file is linked into
        # the JOREK executable. "Compiled" != "in the main binary"; say which.
        _programs = []
        for _x in live:
            _pr = _progof(_x[0])
            if _pr:
                _programs.append(_pr)
        if _programs and not any('jorek2_main' in x for x in _programs):
            p(f'  VERDICT: OTHER-BINARY ONLY -- every site is compiled, but only '
              f'into '
              f'{"/".join(sorted(set(_programs)))} (separate executable(s)). '
              f'The JOREK binary never reads this key, so a run of jorek_model600 '
              f'is unaffected by it.')
        else:
            p('  VERDICT: LIVE -- every site sits in a compiled file AND at least '
              'one read feeds executable code, so setting this key reaches the '
              'binary.')
    elif live:
        # ★ 2026-12-11 (user acceptance run): PARTIAL used to fire whenever any
        # site lived in an uncompiled file -- including the 20 `models/modelNNN/`
        # copies that every model ships. For `heatsource` all 16 inert sites
        # were other-MODEL copies, so the verdict read like "this knob is half
        # wired up" when it is fully wired into the one model this build
        # compiles. Only a dead site OUTSIDE models/ is a real gap.
        _realgap = [x for x in dead if not _other_model_copy(x[0])]
        if not _realgap:
            p(f'  VERDICT: LIVE ({_active_model_upper() or "active MODEL"}) -- every '
              f'site is in this build; the {len(dead)} inert site(s) are other-MODEL '
              f'copies under models/ (normal, not a gap).')
            # ★ Audit r17 (subagent, tauIC): "every site is in this build" is
            # true but incomplete -- 17 of tauIC's 118 compiled sites are in
            # jorek2vtk / jorek2vtk_GaussVortTerms, separate executables. A
            # reader who takes LIVE as "changing the namelist changes my run"
            # is right about jorek_model600 and wrong about those 17 lines.
            _exe = {}
            for _x in live:
                _pr = _progof(_x[0])
                if _pr and 'JOREK2' not in _pr.split(','):
                    _exe[_pr] = _exe.get(_pr, 0) + 1
            if _exe:
                p(f'  -- but {sum(_exe.values())} of the {len(live)} compiled site(s) '
                  f'belong to separate executable(s): '
                  + ', '.join('%s(%d)' % kv for kv in sorted(_exe.items())))
                p('     a namelist change reaches jorek_model600 only; those '
                  'programs read their own input.')
        else:
            p(f'  VERDICT: PARTIAL -- {len(live)} site(s) are compiled, {len(dead)} '
              f'are not ({len(_realgap)} of them outside models/). What you see in '
              f'the run comes only from the compiled ones.')
    else:
        p(f'  VERDICT: INERT -- none of the {len(r)} site(s) is compiled. Setting '
          f'this key does NOTHING in this build; the code that reads it belongs '
          f'to another MODEL or to a tool that is not built.')


def v_param(kw=None, show_all=False):
    """`parameter` constants -- the hard caps that size every array.

    ★ Not only `integer, parameter ::`. The `params` table holds every Fortran
    `parameter` declaration: 1,200 `integer`, 403 `real*8`, 284 `logical`, 70
    `real*8, dimension(3)`, 28 `character(len=64)`, ... (2,347 rows). The
    dimension limits a reader usually wants ARE the integer ones, but calling
    the verb "integer, parameter :: constants" sent a reader looking for `PI`
    (a `real*8, parameter`) to the wrong conclusion when the first search missed.

    Why this verb exists: `nml`/`comp`/`find` all answer "nothing" for
    `n_wall_blocks_max`, and "nothing" reads exactly like "no such name". It
    exists and it is load-bearing: models/phys_module.f90:238 says
    `integer, parameter :: n_wall_blocks_max = 30  !< Maximum number of blocks
    (30 should be enough)`, and nine arrays in the same module are dimensioned
    by it (phys_module.f90 lines 241-249: R_block_points_left/_right,
    Z_block_points_left/_right, R_block_points_up/_down, Z_block_points_up/_down,
    plus corner_block itself on 238). Before this verb an audit agent could not
    answer "how many wall blocks can there be at most", which is a question the
    author of a grid namelist asks on day one.

    The `params` table was already populated (2,347 rows) by build_index.py --
    the data was never missing, only unreachable through any verb.
    """
    have = one("SELECT name FROM sqlite_master WHERE type='table' AND name='params'")
    if not have:
        p('params table is missing.')
        p('Fix: rebuild with .\\rebuild.ps1 (build/build_index.py creates it).')
        return
    allr = rows("""SELECT name,value,type,file,line,scope FROM params
                    ORDER BY file, line, name""")
    if kw:
        k = kw.lower()
        r = [x for x in allr if k in x[0].lower()]
    else:
        r = allr
    if not r:
        p(f'no `parameter` constant matching {kw!r}')
        p('  note: this verb covers integer/real/logical/character constants only.')
        p('  a NAMELIST key is `jq.py nml <name>`; a type member is `jq.py comp <name>`.')
        return True
    p(f'{len(r)} `parameter` constant(s)' +
      (f' matching {kw!r}' if kw else '') + ':')
    # ★★ Audit r14: the old line printed `{v[:40]:40s}` -- a bare 40-char cut
    # with NO marker. `Xgauss = [0.019855071751232d0, 0.101666**` looked like a
    # complete value; the stored one was itself cut at 160 chars upstream, so
    # the tool showed a 5-node Gauss table that was missing its top node.
    # Now: short values print in full, long ones print in full when only ONE
    # declaration matches (that is a lookup, not a survey), and are marked
    # `... (N chars)` otherwise -- never silently.
    _showval = (len(r) == 1)
    for n, v, t, f, l, sc in r[:60]:
        vv = v if (_showval or len(v) <= 40) else (v[:40] + '... (%d chars)' % len(v))
        p(f'  {n:34s} = {vv:40s} {t[:26]:26s} {f}:{l}' +
          (f'   in {sc}' if sc else ''))
    if len(r) > 60:
        p(f'  ... {len(r)-60} more')
    # `var_uses` only covers NAMELIST keys, so a `integer, parameter :: n=30`
    # constant showed 5 sites while the tree has 14 -- and the 9 missing ones
    # were exactly the array bounds (`integer :: corner_block(n_wall_blocks_max)`),
    # i.e. the answer to "what does changing this constant break". Scan the
    # source for those instead of trusting a table that never collected them.
    if kw and len(r) <= 8:
        p('')
        # ★ One block per NAME, not per declaration. `n_nodes_max` is declared
        # in TWO files with different values (100000 in
        # diagnostics/CARIDDI_wall_curr.f90:23, 150001 in models/mod_settings.f90:12)
        # and the per-declaration loop printed the entire 105-line hit list
        # twice -- the same text, twice, which reads like a bug and buries the
        # one thing that differs (which value the build actually uses).
        seen_nm = set()
        for n, _v, _t, _f, _l, _sc in r:
            if n.lower() in seen_nm:
                continue
            seen_nm.add(n.lower())
            decls = [x for x in r if x[0].lower() == n.lower()]
            pat = re.compile(r'\b%s\b' % re.escape(n), re.I)
            hits = []
            for dirpath, _d, fns in os.walk(SRC):
                for fn in fns:
                    if not fn.lower().endswith(('.f90', '.f')):
                        continue
                    full = os.path.join(dirpath, fn)
                    try:
                        with open(full, encoding='utf-8', errors='replace') as fh:
                            for i, line in enumerate(fh, 1):
                                if pat.search(line):
                                    rel = os.path.relpath(full, SRC).replace(os.sep, '/')
                                    hits.append((rel, i, line.strip()))
                    except OSError:
                        continue
            hits.sort()
            if hits:
                # ★ Array bounds go FIRST, even when they fall past the display
                # cap. `n_wall_blocks_max` appears on 14 lines, and the two that
                # answer "what does changing this break" are
                # phys_module.f90:248/249 (R_block_points_right /
                # Z_block_points_right) -- exactly the two a plain `[:12]` tail
                # cut off. Truncation must never drop the highest-value rows.
                def _isbound(txt):
                    # ★ A bound is a DECLARATION that sizes an array, i.e. the
                    # name appears inside the DIMENSION LIST of a declared
                    # entity: `integer :: fbnd(n_bnd_max)`.
                    # ★★ 2026-12-10 (audit-param BLOCKER): the test used to be
                    # `[\(\,]\s*NAME`, and the `\,` alternative made every
                    # comma-separated SCALAR declaration an "ARRAY BOUND":
                    # `param volume` headed its list with
                    # `datatypes/mod_projection_type.f90:54  real*8 :: area, volume`
                    # and claimed "13 array(s) are sized by it, but no site
                    # enforces" -- for a constant that sizes nothing. `,\s*NAME`
                    # was never a bound; a comma separates entities, it does not
                    # dimension them. Keep this to `ident(...)` groups.
                    # ★★ 2026-12-10 (audit-r16 WRONG): `integer(kind=int_all)`
                    # was counted as an ARRAY BOUND, so `param int_all` headed
                    # its list with 145 "bounds" that are kind-selectors and
                    # announced "13 array(s) are sized by it" for a kind
                    # constant (it sizes nothing). A bound is a dimension list
                    # AFTER `::` -- the left side is the TYPE and its
                    # `kind()`/`len()` selectors are not dimensions. Also skip
                    # `kind=`/`len=` groups in case they appear on the right.
                    code = txt.split('!')[0]
                    if '::' not in code:
                        return False
                    rhs = code.split('::', 1)[1]
                    dims = [g for g in re.findall(r'[A-Za-z_]\w*\s*\(([^()]*)\)', rhs)
                            if not re.match(r'\s*(kind|len)\s*=', g, re.I)]
                    return any(re.search(r'\b%s\b' % re.escape(n), g, re.I)
                               for g in dims)

                bounds = [h for h in hits if _isbound(h[2])]
                # Lines that are not bounds AND not the declaration itself.
                others = [h for h in hits
                          if not _isbound(h[2])
                          and not re.search(r'\bparameter\b\s*::', h[2], re.I)]
                shown = bounds + others
                # ★ The cap must NEVER cut an array bound: `n_nodes_max` has 14
                # bounds and the old `[:12]` dropped two of them. Bounds answer
                # "what does changing this break", so they are the rows a reader
                # came for.
                cap = len(shown) if show_all else max(12, len(bounds))
                # ★★ 2026-12-10 (audit-param MISLEADING): "where N appears" counts
                # every line that matches the NAME, so `param R_geo` mixed two
                # benchmark-local `R_geo = 1.d0` constants with the 125 uses of the
                # `&in1` namelist variable of the same spelling and then quoted the
                # namelist variable's guard as this constant's "enforcement". Say
                # which one the count covers.
                n_key = one("SELECT COUNT(*) FROM nml_vars WHERE lower(var)=?", n.lower())
                n_key = n_key[0] if n_key else 0
                p(f'  where the NAME {n} appears ({len(hits)} line(s)' +
                  (f', {len(bounds)} of them ARRAY BOUNDS' if bounds else '') + '):')
                if n_key:
                    p(f'    ! NAME-level, not this constant only: `{n}` is also a '
                      f'namelist key ({n_key} site(s)). A line reading a namelist '
                      f'variable belongs to `jq.py nml {n}`, not to this constant.')
                for uf, ul, ut in shown[:cap]:
                    p(f'    {uf}:{ul}   {"[ARRAY BOUND] " if _isbound(ut) else ""}'
                      f'{_short_when(ut, 130)}')
                if len(shown) > cap:
                    p(f'    ... {len(shown)-cap} more (add --all to see every one)')
                # ★ "Does anything ENFORCE this cap?" -- a `parameter` constant
                # that only appears in array bounds is a memory layout, not a
                # validation. Set `n_wall_blocks = 31` with
                # n_wall_blocks_max = 30 and the tree does not test it anywhere:
                # the loops that fill the arrays are unbounded (`do i = 1, n_wall_blocks`
                # in grid_double_xpoint_inside_wall.f90:312 and
                # grid_patches_on_existing_grid.f90:104), so the 31st block
                # silently overwrites the neighbouring array. A reader who asks
                # "how many blocks can I set" needs that sentence, not just a
                # list of declarations.
                #
                # ★ The first version of this test could ONLY say NONE: it
                # required `NAME <op>` (constant on the left) or a `SIZE(NAME)`
                # pattern, so `element_list%n_elements > n_nodes_max`
                # (communication/mod_import_gvec.f90:352) and
                # `n_adas > n_imp_max` (models/model002/initialise_parameters.f90:319)
                # -- the two most common real shapes, with the constant on the
                # RIGHT -- matched nothing, and it reported NONE for a constant
                # that is explicitly checked in eight places.
                #
                # Fix: require only that the line CARRIES a relational operator
                # AND names the constant, then CLASSIFY by what is on the other
                # side. `n_nodes_max < 1` is a sanity check on the constant
                # itself (harmless, tells you nothing about the caller);
                # `n_elements > n_nodes_max` is a real guard.
                enforced = []
                sanity = []
                _CMP = re.compile(r'\.gt\.|\.ge\.|\.lt\.|\.le\.|>=|<=')
                for h_ in others:
                    code = h_[2].split('!')[0]
                    if not _CMP.search(code.replace('>', '>')) and \
                       not re.search(r'[<>]=?', code):
                        continue
                    if not re.search(r'\b%s\b' % re.escape(n), code, re.I):
                        continue
                    # what is compared against it?
                    pat_rhs = re.compile(
                        r'([A-Za-z_0-9%%\.\(\)]+)\s*(?:\.gt\.|\.ge\.|\.lt\.|\.le\.|>=|<=\s*|>\s*|<\s*)\s*'
                        r'\b%s\b' % re.escape(n), re.I)
                    pat_lhs = re.compile(
                        r'\b%s\b\s*(?:\.gt\.|\.ge\.|\.lt\.|\.le\.|>=|<=\s*|>\s*|<\s*)\s*'
                        r'([A-Za-z_0-9%%\.\(\)]+)' % re.escape(n), re.I)
                    m2 = pat_rhs.search(code) or pat_lhs.search(code)
                    # ★ No counterpart captured means the operator on this line
                    # belongs to something ELSE: `if (nstep .gt. 0) call
                    # tr_allocate(energies,1,n_tor,1,2,1,nstep,...)` carries
                    # `.gt.` and names n_tor but never compares them. The
                    # previous code fell through with other='' and counted it as
                    # enforcement with a `[? vs n_tor]` label -- six of those in
                    # `param n_tor` alone.
                    if not m2:
                        continue
                    other = m2.group(1).strip().strip('()').strip()
                    if not other:
                        continue
                    if re.fullmatch(r'[0-9]+(?:\.[0-9dDeE+-]*)?', other):
                        sanity.append((h_[0], h_[1], code.strip(), other))
                    else:
                        enforced.append((h_[0], h_[1], code.strip(), other))
                p('')
                if enforced:
                    p(f'  enforcement: {len(enforced)} guard(s) COMPARE A VARIABLE '
                      f'against this constant -- a value the loops cannot hold is '
                      f'rejected before it is used:')
                    # ★ Real guards first. `n_tor_restart vs n_tor` is a check on
                    # a RESTART file's toroidal count, not on the namelist value
                    # the reader is about to change, so the three genuine
                    # mod_startup_teardown.f90:327/331/336 sites must not be
                    # buried under it.
                    enforced.sort(key=lambda x: (0 if n.lower() in x[3].lower() else 1,
                                                 x[0], x[1]))
                    seen_ef = set()
                    # ★ `enforcement: 33 guard(s)` counted every MODEL copy of the
                    # same file. Only model600 is compiled here, and the other 16
                    # guards live in model002/003/004/183/303/307/401/500/710/711/
                    # 712/750 -- they never enter the binary and can never reject
                    # anything at run time. Counting them turns "5 real guards"
                    # into "33 guards" and reads as "the limit is enforced".
                    # Split the list instead of dropping it: a same-named sibling
                    # copy is still evidence that the guard EXISTS somewhere.
                    _live_ef = [x for x in enforced if not _other_model_copy(x[0])]
                    _dead_ef = [x for x in enforced if _other_model_copy(x[0])]
                    if _dead_ef:
                        p(f'  enforcement: {len(_live_ef)} guard(s) in the COMPILED '
                          f'model + {len(_dead_ef)} in same-named copies of OTHER '
                          f'models (never compiled here, cannot reject anything):')
                    for ef, el, et, ov in (_live_ef + _dead_ef):
                        if (ef, el, et) in seen_ef:
                            continue
                        seen_ef.add((ef, el, et))
                        _dm = '   [not compiled]' if _other_model_copy(ef) else ''
                        p(f'    {ef}:{el}   [{ov or "?"} vs {n}]   '
                          f'{_short_when(et, 110)}{_dm}')
                else:
                    p(f'  enforcement: NONE. {len(bounds)} array(s) are sized by it, but '
                      f'no site compares a variable against this constant. An '
                      f'out-of-range namelist value is accepted at parse time and '
                      f'fails later as an out-of-bounds write (or, if the array is '
                      f'larger than the loops, silently does nothing).')
                if sanity:
                    p(f'  (note: {len(sanity)} other site(s) compare the CONSTANT against '
                      f'a literal, which checks the constant, not the caller:')
                    for sf, sl, st, ov in sanity[:3]:
                        p(f'    {sf}:{sl}   {_short_when(st, 110)}')


def v_comp(kw=None):
    """Derived-type components -- the layer where JOREK's physics knobs actually live.

    `find`/`who`/`hot` index subroutines only, so asking them about `weight_factor`
    or `diff_perp_alpha` returns nothing, and "nothing" reads exactly like "this
    parameter does not exist". It does exist: it is a component of
    type_wall_act_config at models/phys_module.f90:1073. This verb shows the owning
    type, the declaration line, the default value, and the trailing `!<` comment
    (which in this tree carries the physics rationale, sometimes in Chinese).
    """
    have = one("SELECT name FROM sqlite_master WHERE type='table' AND name='components'")
    if not have:
        p('components table is missing.'); p('Fix: python build/extract_components.py'); return
    allr = rows("SELECT type_name,name,decl,value,doc,file,line FROM components ORDER BY type_name,name")
    r = [x for x in allr if kw.lower() in x[1].lower()] if kw else allr
    if not r:
        p(f'no component matching {kw!r}'); return True
    p(f'{len(r)} component(s)' + (f' matching {kw!r}' if kw else '') + ':')
    for t, n, decl, val, doc, f, l in r[:40]:
        p(f'  {t}%{n}')
        p(f'      {decl}   @ {f}:{l}' + (f'   = {val}' if val else ''))
        if doc:
            p(f'      !< {doc}')


def lit_rows(var):
    """var_uses rows for `var` whose text contains a string literal.

    Kept separate so the enum harvest cannot accidentally pull literals from
    a *different* variable that happens to share the line -- the WHERE is on
    var alone, and the quote test is applied in Python where it is cheap.
    """
    return [r for r in rows("""SELECT file,line,text FROM var_uses WHERE var=?""",
                            var.lower())
            if "'" in r[2] or '"' in r[2]]


def v_nml(kw=None):
    """Namelist variables, not group names. `jq.py nml n_leg_out` answers
    "which model declares this key and at what line" -- which is the question
    people actually ask. Bare group listing is available via `nml group <name>`.

    NOTE: the nml_vars table is filled by build/extract_nml_vars.py, NOT by
    build_index.py (which recreates the database from scratch and would drop it).
    Run it after every rebuild -- see README 搂7.
    """
    have = one("SELECT name FROM sqlite_master WHERE type='table' AND name='nml_vars'")
    if not have:
        p('nml_vars table is missing -- rebuild order was not followed.')
        p('Fix: python build/extract_nml_vars.py   (then re-run this verb)')
        return
    if kw and kw.lower() == 'group':
        # ★ 2026-12-11: read the value from the dispatcher, not sys.argv --
        # `jq.py --json nml group in1` shifts sys.argv so argv[3] is the
        # literal 'group', which silently listed every group again.
        g = _FLAGS.get('nml_group_kw') or ''
        # rows() is `rows(sql, *params)` -- variadic, not (sql, tuple).
        # Passing ('%x%',) binds ONE parameter whose value is a tuple and dies with
        # "Error binding parameter 1: type 'tuple' is not supported".
        # `stmt_line` is where `namelist /in1/` starts; `line` is where the
        # first token of the group sits. Both are worth showing -- a reader
        # editing a key needs the token line, a reader citing the group needs
        # the statement line.
        r = rows("""SELECT grp,file,MIN(stmt_line),COUNT(*),MIN(line)
                    FROM nml_vars
                    WHERE grp LIKE ? GROUP BY grp,file ORDER BY grp""",
                 '%'+g.lower()+'%')
        for grp, f, stmt, c, tok in r:
            extra = f'  (first key at :{tok})' if stmt and tok and tok != stmt else ''
            p(f'  &{grp}  {f}:{stmt}   ({c} vars){extra}')
        return
    allr = rows("SELECT var,grp,file,line FROM nml_vars ORDER BY var")
    r = [x for x in allr if kw.lower() in x[0].lower()] if kw else allr
    if not r:
        # ★ A miss here is the same class of miss as `knife`'s, and it used to
        # exit **0** while `knife` exited 1 -- a script could not tell "found
        # nothing" from "found something". `nml weight_factor` returned 0 hits
        # with a zero exit code, because `weight_factor` is a derived-type
        # COMPONENT, not a namelist key: the right verb is `jq.py comp`.
        p(f'no namelist variable matching {kw!r}')
        if kw:
            _n = one("""SELECT 1 FROM components WHERE lower(name)=?""", kw.lower())
            if _n:
                p(f'  but {kw!r} IS a derived-type component -- not a namelist key.')
                p(f'  try:  jq.py comp {kw}     (definition, doc, every read site)')
                sys.exit(1)
            # ★ Audit r16: `n_seg_max` lives in the FACTORY as a `parameter`
            # constant (`integer, parameter :: n_seg_max = ...`), not as a
            # namelist key. Name the pool -- "did you mean n_seg_max" about the
            # query itself is nonsense.
            _p = rows("""SELECT name, file, line FROM params
                          WHERE lower(name)=?""", kw.lower())
            if _p:
                p(f'  but {kw!r} IS a `parameter` constant -- not a namelist key:')
                for nm_, pf_, pl_ in _p[:4]:
                    p(f'    {nm_}  {pf_}:{pl_}')
                p(f'  try:  jq.py param {kw}     (declared value, every mention)')
                sys.exit(1)
            _sg, _why = _suggest(kw, pools=('key', 'const'))
            if _sg:
                p('  did you mean: ' + ', '.join(_sg))
                for _x in _sg[:2]:
                    p(f'    jq.py nml {_x}')
        sys.exit(1)
    byvar = collections.defaultdict(list)
    for v, g, f, l in r:
        byvar[v].append((g, f, l))

    # Answer the three questions a stranger actually asks, not just "where".
    have_doc = one("SELECT name FROM sqlite_master WHERE type='table' AND name='var_docs'")
    docs = {}
    defs = {}
    uses = {}
    if have_doc:
        # Pick by TIER, not by the longest sentence. v1 used `len(d) > len(...)`,
        # i.e. "the most verbose same-named declaration wins" -- that is exactly
        # how `tol` ended up documented as the Newton_solver local. Tier order is
        # the only defensible ranking: A same file+scope > B same file >
        # C phys_module > X nothing (tier X rows carry an empty doc on purpose).
        has_tier = one("SELECT name FROM pragma_table_info('var_docs') WHERE name='tier'")
        dsel = ("SELECT var,doc,file,line,grp,tier FROM var_docs"
                if has_tier else
                "SELECT var,doc,file,line,grp,NULL FROM var_docs")
        RANK = {'A': 0, 'B': 1, 'C': 2}
        for v, d, f, ln, g, t in rows(dsel):
            rk = RANK.get((t or 'X').split('-')[0], 3)
            if v not in docs or rk < docs[v][4]:
                docs[v] = (d, f, ln, g, rk, t)
        for v, val, f, ln in rows("SELECT var,value,file,line FROM var_defaults"):
            if v not in defs or 'preset_parameters' in f:
                defs[v] = (val, f, ln)
        for v, n in rows("SELECT var,COUNT(*) FROM var_uses "
                         "WHERE in_scope=1 GROUP BY var"):
            uses[v] = n

    p(f'{len(byvar)} distinct namelist key(s)' + (f' matching {kw!r}' if kw else '') +
      f'  ({len(r)} declarations):')    # Enum harvest: a character key is only usable if you know its legal values,
    # and the declaration never says. The comparisons do:
    #   if (tokamak_device(1:4) .eq. 'MAST') then
    # Collect every string literal compared against this key anywhere in the
    # tree, so `nml tokamak_device` answers "what can I set it to" by itself.
    enum_vals = {}
    # A string comparison against a numeric key is nonsense -- `tol` (a real*8)
    # was offering VALUES: '(A,E14.6)', which is a FORMAT descriptor from a
    # write() far away. Only character-typed keys have enumerable values.
    char_keys = set()
    # ★ Type matters for the VALUES line. The old code knew only "character" and
    # "everything else", so a LOGICAL key (n_ext_equidistant, default .false.)
    # was told "an integer key is not validated, so an out-of-range value ... is
    # an overflow". A logical cannot overflow. Harvest the declared kind too.
    kind_keys = {}
    for v, typ in rows("""SELECT DISTINCT lower(name), type FROM locals_vars
                          WHERE type IS NOT NULL"""):
        t = (typ or '').lower()
        if 'char' in t:
            char_keys.add(v)
            kind_keys.setdefault(v, 'char')
        elif 'logical' in t:
            kind_keys.setdefault(v, 'logical')
        elif 'complex' in t:
            kind_keys.setdefault(v, 'complex')
        elif re.search(r'real|double', t):
            kind_keys.setdefault(v, 'real')
        elif 'integer' in t:
            kind_keys.setdefault(v, 'integer')
    for v in byvar:
        if v.lower() not in char_keys:
            continue
        got = set()
        for f, ln, txt in lit_rows(v):
            for m in re.finditer(r"'([^']{1,24})'|\"([^\"]{1,24})\"", txt):
                s = (m.group(1) or m.group(2)).strip()
                if not s or s.lower() == v.lower():
                    continue
                if len(s) > 16 or ' ' in s or '%' in s:
                    continue
                if s.lower() in ('true', 'false', 'none', 'null'):
                    continue
                got.add(s)
        if got:
            enum_vals[v] = got
    # ★ `one()` returns a ROW TUPLE, and a tuple is truthy even when it holds 0.
    # `(one("SELECT compiled ...") or 0)` therefore scored every copy as
    # compiled, `live` held all 17 declarations, and `live[0]` was again
    # model002 -- the fix was a no-op until the row was unpacked.
    compiled_paths = {p for (p,) in
                      rows("SELECT path FROM build_files WHERE compiled=1")}
    # ★★ 2026-11-11 (agent feedback): a key can be declared by a STANDALONE
    # program (util/neoclass_program declares its own /in1/ central_density,
    # which is a NORMALISED INPUT DENSITY, not the model's axis density). Both
    # used to look like the same key, and the standalone copy was invisible
    # because `nml` only printed the first compiled declaration. Mark them.
    def _standalone(f):
        p_ = (f or '').replace('\\', '/')
        return (p_ not in compiled_paths) and (p_.startswith('util/')
                                              or p_.startswith('tools/'))
    for v in sorted(byvar)[:30]:
        locs = byvar[v]
        # ★ The example declaration must be a COMPILED one.
        #
        # `locs` comes back in file order, and `models/model002` sorts before
        # `models/model600`, so `nml n_ext_block` advertised
        #     e.g. models/model002/initialise_parameters.f90:21
        # while `jq.py build` reports model002 as [DEAD] and the live
        # declaration is model600:56. The reader is then sent to a file that is
        # not part of the binary at all. `knife` and `use` already rank
        # compiled copies first; `nml` never joined build_files.
        live = [x for x in locs if x[1] in compiled_paths]
        stand = [x for x in locs if _standalone(x[1])]
        pick = live[0] if live else (stand[0] if stand else locs[0])
        # ★ One count line instead of a bare "N decl(s)": an agent deciding
        # whether to trust the key needs to know how much of it is in the
        # binary. `[not compiled]` alone conflates "another MODEL's copy" with
        # "a separate executable" -- two very different answers.
        cnt = f'{len(locs):3d} decl(s)'
        if live:
            cnt += f' · {len(live)} compiled [C]'
        if stand:
            cnt += f' · {len(stand)} STANDALONE'
        _other = len(locs) - len(live) - len(stand)
        if _other:
            cnt += f' · {_other} other-MODEL/dead'
        note = '' if live else '   [not compiled]'
        p(f'  {v:26s} &{pick[0]:14s} {cnt}  e.g. {pick[1]}:{pick[2]}{note}')
        if have_doc:
            if v in docs:
                d, f, ln, _g, _rk, t = docs[v]
                if d:
                    p(f'      meaning : {d}')
                    p(f'                ({f}:{ln}  [{t or "?"}])')
                else:
                    p(f'      meaning : (declared as {f}:{ln} but has no !< comment)')
            else:
                p('      meaning : (no trustworthy doc -- the key is declared in a '
                  'file')
                p('                 that carries no comment; NOT borrowed from a '
                  'same-named')
                p('                 variable elsewhere)')
            if v in defs:
                val, f, ln = defs[v]
                p(f'      default : {val}   ({f}:{ln})')
            else:
                p('      default : (not set in preset_parameters)')
            if v in enum_vals:
                vals = sorted(enum_vals[v])
                p(f'      VALUES  : {", ".join(repr(x) for x in vals[:8])}'
                  + (f'  (+{len(vals)-8} more)' if len(vals) > 8 else ''))
                p('                (harvested from string comparisons against this')
                p('                 key -- these are the values the code tests for)')
            elif v.lower() not in char_keys:
                # ★ Silence here reads as "anything goes", and for a numeric key
                # that is a wrong answer. Tailor the failure mode to the declared
                # kind: an integer overflows, a real silently degrades, a logical
                # has no out-of-range at all (it is whatever Fortran reads).
                #
                # ★★ 2026-12-11 (agent feedback): this used to be 3 lines of
                # prose per key, so 5 keys cost ~1/3 of the output. One line
                # keeps the same answer; the typing is what a caller needs.
                kd = kind_keys.get(v.lower())
                # ★ Audit r17 (subagent, tauIC): "no validation anywhere" was
                # false -- model501:263 / model502:277 clamp the key to 0 at
                # start-up with a WARNING. Those copies are not compiled here,
                # so the claim holds for the ACTIVE model only; name the
                # overrides instead of letting the reader discover them later.
                _ov = [x for x in rows("""SELECT file,line FROM var_uses
                                            WHERE var=? AND kind='assign'""",
                                       v.lower())
                       if _other_model_copy(x[0])]
                _ovtxt = ''
                if _ov:
                    _ovtxt = ('; %d other-MODEL copy(ies) OVERWRITE it at start-up '
                              '(e.g. %s:%d)' % (len(_ov), _ov[0][0], _ov[0][1]))
                if kd == 'logical':
                    p('      VALUES  : .true. / .false.  '
                      '(unchecked; anything else is a read error at parse time)'
                      + _ovtxt)
                elif kd == 'real':
                    p('      VALUES  : unchecked (real; no validation anywhere -- '
                      'out-of-range or negative is accepted, fails later)'
                      + _ovtxt)
                else:
                    p('      VALUES  : unchecked (integer; no validation anywhere -- '
                      'out-of-range is accepted, overflows or fails later)'
                      + _ovtxt)
            # ★★ 2026-12-11: a standalone program declaring the SAME key name is
            # a different key in a different executable -- util/neoclass_program
            # reads /in1/ central_density as a NORMALISED input density, not the
            # model's axis density. Without this line an agent that greps the
            # key can "fix" the wrong meaning.
            for (_g, _f2, _l2) in stand[:2]:
                p(f'      also    : &{_g} {_f2}:{_l2}   [STANDALONE -- separate '
                  f'executable, NOT jorek_model]')
            if v in uses:
                p(f'      used at : {uses[v]} sites  ->  `jq.py use {v}`')
            else:
                p('      used at : 0 sites (declared only)')
        # ── --json row (one per key) ────────────────────────────────────────
        _emit(key=v, group=pick[0], decls=len(locs),
              compiled_decls=len(live), standalone_decls=len(stand),
              decl_file=pick[1], decl_line=pick[2],
              decl_is_compiled=bool(live),
              also_standalone=['%s:%s' % (x[1], x[2]) for x in stand],
              meaning=(docs[v][0] or None) if v in docs else None,
              meaning_src=('%s:%s' % (docs[v][1], docs[v][2]))
              if v in docs and docs[v][0] else None,
              default=defs[v][0] if v in defs else None,
              default_src=('%s:%s' % (defs[v][1], defs[v][2]))
              if v in defs else None,
              values=sorted(enum_vals[v]) if v in enum_vals else None,
              use_sites=uses.get(v))

def v_changed(kw=None):
    """Files differing from github/develop, optionally filtered.

    A bare substring filter over the PATH is a trap: `changed puff` used to print
    "111 files differ ... 0 of them match 'puff'", which reads as "the puffing code
    never changed" while `particles/mod_eckstein_thompson.f90` and
    `particles/examples/full_coupling_puff.f90_dep` are both in the list. Filtering
    on path alone cannot see a change that lives inside a differently-named file, so
    this now also reports which changed files *use or define* something matching, and
    says so explicitly instead of leaving a bare zero.
    """
    allr = rows("""SELECT path,chg,lines,header_doc FROM files WHERE chg<>'' ORDER BY path""")
    tot = len(allr)
    # ★★ Audit r16: 18 of the 111 changed files sit in model dirs this MODEL does
    # not build, yet they were listed toe-to-toe with `models/model600/...`.
    # "Differs from develop" and "differs from the running binary" are different
    # claims; a reader diffing the wrong file loses an afternoon.
    _comp = {x for (x,) in rows("SELECT path FROM build_files WHERE compiled=1")}
    _live = sum(1 for x in allr if x[0] in _comp)
    if not kw:
        p(f'{tot} files differ from github/develop (M modified / A added / D deleted):')
        p(f'  {_live} of them are compiled for the active MODEL; {tot - _live} are '
          f'not in this build (other model dirs / tools).')
        for path, chg, ln, hdr in allr:
            mark = '' if (not _comp or path in _comp) else '   [NOT in this build]'
            p(f'  [{chg}] {path}  ({ln} lines){mark}')
        return
    low = kw.lower()
    hit = [x for x in allr if low in x[0].lower()]
    # ★★ Audit r14 defect: `changed zzz_no_such_path_9f3` printed
    #     "111 files differ; 0 match 'zzz...' in the path."
    # and exited 0 -- a MISS indistinguishable from a HIT, which breaks the
    # contract every other query verb now honours. Track whether ANY of the
    # three passes (path / symbol / module) found something; if none did, this
    # verb owes the caller exit 1.
    _found = bool(hit)
    if hit:
        p(f'{tot} files differ from github/develop; {len(hit)} match {kw!r} in the path:')
        for path, chg, ln, hdr in hit:
            mark = '' if (not _comp or path in _comp) else '   [NOT in this build]'
            p(f'  [{chg}] {path}  ({ln} lines){mark}')
    else:
        p(f'{tot} files differ from github/develop; {len(hit)} match {kw!r} in the path.')
    # second pass: content-level, so a zero above is never the whole answer
    sym = rows("""SELECT s.name,s.file,s.kind FROM symbols s
                  WHERE lower(s.name) LIKE ? AND s.kind IN
                        ('subroutine','function','program','type') LIMIT 40""", '%'+low+'%')
    if sym:
        changed_paths = {x[0] for x in allr}
        _found = True
        p(f'\n  {len(sym)} symbol(s) whose NAME matches {kw!r}'
          f' -- a changed file may contain them without naming them:')
        for n, f, k in sym:
            mark = '  [in a changed file]' if f in changed_paths else ''
            p(f'    {k:10s} {n:28s} {f}{mark}')
    mods = rows("""SELECT u.module,u.file FROM uses u
                   WHERE lower(u.module) LIKE ? LIMIT 40""", '%'+low+'%')
    if mods:
        changed_paths = {x[0] for x in allr}
        files = sorted({f for _, f in mods if f in changed_paths})
        if files:
            _found = True
            p(f'\n  changed files that USE a module matching {kw!r}:')
            for f in files:
                p(f'    {f}')
    if not _found:
        p('')
        p(f'  NOTHING matching {kw!r} -- not in a path, not in a symbol name, '
          f'not in a used module name.')
        p('  This is a MISS, not "the puffing code never changed":')
        p(f'    jq.py changed              <- the full list')
        p(f'    jq.py use {kw}             <- who reads/writes it')
        return True

def v_search(text):
    """Find every place a name/word occurs: index rows AND literal source lines.

    ★★ Audit r16 BLOCKER: this verb used to search ONLY `docs_fts` (symbol
    names, signatures, header comments) and answer "no full-text hit" for
    anything else. `search regrid_from_rz` printed `no full-text hit` while the
    tree contains 21 real occurrences (`jorek2_main.f90:514 if_not_regrid_from_rz`,
    `models/phys_module.f90:78`, `preset_parameters.f90:63`, ...) -- and that
    string is the one a reader greps when asking "what else touches this key?".
    A verb that says "full-text" and does not read the files is a wrong answer
    generator: it makes an EXISTING identifier look absent.
    Now: (1) the index rows, (2) a real line scan of the dropped-in source tree.
    """
    if text in ('--help', '-h', 'help'):
        p('usage: jq.py search <words...>')
        p('  Metadata hits from the index (symbols, signatures, doc comments)')
        p('  PLUS literal line matches from the source tree. Case-insensitive;')
        p('  a multi-word query requires every word on the SAME line unless it')
        p('  is quoted, in which case the quoted phrase must appear verbatim.')
        p('  Exit: 0 found, 1 nothing found, 2 the query is not valid FTS.')
        return
    quoted = text.strip().startswith('"') and text.strip().endswith('"')
    phrase = text.strip().strip('"')
    words = [w for w in re.split(r'\s+', phrase) if w]

    hits = []
    q = phrase if not any(c in phrase for c in '"*()') else '"' + phrase.replace('"', '') + '"'
    try:
        hits = rows("SELECT path,kind,name,body FROM docs_fts WHERE docs_fts MATCH ? LIMIT 25", q)
    except sqlite3.OperationalError as e:
        # ★ A rejected FTS *query* is a USAGE error, and it used to exit 0 --
        # "the query is broken" was indistinguishable from "this is the answer"
        # for any wrapper script.
        p(f'FTS query rejected ({e}).')
        p('  That is a malformed query, not an empty result: try a single word '
          'or a "quoted phrase".')
        sys.exit(2)

    files = [x[0] for x in rows("SELECT path FROM files ORDER BY path")]
    compiled = {x[0] for x in rows("SELECT path FROM build_files WHERE compiled=1")}
    lo = [w.lower() for w in words]
    src_hits, scanned = [], 0
    for rel in files:
        full = os.path.join(SRC, rel.replace('/', os.sep))
        try:
            with open(full, encoding='utf-8', errors='replace') as fh:
                for i, ln in enumerate(fh, 1):
                    low = ln.lower()
                    ok = (phrase.lower() in low) if quoted else all(w in low for w in lo)
                    if ok:
                        src_hits.append((rel, i, ln.rstrip('\n').strip(), rel in compiled))
                        if len(src_hits) >= 40:
                            break
        except OSError:
            continue
        scanned += 1
        if len(src_hits) >= 40:
            break

    if not hits and not src_hits:
        p(f'no hit for {text!r} -- searched {scanned} source file(s) line by line '
          f'and the index (symbols/signatures/docs).')
        return True

    if hits:
        p(f'{len(hits)} index hit(s):')
        for f, k, nm, t in hits:
            p(f'  [{k}] {nm}  @ {f}')
            if t: p(f'      {t[:200]}')
    if src_hits:
        p(f'{len(src_hits)}{"+" if len(src_hits) >= 40 else ""} source line(s):'
          f'   (C = compiled, D = not compiled for this MODEL)')
        for rel, i, ln, comp in src_hits:
            p(f'  {"C" if comp else "D"} {rel}:{i}  {ln[:150]}')
        if len(src_hits) >= 40:
            p('  (stopped at 40 lines -- narrow the query)')
    return


def v_build(kw=None):
    """Is this file in the binary?  The one question the call graph cannot answer.

    `models/` holds 21 model dirs and `Makefile` compiles exactly one of them
    (`Makefile:136  DIRS += ... models/$(MODEL) ...`), so 194 of 257 model files
    are dead for any given build.  Active MODEL is NOT in the tree: it lives in
    `Makefile.inc`, which is generated from one of the 33 `Make.inc/*.inc`
    fragments (or by `util/config.sh`).  So this answer is conditional --
    `build_meta.active_model` records the assumption used when the table was
    written; pass `--model <m>` to extract_build.py and re-run it to change it.
    """
    try:
        meta = {k: v for k, v in rows('SELECT key,value FROM build_meta')}
    except sqlite3.OperationalError:
        p('[!] build tables are missing. Run:  python build/extract_build.py')
        # ★ "I cannot decide" is not "not here". The dispatcher already routes
        # `build` through _finish(), so returning None made this exit 0 -- the
        # same "silent yes" that made `effective z_end` declare a live grid
        # bound inert. 3 = rebuild first (README §7 one ladder).
        return INCOMPLETE
    if kw in ('--meta', 'meta'):
        # ★ 2026-12-11 (user acceptance run): say INFERRED out loud. `model600`
        # is deduced from the source tree, not read from a Makefile.inc that
        # does not exist -- a reader quoting "active MODEL = model600" as if it
        # were the build's own statement would be over-claiming.
        p('active MODEL = %s   (%s compiled / %s files)   [INFERRED from the tree]'
          % (meta.get('active_model'), meta.get('n_compiled_files'),
             meta.get('n_files')))
        p('model comes from %s' % meta.get('model_source'))
        p('Makefile.inc present in tree: %s   (include at %s)'
          % (meta.get('makefile_inc_present'), meta.get('modules_dir_include_line')))
        p('')
        # ★ The hard-coded `--model model601` named a directory that does not
        # exist (the models/ dirs are 001 002 003 004 180 183 199 303 305 306
        # 307 333 401 500 501 502 600 710 711 712 750). A reader following it
        # gets "model601 is not a known model" and concludes the tool is broken.
        # List what is actually there.
        # ★ `build_files` has NO `model` column -- it has `model_required`.
        # SELECT DISTINCT model raised `sqlite3.OperationalError: no such column:
        # model` and killed `build --meta` with a traceback AFTER printing two
        # useful header lines, so the reader lost the list of usable model
        # names. Take them from `build_models`, which is the table that exists.
        seen = [x[0] for x in rows("""SELECT DISTINCT model FROM build_models
                                       WHERE model IS NOT NULL AND model<>''
                                       ORDER BY model""")]
        if seen:
            p('re-run for another model, e.g.  python build/extract_build.py '
              '--model <name>')
            p('   models in this tree: %s' % ' '.join(seen))
        else:
            p('re-run for another model:  python build/extract_build.py '
              '--model <name>')
        return

    pat = kw.lower()
    r = rows("""SELECT b.path, b.compiled, b.model_required, f.lines, f.model
                FROM build_files b LEFT JOIN files f ON f.path=b.path
                WHERE lower(b.path) LIKE ? ORDER BY b.compiled DESC, f.lines DESC""",
             '%' + pat + '%')
    if not r:
        # ★ Audit r16 CLI WRONG: `build ppplib` / `build RFT2` answered
        # "no file matches" and exited 1 even though both files are in the tree
        # (`plots/ppplib.f`, `grids/grid_utils/RFT2.f`). README §6 says `extend`
        # scans .f90 only, so the BUILD tables cannot speak about fixed-form
        # files -- but "my scope does not cover this" is not "not here".
        # Distinguish: missing from the tree (exit 1) vs out of extractor scope
        # / stale build table (exit 3 = index cannot decide).
        found = []
        for dp, _dn, fns in os.walk(SRC):
            for fn in fns:
                if pat in fn.lower():
                    found.append(os.path.relpath(os.path.join(dp, fn), SRC)
                                 .replace(os.sep, '/'))
        if not found:
            p('no file in the tree matches %r  (searched %s)' % (kw, SRC))
            return True
        indexed = {x[0] for x in rows("SELECT path FROM files")}
        stale = [f for f in found if f in indexed]
        p('%r matches %d file(s) in the tree, but none is in `build_files`:'
          % (kw, len(found)))
        for f in found[:8]:
            why = ('indexed by extract_index, missing from the build table -- '
                   'run: python build/extract_build.py') if f in indexed else \
                  ('fixed-form / out of scope: extract_build scans .f90 only') \
                  if not f.lower().endswith('.f90') else 'not in build_files'
            p('   %-58s %s' % (f, why))
        if len(found) > 8:
            p('   ... %d more' % (len(found) - 8))
        p('=> the index cannot say whether this is compiled. 3 = rebuild/'
          'out of scope (README §7 one ladder).')
        return INCOMPLETE

    p('%d file(s); active MODEL = %s' % (len(r), meta.get('active_model')))
    for path, compiled, req, lines, model in r[:20]:
        tag = 'COMPILED' if compiled else 'DEAD    '
        why = ('model=%s' % req) if req else 'dir not in DIRS'
        if compiled:
            why = ('model=%s' % req) if req else 'dir in DIRS'
        p('  [%s] %-58s %6s lines  (%s)'
          % (tag, path, lines if lines is not None else '?', why))
    if len(r) > 20:
        p('  ... %d more' % (len(r) - 20))


def v_builddirs():
    """The DIRS list, with what is present on disk and what is not."""
    meta = {k: v for k, v in rows('SELECT key,value FROM build_meta')}
    p('active MODEL = %s  |  DIRS entries = %s  |  missing on disk = %s'
      % (meta.get('active_model'), meta.get('n_dirs'), meta.get('n_dirs_missing')))
    for d, kind, n, present, role in rows(
            'SELECT dir,dir_kind,n_f90,present,role FROM build_dirs ORDER BY n_f90 DESC'):
        mark = '' if present else '   [!] NOT ON DISK'
        p('  %-42s %4s f90  %s%s' % (d, n, role, mark))
    p('')
    p('basename collisions in the compiled set -- object files are keyed by BASENAME:')
    p('  %s' % meta.get('object_key'))
    p('  %s' % meta.get('duplicate_check_lines'))
    for n, fl in rows('SELECT name, files FROM build_conflicts'):
        p('  %-22s <- %s' % (n, fl))


def _nml_read_sites(key):
    """Where is this namelist key READ IN from the input file?  [(file, line, grp)]

    ★ 2026-12-11 (user acceptance run): `use n_leg_mid_1` listed the default,
    the broadcast and every consumer but NOT the one line that loads the value
    from the namelist -- the first thing anyone looks for. It cannot come from
    `var_uses`: the source says `read(42,in1)`, naming the GROUP, so the key
    never appears on that line. Resolve it the other way round: ask which
    group declares the key (`nml_vars`), then scan the COMPILED copies of the
    file that declares that group for `read(<unit>,<grp>)`.
    """
    g = one("SELECT grp FROM nml_vars WHERE var=? LIMIT 1", key)
    if not g or not g[0]:
        return []
    grp = g[0]
    pat = re.compile(r'\bread\s*\(\s*[^,()]*,\s*' + re.escape(grp) + r'\s*\)', re.I)
    compiled = {x for (x,) in rows("SELECT path FROM build_files WHERE compiled=1")}
    out, seen = [], set()
    for f in [x for (x,) in rows("SELECT DISTINCT file FROM nml_vars WHERE grp=?", grp)
              if x in compiled]:
        if f in seen:
            continue
        seen.add(f)
        try:
            with open(os.path.join(SRC, f), encoding='utf-8', errors='replace') as fh:
                for i, line in enumerate(fh, 1):
                    if pat.search(line.partition('!')[0]):
                        out.append((f, i, grp))
        except OSError:
            pass
    return out


def v_use(kw=None):
    """Where is a parameter/global actually READ or WRITTEN?

    `nml` tells you what a key means; `use` tells you who consumes it. That is
    the difference between knowing a knob exists and knowing which line moves.

    The `in_scope` column matters: without it, `program eqdsk`'s own `n_ext`
    and export_helena's own `n_flux` were counted as uses of the namelist key
    (3095 such shadow rows). They are shown separately, never counted.
    """
    have = one("SELECT name FROM sqlite_master WHERE type='table' AND name='var_uses'")
    if not have:
        p('var_uses table is missing -- rebuild order was not followed.')
        p('Fix: python build/extract_var_semantics.py   (then re-run this verb)')
        return
    if not kw:
        p('usage: jq.py use <name>'); return
    scoped = one("SELECT name FROM pragma_table_info('var_uses') WHERE name='in_scope'")
    cond = "AND in_scope=1" if scoped else ""
    has_gate = one("SELECT name FROM pragma_table_info('var_uses') WHERE name='gate'")
    has_qual = one("SELECT name FROM pragma_table_info('var_uses') WHERE name='qual'")
    has_fld = one("SELECT name FROM pragma_table_info('var_uses') WHERE name='is_field'")
    gcols = ", gate, gate_keys, ancestor_gates" if has_gate else ""
    gcols += ", qual" if has_qual else ""
    gcols += ", is_field, field_owner" if has_fld else ""
    # ★ Column indexes computed from what was ACTUALLY selected, not hard-coded.
    # The first version assumed `qual` existed, so with qual present `is_field`
    # was column 9 and the field block never fired -- it printed no owner at
    # all and looked like the patch had not applied.
    _c = 5
    i_gate = _c + 0 if has_gate else None
    i_gk   = _c + 1 if has_gate else None
    i_anc  = _c + 2 if has_gate else None
    # ★ Every index must be None when its column is absent. The first version
    # ended with `i_qual = _c + 3 if has_gate` and only overwrote it `if
    # has_qual` -- so with qual absent i_qual pointed at column 8, which later
    # became `is_field`, and the `[qual%kw]` tag printed `[1%rates]`: the
    # boolean flag rendered as if it were a receiver name.
    i_qual = (_c + 3) if (has_gate and has_qual) else (_c if has_qual else None)
    i_isfld = None
    i_fowner = None
    if has_fld:
        base = _c + (3 if has_gate else 0) + (1 if has_qual else 0)
        i_isfld, i_fowner = base, base + 1
    r = rows("""SELECT file,line,scope,kind,text%s FROM var_uses
                WHERE var=? %s ORDER BY file,line""" % (gcols, cond), kw.lower())
    shadow = 0
    if scoped:
        shadow = (one("""SELECT COUNT(*) FROM var_uses
                         WHERE var=? AND in_scope=0""", kw.lower()) or (0,))[0]
    if not r and not shadow:
        p(f'no recorded use of {kw!r}')
        p('  (try `jq.py nml %s` for a namelist key, or `jq.py find` for a routine)' % kw)
        return True
    byscope = collections.defaultdict(list)
    fieldrows = 0
    fieldowners = set()
    # ★ A `integer, intent(in) :: n_flux` line inside an `interface` block is a
    # DECLARATION, not a use. It was counted as a site (`use n_flux` said 96 and
    # listed projection_helpers.f90:22) because the dummy demotion in
    # mark_dummies.py skips rows sitting in an interface body -- no enclosing
    # subroutine exists for its line-range lookup. Split them out here rather
    # than rebuild the index for one cosmetic row.
    #
    # ★★ 2026-12-10 (audit-param): a ROUTINE SIGNATURE is a declaration too.
    # `use xpoint` counted `projection_helpers.f90:14
    # subroutine grid_flux_surface(xpoint,...)` as a read while excluding :17
    # (a declared dummy) -- same argument, opposite verdict. `use R_xpoint`
    # likewise counted `mod_bootstrap_functions.f90:29`, a continuation line of
    # `bootstrap_current`'s dummy list. Match by LINE RANGE of the signature
    # (parenthesis balance from the `subroutine/function` keyword), because a
    # multi-line dummy list has no keyword on its own line.
    def _signature_lines(rel):
        cached = _SIGCACHE.get(rel)
        if cached is not None:
            return cached
        out = set()
        try:
            with open(os.path.join(SRC, rel), encoding='utf-8', errors='replace') as fh:
                lines = fh.read().splitlines()
        except OSError:
            _SIGCACHE[rel] = out
            return out
        i = 0
        while i < len(lines):
            s = lines[i]
            if (not s.lstrip().startswith('!')
                    and re.match(r'\s*(?:\w+\s+)*(subroutine|function)\b', s, re.I)):
                depth, started, j = 0, False, i
                while j < len(lines):
                    code = lines[j].partition('!')[0]
                    depth += code.count('(') - code.count(')')
                    if '(' in code:
                        started = True
                    out.add(j + 1)
                    if started and depth <= 0:
                        break
                    if not started and j - i >= 3:
                        break          # `subroutine foo` with no argument list
                    j += 1
                i = j + 1
            else:
                i += 1
        _SIGCACHE[rel] = out
        return out

    def _isdecl(row):
        f, ln, txt = row[0], row[1], row[4]
        if ('::' in (txt or '')) or ('intent(' in (txt or '').lower()):
            return True
        return ln in _signature_lines(f)
    # row[3] is KIND, row[4] is the source TEXT -- testing row[3] never matched.
    decls = [x for x in r if _isdecl(x)]
    if decls:
        r = [x for x in r if not _isdecl(x)]
    # ★★ 2026-12-11 (agent feedback): `--compiled-only`. An agent asking "what
    # reads this key" almost always means the binary that will run, not the 20
    # other MODELs' stale copies; filtering here (before the grouping) keeps
    # every count below honest about what was dropped.
    if _FLAGS['compiled_only']:
        _cs = {x for (x,) in rows("SELECT path FROM build_files WHERE compiled=1")}
        _n0 = len(r)
        r = [x for x in r if x[0] in _cs]
        if not r:
            p(f'no COMPILED site for {kw!r} -- the {_n0} site(s) that exist are '
              f'all in other MODELs / dead programs')
            p('  (drop --compiled-only to see them)')
            return True
    global _JSON_TOTAL
    _JSON_TOTAL = len(r)
    for row in r:
        f, ln, sc, kind, txt = row[:5]
        gate = row[i_gate] if i_gate is not None else None
        gk = row[i_gk] if i_gk is not None else None
        anc = _ancestors(row[i_anc] if i_anc is not None and len(row) > i_anc else None)
        qual = (row[i_qual] if i_qual is not None and len(row) > i_qual else None) or ''
        isf = (row[i_isfld] if i_isfld is not None and len(row) > i_isfld else None) or 0
        owner = (row[i_fowner] if i_fowner is not None and len(row) > i_fowner else None) or ''
        byscope[sc or '(file scope)'].append((f, ln, kind, txt, gate, gk, anc, qual))
        if isf:
            fieldrows += 1
            if owner:
                fieldowners.add(owner)
    writes = sum(1 for x in r if x[3] in ('assign', 'default'))
    defs = sum(1 for x in r if x[3] == 'default')
    p(f'{len(r)} site(s) for {kw!r}  '
      f'({writes} assign, {len(r)-writes} read)'
      + (f'   [{defs} of the assigns are the DEFAULT, in preset_parameters]' if defs else ''))
    # ★★ 2026-12-11 (agent feedback): `path` had a one-line orientation header
    # and `use` did not, so a 121-line dump gave no way to tell how much of it
    # was the live binary vs other MODELs' copies without reading every row.
    # Same numbers, one line, before the dump.
    _cset0 = {x for (x,) in rows("SELECT path FROM build_files WHERE compiled=1")}
    _amdir0 = _active_model_upper().lower()
    _nrout = len({(x[2], x[0]) for x in r})
    _ncomp = len({x[0] for x in r if x[0] in _cset0})
    _ncopy = sum(1 for x in r if _other_model_copy(x[0], _amdir0))
    p(f'  = {_nrout} routine(s) / {len({x[0] for x in r})} file(s); '
      f'{_ncomp} compiled [C], {_ncopy} other-MODEL copy'
      + (f', {len(decls)} declaration/signature line(s) excluded' if decls else '')
      + ('   [--compiled-only]' if _FLAGS.get('compiled_only') else ''))
    # ★ 2026-12-11: the namelist read-in line. `read(42,in1)` names the group,
    # not the key, so var_uses cannot hold it -- and every consumer listing
    # therefore started one hop too late. Print it first: it is the site that
    # decides whether the input file value is ever loaded at all.
    _nrs = _nml_read_sites(kw.lower())
    if _nrs:
        _comp = {x for (x,) in rows("SELECT path FROM build_files WHERE compiled=1")}
        p('  read in from the namelist:')
        for _f, _ln, _g in _nrs[:4]:
            p('    %s %-28s %s:%-5d read(<unit>,%s)'
              % ('C' if _f in _comp else 'x', 'initialise_parameters', _f, _ln, _g))
        if len(_nrs) > 4:
            p('    ... %d more namelist read(s)' % (len(_nrs) - 4))
        # ★ Audit r17 (subagent, tauIC): model600:262 `read(42,in1)` and :265
        # `read(5,in1)` are the two arms of one if/else (file vs stdin), but
        # they printed as two independent reads -- "the key is read twice" is
        # the natural (wrong) reading. Say it when the lines are adjacent.
        if len(_nrs) >= 2 and abs(_nrs[1][1] - _nrs[0][1]) <= 6:
            p('    (two adjacent reads = the if/else arms of ONE read: a file '
              'or stdin -- only one runs)')
    # ★ Does `obj%kw` mean THIS type's field? 169 of 862 component names are
    # declared by several types (`q` by 7), and var_uses stores them under the
    # bare name -- so the count above mixes two different things: real
    # `obj%field` sites and unrelated LOCALS that happen to share the name
    # (94% of `nsub`).
    #
    # ★ 2026-12-10: the ratio used to be printed as "{fieldrows} of these",
    # i.e. the denominator was len(r) -- the IN-SCOPE rows. An auditor measured
    # `use q` printing "14 of these 52", but var_uses held 289 `%q` rows in
    # total and 275 of them were out of scope, so 14/52 = 27% was meaningless:
    # it read as "a quarter of the uses are fields" when in fact the field
    # sites outnumber the in-scope ones five to one. Print both populations,
    # and say plainly which one the reader is looking at.
    if has_fld and fieldrows:
        fieldout = (one("""SELECT COUNT(*) FROM var_uses
                           WHERE var=? AND in_scope=0 AND is_field=1""",
                       kw.lower()) or (0,))[0]
        p(f'  of the {len(r)} listed above, {fieldrows} are written as '
          f'`obj%{kw}` (derived-type field)')
        if fieldout:
            p(f'  ({fieldout} MORE `%{kw}` sites exist outside this scope and are '
              f'not listed --')
            p(f'   field sites therefore total {fieldrows + fieldout}, most of them '
              f'not consumers of this key)')
    # ★ 2026-12-10 (audit r13, bug 39): the owner list used to live INSIDE the
    # `if has_fld and fieldrows:` block above, so a name whose every field row is
    # out of scope never reached it. `use q` printed "0 site(s) for 'q'" and
    # said nothing about the SEVEN types that declare `q` -- exactly the case
    # where a reader most needs to be told. Ownership is a property of the NAME,
    # not of the in-scope rows, so it is printed unconditionally.
    #
    # Ask `components`, not the rows: field_owner is a single constant per name,
    # so `len(fieldowners)` was always 1 and the "several types" warning could
    # never fire (measured: 0 of 844 field names had more than one owner
    # string). components now catches array declarations too.
    hosts = (rows("""SELECT DISTINCT type_name, file, line FROM components
                     WHERE lower(name)=? ORDER BY type_name""", kw.lower())
             if has_fld else [])
    if hosts:
        # ★ Count TYPES, not declaration rows. `SELECT DISTINCT type_name, file,
        # line` returns 8 rows for `q` because `eckstein_coeff_set` is declared
        # in two different files -- printing "8 derived type(s)" then contradicts
        # the "SAME NAME IN 8 TYPES" line below, and both are wrong: there are
        # 7 types and 8 declarations.
        ntypes = len({h[0] for h in hosts})
        if len(hosts) == ntypes:
            p('  declared by %d derived type(s):' % ntypes)
        else:
            p('  declared by %d derived type(s), %d declaration(s):'
              % (ntypes, len(hosts)))
        for tn, tf, tl in hosts:
            p(f'     type {tn:28s} {tf}:{tl}')
        if ntypes > 1:
            p('   ★ SAME NAME IN %d TYPES: the receiver on each line decides '
              'which one' % ntypes)
            p('     it is, and this index does not resolve receivers.')
    elif fieldowners:
        p('  declared by: ' + ', '.join(sorted(fieldowners)))
    if has_fld and fieldrows:
        p('  (the OBJECT each line uses is a local declaration in that scope; '
          'this index does not resolve it -- read the declaration in the same routine)')
    if decls:
        p(f'  ({len(decls)} declaration/signature line(s) excluded -- '
          f'{decls[0][0]}:{decls[0][1]} is a dummy or a routine argument list, '
          f'not a use)')
    # gate_keys is the coupling a stranger needs: "grid_to_wall only matters when
    # n_wall_blocks>0" is visible nowhere else in this index.
    couple = collections.Counter()
    for x in byscope.values():
        for _f, _l, _k, _t, _g, gk, _a, _q in x:
            for k in (gk or '').split(','):
                if k:
                    couple[k] += 1
    for sc in sorted(byscope):
        p(f'  in {sc}')
        # A truncated list used to print the first 10 rows of a 21-row scope and
        # then say "11 more", so the ONE row from the compiled model (model600
        # boundary_conditions) fell outside the window and `use grid_to_wall`
        # read as "model600 does not use this key". The models dirs hold one
        # copy per MODEL and only one is compiled; sort the rows so the
        # COMPILED model's copy comes first, and mark the dead ones.
        _am = _active_model_upper()
        _amdir = _am.lower()   # build_meta stores 'MODEL600'; the dir is 'model600'

        def _is_model_copy(fp):
            return _other_model_copy(fp, _amdir)

        def _rank(row_):
            fp = row_[0]
            return (1 if _is_model_copy(fp) else 0, fp, row_[1])
        _cap = _FLAGS['limit'] or 14
        _allrows = sorted(byscope[sc], key=_rank)
        shown = _allrows[:_cap]
        # ★ --json: structured rows for the rows that get printed. The
        # "N more" tail stays in `text` on purpose -- an agent that wants the
        # rest lowers `--limit` instead of paying for a 560-row document.
        for _f3, _ln3, _kd3, _tx3, _g3, _gk3, _a3, _q3 in shown:
            _emit(file=_f3, line=_ln3, scope=sc, kind=_kd3, when=_g3,
                  couples=(_gk3 or None), qual=(_q3 or None),
                  compiled=(_f3 in _cset0), model_copy=_is_model_copy(_f3),
                  expr=(_tx3 or '')[:160])
        # ★ When the name is a DERIVED-TYPE FIELD, the same field name belongs to
        # several types and the receiver on the line is the only thing that tells
        # them apart: `weight_factor` is type_wall_act_config's yield albedo in
        # broadcast_phys/preset_parameters, but type wall_action's OWN copy in
        # mod_particle_wall_interaction. Printing 8 sites as one list said "this
        # key is read in 8 places" when it is really two unrelated knobs.
        _quals = {q for _f, _l, _k, _t, _g, _gk, _a, q in shown if q}
        if len(_quals) > 1:
            p(f'    -- receivers: ' + ', '.join(sorted(_quals))
              + '   (same field name, DIFFERENT types -- not one knob)')
        for f, ln, kind, txt, gate, gk, anc, qual in shown:
            mark = 'D' if kind == 'default' else ('=' if kind == 'assign' else ' ')
            dead = '   [other MODEL copy -- not compiled]' if _is_model_copy(f) else ''
            tag = f'   [{qual}%{kw}]' if qual else ''
            p(f'    {mark} {f}:{ln}   {txt[:100]}{tag}{dead}')
            if gate:
                p(f'        when: {gate[:150]}')
                if gk:
                    p(f'        couples with: {gk}')
            for a_ln, a_kind, a_cond in anc:
                # ★ Audit r13 problem 7: a capped stack stores a sentinel entry
                # `('TRUNCATED', 'deeper nesting not shown', line)`. Printing it
                # as `inside TRUNCATED @1234: deeper nesting not shown` reads
                # like a real `if (TRUNCATED)` guard. Say what it is.
                if a_kind == 'TRUNCATED':
                    p(f'        ... {a_cond} (deeper than {len(anc) - 1} levels;'
                      f' read the file at {a_ln})')
                    continue
                p(f'        inside {a_kind} @{a_ln}: {a_cond[:130]}')
        if len(byscope[sc]) > len(shown):
            p(f'    ... {len(byscope[sc])-len(shown)} more')
    # ★ "imported but never read". Once the import rows stopped being counted
    # as reads, a file like models/model600/mod_boundary_conditions.f90 -- it
    # imports grid_to_wall at :39 and never mentions it again -- simply
    # vanished from the consumer list. Vanishing is wrong: the reader then
    # believes the compiled model has nothing to do with this key, when the
    # truth is "the import was copied from the sibling models and is unused".
    # That is the exact question behind "is this key still wired here?", so
    # state it instead of dropping it.
    if kw and kw.replace('_', '').isalnum():
        # NB 1: an EMPTY string literal inside SQL is `''`. Writing that inside
        # a Python triple-quoted literal is fine (`"""` is what ends it), but
        # the earlier attempt pasted `''''` and died with `unrecognized token:
        # "')`. Keep it to plain `''`.
        # NB 2: replacing whitespace with char(0) is wrong -- three spaces
        # became three NULs, so ',   grid_to_wall' never matched '%,grid_to_wall,%'.
        # Delete the whitespace entirely; the list is comma-separated anyway.
        _imp_only = rows("""
            SELECT u.file, u.line FROM uses u
             WHERE u.only_list IS NOT NULL
               AND (',' || REPLACE(REPLACE(REPLACE(u.only_list,char(32),'')
                      ,char(10),''),char(9),'') || ',') LIKE ?
               AND NOT EXISTS (SELECT 1 FROM var_uses v
                                WHERE v.var=? AND v.file=u.file AND v.in_scope=1)
             ORDER BY u.file LIMIT 12""",
                         '%,' + kw.lower() + ',%', kw.lower())
        if _imp_only:
            p(f'  imported but NEVER read in {len(_imp_only)} file(s) -- the name is')
            p('  in an `only:` list, yet no live statement in that file touches it:')
            for f_, l_ in _imp_only:
                # ★ `l_` is the line the USE STATEMENT STARTS on, which for a
                # continued list is NOT where the name is written:
                #   models/model600/mod_boundary_conditions.f90:35  use phys_module, only: F0, ..., &
                #                                              :39  ..., grid_to_wall, n_wall_blocks, ...
                # The tool printed `:35`; jumping there in an editor lands on a
                # line that does not contain the name. Find the real one.
                _real = _find_name_line(f_, l_, kw)
                if _real and _real != l_:
                    p(f'     {f_}:{_real}   (import only, no consumer; `use` starts '
                      f'at :{l_})')
                else:
                    p(f'     {f_}:{l_}   (import only, no consumer)')
    # ★ A key can be WRITTEN into a namelist as a string literal, and no
    # `var_uses` row can see it: `communication/eqdsk2jorek.f90:605` does
    #     write(21,*) ' grid_to_wall        = .t.'
    # i.e. it FABRICATES a namelist with this key pre-set. A reader trusting
    # `use` concluded "this key is read in 22 places" and never learned that
    # eqdsk2jorek can emit a `jorek_namelist` where the flag is already true.
    # Same file pins `n_radial = 0` and `n_open = 15`. These are the sharpest
    # occurrences in the whole tree, so surface them by name.
    if kw and kw.replace('_', '').isalnum():
        _lit = []
        _pat = re.compile(r'(?<![A-Za-z0-9_])' + re.escape(kw) + r'(?![A-Za-z0-9_])', re.I)
        for (rel,) in rows("SELECT path FROM build_files"):
            try:
                with open(os.path.join(SRC, rel), encoding='utf-8',
                          errors='replace') as _fh:
                    _lines = _fh.read().splitlines()
            except OSError:
                continue
            for _n, _raw in enumerate(_lines, 1):
                mm = _pat.search(_raw)
                if not mm:
                    continue
                _q = _raw[:mm.start()].count("'") + _raw[:mm.start()].count('"')
                if (_q % 2) == 0:
                    continue                      # not inside a string
                _s = _raw.strip()
                # ★ Decide from the STRING LITERAL's own content, not from the
                # line. A log line is `write(*,"(A)") "RESULT: n_radial= ", n_radial`
                # -- the literal ends at the `=`, and the value arrives as the
                # NEXT write argument, so it is not a namelist. A namelist
                # fabrication is `write(21,*) ' n_radial = 0'`: the literal
                # itself carries `= 0`.
                _lit_txt = _string_at(_raw, mm.start())
                if _lit_txt is None:
                    continue
                if not re.match(r'^\s*' + re.escape(kw) + r'\s*=\s*'
                               r'(.t.|.f.|[0-9+-.])', _lit_txt, re.I):
                    continue
                _lit.append((rel, _n, _s[:120]))
        if _lit:
            p(f'  ★ {len(_lit)} occurrence(s) WRITE this key as a string literal '
              f'(namelist fabrication -- invisible to every `use` row):')
            for rel, n, s in _lit[:6]:
                p(f'     {rel}:{n}')
                p(f'        {s}')
    if couple:
        p('  this key is gated together with: '
          + ', '.join('%s(%d)' % (k, v) for k, v in couple.most_common(6)))
    if shadow:
        # ★ 2026-12-10: the old text here said, unconditionally, that the
        # out-of-scope remainder were "same-named locals in files that never
        # `use` the host module". An auditor measured that claim FALSE:
        # for `n_tor`, `param` reports 1751 lines while `use` reports 1044, and
        # the 326-row gap contains `use mod_parameters, only: n_tor` import
        # statements (communication/live_data.f90:276), mentions inside string
        # literals (communication/IMAS/jorek2_IDS.f90:249), and plain un-
        # recognised code (communication/broadcast_nodes.f90:34-62). None of
        # those are "same-named locals". Blaming them that way also hid the
        # fact that the two verbs count DIFFERENT quantities, which invited
        # readers to compare 1751 with 1044 as if they should agree.
        # Now the remainder is broken down by what it actually is.
        dum = (one("""SELECT COUNT(*) FROM var_uses
                       WHERE var=? AND in_scope=0 AND dummy_in IS NOT NULL""",
                   kw.lower()) or (0,))[0]
        # ★ Audit r16 WRONG: this loop read ALL in_scope=0 rows, including the
        # `dum` dummy-argument rows that the line above had just separated out.
        # `use n_leg_out` then printed "5 left out ... 3 are DUMMY ARGUMENTS"
        # followed by "5 code lines the extractor did not resolve" -- 5 = 3+2,
        # so the dummy rows were counted twice and the breakdown contradicted
        # its own header. Exclude them here; the header names them separately.
        _oc = rows("""SELECT text FROM var_uses
                       WHERE var=? AND in_scope=0 AND dummy_in IS NULL""",
                   kw.lower())
        _cat = {'import': 0, 'string': 0, 'decl': 0, 'comment': 0, 'code': 0}
        for (_t,) in _oc:
            _t = (_t or '')
            _s = _t.strip()
            if not _s or _s.startswith('!'):
                _cat['comment'] += 1
            elif re.match(r'^\s*use\b', _s, re.I):
                _cat['import'] += 1
            elif '::' in _t and re.search(r'::[^!]*\b' + re.escape(kw) + r'\b',
                                          _t, re.I):
                _cat['decl'] += 1
            else:
                _code = re.sub(r"'[^']*'", '', _t)
                if re.search(r'(?<![A-Za-z0-9_])' + re.escape(kw) + r'(?![A-Za-z0-9_])',
                             _t, re.I) and not re.search(
                                 r'(?<![A-Za-z0-9_])' + re.escape(kw) + r'(?![A-Za-z0-9_])',
                                 _code, re.I):
                    _cat['string'] += 1
                else:
                    _cat['code'] += 1
        _bits = []
        for _k, _label in (('import', '`use ..., only:` import lines'),
                           ('string', 'mentions inside string literals'),
                           ('decl', 'declarations'),
                           ('comment', 'comments'),
                           ('code', 'code lines the extractor did not resolve')):
            if _cat[_k]:
                _bits.append('%d %s' % (_cat[_k], _label))
        if dum:
            top = rows("""SELECT dummy_in, COUNT(*) FROM var_uses
                           WHERE var=? AND in_scope=0 AND dummy_in IS NOT NULL
                           GROUP BY dummy_in ORDER BY 2 DESC LIMIT 3""", kw.lower())
            p(f'  (out of scope: {shadow} occurrence(s) were left out of the {len(r)}')
            p(f'   above. {dum} of them are DUMMY ARGUMENTS -- the value arrives from the')
            p('   call site, not from the namelist: '
              + ', '.join('%s(%d)' % (a, b) for a, b in top) + ')')
        else:
            p(f'  (out of scope: {shadow} occurrence(s) were left out of the {len(r)} above.')
        if _bits:
            p('   Of the remaining lines: ' + '; '.join(_bits) + '.' +
              ('  (these add up to %d, the non-dummy remainder)' % sum(_cat.values())
               if dum else ''))
        p('   ★ The counts are NOT the same quantity as `param <key>`, which '
          'reports')
        p('   ALL lines mentioning the name. `use` filters to rows where the '
          'value can')
        p('   actually reach this routine, so for a namelist key `param` will '
          'always be')
        p('   larger. Compare `use` with `use`, not with `param`.')
        if not dum:
            # ★ The blanket "same-named locals" wording is FALSE for a derived-
            # type component. `weight_factor` is declared by TWO types here:
            #   type_wall_act_config  (models/phys_module.f90:1076) -- the
            #     namelist knob, reached as part_group_configs(j)%wall_act_configs(k)%
            #   wall_action           (this same file, :129) -- the runtime copy
            # and `particles/mod_particle_wall_interaction.f90` DOES
            # `use phys_module, only: ..., type_wall_act_config` (see :182). So
            # `config%weight_factor` at :356/:359/:360/:363 is a real consumer of
            # the NAMELIST value and was thrown into "out of scope" together with
            # `this%weight_factor`, which belongs to the other type.
            # That matters because weight_factor is the ONE parameter the
            # open/close comparison is allowed to differ in -- hiding its
            # consumers hides what the comparison actually changes.
            _qnames = rows("""SELECT DISTINCT qual FROM var_uses
                               WHERE var=? AND in_scope=0 AND qual IS NOT NULL""",
                           kw.lower())
            _hosts = rows("""SELECT type_name, file FROM components WHERE lower(name)=?""",
                          kw.lower())
            # ★ The "N further occurrence(s)" figure counts ROWS, not code sites.
            # `weight_factor` reported 13 while the source has 16 code LINES:
            # declarations (2), the `:355` comment banner, and the four rows
            # whose only appearance is inside a string literal are not places
            # a reader can edit. Count lines that actually carry the identifier
            # outside strings and outside a declaring `::`.
            _nrows = shadow
            try:
                _code_lines = set()
                _decl_lines = set()
                for (_f, _l, _t) in rows("""SELECT DISTINCT file, line, text FROM var_uses
                                            WHERE var=? AND in_scope=0""", kw.lower()):
                    _t = (_t or '')
                    _code = '' if "'" not in _t else re.sub(r"'[^']*'", '', _t)
                    _code = _code if _code else _t
                    if '::' in _t and re.search(r'::[^!]*\b' + re.escape(kw) + r'\b',
                                                _t, re.I):
                        _decl_lines.add((_f, _l))
                        continue
                    if re.search(r'(?<![A-Za-z0-9_])' + re.escape(kw) + r'(?![A-Za-z0-9_])',
                                 _code, re.I):
                        _code_lines.add((_f, _l))
                if _code_lines:
                    _nrows = len(_code_lines)
                    _extra = ('.  This is a LOWER bound: the index stores one row'
                              ' per name occurrence that its extractor recognised,'
                              ' so a line carrying the name twice, a declaration,'
                              ' or a mention inside a string is not counted here')
                    _decls = ''
                else:
                    _extra, _decls = '', ''
            except Exception:
                _extra, _decls = '', ''
            if _qnames and _hosts:
                p(f'  (out of scope: {_nrows} further occurrence(s) ignored -- and these '
                  f'are NOT all unrelated:{_extra}{_decls}')
                p('   `%s` is a component of %d derived type(s):' % (kw, len(_hosts)))
                for _tn, _tf in _hosts:
                    p(f'     type {_tn:24s} declared in {_tf}')
                _qs = ', '.join(sorted(x[0] for x in _qnames)[:5])
                p(f'   occurrences here use the receivers: {_qs}')
                p('   A receiver declared as one of those types reads THIS component, '
                  'so it belongs in the list above no matter which module declares it.')
        p('')


def _wrap(s, n):
    """Cut at a word boundary so gates stay readable."""
    s = ' '.join(s.split())
    if s.startswith('if '):
        s = s[3:]
    if len(s) <= n:
        return s
    cut = s[:n]
    k = cut.rfind(' ')
    return (cut[:k] if k > n * 0.6 else cut) + ' ...'


def v_path(kw=None):
    """Follow a namelist key from INPUT to the routines it actually drives.

    `use` answers "where does this name appear"; that is the wrong shape for the
    question people really ask -- "I set this knob, what does it do?".  `path`
    keeps the same var_uses rows but orders them as a route:

        set       the lines that assign the value (preset default / namelist read)
        read      the consuming routines -- compiled ones first, with the gate
        calls     what those routines call, keeping only call contexts that
                  mention this key (that is where the knob picks a branch)
        handed    subroutines the value is passed INTO (dummy arguments)

    Static only: "no recorded use" means the name is not a plain variable -- it
    may be a derived-type component (`jq.py comp`) or a compile-time parameter
    (`jq.py param`).  A route that exists is not proof a run executed it.
    """
    if not kw:
        p('usage: jq.py path <key>'); return
    _decl = re.compile(r'::|intent\s*\(|^\s*nml\s*=', re.I)
    has_gate = one("SELECT name FROM pragma_table_info('var_uses') WHERE name='gate'")
    has_dummy = one("SELECT name FROM pragma_table_info('var_uses') WHERE name='dummy_in'")
    cols = ['file', 'line', 'scope', 'kind', 'text', 'in_scope']
    if has_gate:
        cols.append('gate')
    if has_dummy:
        cols.append('dummy_in')
    i_gate = cols.index('gate') if has_gate else None
    i_dummy = cols.index('dummy_in') if has_dummy else None
    rs = rows('SELECT %s FROM var_uses WHERE var=? ORDER BY file,line' % ', '.join(cols),
              kw.lower())
    if not rs:
        p('no recorded use of %r' % kw)
        n_ = one("SELECT grp FROM nml_vars WHERE var=?", kw.lower())
        if n_:
            p('  it IS a namelist key (group %r) but nothing in the tree reads it as a variable.' % n_[0])
        p('  if it is a derived-type field: jq.py comp %s' % kw)
        p('  if it is a compile-time constant: jq.py param %s' % kw)
        p('  raw sites (exact FTS text): jq.py search %s' % kw)
        return True
    compiled = {r[0]: r[1] for r in rows('SELECT path, compiled FROM build_files')}

    def _c(f):
        return 'C' if compiled.get(f) else 'x'   # C = compiled for the active MODEL

    # Declarations and routine signatures are not uses (same filter as v_use).
    sites = []
    for r in rs:
        txt = r[cols.index('text')] or ''
        if _decl.search(txt):
            continue
        sites.append(r)
    sets = [r for r in sites if r[cols.index('kind')] in ('assign', 'default')]
    reads = [r for r in sites if r[cols.index('kind')] == 'read' and r[5]]
    nmeta = one("SELECT grp, file, line FROM nml_vars WHERE var=?", kw.lower())
    p('%s   (%s)' % (kw, ('namelist key, group %r' % nmeta[0]) if nmeta else
                     'not a namelist key -- component / global / parameter'))
    # ── set ─────────────────────────────────────────────────────────────────
    if sets:
        shown = 0
        for r in sets:
            # --json: one row per printed site, `section` says which block.
            _emit(section='set', routine=r[2], file=r[0], line=r[1],
                  kind=r[3], compiled=bool(compiled.get(r[0])))
            p('  set   %-26s %s:%d  [%s]  %s'
              % (r[2], r[0], r[1], r[3], _c(r[0])))
            shown += 1
            if shown == 4:
                break
        if len(sets) > shown:
            p('        ... %d more set site(s)' % (len(sets) - shown))
    else:
        p('  set   (none recorded -- the value arrives as an argument, not an assignment)')
    # ★ 2026-12-11: the input-file load itself. `read(42,in1)` names the group,
    # so no var_uses row can carry it -- without this line the route starts at
    # the default and never shows the line that actually reads the run's input.
    for _f, _ln, _g in _nml_read_sites(kw.lower())[:3]:
        _emit(section='set', routine='initialise_parameters', file=_f,
              line=_ln, kind='namelist read', group=_g,
              compiled=bool(compiled.get(_f)))
        p('  set   %-26s %s:%d  [namelist read]  %s'
          % ('initialise_parameters', _f, _ln, _c(_f)))
    # ── read ────────────────────────────────────────────────────────────────
    if reads:
        def _g(r):
            return (r[i_gate] or '') if i_gate is not None else ''
        by = collections.Counter((r[2], r[0]) for r in reads)
        bygate = collections.Counter((r[2], r[0], _g(r)) for r in reads)
        comp = [k for k in by if compiled.get(k[1])]
        p('  read  %d site(s) in %d routine(s); %d of those routines are compiled [C]'
          % (len(reads), len(by), len(comp)))
        # ★ 2026-12-11 (user acceptance run): one line per (routine, gate).
        # The old key was (routine, file) and it printed only the FIRST row's
        # gate, so `element_matrix_fft` showed "5 site(s) when: with_TiTe" while
        # :1278 was the `NOT (with_TiTe)` branch and :1296+ were threshold
        # guards -- a single-temperature run reads that as "this key only works
        # with TiTe", which is exactly backwards.
        ordered = sorted(bygate.items(),
                         key=lambda kv: (0 if compiled.get(kv[0][1]) else 1,
                                         -kv[1], kv[0][0], kv[0][2]))
        shown, per_routine = 0, collections.Counter()
        for (sc, f, gate), n in ordered:
            if per_routine[(sc, f)] >= 6:
                continue
            per_routine[(sc, f)] += 1
            first = next(r for r in reads
                         if r[2] == sc and r[0] == f and _g(r) == gate)
            _emit(section='read', routine=sc, file=f, line=first[1],
                  sites=n, when=(gate or None),
                  compiled=bool(compiled.get(f)))
            p('    %s %-28s %s:%-5d %2d site(s)%s'
              % (_c(f), sc, f, first[1], n,
                 ('   when: ' + _wrap(gate, 108)) if gate else ''))
            shown += 1
            if shown >= 12:
                break
        if len(ordered) > shown:
            p('    ... %d more gate group(s) -- `jq.py use %s` prints every site'
              % (len(ordered) - shown, kw))
    # ── calls: where this key picks a branch ────────────────────────────────
    seen_call = 0
    for (sc, f), _n in sorted(by.items(), key=lambda kv: (0 if compiled.get(kv[0][1]) else 1,
                                                          -kv[1])) if reads else []:
        if not compiled.get(f):
            continue
        cs = rows("""SELECT callee, line, ctx FROM calls
                     WHERE caller=? AND caller_file=? AND resolved_id IS NOT NULL
                     ORDER BY line""", sc, f)
        if not cs:
            continue
        hit = [c for c in cs if kw.lower() in (c[2] or '').lower()]
        if not hit:
            continue          # this routine reads the key but the call is not gated by it
        p('  calls from %s' % sc)
        for callee, line, ctx in hit[:6]:
            seg = [x.strip() for x in (ctx or '').split('|')
                   if kw.lower() in x.lower()]
            _emit(section='calls', routine=sc, callee=callee, file=f, line=line,
                  when=(' / '.join(seg) or None), compiled=bool(compiled.get(f)))
            p('    -> %-34s %s:%-5d  when: %s'
              % (callee, f, line, _wrap(' / '.join(seg), 96)))
        if len(hit) > 6:
            p('       ... %d more gated call(s)' % (len(hit) - 6))
        seen_call += 1
        if seen_call == 3:
            break
    # ── handed on as an argument ────────────────────────────────────────────
    if i_dummy is not None:
        handed = [r for r in sites if r[i_dummy]]
        if handed:
            seen = set()
            p('  handed to (dummy argument of):')
            for r in handed:
                key = (r[i_dummy], r[0])
                if key in seen:
                    continue
                seen.add(key)
                _emit(section='handed', routine=r[i_dummy], file=r[0],
                      line=r[1], caller=r[2],
                      compiled=bool(compiled.get(r[0])))
                p('    %-30s <- %s:%d   (caller %s)'
                  % (r[i_dummy], r[0], r[1], r[2]))
                if len(seen) == 6:
                    break
            if len(handed) > len(seen):
                p('    ... %d more hand-off site(s)' % (len(handed) - len(seen)))
    p('  note: static route -- a site proves the code path exists, not that a run took it.')
    return False


VERBS = {'find': v_find, 'who': v_who, 'call': v_call, 'mod': v_mod, 'file': v_file,
         'use': v_use, 'dead': v_dead,
         'chain': v_chain, 'entry': v_entry, 'hot': v_hot, 'nml': v_nml, 'knife': v_knife,
         'changed': v_changed, 'search': v_search, 'comp': v_comp,
         'param': v_param, 'effective': v_effective, 'path': v_path,
         'build': v_build, 'builddirs': v_builddirs}

# ★ The tables each verb cannot answer without. The dispatcher checks this ONCE
# (see main) instead of trusting 19 verbs to check it themselves: before r16,
# 11 verbs died with `sqlite3.OperationalError: no such table: symbols` (a
# traceback, exit 1 = "not in this tree") and 6 more printed "table is
# missing" and exited 0 (= "answered"). README:711 says a missing table is
# exit 3 and that "a CI step may rely on it".
VERB_TABLES = {
    'find':      ('symbols',),
    'who':       ('symbols', 'calls', 'build_files'),
    'call':      ('calls', 'symbols', 'build_files'),
    'mod':       ('symbols', 'modules'),
    'file':      ('files', 'symbols'),
    'use':       ('var_uses',),
    'dead':      ('calls', 'symbols'),
    'chain':     ('calls', 'symbols'),
    'entry':     ('symbols',),
    'hot':       ('symbols',),
    'nml':       ('nml_vars',),
    'knife':     ('var_uses',),
    'changed':   ('files', 'changes'),
    'search':    ('symbols', 'files'),
    'comp':      ('components',),
    'param':     ('params',),
    'effective': ('var_uses', 'symbols'),
    'path':      ('var_uses', 'calls'),
    'build':     ('build_files', 'build_meta'),
    'builddirs': ('build_files',),
}

def main(argv):
    argv = list(argv)
    # ── global switches (must be stripped before verb dispatch) ──────────────
    # ★★ 2026-11-11: `--json`, `--compiled-only`, `--limit N` belong to every
    # verb, so they are parsed here and removed from argv. A verb that then
    # sees them would take them as its query (the old `param --all` bug).
    for _sw in ('--json', '--compiled-only'):
        if _sw in argv:
            _FLAGS[_sw.lstrip('-').replace('-', '_')] = True
            argv.remove(_sw)
    for _a in list(argv):
        if _a == '--limit' or _a.startswith('--limit='):
            _v = _a.split('=', 1)[1] if '=' in _a else None
            if _v is None:
                _i = argv.index(_a)
                _v = argv[_i + 1] if _i + 1 < len(argv) else None
                if _v:
                    argv.pop(_i + 1)
            argv.remove(_a)
            try:
                _FLAGS['limit'] = int(_v)
            except (TypeError, ValueError):
                p('--limit needs an integer, e.g. --limit 6')
                raise SystemExit(2)
    if len(argv) < 2 or argv[1] in ('-h', '--help', 'help'):
        _FLAGS['verb'], _FLAGS['query'] = '', ''
        p(__doc__)
        # ★ The verb list above is hand-written; VERBS is not. They drifted
        # once already (`effective` was dispatchable but absent from --help,
        # i.e. documented nowhere a user reads), so count both and say it.
        # Match "4 spaces + verb + space", NOT a fixed column: the help table
        # pads by hand (`find  <name>`), so a `%-9s` template matched nothing
        # and the first version claimed 15 of 19 were missing.
        _doc_verbs = [v for v in VERBS
                      if re.search(r'\n    %s ' % re.escape(v), __doc__ or '')]
        _missing = sorted(set(VERBS) - set(_doc_verbs))
        p('  (%d verbs dispatchable, %d listed above%s)'
          % (len(VERBS), len(_doc_verbs),
             '' if not _missing else
             ' -- MISSING FROM THIS LIST: ' + ', '.join(_missing)))
        return
    verb = argv[1]
    _FLAGS['verb'], _FLAGS['query'] = verb, ' '.join(argv[2:])
    if verb not in VERBS:
        p(f'unknown verb {verb!r}. one of: ' + ', '.join(VERBS))
        # Exit non-zero: a typo in a script must fail loudly, not look like an
        # empty-but-successful answer.
        sys.exit(2)
    # Every answer says which build of the index produced it (see _index_stamp).
    # --quiet-stamp suppresses it for scripts that parse the output.
    if '--quiet-stamp' not in argv and not _FLAGS['json']:
        _index_stamp()
    argv = [a for a in argv if a != '--quiet-stamp']
    # ★★ Audit r16 WRONG: no verb had its own --help. `jq.py find --help`
    # answered "no definition, and no interface declares it" (exit 1) and
    # `jq.py search --help` ran an FTS query -- a reader had to read the source
    # to learn the syntax. Print the verb's own docstring; works even on a
    # half-built index (documentation must not depend on the tables).
    if len(argv) > 2 and any(a in ('--help', '-h') for a in argv[2:]):
        _fn = VERBS.get(verb)
        p(f'usage: jq.py {verb} <args>      (all verbs: jq.py --help)')
        p('')
        if _fn is not None:
            for _ln in (_fn.__doc__ or '').strip().splitlines()[:20]:
                p('  ' + _ln.rstrip())
        p('')
        p('  exit: 0 answered, 1 not in this tree, 2 usage error, '
          '3 the index cannot decide')
        return
    # ★★ One guard for all 19 verbs, BEFORE any verb-specific branch: without
    # it a half-finished rebuild looked like "the name is not in this tree"
    # (exit 1, 11 verbs crashed outright) or even success (exit 0, 6 verbs).
    # See VERB_TABLES. Exit 3 = "the index cannot decide".
    _need = VERB_TABLES.get(verb)
    if _need:
        _missing = [t for t in _need
                    if not one("SELECT name FROM sqlite_master "
                               "WHERE type='table' AND name=?", t)]
        if _missing:
            p('⚠ INDEX IS INCOMPLETE -- `%s` needs table(s) %s, which do not exist.'
              % (verb, ', '.join(_missing)))
            p('  This is what a half-finished rebuild looks like. Wait for '
              'rebuild.ps1 to finish (or rerun it); this is NOT "the name does '
              'not exist".')
            p('  Tables present: ' + (', '.join(
                x for (x,) in rows("SELECT name FROM sqlite_master WHERE type='table' "
                                   "AND name NOT LIKE 'sqlite_%' ORDER BY name")) or '(none)'))
            return INCOMPLETE
    args = argv[2:]
    if verb == 'param':
        # `--all` used to be taken as a keyword: `param --all n_wall_blocks`
        # answered "no 'parameter' constant matching '--all'" and never showed a
        # single row. Strip the switch, keep the CRITERION positional.
        showall = '--all' in args
        pos = [a for a in args if not a.startswith('--')]
        res = v_param(pos[0] if pos else None, showall)
        # ★ These dedicated branches used to CALL the verb and throw its
        # return value away, so `param`/`chain` exited 0 on a miss while
        # `find`/`who`/`use` exited 1 -- an incoherent contract. Every verb
        # that can report "not here" must funnel its True through here.
        sys.exit(1) if res is True else None
        return
    if verb == 'chain':
        if len(args) < 2:
            # ★ A usage error is NOT "no match": it must not exit 0, or a batch
            # script cannot tell "the answer is empty" from "you called it wrong".
            p('chain needs two names -- usage: jq.py chain <from> <to>')
            raise SystemExit(2)
        live = '--live' in args
        nums = [a for a in args if not a.startswith('--')]
        res = v_chain(nums[0], nums[1], int(nums[2]) if len(nums) > 2 else 6, live)
        sys.exit(1) if res is True else None
        return
    if verb == 'hot':
        # `hot 20` ranks; `hot <name>` filters the ranking; `hot 20 all` keeps
        # the excluded wrappers. Never let a bare word reach int() -- that
        # printed a raw ValueError traceback.
        n_ = 20; ex_ = None; kw_ = None
        for a in args:
            if a.isdigit():
                n_ = int(a)
            elif a.lower() in ('all', '--all'):
                ex_ = 'all'
            else:
                kw_ = a
        v_hot(n_, ex_, kw_); return
    # ★★ Audit r14: `changed` and the other early-dispatch branches called the
    # verb and let the return value fall on the floor (`v_changed(...); return`),
    # so a verb that correctly reported "nothing matched" still exited 0 -- the
    # `changed zzz_no_such_path` MISS the audit measured. Every branch that can
    # report a MISS now goes through the SAME exit-code logic as the tail, via
    # `_finish()`. Keep this single exit point, or the contract will drift again.
    def _finish(res):
        if res is True:
            sys.exit(1)
        # ★ 3 = "the index itself cannot decide" (never 0, which would read as
        # "yes, wired up"). See v_effective / _require_tables.
        if res is INCOMPLETE:
            sys.exit(3)
    if verb in ('entry', 'dead'):
        # `dead` accepts an optional FILE filter (it used to drop it silently).
        if verb == 'dead':
            _finish(v_dead(args[0] if args else None)); return
        _finish(VERBS[verb]()); return
    if verb == 'nml':
        _FLAGS['nml_group_kw'] = args[1] if len(args) > 1 else ''
        _finish(v_nml(args[0] if args else None)); return
    if verb == 'changed':
        _finish(v_changed(args[0] if args else None)); return
    if verb == 'builddirs':
        _finish(v_builddirs()); return
    if verb == 'build':
        _finish(v_build(args[0] if args else '--meta')); return
    if not args:
        # ★★ Audit r14: this printed a usage line and exited 0, while `unknown
        # verb` and `chain` correctly exit 2. README §7 promises usage errors
        # exit 2, and a usage error that exits 0 is a silent failure in any
        # wrapper script. One ladder: 2 = wrong invocation.
        p(f'{verb} needs an argument'); sys.exit(2)
    if verb == 'knife':
        # knife takes a MULTI-WORD query plus the --all switch. Passing only
        # args[0] silently dropped everything after the first word, so
        # `knife --all "grid rebuild"` answered "usage:" instead of running.
        _finish(v_knife(*args)); return
    res = VERBS[verb](args[0] if verb != 'search' else ' '.join(args))
    # ★ A verb that RETURNS True is reporting "the thing you asked for is not
    # here". Exit 1 so a script or CI step can tell absent from found: r10
    # measured `find zzzznotathing` printing one line and exiting 0, which
    # makes "does not exist" indistinguishable from "here it is" in a pipe.
    # ★ 2026-12-10 UPDATE: every query verb that can report "not here" now
    # returns True -- find/who/use/nml/param/knife/search/call/mod/chain/
    # effective/changed. A half-enforced contract is worse than none: `find`
    # exiting 1 while `use` exits 0 is not a convention, it is a coincidence a
    # script cannot rely on. `build/regress_all.py` pins both directions.
    #
    # Exit codes (one ladder, no exceptions):
    #   0  the thing is here
    #   1  the thing is NOT here (and the verb said so)
    #   3  the index CANNOT decide (unfinished rebuild, or a key whose every
    #      use the scope classifier discarded). Never 0: "cannot decide" read
    #      as 0 once made `effective z_end` claim a live grid bound was inert.
    _finish(res)

if __name__ == '__main__':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
    # ★★ 2026-12-11 (agent feedback): on a cold disk the first query took 9 s
    # and printed NOTHING for those 9 seconds -- the caller cannot tell "slow"
    # from "hung". Say it is loading, on stderr so stdout stays parseable.
    _t0 = time.time()
    if '--quiet-stamp' not in sys.argv:
        sys.stderr.write('jq.py: loading index ...\n')
        sys.stderr.flush()
    # ★ `main` RETURNS the verdict for the generic path (True = not here,
    # INCOMPLETE = index cannot decide); the dedicated branches call sys.exit
    # themselves. The old `main(sys.argv)` threw that return value away, so the
    # new dispatcher-level INCOMPLETE guard printed exit-3 text and still exited
    # 0 -- exactly the "answered" lie it exists to prevent.
    #
    # ★★ 2026-12-11 (--json): the document must be emitted even when a verb
    # exits non-zero ("not here" is a normal answer, exit 1), so the flush lives
    # in `finally` and the exit code is mirrored both in the document and on
    # the shell. One invocation = exactly one JSON document, never two.
    _code = 0
    _exc = None
    try:
        _res = main(sys.argv)
        if _res is INCOMPLETE:
            _code = 3
        elif _res is True:
            _code = 1
    except SystemExit as _e:
        _exc = _e
        _code = _e.code if isinstance(_e.code, int) else 0
    finally:
        if _FLAGS['json']:
            _json_out(_FLAGS.get('verb', ''),
                      _FLAGS.get('query', ''), _code)
    if _exc is not None:
        raise _exc
    _dt = time.time() - _t0
    if _dt > 2.0 and '--quiet-stamp' not in sys.argv:
        sys.stderr.write('jq.py: took %.1f s (cold disk / first open of the index)\n'
                         % _dt)
    sys.exit(_code)
