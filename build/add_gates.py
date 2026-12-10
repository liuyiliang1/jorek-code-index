"""Attribute each use of a parameter to the `if (...)` that decides whether it runs.

`r2-param` named this the single highest-value missing feature: every consumer
list is a flat list of lines, so a stranger cannot tell that

    n_ext > 0  with  grid_to_wall = .false.

is silently inert -- the only two constructors that consume `n_ext`
(`grid_xpoint_wall`, `grid_upper_xpoint_wall`) are reachable only from the
`grid_to_wall=.true.` branch of `core/mod_flux_grid.f90`.

Same question for `dPSI_outer`, which only acts under `xcase == DOUBLE_NULL`.

So: for every var_uses row, walk UP the source from its line and record the
innermost enclosing `if/elseif/else/select case` condition, plus any OTHER
namelist keys that condition mentions (that is the coupling the report asked
for: grid_to_wall & n_wall_blocks, n_flux & xpoint).
"""
import json
import os
import re
import sqlite3

DB = r'K:\JOREK_code_data\db\jorek.db'
SRC = r'K:\JOREK_code_data\source\JOREK_sputoff_bc53cc561'

# ★ No optional `else` prefix here. A leading `else` is handled explicitly
# (RE_ELSEIF / RE_ELSE); letting RE_IF swallow it made `else if (...)` score as
# a fresh block, which then consumed a depth unit that no `end if` ever supplies.
#
# ★★ THE `NAME:` PREFIX. Fortran allows a named construct:
#
#     :499  if_not_restart: if (.not. restart) then
#     :514  if_not_regrid_from_rz: if (.not. regrid_from_rz) then
#
# The pattern used to require `if` at the start of the line (`(?:\d+ )?if(`),
# so EVERY named construct was invisible: the opener never matched, its `end if
# if_not_restart` still incremented depth, and the whole block's calls got NO
# guard at all. Measured: `who initial_grid` printed zero `when:` lines for the
# `jorek2_main.f90:518 call initial_grid(...)` inside `if_not_restart`, while
# README promised both `(.not. restart)` and `(.not. regrid_from_rz)`. 895 call
# rows sit inside a 21-construct named block; only 209 had any ctx, and none of
# them had the named ones (jorek2_main.f90 alone: 0 rows mentioning restart).
# NOTE the `end if <name>` form is already covered: RE_END-level matching uses
# `end\s*(if|do|...)` and tolerates a trailing name.
RE_IF = re.compile(r'^(?:\d+\s*)?(?:\w+\s*:\s*)?if\s*\((.+)\)\s*then', re.I)
# ★ `if (cond) &` with the statement on the next line is a ONE-LINE if written
# with a continuation marker. RE_IF requires a trailing `then`, so this form
# matched nothing and its condition vanished:
#     if ( extend_existing_grid .and. (n_flux .le. 0) ) &
#         call grid_patches_on_existing_grid(node_list, element_list)
# ⇒ `who grid_patches_on_existing_grid` reported that call site as
# `when: if (my_id == 0) then` -- both keys of the real guard missing, at the
# one line a reader would go to when asking "what makes the patches routine run?
# `re.search` (not match) so a leading `)... &` tail still works after stripping.
RE_IF_INLINE = re.compile(r'^(?:\d+\s*)?if\s*\((.+)\)\s*&?\s*$', re.I)
# ★ A one-line `if (cond) statement` -- the condition and the thing it guards are
# the SAME line. Walking up from such a site never sees its own guard, so the
# walk reported the PREVIOUS statement's condition. Measured (audit r13):
#   jorek2_main.f90:552  `if(my_id ==0 ) call export_nemec(...)`  -> stored
#                        `export_for_nemec` (line 551's condition)
#   jorek2_main.f90:461  `if (xcase .eq. DOUBLE_NULL .or. ...) call ...`
#                        -> stored `xpoint`
# 1,094 rows were affected (617 with a `then` tail that RE_IF consumed, 477
# plain one-liners). This pattern captures the condition of a one-line if whose
# statement follows on the same line, without a `then`.
RE_IF_ONELINE = re.compile(
    r'^(?:\d+\s*)?(?:\w+\s*:\s*)?if\s*\((.+)\)\s*(?:then\s*)?[A-Za-z_][\w\s(]?\s*$',
    re.I)


