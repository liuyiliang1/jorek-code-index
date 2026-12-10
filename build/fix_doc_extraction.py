"""Recover routine doc that the index dropped: `!<` above the signature, and
multi-line `!>` / `!!` banners.

Why this exists
---------------
`find flux_grid` answered

    doc: (none -- this routine has no !> comment at its definition)

while `core/mod_flux_grid.f90:13` literally reads

    !< Create a grid from parameters n_flux, n_pol

and `find grid_polar_bezier` said the same while `grids/grid_polar_bezier.f90:1-2`
carries a two-line `!> Defines a polar grid ...` / `!! cubic Hermite ...` banner.
1,975 of 3,734 routines came out with an empty `doc`, so "what does this routine
do?" -- the FIRST question the README promises to answer -- was unanswerable for
half the tree.

Root cause: `build_index.doc_block()` walks upward from `stmt_line - 2` and only
accepts lines starting with `!>` (plus `!!` continuation) or blank. It never
accepts `!<` at all, and its `!!` clause requires `lines` to be non-empty, so a
banner written as `!!` continuation works only after a `!>` line -- fine -- but
the walk starts BELOW the blank line that often separates the banner from the
signature, and any intervening `! ordinary comment` breaks it. Rather than
re-derive the old walk's edge cases, this script implements the two spellings
explicitly and takes whichever finds text, without touching `doc_block`
(no rebuild is needed: it only UPDATEs `symbols.doc`).

Spellings handled, in priority order:
  1. Doxygen "after" form: `!<` on the line(s) immediately above the signature,
     skipping blank lines (limit 6 lines up). Ordinary `!` comments are accepted
     too when they sit in that window and are not a ruler/separator.
  2. Doxygen "before" form: a run of `!>` then `!!` lines ending immediately
     above the signature (again skipping blanks), joined into one sentence.
  3. Body banner: the signature may span `&` continuations; the first 8
     comment-only lines after it, stopping at the first non-comment line.

Whatever the old value was, it is only replaced when the new one is non-empty
AND the old one was empty -- an existing doc is a curated answer and this script
has no business overwriting it.
"""
import heapq
import io
import os
import re
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, 'db', 'jorek.db')
SRC = os.path.join(ROOT, 'source', 'JOREK_sputoff_bc53cc561')

RE_RULER = re.compile(r'^[-=*#~]{5,}$')


def _clean(s):
    """Strip the comment marker and leading decoration, keep the sentence."""
    s = s.strip()
    s = re.sub(r'^!+[<>]?', '', s).strip()
    if not s or RE_RULER.match(s):
        return ''
    return s


def doc_above(raw, decl_line, window=6):
    """`!<` / `!` block immediately above `raw[decl_line-1]`."""
    pieces = []
    i = decl_line - 2                      # 0-based line just above the sig
    stop = max(-1, i - window)
    while i > stop:
        s = raw[i].strip()
        if not s:
            i -= 1
            continue
        if not s.startswith('!'):
            break
        txt = _clean(s)
        if txt:
            pieces.insert(0, txt)
        i -= 1
    return ' '.join(pieces).strip()


def doc_banner(raw, decl_line, window=6):
    """`!>` + `!!` banner immediately above the signature."""
    pieces = []
    i = decl_line - 2
    stop = max(-1, i - window)
    while i > stop:
        s = raw[i].strip()
        if not s:
            i -= 1
            continue
        if s.startswith('!>') or (s.startswith('!!') and pieces):
            txt = _clean(s)
            if txt:
                pieces.insert(0, txt)
        else:
            break
        i -= 1
    return ' '.join(pieces).strip()


def doc_body(raw, decl_line, after=8):
    """Comment banner directly under the (possibly continued) signature."""
    i = decl_line                            # 0-based index of the first line after
    while i < len(raw) and raw[i].rstrip().endswith('&'):
        i += 1
    i += 1
    pieces = []
    limit = i + after
    while i < len(raw) and i < limit:
        s = raw[i].strip()
        if not s:
            i += 1
            continue
        if not s.startswith('!'):
            break
        if s.startswith('!'):
            txt = _clean(s)
            # A plain `!` banner is only accepted if it is a `!>`/`!!` continuation,
            # otherwise every "! local variable" note becomes a doc sentence.
            if s.startswith(('!>', '!!')) and txt:
                pieces.append(txt)
        i += 1
    return ' '.join(pieces).strip()


def main():
    db = sqlite3.connect(DB)
    files = {}
    for (pat,) in db.execute("""SELECT DISTINCT file FROM symbols
                                  WHERE kind IN ('subroutine','function','program','module')"""):
        fp = os.path.join(SRC, pat)
        if not os.path.isfile(fp):
            continue
        try:
            files[pat] = open(fp, encoding='utf-8', errors='replace').read().split('\n')
        except OSError:
            pass
    todo = db.execute("""SELECT rowid,name,file,line,COALESCE(doc,'') FROM symbols
                          WHERE kind IN ('subroutine','function','program','module')""").fetchall()
    upd, hit, miss_file = [], 0, 0
    for rid, name, f, ln, old in todo:
        raw = files.get(f)
        if raw is None:
            miss_file += 1
            continue
        if old.strip():
            continue
        new = doc_above(raw, ln) or doc_banner(raw, ln) or doc_body(raw, ln)
        if new:
            upd.append((new, rid))
            hit += 1
    db.executemany('UPDATE symbols SET doc=? WHERE rowid=?', upd)
    db.commit()
    tot = db.execute("SELECT COUNT(*) FROM symbols WHERE kind IN "
                     "('subroutine','function','program','module')").fetchone()[0]
    empty = db.execute("SELECT COUNT(*) FROM symbols WHERE kind IN "
                       "('subroutine','function','program','module') "
                       "AND COALESCE(doc,'')=''").fetchone()[0]
    print('routine doc recovered :', hit)
    print('rows still without doc:', empty, 'of', tot)
    print('files not on disk     :', miss_file)
    for nm in ('flux_grid',):
        r = db.execute("SELECT file,line,substr(doc,1,72) FROM symbols WHERE name=?",
                       (nm,)).fetchone()
        print('  spot-check %-12s %s:%s  %r' % (nm, r[0], r[1], r[2]))


if __name__ == '__main__':
    main()
