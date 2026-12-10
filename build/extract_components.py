"""Index derived-type components.

Why this matters more than it looks: in JOREK the physics knobs are not scalars
at file scope, they are *components of derived types*. `weight_factor`,
`diff_perp_alpha`, `supers_ratio_puff` all live inside `type_wall_act_config` /
`type_puff_ctrl` at models/phys_module.f90:1073-1064. The name-based views
(`find`/`who`/`hot`) index subroutines only, so every one of these keys returned
zero hits -- which reads exactly like "this parameter does not exist". Having
built this table, `jq.py comp weight_factor` answers "which type owns it, in
which file/line, and what does its comment say", which is the question that
actually gets asked when checking a namelist against the source.

Parsing rules (JOREK conventions, verified against phys_module.f90):
  * a DEFINITION is `type [, attrs] :: Name` or legacy `type Name`, with no
    parentheses directly after `type`
  * a DECLARATION is `type(...) :: name` -- a variable of that type, skip it
  * components are the `::` declaration lines between the definition and
    `end type`, including continuation lines
  * the trailing `!< ...` comment is the field's documentation, and in this tree
    it often carries the physics rationale (incl. Chinese notes) -- always keep
"""
import os, re, sys, json, sqlite3, collections

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = r'K:\JOREK_code_data\source\JOREK_sputoff_bc53cc561'
DB = os.path.join(ROOT, 'db', 'jorek.db')

DEF_RE = re.compile(r'^\s*type\s*(?:,[^:]*)?::\s*(\w+)\s*(?:!.*)?$', re.I)
DEF_OLD = re.compile(r'^\s*type\s+(\w+)\s*(?:!.*)?$', re.I)
END_T = re.compile(r'^\s*end\s*type', re.I)
##  ★ 2026-12-10: the old COMP_RE had two defects that silently dropped most
##  array-typed components (table had 1198 rows vs a true ~1455):
##    1. the decl part was `[^:]*?`, which CANNOT match `dimension(:)` or
##       `dimension(:,:)` -- i.e. exactly the allocatable arrays. `aid=0`
##    2. it captured ONE name, so `real*8 :: val_R, val_Z` lost val_Z, and
##       `comp puff_ctrl` returned "no component" though
##       particles/mod_particle_puffing.f90:36 declares it.
##  This broke the `declared by:` line in `use`: the SECOND owner of a field
##  name was invisible, so a reader was told there is only one.
##  Now: decl part allows colons up to `::`, and the name list is split
##  paren-aware so `dimension(n,m)` commas do not split names.
DECL_RE = re.compile(r'^\s*((?:real|integer|logical|character|complex|type|procedure|class)'
                     r'\s*[^!]*?)\s*::\s*(.*)$', re.I)


def split_names(s):
    """Split a component name list on top-level commas (paren/bracket aware)."""
    out, buf, depth = [], '', 0
    for ch in s:
        if ch in '([':
            depth += 1
        elif ch in ')]':
            depth -= 1
        if ch == ',' and depth == 0:
            out.append(buf); buf = ''
        else:
            buf += ch
    if buf.strip():
        out.append(buf)
    return [x.strip() for x in out if x.strip()]


NAME_RE = re.compile(r'^(\w+)(?:\s*\(([^)]*)\))?\s*(?:=>?\s*(.*))?$', re.I)