def cond_of(text):
    """The parenthesised condition of an `if (...)`, paren-balanced.

    ★ `RE_IF_ONELINE` used a greedy `(.+)` between `if (` and the last `)`, so
    `if(my_id ==0 ) call export_nemec(node_list, ...)` captured the statement as
    well: the stored gate read `my_id ==0 ) call export_nemec(node_list, ...)`.
    A gate is what a reader copies into a config file; it must be the condition
    and nothing else.
    """
    m = re.match(r'^(?:\d+\s*)?(?:\w+\s*:\s*)?if\s*\(', text, re.I)
    if not m:
        return None
    d = 1
    i = m.end()
    while i < len(text) and d:
        if text[i] == '(':
            d += 1
        elif text[i] == ')':
            d -= 1
        i += 1
    if d:                       # unbalanced: fall back to the regex
        return None
    return text[m.end():i - 1].strip()
RE_ELSEIF = re.compile(r'^(?:\d+\s*)?else\s*if\s*\((.+)\)\s*then', re.I)
RE_SELECT = re.compile(r'^(?:\d+\s*)?select\s*(?:case|type)\s*\((.+)\)', re.I)
RE_END = re.compile(r'^(?:\d+\s*)?end\s*(?:if|do|select|where|forall|associate|block|subroutine|function|program|module)?\s*$', re.I)
RE_DO = re.compile(r'^(?:\d+\s*)?(?:do\b|do\s+while)', re.I)
RE_ELSE = re.compile(r'^(?:\d+\s*)?else\s*$', re.I)


def strip_str(s):
    """Blank out string literals -- but only for BLOCK-STRUCTURE detection.

    ★ This function used to be applied to the condition TEXT that gets stored,
    so `if (tokamak_name == 'ITER')` came out as `if (tokamak_name == '')`.
    Every device-dispatch guard in the tree (ITER / JET / DIII-D / EAST /
    HL-2M / EXL-50U / EHL2 / CFETR) then read identically, and the one thing a
    reader needs -- WHICH device the branch is for -- was thrown away.

    String literals matter only when we must not see keywords or `(`/`)` inside
    them, i.e. while scanning for block openers. The text we STORE must keep
    them, so callers that want to record a condition pass raw=True.
    """
    return re.sub(r"'[^']*'|\"[^\"]*\"", "''", s)


def _blank_literals_only(s):
    return re.sub(r"'[^']*'|\"[^\"]*\"", "''", s)


def _negate(c):
    """Return the condition under which the OTHER branch runs.

    ★ This is what stops the tool from printing the exact inverse of the truth.

    `grids/grid_utils/define_extension_patch.f90` really reads:

        :861  if (.not. attached) then
        :862    n_seg = n_ext_block(i_ext)
        :863  else
        :864    if (diff_with_grid .gt. side_tolerance) then
        :865      if (n_block_points_left(i_ext) .gt. n_block_points_right(i_ext-1)) then
        :866        if (n_ext_block(i_ext) .le. n_seg_prev+2) then
        :869          n_seg = n_seg_prev + int(length_find/length_tmp) + 1
        :870        else
        :871          n_seg = n_ext_block(i_ext)          <- the line that makes a
        :872        endif                                      nonzero value WIN

    So `:871` runs when `attached` is TRUE and when
    `n_ext_block(i_ext) .gt. n_seg_prev+2` -- precisely the branch a user must
    recognise to know their value takes effect. Before this fix the tool
    printed `.not. attached` and `.le.`: both inverted, on the one statement
    that decides whether the parameter matters at all.

    For a bare `else` the inverse of `X` is `NOT (X)`, but a single
    comparison has an exact opposite operator, and printing that is far more
    readable than a `NOT (...)`. `.not. attached` flips back to `attached`
    with no wrapper at all.
    """
    t = c.strip()
    low = t.lower()
    # ★ Already wrapped by us (or by an `else` of an `else`): unwrap instead of
    # stacking a second negation. `NOT (NOT (x .and. y))` is the same thing as
    # `x .and. y`, but printing it twice reads like a parser bug and hides the
    # real condition behind two layers of noise.
    if low.startswith('not ('):
        inner = t[4:].strip()
        if inner.startswith('(') and inner.endswith(')'):
            return inner[1:-1].strip()
        return inner
    # `.not. X` -> `X`  (strip the wrapper, keep X's own parentheses)
    if low.startswith('.not.'):
        inner = t[len('.not.'):].strip()
        low2 = inner.lower()
        if low2.startswith('not.'):
            inner = inner[4:].strip()
        if inner.startswith('(') and inner.endswith(')'):
            # only unwrap if the outer parens are the whole expression
            d = 0
            whole = True
            for i, ch in enumerate(inner):
                d += 1 if ch == '(' else -1 if ch == ')' else 0
                if d == 0 and i != len(inner) - 1:
                    whole = False
                    break
            if whole:
                inner = inner[1:-1].strip()
        return inner
    # a top-level single comparison: flip the operator exactly
    d = 0
    for i, ch in enumerate(t):
        if ch in '([':
            d += 1
        elif ch in ')]':
            d -= 1
    # find comparison ops that sit at paren depth 0
    d = 0
    ops = []
    i = 0
    while i < len(t):
        ch = t[i]
        if ch in '([':
            d += 1
        elif ch in ')]':
            d -= 1
        elif d == 0:
            for op in ('==', '/=', '<=', '>=', '<', '>'):
                if t.startswith(op, i):
                    ops.append((i, op))
                    i += len(op) - 1
                    break
            else:
                for op in ('.le.', '.ge.', '.lt.', '.gt.', '.eq.', '.ne.'):
                    if low.startswith(op, i):
                        ops.append((i, op))
                        i += len(op) - 1
                        break
        i += 1
    # only if there is exactly ONE top-level comparison and no .and./.or.
    if len(ops) == 1 and not re.search(r'\.(and|or|not)\.', low):
        flip = {'==': '/=', '/=': '==', '<': '>=', '>': '<=', '<=': '>', '>=': '<',
                '.le.': '.gt.', '.gt.': '.le.', '.ge.': '.lt.', '.lt.': '.ge.',
                '.eq.': '.ne.', '.ne.': '.eq.'}
        at, op = ops[0]
        rep = flip[op]
        # preserve the original casing for the .xx. forms
        if op.startswith('.'):
            rep = t[at:at + len(op)].lower() and rep
        return (t[:at] + rep + t[at + len(op):]).strip()
    return 'NOT (%s)' % t


