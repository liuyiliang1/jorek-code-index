#!/usr/bin/env python3
"""JOREK source -> SQLite code database + reach tree.

Builds a queryable graph of the JOREK Fortran tree:
    files / modules / symbols / interfaces / calls / uses / params /
    namelist_groups / globals / comments / changes(vs develop)

Resolution order for a call `call NAME`:
    generic interface in scope -> same-scope procedure -> same-file procedure ->
    unique global -> interface anywhere -> external library (MPI/HDF5/FFTW/fruit)

Usage: python build_index.py <source_root> <db_path> <jsonl_dir> [changes.txt]
"""
import os, re, sqlite3, sys, json, collections
from collections import defaultdict

# ---------------------------------------------------------------- scanning

def strip_comment(line):
    out, i, q, n = [], 0, None, len(line)
    while i < n:
        c = line[i]
        if q:
            if c == q:
                if i + 1 < n and line[i+1] == q:
                    out.append(c); i += 2; continue
                q = None
            out.append(c)
        else:
            if c in "'\"":
                q = c; out.append(c)
            elif c == '!':
                break
            else:
                out.append(c)
        i += 1
    return ''.join(out)

def split_semicolons(s):
    parts, cur, q, i = [], [], None, 0
    while i < len(s):
        c = s[i]
        if q:
            cur.append(c)
            if c == q: q = None
        elif c in "'\"":
            q = c; cur.append(c)
        elif c == ';':
            parts.append(''.join(cur)); cur = []
        else:
            cur.append(c)
        i += 1
    parts.append(''.join(cur))
    return [p for p in parts if p.strip()]

RE_MODULE   = re.compile(r'^module\s+(\w+)$', re.I)
RE_PROGRAM  = re.compile(r'^program\s+(\w+)', re.I)
# ★★ Audit r13 defect 1: the prefix group used to be a FIXED ORDER
# `(recursive\s+)?(pure\s+)?(elemental\s+)?`, so `pure recursive subroutine`
# never matched and `quicksort_sub` (tools/mod_quicksort.f90:17) was reported
# as "no definition, and no interface declares it" even though three call
# sites exist at :13/:41/:42. Fortran allows the attributes in ANY order and
# repeats them; match a free sequence instead of a fixed one.
RE_SUB      = re.compile(r'^(end\s+)?'
                         r'((?:recursive|pure|elemental|impure|non_recursive'
                         r'|module)\s*)*'
                         r'subroutine\s+(\w+)\s*(?:\(([^)]*)\))?', re.I)
RE_FUNC     = re.compile(r'^(end\s+)?'
                         r'(?:(?:recursive|pure|elemental|impure|module|non_recursive)\s*)*'
                         r'((?:integer|real|logical|character|complex|'
                         r'double\s+precision|doubleprecision|procedure|'
                         r'type\s*\([^)]*\)|class\s*\([^)]*\)|\w+)\s*'
                         r'\([^)]*\)\s*'
                         r'|(?:integer|real|logical|character|complex|'
                         r'double\s+precision|doubleprecision|procedure|'
                         r'type\s*\([^)]*\)|class\s*\([^)]*\))\s*)?'
                         # ★ The old-KIND spelling `real*8 function f(x)` /
                         # `character*20 function f(x)` is still everywhere in
                         # this tree (71 declarations), and it matched NEITHER
                         # alternative above: `\w+` stops at the `*`, and the
                         # keyword alternative stops at `*8`. So these bodies
                         # were never registered as routines -- their
                         # definitions vanished from `symbols`, and because
                         # most of them sit AFTER `contains`, every call into
                         # them was silently dropped too (audit D3: 35 calls
                         # from ELM_build_variables to get_deriv_x/_y/_xx/_yy/
                         # _xy produced no edges at all).
                         r'(?:(?:integer|real|logical|character|complex)'
                         r'\s*\*\s*\d+\s*)?'
                         r'(?:(?:recursive|pure|elemental|impure|module|non_recursive)\s*)*'
                         r'function\s+(\w+)\s*(?:\(([^)]*)\))?\s*(?:result\s*\(\s*(\w+)\s*\))?',
                         re.I)
# ★★ Audit r13 defect 2: this REQUIRED `::`, so the old-style body
# `type t_equil_state` / `type type_node` / `type type_bcs` (60 of the 175
# derived types in the tree) never became symbols -- `jq.py find t_equil_state`
# answered "NO routine is named exactly ..." and `find type_node` answered
# "no definition, and no interface declares it", both for types that are right
# there in models/equil_info.f90:33, datatypes/data_structure.f90:12,
# models/phys_module.f90:196. `::` is optional in Fortran.
# A declaration head is ALWAYS `type` + (space | comma): `type name` or
# `type, attrs :: name`. The lookahead rejects `type(` (a declaration of
# variables like `type(wall_action) :: wa`) and `type%` (a component access).
RE_TYPE     = re.compile(r'^type(?=[\s,])'
                         r'\s*(?:,[^:]*)?'
                         r'(?:::)?\s*'
                         r'(\w+)\s*$', re.I)
RE_NAMELIST = re.compile(r'^namelist\s*/([^/]+)/\s*(.*)', re.I)
RE_USE      = re.compile(r'^use\s*(?:,\s*(?:intrinsic\s*)?::)?\s*(\w+)\s*(?:,\s*only\s*:\s*(.*))?', re.I)
RE_OPTLIST  = re.compile(r'^(public|private)\s*::\s*(.*)', re.I)
RE_CALL     = re.compile(r'\bcall\s+(\w+)\s*(?:\(|$)', re.I)
# EXPRESSION-POSITION FUNCTION CALL: `name(` preceded by something that can only
# start an expression (`=`, `(`, `,`, operators). This is how Fortran writes most
# function calls -- `x = f(y)` -- and `RE_CALL` above cannot see any of them.
# Deliberately excludes a leading `if (`: that shape is dominated by
# `if (array(i) ...` and one missed site is cheaper than one false edge. Every
# hit is still vetoed below by `locals_` (an array index is not a call).
RE_EXPRCALL = re.compile(r'(?:=\s*|,+\s*|\+\s*|-\s*|\*\s*|/\s*|\*\*\s*|'
                         r'\b(?:eq|ne|lt|le|gt|ge|and|or|not)\w*\.\s*)'
                         r'(\w+)\s*\(', re.I)
# ATTRIBUTE statements that also use `::` but declare NO entity of their own.
# `public :: wall_actions_from_config`
# (particles/mod_particle_wall_interaction.f90:74) is a visibility statement;
# treating it as a declaration made the veto reject the function's ONLY call
# site (kinetic_main.f90:210). Anything here is skipped when building `locals_`.
RE_DECL_NONENTITY = {'public', 'private', 'optional', 'external', 'intrinsic',
                     'save', 'target', 'protected', 'volatile', 'import',
                     'procedure', 'generic', 'interface', 'namelist'}
# F77-STYLE DECLARATIONS WITHOUT `::` -- `DIMENSION R(*),TH(*),F(NDIM,*)`
# (plots/ppplib.f:2591). RE_DECL requires `::`, so without this rule the name F
# never enters `locals_`, and every `S*F(I,J)` (8 sites in that one routine)
# survives the veto as a phantom call to the FUNCTION f. Fixed-form files are
# where this style lives; applying it only there keeps the risk contained, since
# `c`/`f` are legal identifiers in free-form but column-1 comment markers here.
RE_DECL_F77 = re.compile(r'^(dimension|integer|real|logical|character|complex'
                         r'|double\s*precision|doublecomplex)'
                         r'(?:\s*\*\s*(\d+|\w+))?\s+(\w[\w\s(),*:+-]*)', re.I)