def parse_decl(s):
    """`real*8, dimension(:), allocatable :: times` -> (decl, [(name, shape, value)])

    A type-definition header (`type :: Name`) must NOT be parsed as a component;
    the caller already tracks that with DEF_RE/END_T.
    """
    m = DECL_RE.match(s)
    if not m:
        return None
    decl = m.group(1).strip()
    rest = m.group(2)
    # ★ Strip the inline doc comment BEFORE splitting names. Without this the
    # `!< ...` text becomes the last "name" and NAME_RE's \w+ fails, which is
    # what silently dropped 376 rows on the first attempt (2026-12-10).
    bang = rest.find('!')
    if bang >= 0:
        rest = rest[:bang]
    names = []
    for piece in split_names(rest):
        nm = NAME_RE.match(piece)
        if not nm:
            continue
        # ★ shape (group 2) was being DROPPED: `Aspline(:,:)` came back as plain
        # `real*8, allocatable`, i.e. an array field that reads like a scalar.
        # Two spellings lose the shape differently -- `dimension(...)` keeps it
        # in the decl, `real*8 :: a(:)` keeps it in the NAME. After the fix the
        # table carries 394 array rows (389 distinct (type,name), 331 names);
        # the old comment here said "228 array fields" from a def that could
        # not be reproduced by any of: dimension-only (156), colon-only (271),
        # excluding character (389).
        names.append((nm.group(1), (nm.group(2) or '').strip(),
                      (nm.group(3) or '').strip()))
    return decl, names



def strip_cont(lines):
    """Join Fortran continuations so `real*8 :: a, &` / `& b` becomes one decl.

    Returns [(logical_line_text, 1_based_first_physical_line_no)]. Joining also
    FIXES A SILENT LOSS: the declaration of a continued component used to be
    dropped entirely, because the second half alone never matched DECL_RE.

    ★ Only join when the accumulated text ENDS WITH `&`. A first attempt used
    `if buf:` as the test, which merged every consecutive non-blank line in the
    file into one gigantic "line": components fell from 1536 to 505 rows and
    only 14 type bodies survived. The `&` test is the whole point.
    """
    out, buf, start = [], '', 0
    for i, ln in enumerate(lines, 1):
        s = ln.split('!')[0].rstrip()
        if not s.strip():
            if buf:
                out.append((buf, start)); buf = ''
            continue
        if buf:
            buf += ' ' + s.lstrip().lstrip('& ')
        else:
            buf, start = s, i
        if not buf.rstrip().endswith('&'):
            out.append((buf, start)); buf = ''
    if buf:
        out.append((buf, start))
    return out


def read_doc(raw, ln):
    """The `!<` doc of the declaration starting at physical line `ln` (1-based),
    plus any immediately following pure `!<` continuation lines.

    ★ This module used to search `!<` inside the LOGICAL line returned by
    `strip_cont`, which has already cut everything from the first `!` -- so
    `components.doc` was '' for all 1,536 rows even though the tree carries the
    physics rationale there (`models/phys_module.f90:1077`:
    `real*8 :: diff_perp_alpha = 0.2d0  !< [2026-09-30] ...`, continued on
    1078-1079). README §"comp" shows exactly that text as the expected output.
    Read the doc from the RAW lines instead; the code path keeps using the
    comment-free logical line.
    """
    pieces = []
    if ln < 1 or ln > len(raw):
        return ''
    m = re.search(r'!<\s*(.*)', raw[ln - 1])
    if not m:
        # No `!<` on the declaration line itself. Do NOT look ahead: two
        # declarations can sit on consecutive lines and the next one's doc
        # would then be attached to this one (misattribution is worse than an
        # empty doc). Continuation-line docs are handled below when the
        # following lines are pure `!<`.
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