def gates_stacked(raw, line):
    """Walk up from `line` collecting the enclosing if/select conditions.

    The previous version skipped EVERY line beginning with `end`, so the walk
    drifted past any number of closed blocks and attached a condition from far
    above.  Measured: grid_upper_xpoint_wall.f90:194 was tagged `when: write_ps`
    although it sits at file level, ~100 lines below that block.

    Correct rule: walking upward, `end if/do/select` means we are leaving a
    block that has ALREADY closed above us -> depth += 1.  The matching opener
    then decrements depth and is NOT a gate (it is the block we just walked
    through).  Only an opener seen while depth == 0 encloses our line.
    A one-line `if (...) stmt` (no `then`) is not a block at all and is skipped.
    """
    out = []
    depth = 0
    # ★ Branch markers seen at depth 0 while walking up, nearest first.
    #
    # Walking UPWARD, the branches of an enclosing if are met in reverse:
    # for a line in the final `else`, the first marker above it is that bare
    # `else`, and the branch condition is the negation of whatever opened the
    # block (`NOT (C)`), or the negation of the `else if` condition when the
    # chain has one. Without this stack the walk simply reported the opener's
    # own condition, i.e. the exact inverse of when the line really runs.
    mk = []
    i = line - 2                      # 0-based index of the line above
    # ★ If the SITE ITSELF is an `else if (...) then` header, its own condition
    # IS its guard. The walk starts one line ABOVE, so the site's own marker was
    # never read; `_resolve_branch` then found an empty `mk` and returned the
    # OPENER's condition -- i.e. the condition of the PRECEDING branch.
    #
    # Measured: core/mod_initial_grid.f90:52 is
    #     else if ((n_R > 0) .and. (n_Z > 0) .and. (n_radial > 0)) then
    # and was tagged `when: (n_R>0) .and. (n_Z>0) .and. RZ_grid_inside_wall`
    # -- line 48's condition. The reader asking "does n_radial do anything on a
    # wall grid?" was told the EXACT OPPOSITE of the truth. 440 in-scope sites
    # sat on an elseif header, so this inverted truth at the one instruction an
    # engineer actually edits.
    m_self = RE_ELSEIF.match(strip_str(raw[line - 1].strip())) if line >= 1 else None
    if m_self:
        mo_self = RE_ELSEIF.match(raw[line - 1].strip()) or m_self
        mk.append(('elseif', mo_self.group(1).strip()))
        i = line - 2
    while i >= 0:
        orig = raw[i].strip()               # keep literals: this is what we store
        s = strip_str(orig)                 # blanked: this is what we parse
        if not s:
            i -= 1
            continue
        low = s.lower()
        # normalise `endif` / `end do` / `endselect` to one check
        if re.match(r'end\s*(if|do|select|where|forall|associate|block)\b', low) \
                or low in ('endif', 'enddo', 'endselect', 'endwhere'):
            depth += 1
            i -= 1
            continue
        m_do = re.match(r'do\b(?:\s*\d+)?\s*$|do\s+while\b|\bdo\s+.*?,\s*\w+\s*=', low)
        # ★ `else if (...)` MUST NOT be scored as a fresh `if` block.
        #
        # RE_IF used to accept an optional `else` prefix, so an `else if` line
        # matched it and -- walking upward -- consumed a depth unit that no
        # matching `end if` would ever supply. The walk then ran out of depth
        # before reaching the real `end if` and kept climbing, tagging line 398
        # of communication/eqdsk2jorek.f90 with `tokamak_name == ''` from the
        # ITER/JET block that CLOSED at line 302, ~96 lines above.
        # Measured consequence: `use n_ext` showed guards on 47 in-scope rows
        # that sat inside no conditional at all.
        m_elseif = RE_ELSEIF.match(s)
        m_bare_else = RE_ELSE.match(s)
        # `case (1)` / `case default` / `case (1:5)` -- a branch of `select`
        m_case = re.match(r'^(?:\d+\s*)?case\s*(?:\((.*)\)|(default))', low)
        if m_elseif and depth == 0:
            mo = RE_ELSEIF.match(orig) or m_elseif
            mk.append(('elseif', mo.group(1).strip()))
            i -= 1
            continue
        if m_bare_else and depth == 0:
            mk.append(('else', None))
            i -= 1
            continue
        if m_case and depth == 0:
            lbl = (m_case.group(1) or m_case.group(2) or '').strip()
            mk.append(('case', lbl))
            i -= 1
            continue
        m_if = None if (m_elseif or m_bare_else) else RE_IF.match(s)
        m_sel = RE_SELECT.match(s)
        opener = None
        if m_if:
            # Extract the condition from the ORIGINAL line so string literals
            # survive; fall back to the blanked match if the original fails.
            mo = RE_IF.match(orig) or m_if
            opener = ('if', mo.group(1).strip())
        elif m_sel:
            mo = RE_SELECT.match(orig) or m_sel
            opener = ('select', mo.group(1).strip())
        if opener is not None or m_do:
            if depth > 0:
                depth -= 1            # this opener closed a block above us
            elif opener is not None:
                cond = _resolve_branch(opener[1], mk)
                # record the SOURCE LINE of the guard, not just its text: a
                # stranger correcting a config needs to jump to the condition.
                out.append((opener[0], cond, i + 1))
                mk = []
                # ★ Say so. The old cap (6) silently dropped the OUTERMOST
                # blocks: jorek2vtk.f90:1535 is nested 4 deep and printed a
                # cursor chain missing two real ancestors, with no marker
                # -- the reader cannot tell "nothing above" from "cut off".
                #
                # ★★★ Audit r13 problem 7: raising the cap does NOT clear it.
                # The TRUNCATED sentinel is appended to `out`, and the consumer
                # takes `st[-1]` as the INNERMOST guard -- so the sentinel ends
                # up as `st[-1]`, `gate` becomes 'deeper nesting not shown',
                # and `st[:-1]` (the real ancestors) is thrown away. That is
                # why cap 24 and cap 64 both left exactly 13 stacks with a
                # sentinel and a SHORTER ancestor list than cap 12 did.
                # The sentinel must say "this record is older than the sentinel"
                # without ever becoming an entry that a consumer can read as a
                # guard. Put it FIRST and type it distinctly.
                if len(out) >= 96:
                    out.insert(0, ('TRUNCATED',
                                   'this site nests deeper than 96 levels; '
                                   'levels further out than this are not shown',
                                   line))
                    break
            i -= 1
            continue
        i -= 1
    # ★ A single-line `if (cond) &` with the statement on the NEXT line is a
    # guard sitting on the SITE ITSELF, not above it:
    #     if ( extend_existing_grid .and. (n_flux .le. 0) ) &
    #         call grid_patches_on_existing_grid(node_list, element_list)
    # The walk only looks upward, so it reported the outer `my_id == 0` and
    # silently dropped BOTH keys of the real condition. `use` fixed this for
    # var rows (the site is the condition's own line); call sites still lost it
    # and `who grid_patches_on_existing_grid` claimed `initial_grid:74` is
    # unconditional inside `my_id==0`.
    _self_if = (RE_IF.match(strip_str(raw[line - 1].strip()))
                or RE_IF_INLINE.match(strip_str(raw[line - 1].strip()))
                ) if line >= 1 else None
    # ★ A site whose OWN line is a one-line `if (cond) stmt` is guarded by that
    # line, not by whatever sits above it. Only needed when the upward walk found
    # nothing (otherwise the enclosing block is the real answer and this is an
    # inner detail). $selfline$ distinguishes this entry from the upward-walked
    # ones, which are genuine ancestors.
    _self_oneline = RE_IF_ONELINE.match(strip_str(raw[line - 1].strip())) \
        if line >= 1 else None
    if _self_if:
        # ★ `RE_IF_INLINE` requires the line to END with `)`, and
        # `if(my_id ==0 ) call export_nemec(... xcase)` ends with `)` too -- so it
        # matched and its greedy `(.+)` swallowed the whole statement. Always
        # take the condition from `cond_of` (paren-balanced) when it can.
        _src = raw[line - 1].strip()
        _c = cond_of(_src)
        if _c is None:
            _mo = (RE_IF.match(_src) or RE_IF_INLINE.match(_src) or _self_if)
            _c = _mo.group(1).strip()
        out.append(('if', _c, line))
    elif not out and _self_oneline:
        _src = raw[line - 1].strip()
        _c = cond_of(_src)
        if _c is None:
            _mo = RE_IF_ONELINE.match(_src) or _self_oneline
            _c = _mo.group(1).strip()
        out.append(('if', _c, line))
    return list(reversed(out))


