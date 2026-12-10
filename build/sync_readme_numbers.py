"""Regenerate the numeric tables in README.md from db/jorek.db.

WHY THIS EXISTS
---------------
README's scale table was hand-copied and drifted: a reader could find README
saying "751 files, 3,221 procedures, 13,370 edges" while `jq.py`'s own banner
said "files=753 call_sites=20365". Two answers to the same question is worse
than one stale answer, because it destroys trust in every other number.

So: every number in the "Scale reference" section is now written by this
script from the DB, and `regress_all.py` asserts (by calling this script with
`--check`) that re-running it produces byte-identical rows. If a builder step
changes a count, run

    python build/sync_readme_numbers.py

and commit the README. If you forget, `regress_all.py` fails.
(`--check` used to be documented as living in `check_readme.py`, a file that
never existed — r10 caught that a reader would chase a missing script.)

Usage:
    python build/sync_readme_numbers.py            # rewrite README in place
    python build/sync_readme_numbers.py --check    # exit 1 if out of date
"""
import json
import os
import re
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, 'db', 'jorek.db')
README = os.path.join(ROOT, 'README.md')
# the indexed source tree (single one at a time; discovered from db/files.path)
SRC = os.path.join(ROOT, 'source', 'JOREK_sputoff_bc53cc561')

BEGIN = '<!-- BEGIN SYNCED NUMBERS -->'
END = '<!-- END SYNCED NUMBERS -->'


def counts():
    c = sqlite3.connect(DB)

    def q(s):
        return c.execute(s).fetchone()[0]

    d = {}
    d['files'] = q("SELECT COUNT(*) FROM files")
    d['lines'] = q("SELECT SUM(lines) FROM files") or 0
    d['modules'] = q("SELECT COUNT(*) FROM modules")
    d['subs'] = q("SELECT COUNT(*) FROM symbols WHERE kind='subroutine'")
    d['funcs'] = q("SELECT COUNT(*) FROM symbols WHERE kind='function'")
    d['progs'] = q("SELECT COUNT(*) FROM symbols WHERE kind='program'")
    d['ifaces'] = q("SELECT COUNT(*) FROM symbols WHERE kind='interface'")
    d['types'] = q("SELECT COUNT(*) FROM symbols WHERE kind='type'")
    # ★ r14 §C: 181 vs 175 was not a contradiction, it was two units sharing
    # one label. 181 = declaration ROWS (six type names are declared in both a
    # production tree and a per-model copy), 175 = distinct NAMES. Both are
    # correct; neither was labelled. Emit both, with the unit spelled out.
    d['types_distinct'] = q("SELECT COUNT(DISTINCT name) FROM symbols "
                            "WHERE kind='type'")
    d['types_dup'] = d['types'] - d['types_distinct']
    d['symbols'] = q("SELECT COUNT(*) FROM symbols")
    d['procs'] = d['subs'] + d['funcs']
    d['calls'] = q("SELECT COUNT(*) FROM calls")
    d['resolved'] = q("SELECT COUNT(*) FROM calls WHERE resolved_id IS NOT NULL")
    d['unres'] = d['calls'] - d['resolved']
    d['macro'] = q("SELECT COUNT(*) FROM calls WHERE macro IS NOT NULL AND macro<>''")
    d['neg'] = q("SELECT COUNT(*) FROM calls WHERE macro LIKE '!%'")
    d['vu'] = q("SELECT COUNT(*) FROM var_uses")
    d['vu_scope'] = q("SELECT COUNT(*) FROM var_uses WHERE in_scope=1")
    d['vu_gate'] = q("SELECT COUNT(*) FROM var_uses WHERE in_scope=1 AND gate IS NOT NULL")
    d['nml_rows'] = q("SELECT COUNT(*) FROM nml_vars")
    d['nml_keys'] = q("SELECT COUNT(DISTINCT var) FROM nml_vars")
    d['nml_in1'] = q("SELECT COUNT(*) FROM nml_vars WHERE grp='in1'")
    d['params'] = q("SELECT COUNT(*) FROM params")
    d['comps'] = q("SELECT COUNT(*) FROM components")
    # ★ audit r14 §C: ONE number, "1,536 fields", was used for a table that
    # holds 1,274 `field` rows plus 262 type-bound `binding` rows. A reader who
    # asks "how many fields does t_equil_state have" and one who asks "how many
    # component rows are there" must not get the same word for two numbers.
    d['comp_fields'] = q("SELECT COUNT(*) FROM components WHERE kind='field'")
    d['comp_bind'] = q("SELECT COUNT(*) FROM components WHERE kind='binding'")
    d['ctypes'] = q("SELECT COUNT(DISTINCT type_name) FROM components")
    d['ctypes_field'] = q("SELECT COUNT(DISTINCT type_name) FROM components "
                          "WHERE kind='field'")
    d['uses'] = q("SELECT COUNT(*) FROM uses")
    d['doc'] = q("SELECT COUNT(*) FROM symbols WHERE doc IS NOT NULL AND doc<>''")
    d['guarded'] = ("SELECT COUNT(*) FROM symbols "
                    "WHERE guard IS NOT NULL AND guard<>''")
    d['guarded'] = q(d['guarded'])
    d['compiled'] = q("SELECT COUNT(*) FROM build_files WHERE compiled=1")
    d['build_files'] = q("SELECT COUNT(*) FROM build_files")
    # r14 §C "751 vs 753": `extract_build.py` only scans *.f90, so the two
    # fixed-format *.f files (grids/grid_utils/RFT2.f, plots/ppplib.f) have no
    # build row at all. Say that in the row instead of leaving a reader to
    # guess which 2 of 753 went missing.
    d['files_nonf90'] = q("SELECT COUNT(*) FROM files WHERE path NOT LIKE '%.f90'")
    d['changed'] = q("SELECT COUNT(*) FROM files WHERE chg IS NOT NULL AND chg<>''")
    d['reach'] = q("SELECT COUNT(*) FROM files WHERE reach_depth >= 1")
    d['unreach'] = q("SELECT COUNT(*) FROM files WHERE reach_depth IS NULL")
    d['entries'] = q("SELECT COUNT(*) FROM files WHERE reach_depth = 0")
    # independent recomputation: count '\n' on disk for the indexed paths.
    # 26 files here have no trailing newline, so their last line has no LF.
    # A logical-line count is therefore `newlines + (files without a final LF)`,
    # and THAT is what the `files.lines` column stores. Report both so the two
    # numbers cannot look like a contradiction to a reader.
    disk_nl = 0
    disk_no_final_lf = 0
    miss = 0
    for (p,) in c.execute('SELECT path FROM files'):
        fp = os.path.join(SRC, p)
        try:
            with open(fp, 'rb') as fh:
                data = fh.read()
        except OSError:
            miss += 1
            continue
        disk_nl += data.count(b'\n')
        if data and not data.endswith(b'\n'):
            disk_no_final_lf += 1
    d['lines_nl'] = disk_nl
    d['lines_nolf'] = disk_no_final_lf
    d['lines_missing'] = miss
    try:
        meta = dict(c.execute("SELECT key,value FROM build_meta").fetchall())
    except sqlite3.Error:
        meta = {}
    d['version'] = meta.get('build_version', '?')
    d['built'] = meta.get('index_built', '?')
    # ★ `index_md5` is gone: it was the self-referential file hash (stamping the
    # file with its own md5), and it could never match. The durable stamp is
    # `index_content_md5`, a hash of every row except build_meta.
    d['md5'] = (meta.get('index_content_md5') or '?')[:8]
    d['narr'] = q("SELECT COUNT(*) FROM components WHERE decl LIKE '%dimension%'")
    for name in ('cards_procs', 'edges_calls', 'edges_uses',
                 'cards_modules', 'cards_files'):
        path = os.path.join(ROOT, 'jsonl', name + '.jsonl')
        try:
            with open(path, encoding='utf-8') as fh:
                d[name] = sum(1 for _ in fh)
        except OSError:
            d[name] = -1
    c.close()
    return d