# Type-bound call: `call obj%binding(args)`, `call arr(i)%binding(...)`.
# RE_CALL sees only the OBJECT name (a variable), so these used to be recorded as
# `call puff_actions(...)` -> unresolved. `do` is a binding of type_particle_puffing
# (particles/mod_particle_wall_interaction.f90:145), and losing it erases the edge
# puffing -> sputtering, which is the whole point of this tree.
RE_CALL_TB  = re.compile(r'\bcall\s+(\w+)\s*(?:\([^)]*\))?\s*%\s*(\w+)\s*\(', re.I)
# whole `call a%b(i)%c(...)` chain: every component before the last one may carry
# its own `(...)`, and the LAST name is the binding being invoked.
# `this%wall_actions(i)%calc_fluid_yield(sim)` -- the two-part form above parses
# this as obj=`this`, binding=`wall_actions`, which silently turns an array
# COMPONENT into the routine name and loses the edge.
RE_CALL_CHAIN = re.compile(
    r'\bcall\s+((?:\w+\s*(?:\([^)]*\))?\s*%\s*)+(?:\([^)]*\))?\w+)\s*\(', re.I)
# declaration of a derived-typed variable:
#   type(particle_puffing),       dimension(:), allocatable :: puff_actions
# NOTE `.*?::` (non-greedy), NOT `[^:]*::` -- the single colon inside `dimension(:)`
# terminated the old pattern, so every array declaration silently failed to match
# and type-bound calls through those objects lost their type.
RE_DECL_TYPE = re.compile(r'^(?:type|class)\s*\(\s*(\w+)\s*\).*?::\s*(\w+)', re.I)
RE_PARAM    = re.compile(r'^(.*)\bparameter\b(.*)::\s*(.*)', re.I)
# ORDINARY DECLARATION: `<type-attrs> :: name[(dims)] [, name ...]`.
# Needed to tell a function invocation `f(x)` from an array index `f(i)`: without
# it every indexed array whose name collides with a function name looks like a
# hidden call site. The type is the whole left side of `::`, including
# `real*8,allocatable`, `integer,intent(in)`, `type(foo)`, `character(len=12)`.
RE_DECL     = re.compile(r'^((?:'
                         r'\w+\s*\*?\s*\w*'
                         r'|\w+\s*\(\s*[^)]*\)'
                         r'|type\s*\([^)]*\)|class\s*\([^)]*\)|'
                         r'double\s+precision|complex|procedure\s*\([^)]*\))'
                         r'(?:\s*,[\w\s()=*:+%-]*)*)\s*::\s*(\w[\w\s()*,=%.:+-]*)', re.I)
RE_IFACE    = re.compile(r'^interface\s+(\w+)', re.I)
RE_ENDU     = re.compile(r'^end\s*interface', re.I)
RE_MODPROC  = re.compile(r'^module\s+procedure\s*(?:::\s*)?(.*)', re.I)
# procedure terminators. NOTE: a bare `end` also closes a module, and `end if` /
# `end do` / `end where` / `end select` / `end type` / `end interface` are NOT
# procedure terminators -- matching them wrongly clears the current procedure and
# silently attributes every later call to module scope.
RE_END_PROC = re.compile(r'^end\s*(?:subroutine|function|program)\s*(?:\w+)?\s*$', re.I)
RE_END_MOD  = re.compile(r'^end\s*module\s*(?:\w+)?\s*$', re.I)
RE_BARE_END = re.compile(r'^end\s*$', re.I)

IFACE_KEYWORDS = {'operator','assignment','read','write','intrinsic'}

EXTERNAL_PREFIX = (
    re.compile(r'^(mpi_|mpi$)', re.I),
    re.compile(r'^(h5[a-z]*_?[a-z]*$|h5open_f|h5close_f|h5get_libversion_f)', re.I),
    re.compile(r'^dfftw_', re.I),
    re.compile(r'^fftw_', re.I),
    re.compile(r'^scalapack|^blacs_|^pdsyev|^pzgetrf', re.I),
    re.compile(r'^mumps_', re.I),
    re.compile(r'^pastix_', re.I),
    re.compile(r'^strumpack_', re.I),
    re.compile(r'^iso_c_', re.I),
)
def is_external_name(name):
    return any(p.match(name) for p in EXTERNAL_PREFIX)


def _param_entities(tail):
    """Split `:: a = 1, b = atan2(0.d0, -1.d0)` into (name, value) pairs.

    ★ The old code used `re.findall(r'(\\w+)\\s*=\\s*([^,]+)', tail)`, i.e. it
    split on EVERY comma. `PI = atan2(0.d0, -1.d0)` (tools/mod_sampling.f90:229)
    therefore stored the value `atan2(0.d0` -- a truncated expression that
    cannot be evaluated and that a reader could mistake for the real initialiser.
    Four rows were wrong this way (`PI` x3, `zero_r4`).

    ★★ 2026-12-10: my first attempt used
        re.match(r'\\s*(\\w+)\\s*=\\s*([^,]+(?:,\\s*[^,)]*?)*)\\s*$', seg, re.S)
    and it ran for 57 minutes of CPU inside `parse()`. The nested quantifier
    `([^,]+(?:,\\s*[^,)]*?)*)` under `\\s*$` with `re.S` backtracks
    exponentially on a segment containing many commas and no matching tail.
    faulthandler pinned it to this line. Do not put two quantifiers over
    overlapping character classes in one regex -- split by hand instead.

    Rule: scan the tail once, keep a paren depth, and cut at commas that are
    both parenthesised-out and immediately followed by `name =` or another
    entity. No nested quantifiers, linear time.
    """
    out = []
    d = 0
    start = 0
    i = 0
    n = len(tail)
    while i < n:
        ch = tail[i]
        if ch in '([':
            d += 1
        elif ch in ')]':
            d = max(0, d - 1)
        elif ch == ',' and d == 0:
            # is what follows another `name = ...`? then this comma is a separator
            rest = tail[i + 1:]
            head = rest.lstrip()[:40]
            mm = re.match(r'\w+\s*=\s*(?!=)', head)
            if mm:
                out.append(tail[start:i])
                start = i + 1
        i += 1
    out.append(tail[start:])
    pairs = []
    for seg in out:
        # ★★ Audit r13 defect 3: this used to be `(\w+)\s*=`. A parameter entity
        # may carry its own SHAPE, which is exactly what the array constants do:
        #   models/model600/mod_model_settings.f90:50
        #       integer, parameter :: n_var_ext(n_mod_ext) = (/ ... /)
        #   tools/mod_atomic_elements.f90:139
        #       real*4, parameter :: atomic_weights(-3:118) = [ &
        #   communication/mod_import_restart.f90:5
        #       character(len=20), parameter :: rst_file_ind_fmt(2) = (/ ... /)
        #   models/mod_bootstrap_functions.f90:409,:623
        #       real*8, parameter :: wgs(4) = ( 0.5d0, ... )
        # All four shapes were dropped, so 78 real constants had no params row.
        # Accept an optional `(...)` after the name and require `=` after it --
        # the `=` requirement is what keeps `n_var_ext(n_mod_ext)` from being
        # stored as a constant with an empty value.
        m = re.match(r'\s*(\w+)\s*(?:\(\s*[*:0-9a-zA-Z_+-]*\s*\))?\s*=\s*(.*)',
                     seg, re.S)
        if not m:
            # an entity SPLIT OFF by the scanner but without `=` is not a constant
            continue
        val = m.group(2).strip()
        pairs.append((m.group(1), val))
    return pairs


