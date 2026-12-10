"""Check the §4 'largest types' list against the DB, and the param type split.

`check_readme_prose.py` asserts the headline counts. This asserts the two nested
lists that ride along with them and that a reader is expected to recognise:

  * "The largest are `a`(N), `b`(N), ..." -- name AND count, in the same order
    the DB ranks them.
  * "1,200 of 2,347 rows" in the `param` line -- the integer share.

A list is the easiest claim to leave half-updated: the headline "1,536 fields
across 175 types" was fixed twice today while the ranked names beside it still
showed `type_part_group_config`(32), which is not in the top six at all.
"""
import io
import os
import re
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
con = sqlite3.connect(os.path.join(ROOT, 'db', 'jorek.db'))
readme = io.open(os.environ.get('JOREK_README_PROSE',
                                os.path.join(ROOT, 'README.md')),
                 encoding='utf-8').read()
bad = []


def parse_list(fragment):
    return [(n, int(c)) for n, c in
            re.findall(r'`(\w+)`\s*\(\s*(\d+)\s*\)', fragment)]


# --- "The largest are ..." -------------------------------------------------
m = re.search(r'The largest are (.*?)\.\n', readme, re.S)
if not m:
    bad.append('largest-types sentence not found')
else:
    claimed = parse_list(m.group(1))
    # Compare against the top len(claimed) rows, not a hardcoded 6: the README
    # may legitimately list 6 or 7, and the check should follow the list.
    top = [(t, n) for t, n in con.execute(
        'SELECT type_name, COUNT(*) FROM components '
        'GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT ?', (len(claimed),))]
    for (cn, cc), (tn, tn_c) in zip(claimed, top):
        if cn != tn or cc != tn_c:
            bad.append('largest-types: README has %s(%d), DB rank has %s(%d)'
                       % (cn, cc, tn, tn_c))
    print('largest types: ' + ', '.join('%s(%d)' % x for x in top))

# --- param integer share ---------------------------------------------------
m = re.search(r'1,(\d+) of (\d,) rows', readme)
if m:
    pass
m = re.search(r'(\d+) of (\d(?:,?\d)*) rows\s*\)\n', readme, re.S)
ints = con.execute("SELECT COUNT(*) FROM params WHERE lower(type) LIKE 'integer%'").fetchone()[0]
tot = con.execute('SELECT COUNT(*) FROM params').fetchone()[0]
print('params: %d of %d are integer' % (ints, tot))
# ★ Written with thousands separators in the README ("1,292 of 2,347 rows") but
# `%d` renders "1292" -- compare digit-by-digit, commas stripped.
if not re.search(r'%s of %s rows' % (format(ints, ',d'), format(tot, ',d')), readme):
    bad.append('param line does not say "%s of %s rows"'
               % (format(ints, ',d'), format(tot, ',d')))

print()
if bad:
    print('NESTED LISTS WRONG (%d):' % len(bad))
    for b in bad:
        print('  ' + b)
    sys.exit(1)
print('§4 nested lists agree with the DB')
con.close()