def render(d):
    banner = ('itself is the banner that `jq.py` prints: '
              '`index: {v}  {md5}  built {b}  files={f} call_sites={c}`.'
              .format(v=d['version'], md5=d['md5'], b=d['built'],
                      f=d['files'], c=d['calls']))
    return '\n'.join([
        BEGIN,
        '',
        '★ **Every number below is generated from `db/jorek.db` by',
        '`python build/sync_readme_numbers.py`.** Do not edit them by hand -- if a',
        'count changes, re-run that script (`sync_readme_numbers.py --check` fails',
        'when this block is out of date). Authority for the index',
        banner,
        '',
        '| | |',
        '|---|---|',
        '| Fortran files on disk | **{files}** |'.format(**d),
        '| lines of Fortran | **{lines:,}** = {lines_nl:,} newlines on disk + {lines_nolf} files whose last line has no final LF |'.format(**d),
        '| modules | {modules} |'.format(**d),
        '| procedures | **{procs:,}** ({subs:,} subroutine + {funcs} function; `program`/{progs} and `interface`/{ifaces} are separate symbol kinds) |'.format(**d),
        '| programs / interfaces / derived types | {progs} / {ifaces} / **{types}** declaration rows = **{types_distinct}** distinct names ({types_dup} names are declared twice, a production copy plus a per-model copy) |'.format(**d),
        '| call sites | **{calls:,}** → {resolved:,} resolved, {unres:,} unresolved |'.format(**d),
        '| call sites under a `#if` (of which negated) | {macro:,} ({neg}) |'.format(**d),
        '| `var_uses` rows / in scope / under a gate | {vu:,} / {vu_scope:,} / {vu_gate:,} |'.format(**d),
        '| namelist declarations / distinct keys | **{nml_rows:,}** / {nml_keys} |'.format(**d),
        '|   of which in `&in1` | {nml_in1:,} |'.format(**d),
        '| `parameter` constants (all kinds) | **{params:,}** |'.format(**d),
        '| derived-type components | **{comps:,}** rows = {comp_fields:,} `field` + {comp_bind} `binding` (type-bound procedures), owned by **{ctypes}** type names ({ctypes_field} of them declare fields; the other {ctypes_bf} carry only bindings) |'.format(ctypes_bf=(d['ctypes'] - d['ctypes_field']), **d),
        '|   of which `field` rows declared as arrays (`dimension(...)`) | **{narr}** |'.format(**d),
        '| `use` statements | {uses:,} |'.format(**d),
        '| symbols with a doc sentence | {doc:,} of {symbols:,} |'.format(**d),
        '| symbols under an `#ifdef` guard | {guarded} |'.format(**d),
        '| files reaching the compiled binary | **{compiled}** of {build_files} `.f90` files (the remaining {files_nonf90} of {files} are fixed-format `.f` — `grids/grid_utils/RFT2.f`, `plots/ppplib.f` — and `extract_build.py` does not map them) |'.format(**d),
        '| files differing from `github/develop` | {changed} |'.format(**d),
        '| entry programs / files reachable from one | {entries} / {reach} |'.format(**d),
        '| files no entry can reach | {unreach} |'.format(**d),
        '| `jsonl/cards_procs.jsonl` | {cards_procs:,} cards — one per subroutine/function **and** program |'.format(**d),
        '| `jsonl/cards_modules.jsonl` | {cards_modules} module cards |'.format(**d),
        '| `jsonl/cards_files.jsonl` | {cards_files} file cards |'.format(**d),
        '| `jsonl/edges_calls.jsonl` | {edges_calls:,} resolved caller→callee edges |'.format(**d),
        '| `jsonl/edges_uses.jsonl` | {edges_uses:,} module dependency edges |'.format(**d),
        '',
        END,
    ])