def read_guard_stack(line, stack):
    """Maintain the preprocessor (`#if`) nesting stack.

    TWO bugs found by audit.py, both silent and both shifting the whole file:

      1. `#ifndef X` was simply IGNORED -- no push. Then its `#endif` (which
         balances an unrecorded #ifndef) popped SOMETHING ELSE, and the stack
         never recovered.  `communication/mod_export_restart.f90` shows the effect:
         by line 652 the real nesting is `USE_HDF5+IF+!WITH_TiTe` but the recorded
         stack was `IF+!WITH_TiTe` -- `USE_HDF5` had already been popped by an
         #endif belonging to an #ifndef.  Measured before the fix: 23,469
         `#ifndef` directives in this tree, i.e. the drift was the NORM, not an
         edge case.
      2. `#if A && B` / `#if A || B` / `#if JOREK_MODEL == 180` were flattened to
         the literal string 'IF', throwing away the only information that says
         WHICH build gets those lines (`#if JOREK_MODEL == 180` is decisive: it
         gates 8 HDF5 writes to the model180 branch).

    `#elif` also has to flip the top of the stack like `#else` does; it was absent
    entirely, so a #elif chain recorded the FIRST branch's polarity only.
    """
    s = line.strip()
    if re.match(r'#\s*ifndef\s+', s, re.I):
        nm = re.sub(r'#\s*ifndef\s+', '', s, flags=re.I).strip().split()[0]
        stack.append('!' + nm)
    elif re.match(r'#\s*ifdef\s+', s, re.I):
        nm = re.sub(r'#\s*ifdef\s+', '', s, flags=re.I).strip().split()[0]
        stack.append(nm)
    elif re.match(r'#\s*if\s+defined', s, re.I):
        syms = re.findall(r'defined\s*\(\s*(\w+)\s*\)|defined\s+(\w+)', s)
        names = [a or b for a, b in syms]
        if names:
            stack.append('+'.join(names))
        elif re.search(r'\s*!', s):
            stack.append('IF')
        else:
            stack.append('IF')
    elif re.match(r'#\s*if\s+', s, re.I):
        # keep the comparison, it is the only thing that says which model/build
        body = re.sub(r'#\s*if\s+', '', s, flags=re.I).strip()
        m = re.search(r'/([a-z_]+)\.inc', body, re.I)
        body = re.sub(r'\\', '', body)[:60]
        stack.append('IF(' + body + ')')
    elif re.match(r'#\s*(?:else|elif)', s, re.I):
        if stack:
            top = stack[-1]
            stack[-1] = top[1:] if top.startswith('!') else '!' + top
    elif re.match(r'#\s*endif', s, re.I):
        if stack:
            stack.pop()

def _cond_text(cond, limit=110):
    """Reduce a stored `if (...) then` guard to just the boolean expression.

    Stored guards keep their `if`/`then` because that is how they appear in the
    source.  Nesting a negation inside one produced `NOT if (a) then`, which
    reads like broken English, so strip the scaffolding here.
    """
    c = re.sub(r'^[\w\d_]+:\s*', '', cond or '').strip()
    c = re.sub(r'^(?:else\s*)?if\s*', '', c)
    c = re.sub(r'\s*then$', '', c)
    return c[:limit].rstrip() + ('...' if len(c) > limit else '')


def _negate(cond, limit=110):
    """Readable negation: `NOT (.not. grid_to_wall)` is `.not.` read twice.

    Negating an already-negated guard must cancel out, otherwise the text says
    the opposite of what the branch does and the double negative just looks like
    a bug in the index.
    """
    c = _cond_text(cond, 400)

    def unwrap(x):
        """Drop one layer of parentheses that encloses the WHOLE expression."""
        x = x.strip()
        while x.startswith('(') and x.endswith(')'):
            depth = 0
            for k, ch in enumerate(x):
                depth += (ch == '(') - (ch == ')')
                if depth == 0 and k < len(x) - 1:
                    return x          # the leading ( closes before the end
            x = x[1:-1].strip()       # it really encloses everything
        return x

    c = unwrap(c)
    if re.match(r'\.not\.', c, re.I):
        inner = unwrap(re.sub(r'\.not\.\s*', '', c, count=1, flags=re.I))
        return inner[:limit].rstrip() + ('...' if len(inner) > limit else '')
    return ('NOT (%s)' % c)[:limit].rstrip() + ('...' if len(c) + 6 > limit else '')


def scan_file(path):
    with open(path, 'r', encoding='utf-8', errors='replace') as fh:
        raw = fh.read().split('\n')
    # ★ A file that ends with a newline yields a trailing '' element, and
    # `lineno` then over-counts by one for every such file (727 of 753 here).
    # The headline "334,604 Fortran lines" was therefore 727 too high, and
    # `file <name>` told a reader a 817-line file had 818. Drop the artefact,
    # not an interior blank line (a real blank line still ends a statement
    # buffer and must stay).
    if raw and raw[-1] == '':
        raw.pop()
    # FIXED-FORM Fortran (`.f`/`.F`): column 1 `C`/`c`/`*`/`D`/`d` marks a COMMENT
    # line, not code. Only `!` was handled, so plots/ppplib.f and RFT2.f leaked
    # their header prose into the statement stream -- `C  UNION OF THE PLANES
    # Z = F(X,Y)` produced 14 phantom `f(...)` call edges once expression-position
    # calls were detected. `.f90` must NOT get this rule: there `c` is a
    # legitimate identifier character at column 1.
    fixed = path.lower().endswith(('.f', '.for'))
    stmts, buf, start, start_guard, guards, lineno = [], [], None, '', [], 0
    # Runtime guard stack: the enclosing `if (...) then` conditions. This exists
    # because the index otherwise cannot tell a live path from a dead one --
    # `jorek2_main.f90:463-472` rebuilds the grid *under* `if (regrid)` inside
    # `if (restart .and. my_id==0)`, and the line above it says
    # "DOES NOT WORK CURRENTLY". A shortest-call-path search happily routes
    # through it. Recording the condition is the cheapest way to stop that.
    conds = []
    for line in raw:
        lineno += 1
        if line.lstrip().startswith('#'):
            read_guard_stack(line, guards); continue
        if fixed and line[:1] in ('c', 'C', '*', 'd', 'D'):
            continue                      # fixed-form comment line
        code = strip_comment(line)
        if start is None and not code.strip():
            continue
        if start is None:
            start = lineno
            start_guard = '+'.join(guards)   # the #if nesting this statement opens under
        body = code.rstrip()
        cont = body.endswith('&')
        if cont: body = body[:-1]
        buf.append(body)
        if not cont:
            text = re.sub(r'^\s*&', '', ''.join(buf))
            for piece in split_semicolons(text):
                p = piece.strip()
                if not p:
                    continue
                s = p.lower()
                # strip a construct name: `if_not_restart: if (.not. restart) then`
                # -- nameless-only matching silently dropped BOTH guards around
                # initial_grid (jorek2_main.f90:499/514), which is exactly the
                # call you need to classify correctly.
                s2 = re.sub(r'^[\w\d_]+:\s*', '', s)
                # enter a new procedure -> any leftover conditions were a misparse
                if re.match(r'^\s*(?:subroutine|function|program)\s+\w', s2) and \
                        not s2.startswith('end'):
                    conds.clear()
                elif re.match(r'^\s*end\s*(?:if|subroutine|function|program)\b', s2) \
                        or re.match(r'^\s*endif\b', s2):
                    # `end if` closes an `if`; `end subroutine` clears the stack
                    if re.match(r'^\s*end\s*(?:subroutine|function|program)\b', s2):
                        conds.clear()
                    elif conds:
                        conds.pop()
                # `else if (B)` and bare `else` REPLACE their sibling guard, so the
                # condition they must carry is the one they NEGATE -- not the text
                # of the line itself.  The old code stored the line verbatim:
                #   conds[-1] = re.sub(..., p)          # `else if`
                #   conds[-1] = 'else-of: ' + p[...]    # bare `else`
                # so a bare `else` produced the literal string "else-of: else" and
                # the PARENT condition -- the only thing that says which branch this
                # is -- was discarded.  Readers saw
                #   `... | else-of: else | else-of: else`  and learned nothing.
                elif re.match(r'^\s*else\s*if\s*\(', s2) or re.match(r'^\s*elseif\s*\(', s2):
                    if conds:
                        new_c = re.sub(r'^[\w\d_]+:\s*', '', p)[:120]
                        conds[-1] = '%s AND %s' % (
                            _negate(conds[-1]), _cond_text(new_c))
                elif re.match(r'^\s*else\b', s2) and conds:
                    conds[-1] = _negate(conds[-1])
                elif re.match(r'^\s*if\s*\(', s2) and s2.rstrip().endswith('then'):
                    conds.append(re.sub(r'^[\w\d_]+:\s*', '', p)[:150])
                stmts.append({'text': p, 'line': start,
                              'guard': '+'.join(guards) if guards else '',
                              'macro': start_guard,
                              'cond': ' | '.join(conds)})
            buf, start = [], None
    return stmts, raw, lineno

