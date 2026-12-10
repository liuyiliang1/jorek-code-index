"""Every function name that the index does NOT hold must be accounted for.

Acceptable explanations, in order of preference:
  1. an `interfaces` row declares it (named interface / type-bound / generic member),
  2. an anonymous `interface` block declares it (external C library body),
  3. it is not a procedural definition at all (my probe regex over-matched).

Anything else is a parser hole, and must be fixed rather than explained away.
"""
import os
import re
import sqlite3
import sys

sys.path.insert(0, r"K:\JOREK_code_data")
ROOT = r"K:\JOREK_code_data\source\JOREK_sputoff_bc53cc561"
DB = r"K:\JOREK_code_data\db\jorek.db"

RE_ANY_FUNC = re.compile(
    r'^(?!\s*end\s)(?:pure\s+|elemental\s+|recursive\s+|impure\s+|'
    r'(?:integer|real|logical|character|complex|double\s+precision)\s*(?:\([^)]*\))?\s*(?:pure\s+)?|'
    r'(?:type|class)\s*\([^)]*\)\s*)?'
    r'function\s+(\w+)', re.I)


def strip_bang(line):
    out, q = [], False
    for ch in line:
        if ch == "'":
            q = not q
        if ch == "!" and not q:
            break
        out.append(ch)
    return "".join(out)


db = sqlite3.connect(DB)
db_names = set(r[0].lower() for r in db.execute(
    "select distinct name from symbols where kind='function'"))
iface_members = set()
for m, in db.execute("select members from interfaces where members != ''"):
    for x in m.split(','):
        if x.strip():
            iface_members.add(x.strip().lower())

# locate every raw declaration, remembering which are inside `interface` blocks
raw = {}
in_iface = set()
for dirpath, _s, names in os.walk(ROOT):
    for nm in names:
        if not nm.lower().endswith(".f90"):
            continue
        p = os.path.join(dirpath, nm)
        depth = 0
        with open(p, encoding="utf-8", errors="replace") as f:
            for i, line in enumerate(f, 1):
                s = strip_bang(line).strip()
                if not s or s.startswith("#"):
                    continue
                if re.match(r'^interface\b', s, re.I):
                    depth += 1
                    continue
                if re.match(r'^end\s*interface\b', s, re.I):
                    if depth:
                        depth -= 1
                    continue
                m = RE_ANY_FUNC.match(s)
                if m:
                    n = m.group(1).lower()
                    raw.setdefault(n, []).append(
                        (os.path.relpath(p, ROOT).replace(os.sep, "/"), i))
                    if depth:
                        in_iface.add(n)

missing = sorted(set(raw) - db_names)
print("raw %d names / db %d names / missing %d" % (len(raw), len(db_names), len(missing)))
unexplained = []
for n in missing:
    loc = raw[n][0]
    if n in iface_members:
        tag = "interface-member (row in interfaces)"
    elif n in in_iface:
        tag = "anonymous interface body (external body)"
    else:
        tag = "UNEXPLAINED"
        unexplained.append((n, loc))
    print("   %-30s %-46s %s" % (n, "%s:%d" % loc, tag))

print("\nUNEXPLAINED: %d" % len(unexplained))