def main():
    check = '--check' in sys.argv
    d = counts()
    block = render(d)
    with open(README, encoding='utf-8') as fh:
        text = fh.read()
    if BEGIN in text and END in text:
        start = text.index(BEGIN)
        stop = text.index(END) + len(END)
        new = text[:start] + block + text[stop:]
    else:
        new = text.rstrip('\n') + '\n\n' + block + '\n'
    # ★★ Audit r14 defect: the `build_version` in the HEADER was hand-written and
    # only step 18 owns the numeric BLOCK, so the header stamp went stale on
    # every rebuild -- r14 measured the README advertising v4-20261210-114639
    # while the live DB said v4-20261210-165733, i.e. a header 3.5 hours older
    # than the data it describes. A reader who trusts the header to know how
    # fresh the index is would be wrong, and nothing failed.
    # Rewrite the stamp here, in the same pass that reads it, and let the
    # `--check` mode fail on drift like every other number in this file.
    # ★★ 2026-12-10 second pass: the r14 fix above was itself dead code --
    # `counts()` stores the stamp under `d['version']`, but this branch read
    # `d.get('build_version')`, which is always None, so the substitution never
    # ran and `--check` could never fail on header drift (it compared a no-op
    # rewrite against the file). Verified: README said v4-20261210-114639 while
    # the DB said v4-20261210-181615 and `--check` still exited 0.
    # Fix the key AND make a missing/duplicated header a hard failure, so the
    # next format change cannot silently reintroduce a stale stamp.
    stamp = d.get('version')
    if stamp:
        new, n = re.subn(r'`build_version` = `v\d-\d{8}-\d{6}`',
                         '`build_version` = `%s`' % stamp, new)
        if n != 1:
            print('README header stamp: regex matched %d time(s), expected 1 '
                  '-- the "Last built" header changed shape, fix this script'
                  % n)
            return 1
        # The build DATE in the same header drifts the same way; derive it from
        # the stamp instead of trusting a hand-copied date.
        built = (d.get('built') or '')[:10]
        if re.match(r'\d{4}-\d{2}-\d{2}$', built):
            new, n = re.subn(r'Last built: \*\*\d{4}-\d{2}-\d{2}\*\*',
                             'Last built: **%s**' % built, new)
            if n != 1:
                print('README header date: regex matched %d time(s), expected 1'
                      % n)
                return 1
    if check:
        if new != text:
            print('README numeric block is OUT OF DATE -- run: '
                  'python build/sync_readme_numbers.py')
            return 1
        print('README numeric block up to date')
        return 0
    if new == text:
        print('README already up to date')
        return 0
    with open(README, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write(new)
    print('README numeric block rewritten ({} rows)'.format(block.count('\n')))
    return 0


if __name__ == '__main__':
    sys.exit(main())