def doc_block(raw, stmt_line):
    # ★★ Audit r14 defect 2: only `!>` and `!!` were accepted, so a routine
    # documented with the TRAILING style never got its sentence:
    #     core/mod_flux_grid.f90:13   !< Create a grid from parameters n_flux, n_pol
    #     core/mod_flux_grid.f90:14   subroutine flux_grid(...)
    # `jq.py find flux_grid` therefore printed "doc: (none -- this routine has
    # no !> comment at its definition)" while the doc sits one line above it.
    # `!<` and `!>` are the same comment kind in Fortran doc tooling (a `!<`
    # trailing a declaration and a `!>` block above it are both "description"),
    # so accept `!<` as a line-start doc marker too. Keep the ORDER rule: a bare
    # `!` comment still does not count (it is usually a disabled statement).
    lines, i = [], stmt_line - 2
    while i >= 0:
        s = raw[i].strip()
        if s.startswith('!>') or s.startswith('!<'):
            lines.append(re.sub(r'^!>\s?|^!<\s?', '', s)); i -= 1
        elif s.startswith('!!') and lines:
            lines.append(re.sub(r'^!!\s?', '', s)); i -= 1
        elif s == '' and lines:
            i -= 1
        else:
            break
    return ' '.join(l.strip() for l in reversed(lines) if l.strip())

def file_header_doc(raw):
    out = []
    for line in raw[:120]:
        s = line.strip()
        if s.startswith('!>'):
            out.append(re.sub(r'^!>\s?', '', s))
        elif s.startswith('!!') and out:
            out.append(re.sub(r'^!!\s?', '', s))
        elif out:
            break
    return ' '.join(out).strip()

# ---------------------------------------------------------------- parse

EXPR_CALL_STATS = {}   # filled by parse(): candidates seen vs kept after the veto