def _resolve_branch(base, mk):
    """Fold the branch markers collected between `line` and its opener.

    `mk` is nearest-first (walking upward): for a site in the last `else if`,
    the nearest marker is that `else if`, then the one before it, ...

    ★ The result must carry the EXCLUSIVITY of an else-if chain, not just its
    own condition. Reporting only `n_radial > 0` for
    `mod_initial_grid.f90:52` told the reader that setting
    `RZ_grid_inside_wall = .t.` still lets that branch run -- but line 48
    (`if (... RZ_grid_inside_wall) then`) swallows it completely. A cold reader
    picking a grid-generation path off that line chooses the wrong one.
    So an `else if` at index i means: its own condition AND the negation of
    every branch above it (its own `mk` entries 0..i-1, which walking upward
    are the PRECEDING branches of the same chain).
    A bare `else` means: the negation of the whole chain above.
    """
    # ── How the chain maps onto `mk` ────────────────────────────────────────
    # A chain `if (C0) then ... else if (C1) then ... else if (C2) then ...`
    # opened by C0. Walking upward from a site inside branch k, the markers met
    # are mk = [Ck, C(k-1), ..., C1] -- nearest first, and the opener C0 is `base`.
    # So for mk[0] == Ck the branches that must ALL be false are mk[1:] plus base.
    # ★ Negating the site's OWN branch (mk[0]) would be a self-contradiction; the
    # first attempt did exactly that for idx>0 and nothing at all for idx==0,
    # which is why line 52 still printed its bare condition.
    for idx, (kind, cond) in enumerate(mk):
        if kind == 'elseif':
            _acc = cond
            for kk in range(idx + 1, len(mk)):
                _k, _c = mk[kk]
                if _k == 'elseif':
                    _acc = 'NOT (%s) .and. (%s)' % (_c, _acc)
            return 'NOT (%s) .and. (%s)' % (base, _acc)
    if not mk:
        return base
    kind, cond = mk[0]
    if kind == 'case':
        return 'case %s of %s' % (cond or 'default', base)
    if kind == 'else':
        _acc = None
        for kk in range(1, len(mk)):
            _k, _c = mk[kk]
            if _k == 'elseif':
                _acc = _c if _acc is None else 'NOT (%s) .and. (%s)' % (_c, _acc)
        if _acc is None:
            _nk, _nc = (mk[1][0], mk[1][1]) if len(mk) > 1 else ('elseif', None)
            if _nk == 'elseif' and _nc:
                return _negate(_nc)
            if _nk == 'case':
                return 'case NOT %s of %s' % (_nc or 'default', base)
            return _negate(base)
        return 'NOT (%s) .and. NOT (%s)' % (base, _acc)
    return base