def parse_file(path, rel):
    try:
        text = open(path, encoding='utf-8', errors='replace').read()
    except OSError:
        return []
    lines = text.split('\n')
    # ★ `strip_cont` was defined and NEVER CALLED, so every component whose
    # declaration wrapped with `&` was silently dropped (`real*8 :: a, &` /
    # `& b`), and line numbers of everything after it drifted. Joining first
    # keeps the FIRST line index of each logical line.
    logical = strip_cont(lines)
    rows = []
    cur = None
    for ln, i in logical:
        s = ln.strip()
        if not s or s.startswith('!'):
            continue
        m = DEF_RE.match(ln) or DEF_OLD.match(ln)
        if m and 'type' not in ln[m.end(1):].lstrip().lower()[:1]:
            # guard: `type Name` vs a stray `type Name, dimension(...)`
            tail = ln[m.end(1):].lstrip()
            if tail.startswith('('):
                continue
            cur = m.group(1); continue
        if END_T.match(ln):
            cur = None; continue
        if cur is None:
            continue
        parsed = parse_decl(ln)
        if not parsed:
            continue
        ctype, names = parsed
        # ★ Was `re.search(r'!<...', ln)` -- but `ln` is the code-only logical
        # line produced by `strip_cont` (it cuts at the first `!`), so the doc
        # was '' for EVERY component. Read it from the raw lines instead.
        # A trailing `!<` documents the declaration line; when one line declares
        # several names it is attached to each (the tree has no per-name form).
        doc = read_doc(lines, i)
        for cname, shape, val in names:
            if cname.lower() in ('public', 'private', 'sequence', 'none',
                                 'pass', 'nopass', 'optional', 'pointer',
                                 'allocatable', 'save', 'parameter', 'intent'):
                continue
            # the default-value capture runs to end of line and swallows the `!<`
            # comment; split them or the doc prints twice and the value looks corrupt
            if '!' in val:
                val = val.split('!')[0].strip()
            # Render the shape into `decl` when the spelling used `name(shape)`
            # rather than `dimension(shape)`, so a reader never sees an array
            # field presented as a scalar.
            full_decl = ctype
            if shape and 'dimension' not in ctype.lower():
                full_decl = '%s, dimension(%s)' % (ctype, shape)
            # ★★ Audit r13 defect 4: `procedure :: do => ...` lines are NOT data
            # fields -- they are type-bound procedure BINDINGS -- but they were
            # stored in the same table with the same shape. Measured on the
            # pre-fix DB: 1,274 real fields + 262 procedure bindings, so the
            # README sentence "212 of 1,114 component names are owned by more
            # than one type" was computed over a set that mixes fields with
            # names like `do`, `run`, `eval`, `copy_to`, `initialize`.
            # Keep the rows (a binding IS part of the type definition) but label
            # them, so a consumer can count fields and see bindings separately.
            kind = 'binding' if re.match(r'^\s*procedure\b', ctype, re.I) else 'field'
            rows.append(dict(type_name=cur, name=cname, decl=full_decl, value=val,
                             doc=doc, file=rel, line=i, kind=kind))
    return rows


def main():
    files = []
    for dirpath, _, fns in os.walk(SRC):
        for fn in fns:
            if fn.lower().endswith(('.f90', '.f')):
                full = os.path.join(dirpath, fn)
                files.append((full, os.path.relpath(full, SRC).replace('\\', '/')))
    allrows = []
    for full, rel in files:
        allrows += parse_file(full, rel)

    db = sqlite3.connect(DB)
    db.execute('DROP TABLE IF EXISTS components')
    db.execute('''CREATE TABLE components(
        type_name TEXT, name TEXT, decl TEXT, value TEXT, doc TEXT, file TEXT, line INT,
        kind TEXT)''')
    db.executemany('INSERT INTO components VALUES(?,?,?,?,?,?,?,?)',
                   [(r['type_name'], r['name'], r['decl'], r['value'],
                     r['doc'], r['file'], r['line'], r.get('kind', 'field'))
                    for r in allrows])
    db.execute('CREATE INDEX ix_comp ON components(name)')
    db.execute('CREATE INDEX ix_comp_type ON components(type_name)')
    db.commit()

    kept = sorted({r['type_name'] for r in allrows})
    print(f'components: {len(allrows)} fields in {len(kept)} types')
    noise = {'x', 'y', 'z', 'a', 'b', 'c', 'n', 'i', 'j', 'k', 'line', 'file', 'name'}
    big = collections.Counter(r['type_name'] for r in allrows).most_common(8)
    print('largest types:', ', '.join(f'{t}({n})' for t, n in big))
    for probe in ('weight_factor', 'diff_perp_alpha', 'supers_ratio_puff', 'nametag'):
        rs = [r for r in allrows if r['name'] == probe]
        print(f'  {probe:18s} {len(rs):3d} hit(s)' +
              (f'  -> {rs[0]["type_name"]}  {rs[0]["file"]}:{rs[0]["line"]}' if rs else ''))


if __name__ == '__main__':
    main()