def parse(root):
    files, mods, syms, calls, uses, params, nmls, comments, ifaces, locals_ = \
        [],[],[],[],[],[],[],[],[],[]
    expr_calls = []   # deferred: need the full `locals_` + symbol table to accept
    f90 = []
    for dirpath, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d != '.git']
        for nm in names:
            if nm.endswith(('.f90','.f','.F90','.F')):
                f90.append(os.path.join(dirpath, nm))
    f90.sort()
    for path in f90:
        rel = os.path.relpath(path, root).replace(os.sep, '/')
        stmts, raw, nlines = scan_file(path)
        # fixed-form flag lives in scan_file, but the F77-no-`::` declaration rule
        # is applied here in the statement loop; recompute it (cheap, pure).
        fixed = path.lower().endswith(('.f', '.for'))
        parts = rel.split('/')
        model = parts[1] if parts[0]=='models' and len(parts)>2 else ''
        mod_names, cur_mod, cur_iface, cur_proc = [], '', None, ''
        cur_tt = ''          # current derived type, for `procedure :: name => target`
        var_t = {}           # varname.lower() -> declared derived type, per file
        decl_here = set()    # (file, name.lower()) declared in this file: veto array-index
        anon_iface_depth = 0
        for st in stmts:
            t = st['text']
            # ANONYMOUS interface block (`interface` ... `end interface`) MUST be handled
            # before anything else: its body declares EXTERNAL procedures
            # (`subroutine foo(...)` + `end subroutine foo`), which are NOT procedure
            # bodies. jorek2_main.f90 L124-142 is exactly this shape; treating the
            # declared `equilibrium` as the current procedure made L135 clear cur_proc
            # and left 600+ later calls with an empty caller.
            if anon_iface_depth:
                if RE_ENDU.match(t):
                    anon_iface_depth -= 1
                continue
            if re.match(r'^interface$', t, re.I):
                anon_iface_depth += 1; continue
            m = RE_MODULE.match(t)
            if m and m.group(1).lower() not in ('procedure','function','subroutine'):
                cur_mod = m.group(1); mod_names.append(cur_mod); cur_proc = ''
                mods.append({'name':cur_mod,'file':rel,'line':st['line'],
                             'doc':doc_block(raw, st['line']),'guard':st['guard']})
                continue
            if RE_END_MOD.match(t):
                cur_mod = ''; cur_proc = ''; continue
            if RE_END_PROC.match(t) and cur_proc:
                cur_proc = ''; continue
            m = RE_IFACE.match(t)
            if m and m.group(1).lower() not in IFACE_KEYWORDS:
                cur_iface = m.group(1)
                ifaces.append({'name':cur_iface,'scope':cur_mod,'proc':cur_proc,'file':rel,
                               'line':st['line'],'members':[],'doc':doc_block(raw, st['line'])})
                continue
            if RE_ENDU.match(t):
                cur_iface = None; continue
            m = RE_MODPROC.match(t)
            if m and cur_iface is not None:
                for nm in m.group(1).split(','):
                    nm = nm.strip().split()[0] if nm.strip() else ''
                    if re.match(r'\w+$', nm):
                        ifaces[-1]['members'].append(nm)
                continue
            # TYPE-BOUND PROCEDURE: `procedure [, attrs] :: name => target`
            # This is the hole that made `call puff_actions(i)%do(sim)`
            # (particles/kinetic_main.f90:321) unresolvable: `do` is a binding of
            # type_particle_puffing, not a module procedure, so the generic/module
            # lookup misses it and the puff->sputtering edge silently disappears.
            # Bindings are recorded into `interfaces` with proc='%<type>' so the
            # resolver can find them by the binding name.
            if cur_tt:
                m = re.match(r'^procedure\s*(?:,[^:]*)?::\s*(\w+)\s*(?:=>\s*(\w+))?', t, re.I)
                if m:
                    bname = m.group(1)
                    target = m.group(2) or bname
                    ifaces.append({'name':bname,'scope':cur_mod,'proc':'%'+cur_tt,'file':rel,
                                   'line':st['line'],'members':[target],
                                   'doc':doc_block(raw, st['line'])})
                    continue
            m = RE_PROGRAM.match(t)
            if m:
                cur_mod = m.group(1); cur_proc = m.group(1)
                syms.append({'name':m.group(1),'kind':'program','scope':m.group(1),'file':rel,
                             'line':st['line'],'args':'','result':'','guard':st['guard'],
                             'doc':doc_block(raw,st['line']),'is_public':1})
                continue
            m = RE_SUB.match(t)
            if m and not m.group(1):
                # group numbers shifted when the attribute prefix became a
                # free sequence: name is g3, args is g4 (was g5/g6).
                cur_proc = m.group(3)
                syms.append({'name':m.group(3),'kind':'subroutine','scope':cur_mod,'file':rel,
                             'line':st['line'],'args':(m.group(4) or '').strip(),'result':'',
                             'guard':st['guard'],'doc':doc_block(raw,st['line']),'is_public':1})
                continue
            m = RE_FUNC.match(t)
            if m and not m.group(1):
                cur_proc = m.group(3)
                syms.append({'name':m.group(3),'kind':'function','scope':cur_mod,'file':rel,
                             'line':st['line'],'args':(m.group(4) or '').strip(),
                             'result':m.group(5) or m.group(3),
                             'guard':st['guard'],'doc':doc_block(raw,st['line']),'is_public':1})
                continue
            m = RE_TYPE.match(t)
            if m and not t.lower().startswith('end'):
                cur_tt = m.group(1)
                syms.append({'name':m.group(1),'kind':'type','scope':cur_mod,'file':rel,
                             'line':st['line'],'args':'','result':'','guard':st['guard'],
                             'doc':doc_block(raw,st['line']),'is_public':1})
                continue
            if re.match(r'^end\s*type', t, re.I):
                cur_tt = ''; continue
            m = RE_USE.match(t)
            if m:
                uses.append({'file':rel,'scope':cur_mod,'proc':cur_proc,'line':st['line'],
                             'module':m.group(1),'only_list':(m.group(2) or '').strip()})
                continue
            m = RE_NAMELIST.match(t)
            if m:
                nmls.append({'group':m.group(1).strip(),
                             'vars':re.sub(r'\s+',' ',m.group(2)).strip().rstrip('&'),
                             'file':rel,'line':st['line'],'scope':cur_mod,'guard':st['guard']})
                continue
            m = RE_DECL_TYPE.match(t)
            if m:
                # `type(particle_puffing), dimension(:), allocatable :: puff_actions`
                # (RE_DECL_TYPE requires the `type(...)` form, so plain type
                #  DEFINITIONS like `type :: foo` cannot be confused with this)
                vt, vn = m.group(1), m.group(2)
                var_t[vn.lower()] = vt
                # Nested objects: inside a type body, `type(wall_action), allocatable,
                # dimension(:) :: wall_actions` declares a COMPONENT. Calls like
                # `this%wall_actions(i)%calc_fluid_yield(sim)`
                # (mod_particle_wall_interaction.f90:962) need the component's type,
                # not a file-scope variable. Register under the bare component name
                # too -- there is no ambiguity in practice: a derived-type component
                # named `wall_actions` means the same type everywhere it appears.
                if cur_tt:
                    var_t.setdefault(vn.lower(), vt)
                continue
            m = RE_PARAM.match(t)
            if m and '::' in t:
                # the type field used to keep the declaration LIST punctuation:
                # `real*4, parameter :: ...` gave type="real*4," and
                # `character(len=20), parameter :: ...` gave type="character(len=20),".
                # A reader filtering `param` by type saw a trailing comma on
                # every entry -- strip it.
                ptype = m.group(1).strip().rstrip(',').strip()[:90]
                for nm, val in _param_entities(m.group(3)):
                    v = val.strip()
                    # ★★ Audit r14 defect 1: this was `if len(v) > 160: v = v[:160]+'...'`
                    # and it silently destroyed 35 parameter VALUES, among them the
                    # two Gauss-Legendre tables in `elements/gauss.f90:14/:23`.
                    # `Xgauss` is written on three continued lines; the joined
                    # statement is ~200 chars, so the stored value ended at
                    # `... 0.98014...` -- losing the LAST quadrature weight node
                    # `0.980144928248768d0` and the closing `]`. `jq.py param Xgauss`
                    # then printed a 5-point table missing its top node, with NO
                    # marker that anything was dropped. A reader checking a
                    # quadrature rule would compute the wrong integral.
                    # Store the whole value: SQLite does not care, and a truncated
                    # constant is worse than a long line. Display-side width is
                    # `jq.py`'s business (it wraps and says so).
                    params.append({'name':nm,'value':v,'type':ptype,
                                   'file':rel,'line':st['line'],'scope':cur_mod,'guard':st['guard']})
            # ORDINARY entity declarations (`real*8,allocatable :: psi(:),f(:)`).
            # `params` above only holds `parameter` constants, which is why an
            # expression-position call detector could not veto `f(i)` (an array
            # index) and produced 1,376 false candidates. `locals` is the veto
            # table: a name declared here in this file is NOT a function call.
            m = RE_DECL.match(t)
            if (m and '::' in t and not re.search(r'\bparameter\b', m.group(1), re.I)
                    and m.group(1).strip().lower().split()[0] not in RE_DECL_NONENTITY):
                decl_t = m.group(1).strip()[:90]
                for part in m.group(2).split(','):
                    nm = re.match(r'\s*(\w+)', part)
                    if nm:
                        decl_here.add((rel, nm.group(1).lower()))
                        locals_.append({'name':nm.group(1),'type':decl_t,'file':rel,
                                        'line':st['line'],'scope':cur_proc,
                                        'is_array':1 if re.search(r'\(', part) else 0})
                continue
            if fixed:
                # F77 declaration without `::` -- same veto effect, same table.
                m = RE_DECL_F77.match(t)
                if m and not re.match(r'^end', t, re.I):
                    for part in m.group(3).split(','):
                        nm = re.match(r'\s*(\w+)', part)
                        if nm and nm.group(1).lower() not in ('function', 'subroutine'):
                            decl_here.add((rel, nm.group(1).lower()))
                            locals_.append({'name':nm.group(1),
                                            'type':m.group(1).strip()[:90],
                                            'file':rel,'line':st['line'],'scope':cur_proc,
                                            'is_array':1 if re.search(r'\(', part) else 0})
                    continue
            for nm in RE_CALL.findall(t):
                calls.append({'file':rel,'line':st['line'],'callee':nm,'caller':cur_proc,
                              'scope':cur_mod,'ctx':st['cond'],'macro':st['macro']})
            # EXPRESSION-POSITION FUNCTION CALLS: `x = f(a)`, `sqrt(abs(f(a)))`.
            # `RE_CALL` above only sees `call NAME(...)` statements, so the ONLY
            # call site of wall_actions_from_config
            # (particles/kinetic_main.f90:210, `wall_act_groups =
            # wall_actions_from_config(sim, edge_elm_template)`) was invisible and
            # `jq.py who` reported 0 callers. Candidates are collected here and
            # filtered at end of parse(), because (a) a function's definition may
            # live in a later file, and (b) the veto needs the whole `locals_`.
            for m in RE_EXPRCALL.finditer(t):
                cand = m.group(1)
                # per-file veto, available immediately: a name declared in this
                # file is an array index or variable here, never a call.
                if (rel, cand.lower()) in decl_here:
                    continue
                expr_calls.append({'file':rel,'line':st['line'],'callee':cand,
                                   'caller':cur_proc,'scope':cur_mod,
                                   'ctx':st['cond'],'macro':st['macro']})
            # `call obj%bind(...)` -- record the BINDING name, not the object name,
            # and skip the object-name row RE_CALL already produced for the same line.
            # The object MUST be a declared variable of derived type; a `%` inside an
            # ARGUMENT is just component access, and matching it invents edges:
            #   call MPI_PACK(part_group_configs(i)%wall_act_configs(j)%type, 20, ...)
            # was read as obj=MPI_PACK, binding=wall_act_configs (64 phantom callees).
            # `call obj%bind(...)` and `call this%arr(i)%bind(...)`.
            #
            # The FIRST version of this only took one `%`, so
            #   call this%wall_actions(i)%calc_fluid_yield(sim)
            # (mod_particle_wall_interaction.f90:962) parsed as obj=`this`,
            # binding=`wall_actions` -- i.e. an array COMPONENT treated as the
            # routine name. That edge is the ONLY path from do_wall_act_group to
            # the sputter yield, so the kinetic->fluid sputtering chain appeared
            # to not exist. Take the whole chain: base object, middle components,
            # and the LAST component before `(` is the binding.
            tb = []
            for chain in RE_CALL_CHAIN.findall(t):
                parts = [x.strip() for x in chain.split('%')]
                if len(parts) < 2:
                    continue
                base = re.sub(r'\s*\(.*$', '', parts[0]).strip().lower()
                if base not in var_t and base != 'this':
                    continue
                bind = re.sub(r'\s*\(.*$', '', parts[-1]).strip()
                # type of the object the binding is invoked on: the component
                # declared just before the binding, or the base object itself
                holder = parts[-2] if len(parts) >= 2 else parts[0]
                holder = re.sub(r'\s*\(.*$', '', holder).strip().lower()
                otype = var_t.get(holder, '')
                if not otype and base == 'this':
                    otype = cur_tt
                tb.append((parts[0], bind, otype))
            if tb:
                finals = {b for _, b, _ in tb}
                calls[:] = [c for c in calls
                            if not (c['file'] == rel and c['line'] == st['line']
                                    and c['callee'] in finals)]
                for _, bind, otype in tb:
                    calls.append({'file':rel,'line':st['line'],'callee':bind,
                                  'caller':cur_proc,'scope':cur_mod,
                                  'obj_type':otype, 'ctx':st['cond'],
                                  'macro':st['macro']})
        for i, line in enumerate(raw, 1):
            s = line.strip()
            if s.startswith('!'):
                comments.append({'file':rel,'line':i,'text':s.lstrip('!').strip()})
        files.append({'path':rel,'dir':os.path.dirname(rel) or '.','name':os.path.basename(rel),
                      'model':model,'lines':nlines,'bytes':os.path.getsize(path),
                      'modules':','.join(mod_names),'header_doc':file_header_doc(raw)})
    # ACCEPT EXPRESSION-POSITION CALLS, now that every file is parsed.
    # A candidate is a real call only if the name is a defined FUNCTION (never a
    # subroutine -- `sub` without `call` is illegal Fortran) and is not declared
    # anywhere as an entity (which is what makes `f(i)` in
    # communication/eqdsk2jorek.f90 an array index, not a call).
    # ★ A generic interface is callable in expression position too, and it is
    # NOT a `function` symbol -- it lives in the `interfaces` table. Without
    # this, `x = particle_puffing(...)` was silently dropped even though the
    # regex found it: `particle_puffing` (the generic) was not in func_names, so
    # the real implementation `new_particle_puffing` ended up with fan_in=0 and
    # `knife puff` called the only live constructor dead.
    func_names = {s['name'].lower() for s in syms if s['kind'] == 'function'}
    func_names |= {i['name'].lower() for i in ifaces if i.get('name')}
    # The veto MUST be per-file. `f` is an array in communication/eqdsk2jorek.f90
    # but a genuine FUNCTION in diagnostics/jorek2_SOLcurrent.f90:707; a global
    # veto would erase every real call to it (and to cross_product, which is
    # declared as a local somewhere and used as a call elsewhere).
    declared_here = {(v['file'].lower(), v['name'].lower()) for v in locals_}
    kept = 0
    for c in expr_calls:
        nm = c['callee'].lower()
        if nm not in func_names:
            continue
        if (c['file'].lower(), nm) in declared_here:
            continue
        calls.append(c)
        kept += 1
    EXPR_CALL_STATS['kept'] = kept
    EXPR_CALL_STATS['candidates'] = len(expr_calls)
    return files, mods, syms, calls, uses, params, nmls, comments, ifaces, locals_

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE files(path TEXT PRIMARY KEY, dir TEXT, name TEXT, model TEXT, lines INT, bytes INT,
                   modules TEXT, header_doc TEXT, reach_depth INT, chg TEXT DEFAULT '');