def gates_for(raw, line):
    """Compatibility shim: the flat condition list that callers used to get."""
    return [g[1] for g in gates_stacked(raw, line)]


def main():
    db = sqlite3.connect(DB)
    keys = {v.lower() for (v,) in db.execute("SELECT DISTINCT var FROM nml_vars")}

    cols = [r[1] for r in db.execute("PRAGMA table_info(var_uses)")]
    for col, typ in (('gate', 'TEXT'), ('gate_keys', 'TEXT'),
                     ('ancestor_gates', 'TEXT'), ('gate_line', 'INT')):
        if col not in cols:
            db.execute('ALTER TABLE var_uses ADD COLUMN %s %s' % (col, typ))

    cache = {}
    work = db.execute("""SELECT rowid,var,file,line FROM var_uses
                         WHERE in_scope=1""").fetchall()
    print('uses to annotate:', len(work))

    upd, filled = [], 0
    for rid, var, f, ln in work:
        if f not in cache:
            p = os.path.join(SRC, f.replace('/', os.sep))
            try:
                cache[f] = open(p, encoding='utf-8', errors='replace').read().split('\n')
            except OSError:
                cache[f] = None
        raw = cache[f]
        if not raw or ln > len(raw):
            continue
        st = gates_stacked(raw, ln)
        # ★ ONLY THE INNERMOST guard counts as a coupling.
        #
        # The old version joined every enclosing `if` with ` | ` and then
        # harvested keys from the WHOLE joined string, which manufactured
        # provable false couplings: `use grid_to_wall` reported
        # `couples with: no_mach1_bc`, yet of the 65 `no_mach1_bc` sites in the
        # tree exactly ONE line also mentions grid_to_wall (and that one is a
        # `use ... only:` list, model501/mod_boundary_conditions.f90:34).
        # Root cause in model303/initial_conditions.f90:
        #   :211 if (.not. no_mach1_bc)          <- outer
        #   :218 if (boundary .eq. 1 .or. ...)   <- middle
        #   :235 if (grid_to_wall)               <- the one that actually gates
        # Three levels flattened into one string made an outer precondition
        # look like a co-condition. `grid_to_wall` is NOT mutually exclusive
        # with `no_mach1_bc`; it merely sits inside it here.
        innermost = st[-1] if st else None
        # ★★★ A TRUNCATED sentinel is not a guard. Before the fix it landed at
        # st[-1] and `gate` literally read 'deeper nesting not shown'; now the
        # sentinel is inserted FIRST (st[0]) so it can never be picked here, and
        # this guard makes that contract explicit rather than positional.
        while innermost and innermost[0] == 'TRUNCATED':
            st = st[:-1]
            innermost = st[-1] if st else None
        gate = innermost[1] if innermost else None
        gate_line = innermost[2] if innermost else None
        # coupling comes from the innermost condition ONLY.
        kk = sorted({w.lower() for w in re.findall(r'\w+', gate or '')} & keys
                    - {var.lower()})
        anc = json.dumps([{'line': a[2], 'kind': a[0], 'cond': a[1][:200]}
                          for a in st[:-1]], ensure_ascii=False) if len(st) > 1 else None
        upd.append((gate[:300] if gate else None,
                    ','.join(kk[:6]) if kk else None,
                    anc, gate_line, rid))
        if gate:
            filled += 1
    db.executemany("UPDATE var_uses SET gate=?, gate_keys=?, ancestor_gates=?, "
                   "gate_line=? WHERE rowid=?", upd)
    db.commit()

    print('rows with an enclosing if/select:', filled)
    print()
    for var in ('n_ext', 'dpsi_outer', 'n_flux'):
        print('--- %s' % var)
        for g, kk, f, ln in db.execute(
                """SELECT gate,gate_keys,file,line FROM var_uses
                   WHERE var=? AND in_scope=1 AND gate IS NOT NULL
                   ORDER BY file,line LIMIT 5""", (var,)).fetchall():
            print('   %s:%d' % (f, ln))
            print('      if: %s' % g[:150])
            if kk:
                print('      couple: %s' % kk)


if __name__ == '__main__':
    main()