CREATE TABLE modules(name TEXT, file TEXT, line INT, doc TEXT, guard TEXT, n_syms INT DEFAULT 0);
CREATE TABLE symbols(id INTEGER PRIMARY KEY, name TEXT, kind TEXT, scope TEXT, file TEXT, line INT,
                     args TEXT, result TEXT, is_public INT, guard TEXT, doc TEXT, called_by INT DEFAULT 0);
CREATE TABLE interfaces(name TEXT, scope TEXT, proc TEXT, file TEXT, line INT, members TEXT, doc TEXT);
CREATE TABLE calls(caller TEXT, caller_file TEXT, line INT, callee TEXT, resolved_id INT, how TEXT, ctx TEXT, macro TEXT);
CREATE TABLE uses(file TEXT, scope TEXT, proc TEXT, line INT, module TEXT, only_list TEXT);
CREATE TABLE params(name TEXT, value TEXT, type TEXT, file TEXT, line INT, scope TEXT, guard TEXT);
CREATE TABLE locals_vars(name TEXT, type TEXT, file TEXT, line INT, scope TEXT, is_array INT);
CREATE TABLE namelist_groups(grp TEXT, vars TEXT, file TEXT, line INT, scope TEXT, guard TEXT);
CREATE TABLE globals(name TEXT, file TEXT, line INT, var TEXT, value TEXT);
CREATE TABLE entries(path TEXT PRIMARY KEY, program TEXT, depth INT);
CREATE TABLE comments(file TEXT, line INT, text TEXT);
CREATE TABLE changes(path TEXT PRIMARY KEY, status TEXT);
CREATE VIRTUAL TABLE docs_fts USING fts5(path, kind, name, body, tokenize='unicode61');
CREATE INDEX i_sym_name ON symbols(name);
CREATE INDEX i_sym_file ON symbols(file);
CREATE INDEX i_call_callee ON calls(callee);
CREATE INDEX i_call_file ON calls(caller_file);
CREATE INDEX i_use_mod ON uses(module);
CREATE INDEX i_files_dir ON files(dir);
CREATE INDEX i_par_name ON params(name);
CREATE INDEX i_nml_grp ON namelist_groups(grp);
"""

def bfs_reach(db, entry):
    """Reachability over the use-graph AND the call-graph.

    Two subtleties that made the first version wrong:

    1. A call resolves to exactly ONE of possibly-many same-named definitions
       (JOREK has 21 copies of `initial_conditions`, `boundary_conditions`, ...).
       Following only the resolved one marks the other 20 model dirs unreachable,
       which is false -- they are compiled for their own MODEL. So a call edge also
       links to every file defining that name (the compiled model selects which).

    2. `use` edges must map module -> every file declaring that module name, same
       reason (module names are unique, but be permissive rather than silent).
    """
    reach, adj = {}, defaultdict(set)
    for cf, cid in db.execute("SELECT caller_file, resolved_id FROM calls WHERE resolved_id IS NOT NULL"):
        tgt = db.execute("SELECT file,name FROM symbols WHERE id=?", (cid,)).fetchone()
        if not tgt:
            continue
        tf, tname = tgt
        if tf != cf:
            adj[cf].add(tf)
        # same-named siblings (model copies) are equally plausible compile targets
        for (other,) in db.execute(
                "SELECT DISTINCT file FROM symbols WHERE lower(name)=lower(?) AND kind IN "
                "('subroutine','function')", (tname,)):
            if other != cf:
                adj[cf].add(other)
    for f, m in db.execute("SELECT DISTINCT file, module FROM uses"):
        for (tf,) in db.execute("SELECT DISTINCT file FROM modules WHERE name=?", (m,)):
            if tf != f: adj[f].add(tf)
    paths = {r[0] for r in db.execute("SELECT path FROM files")}
    dq = collections.deque()
    for e in entry:
        if e in paths: reach[e] = 0; dq.append(e)
    while dq:
        cur = dq.popleft(); d = reach[cur]
        for nxt in adj[cur]:
            if nxt not in reach:
                reach[nxt] = d+1; dq.append(nxt)
    return reach

def main(root, db_path, jsonl_dir, changes_txt=None):
    os.makedirs(jsonl_dir, exist_ok=True)
    os.makedirs(os.path.dirname(db_path) or '.', exist_ok=True)
    files, mods, syms, calls, uses, params, nmls, comments, ifaces, locals_ = parse(root)

    if os.path.exists(db_path): os.remove(db_path)
    db = sqlite3.connect(db_path)
    db.executescript(SCHEMA)

    by_name = defaultdict(list)          # lower name -> symbol dicts
    for s in syms:
        by_name[s['name'].lower()].append(s)

    # insert symbols first (ids needed for call resolution)
    sym_rows, idx = [], 1
    for s in syms:
        s['_id'] = idx; idx += 1
        sym_rows.append((s['_id'],s['name'],s['kind'],s['scope'],s['file'],s['line'],
                         s['args'],s['result'],s['is_public'],s['guard'],s['doc']))

    # interface pseudo-symbols get ids too (kind='interface')
    iface_sym_id = {}
    for f in ifaces:
        iface_sym_id[(f['file'], f['line'], f['name'])] = idx
        sym_rows.append((idx, f['name'], 'interface', f['scope'], f['file'], f['line'],
                         '', '', 1, '', f['doc']))
        idx += 1
    db.executemany("INSERT INTO symbols VALUES (?,?,?,?,?,?,?,?,?,?,?,0)", sym_rows)
    db.executemany("INSERT INTO interfaces VALUES (?,?,?,?,?,?,?)",
                   [(f['name'],f['scope'],f.get('proc',''),f['file'],f['line'],','.join(f['members']),f['doc']) for f in ifaces])

    # ---- resolve call edges
    # interfaces visible to a procedure = (a) declared in the same module,
    # (b) declared in the same file, (c) declared in a module the procedure `use`s
    iface_in_mod = defaultdict(list)     # module_lower -> ifaces
    for f in ifaces:
        iface_in_mod[f['scope'].lower()].append(f)
    mods_used_by = defaultdict(set)      # (file, proc_lower) -> set(module_lower)
    mods_used_in = defaultdict(set)      # file -> set(module_lower)  (module-level / file-level uses)
    for u in uses:
        mods_used_by[(u['file'], (u.get('proc') or '').lower())].add(u['module'].lower())
        if not u.get('proc'):
            mods_used_in[u['file']].add(u['module'].lower())
    iface_in_file = defaultdict(list)    # file -> ifaces
    for f in ifaces:
        iface_in_file[f['file']].append(f)

    def find_iface(c):
        low = c['callee'].lower()
        cands = []
        # a) same module
        cands += [i for i in iface_in_mod.get((c.get('scope') or '').lower(), []) if i['name'].lower()==low]
        # b) used modules (procedure-level then module/file-level)
        for m in mods_used_by.get((c['file'], (c['caller'] or '').lower()), set()):
            cands += [i for i in iface_in_mod.get(m, []) if i['name'].lower()==low]
        for m in mods_used_in.get(c['file'], set()):
            cands += [i for i in iface_in_mod.get(m, []) if i['name'].lower()==low]
        # c) same file
        cands += [i for i in iface_in_file.get(c['file'], []) if i['name'].lower()==low]
        return cands

    call_rows, called, ok, amb, ext, un = [], defaultdict(int), 0, 0, 0, 0
    for c in calls:
        nm = c['callee']; low = nm.lower()
        how, tgt = None, None
        same = find_iface(c)
        if same:
            # Type-bound binding: `procedure :: do => do_wall_action`. There is no
            # symbol whose name is `do`, so resolve through the bound TARGET.
            #
            # CRITICAL: 19 DIFFERENT types in this tree each declare a binding
            # called `do` (do_wall_action, do_wall_act_group, do_particle_puffing,
            # do_stop_action, do_read_action, ...). `find_iface` returns them all,
            # and taking candidates[0] handed `wall_act_groups(i)%do(...)` to
            # `do_stop_action` @ particles/mod_event.f90:395 -- a wrong edge is
            # worse than a missing one, because every chain built on it is wrong
            # but looks authoritative. Select by the OBJECT's declared type first.
            f0 = same[0]
            want_t = (c.get('obj_type') or '').lower()
            if want_t:
                by_type = [i for i in same
                           if (i.get('proc') or '').lower() == '%' + want_t]
                if by_type:
                    f0 = by_type[0]
            if (f0.get('proc') or '').startswith('%'):
                bound = (f0['members'][0] if f0['members'] else f0['name'])
                tc = [s for s in by_name.get(bound.lower(), []) if s.get('_id') and
                      s['kind'] in ('subroutine','function')]
                want_t = (c.get('obj_type') or '').lower()
                # match on BOTH the owning type and the binding name; four types in
                # this module each declare a binding called `do`
                own = [i for i in iface_in_mod.get((f0['scope'] or '').lower(), [])
                       if i['name'].lower() == bound.lower()
                       and (i.get('proc') or '').lower() == '%' + want_t] if want_t else []
                if own:
                    tgt_name = (own[0]['members'][0] if own[0]['members'] else bound)
                    tc = [s for s in by_name.get(tgt_name.lower(), []) if s.get('_id')]
                sc = [s for s in tc if s['scope'].lower() == (f0['scope'] or '').lower()]
                if len(tc) == 1:
                    tgt, how = tc[0], 'type_bound'
                elif sc:
                    tgt, how = sc[0], 'type_bound'
                else:
                    tgt, how = None, 'type_bound_ambiguous:%d' % len(tc)
                call_rows.append((c['caller'],c['file'],c['line'],nm,
                                  tgt['_id'] if tgt else None, how, c.get('ctx',''),
                                  c.get('macro','')))
                if tgt: ok += 1
                else: un += 1
                continue
            tid = iface_sym_id.get((f0['file'], f0['line'], f0['name']))
            call_rows.append((c['caller'],c['file'],c['line'],nm,tid,'interface',c.get('ctx',''),
                              c.get('macro','')))
            # Do NOT increment called[] for interface members: that credit lands on
            # the FIRST candidate of each member name, and 21 model dirs share those
            # names, so `interp_RZ_0` showed 408 callers while having zero real call
            # sites. Real fan-in is computed from the calls table instead (see below).
            ok += 1
            continue
        # 3) procedure in scope / file / unique
        cands = [s for s in by_name.get(low, []) if s.get('_id') and
                 s['kind'] in ('subroutine','function','program')]
        if cands:
            sc = [s for s in cands if s['scope'].lower()==(c.get('scope') or '').lower()]
            sf = [s for s in cands if s['file']==c['file']]
            if sc: tgt, how = sc[0], 'same_scope'
            elif sf: tgt, how = sf[0], 'same_file'
            elif len(cands)==1: tgt, how = cands[0], 'global_unique'
            else: tgt, how = cands[0], 'ambiguous:%d' % len(cands)
            if how.startswith('ambiguous'): amb += 1
            else: ok += 1
            called[tgt['_id']] += 1
            call_rows.append((c['caller'],c['file'],c['line'],nm,tgt['_id'],how,c.get('ctx',''),
                              c.get('macro','')))
            continue
        # 4) external library
        if is_external_name(nm):
            call_rows.append((c['caller'],c['file'],c['line'],nm,None,'external',c.get('ctx',''),
                              c.get('macro',''))); ext += 1
            continue
        call_rows.append((c['caller'],c['file'],c['line'],nm,None,'unresolved',c.get('ctx',''),
                              c.get('macro',''))); un += 1

    db.executemany("INSERT INTO calls VALUES (?,?,?,?,?,?,?,?)", call_rows)
    # Real fan-in = how many resolved call rows actually point at this symbol.
    # `called_by` (the incremental counter above) is kept for compatibility but is
    # no longer trustworthy on its own: interface dispatch and same-named model
    # copies both distort it. Anyone ranking routines must use fan_in.
    db.execute("UPDATE symbols SET called_by=0")
    db.execute("""UPDATE symbols SET called_by=(
                    SELECT COUNT(*) FROM calls WHERE calls.resolved_id=symbols.id)""")
    try:
        db.execute("ALTER TABLE symbols ADD COLUMN fan_in INT DEFAULT 0")
    except sqlite3.OperationalError:
        pass
    db.execute("""UPDATE symbols SET fan_in=(
                    SELECT COUNT(*) FROM calls WHERE calls.resolved_id=symbols.id)""")
    # and the raw, name-based count: how often the NAME appears as a callee, whether
    # or not it resolved (generic interfaces make this the honest number for them)
    db.execute("CREATE TABLE IF NOT EXISTS name_calls(name TEXT PRIMARY KEY, n INT, n_files INT)")
    db.execute("DELETE FROM name_calls")
    db.execute("""INSERT INTO name_calls
                  SELECT lower(callee), COUNT(*), COUNT(DISTINCT caller_file)
                  FROM calls GROUP BY lower(callee)""")

    db.executemany("INSERT INTO modules VALUES (?,?,?,?,?,0)",
                   [(m['name'],m['file'],m['line'],m['doc'],m['guard']) for m in mods])
    db.executemany("INSERT INTO uses VALUES (?,?,?,?,?,?)",
                   [(u['file'],u['scope'],u.get('proc',''),u['line'],u['module'],u['only_list']) for u in uses])
    db.executemany("INSERT INTO params VALUES (?,?,?,?,?,?,?)",
                   [(p['name'],p['value'],p['type'],p['file'],p['line'],p['scope'],p['guard']) for p in params])
    db.executemany("INSERT INTO locals_vars VALUES (?,?,?,?,?,?)",
                   [(v['name'],v['type'],v['file'],v['line'],v['scope'],v['is_array']) for v in locals_])
    db.execute("CREATE INDEX i_loc_name ON locals_vars(name, file)")
    db.executemany("INSERT INTO namelist_groups VALUES (?,?,?,?,?,?)",
                   [(n['group'],n['vars'],n['file'],n['line'],n['scope'],n['guard']) for n in nmls])
    db.executemany("INSERT INTO comments VALUES (?,?,?)",
                   [(c['file'],c['line'],c['text']) for c in comments])
    db.executemany("INSERT INTO files VALUES (?,?,?,?,?,?,?,?,NULL,'')",
                   [(f['path'],f['dir'],f['name'],f['model'],f['lines'],f['bytes'],
                     f['modules'],f['header_doc']) for f in files])

    # global (module-level) variables with initial values
    globs = []
    for f in files:
        with open(os.path.join(root, f['path']), 'r', encoding='utf-8', errors='replace') as fh:
            raw = fh.read().split('\n')
        for i, line in enumerate(raw, 1):
            s = strip_comment(line).strip()
            if not s or s.startswith('&') or ', parameter' in s.lower(): continue
            m = re.match(r'(?:integer|real|logical|character|complex|double\s+precision)\s*(?:\([^)]*\))?'
                         r'\s*(?:,[a-z0-9_()=*:+\s]+\s*)?::\s*(.*)', s, re.I)
            if not m: continue
            for nm, val in re.findall(r'(\w+)\s*=\s*([^,]+)', m.group(1)):
                v = val.strip()
                if len(v) > 100: v = v[:100]+'...'
                globs.append((nm, f['path'], i, nm, v))
    db.executemany("INSERT INTO globals VALUES (?,?,?,?,?)", globs)

    # changed-vs-develop flags
    if changes_txt and os.path.exists(changes_txt):
        rows = []
        for line in open(changes_txt, encoding='utf-8'):
            line = line.strip()
            m = re.match(r'^([MDA])\s+(\S+)$', line)
            if m: rows.append((m.group(2), m.group(1)))
        db.executemany("INSERT OR REPLACE INTO changes VALUES (?,?)", rows)
        db.executemany("UPDATE files SET chg=? WHERE path=?", [(s,p) for p,s in rows])

    db.execute("""UPDATE modules SET n_syms = (
        SELECT COUNT(*) FROM symbols s WHERE s.scope = modules.name
          AND s.kind IN ('subroutine','function','type'))""")

    db.executemany("INSERT INTO docs_fts VALUES (?,?,?,?)",
                   [(f['path'],'file',f['name'],(f['header_doc'] or '')+' '+f['modules']) for f in files])
    db.executemany("INSERT INTO docs_fts VALUES (?,?,?,?)",
                   [(s['file'],'symbol',s['name'],(s['doc'] or '')+' | args: '+s['args']) for s in syms
                    if s['kind'] in ('subroutine','function','program','type')])
    db.executemany("INSERT INTO docs_fts VALUES (?,?,?,?)",
                   [(m['file'],'module',m['name'],m['doc'] or '') for m in mods])

    # Entry points: the two user-named mains, PLUS every module that declares
    # `program <x>` (JOREK ships ~91 standalone executables: diagnostics, particle
    # examples, postprocessors). Excluding them marks 298 real files "unreachable",
    # which is wrong and would mislead a reader into thinking they are dead code.
    entries = ['jorek2_main.f90', 'particles/kinetic_main.f90',
               'diagnostics/postproc/jorek2_postproc.f90']
    for p, in db.execute("SELECT DISTINCT file FROM symbols WHERE kind='program'"):
        if p not in entries:
            entries.append(p)
    reach = bfs_reach(db, entries)
    db.executemany("UPDATE files SET reach_depth=? WHERE path=?", [(d,p) for p,d in reach.items()])
    # a file reachable only as its own program entry point gets depth 0
    db.executemany("INSERT OR REPLACE INTO entries(path,program,depth) VALUES (?,?,?)",
                   [(p, '', 0) for p in entries])
    db.commit()

    stats = dict(files=len(files), fortran_lines=sum(f['lines'] for f in files),
                 modules=len(mods), interfaces=len(ifaces),
                 subroutines=len([s for s in syms if s['kind']=='subroutine']),
                 functions=len([s for s in syms if s['kind']=='function']),
                 types=len([s for s in syms if s['kind']=='type']),
                 call_sites=len(calls), resolved=ok, via_interface=sum(1 for r in call_rows if r[5]=='interface'),
                 ambiguous=amb, external=ext, unresolved=un,
                 uses=len(uses), params=len(params), globals=len(globs),
                 namelist_groups=len(nmls), comments=len(comments),
                 files_reachable=len(reach), files_unreachable=len(files)-len(reach))
    print(json.dumps(stats, indent=2))

    # ---- jsonl exports
    with open(os.path.join(jsonl_dir,'symbols.jsonl'),'w',encoding='utf-8') as fh:
        for s in syms:
            fh.write(json.dumps({'name':s['name'],'kind':s['kind'],'scope':s['scope'],'file':s['file'],
                                 'line':s['line'],'args':s['args'],'result':s['result'],
                                 'doc':s['doc'],'called_by':called.get(s.get('_id'),0),
                                 'public':s['is_public']}, ensure_ascii=False)+'\n')
    with open(os.path.join(jsonl_dir,'files.jsonl'),'w',encoding='utf-8') as fh:
        for f in files:
            fh.write(json.dumps({'path':f['path'],'dir':f['dir'],'model':f['model'],
                                 'lines':f['lines'],'modules':f['modules'],
                                 'header':f['header_doc'],'reach':reach.get(f['path'])},
                                ensure_ascii=False)+'\n')
    with open(os.path.join(jsonl_dir,'calls.jsonl'),'w',encoding='utf-8') as fh:
        for r in call_rows:
            fh.write(json.dumps({'caller':r[0],'file':r[1],'line':r[2],'callee':r[3],'ctx':r[6],'macro':r[7],
                                 'how':r[5]}, ensure_ascii=False)+'\n')
    with open(os.path.join(jsonl_dir,'params.jsonl'),'w',encoding='utf-8') as fh:
        for p in params: fh.write(json.dumps(p, ensure_ascii=False)+'\n')
    with open(os.path.join(jsonl_dir,'namelists.jsonl'),'w',encoding='utf-8') as fh:
        for n in nmls: fh.write(json.dumps(n, ensure_ascii=False)+'\n')
    with open(os.path.join(jsonl_dir,'interfaces.jsonl'),'w',encoding='utf-8') as fh:
        for f in ifaces: fh.write(json.dumps(f, ensure_ascii=False)+'\n')
    return stats

if __name__ == '__main__':
    changes = sys.argv[4] if len(sys.argv) > 4 else None
    main(sys.argv[1], sys.argv[2], sys.argv[3], changes)
