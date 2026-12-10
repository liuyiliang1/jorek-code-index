"""Independent audit of the index -- recompute from RAW SOURCE, no builder code.

Why a separate script: an index that validates itself with the same regexes that
built it can only prove it is self-consistent, not that it is right.  This file
must NOT import build_index.py; it re-derives a small, checkable set of facts with
deliberately simple, different logic, then diffs against the database.

Three naive traps this audit had to learn (v2), each of which made the AUDIT
wrong, not the index -- recorded here so they are not re-litigated:
  1. `jorek2_main.f90` has an ANONYMOUS `interface` block (L124-142) declaring
     `subroutine equilibrium(...)` and `subroutine set_trap_sigterm()`. Naive
     counting calls those 2 definitions; they are declarations, not bodies.
     Same for `use data_structure` at L126, which lives inside that block -> the
     57th `use` is not a file-level use.
  2. `models/` is itself in DIRS, so `build_files.compiled=1 AND path LIKE
     'models/%'` legitimately exceeds the 9 files of `models/model600` --
     63 = 9 (model600) + 54 (models/*.f90 top level).
  3. `interface` is a keyword, not a proc definition (`function`/`subroutine`
     inside it are member declarations).
"""
import os
import re
import sqlite3
import sys

ROOT = r"K:\JOREK_code_data\source\JOREK_sputoff_bc53cc561"
DB = r"K:\JOREK_code_data\db\jorek.db"

SAMPLE = [
    "jorek2_main.f90",
    "particles/kinetic_main.f90",
    "particles/mod_particle_wall_interaction.f90",
    "grids/grid_utils/find_strategic_points.f90",
    "grids/grid_double_xpoint.f90",
    "models/model600/mod_boundary_conditions.f90",
    "communication/mod_export_restart.f90",
    "elements/mod_interp.f90",
]


def raw(p):
    with open(os.path.join(ROOT, p), encoding="utf-8", errors="replace") as f:
        return f.read()


def lines(p):
    return raw(p).split("\n")


def strip_bang(line):
    out, q = [], False
    for ch in line:
        if ch == "'":
            q = not q
        if ch == "!" and not q:
            break
        out.append(ch)
    return "".join(out)


def logical_lines(p):
    """Yield (first_line_no, joined_text) with & continuations merged."""
    out, buf, start = [], [], None
    for i, line in enumerate(lines(p), 1):
        code = strip_bang(line).rstrip()
        if start is None:
            if not code.strip():
                continue
            start = i
        cont = code.rstrip().endswith("&")
        if cont:
            code = code.rstrip()[:-1]
        buf.append(code)
        if not cont:
            out.append((start, re.sub(r"^[\s&]+", "", "".join(buf))))
            buf, start = [], None
    return out


def count_defs(p):
    """Definitions only: skip #if lines and `interface` blocks."""
    n = 0
    depth = 0
    for i, text in logical_lines(p):
        s = text.strip().lower()
        if s.startswith("#"):
            continue
        s = re.sub(r"^[\w\d_]+:\s*", "", s)
        if re.match(r"interface", s) and not re.match(r"interface\s+operator", s):
            depth += 1
            continue
        if re.match(r"end\s*interface", s):
            depth = max(0, depth - 1)
            continue
        if depth:
            continue
        s = re.sub(r"^(?:pure|elemental|recursive|impure)\s+", "", s)
        s = re.sub(r"^(?:integer|real|logical|character|complex|double\s+precision)"
                   r"\s*(?:\([^)]*\))?\s+", "", s)
        if re.match(r"(subroutine|function|program)\s+\w", s):
            n += 1
    return n


def count_uses(p):
    n = 0
    depth = 0
    for i, text in logical_lines(p):
        s = text.strip().lower()
        if s.startswith("#"):
            continue
        if re.match(r"interface", s) and not re.match(r"interface\s+operator", s):
            depth += 1
            continue
        if re.match(r"end\s*interface", s):
            depth = max(0, depth - 1)
            continue
        if depth:
            continue
        if re.match(r"use\s*,\s*(?:intrinsic|non_intrinsic)\s*::\s*\w", s) or \
           re.match(r"use\s+\w", s):
            n += 1
    return n


def if_stack_at(text_by_line, lineno):
    """Independent re-derivation of the #if nesting at a 1-based line."""
    stack = []
    for i, line in enumerate(text_by_line, 1):
        s = line.strip()
        if s.startswith("#"):
            if re.match(r"#\s*ifndef", s, re.I):
                stack.append("!" + re.sub(r"#\s*ifndef\s+", "", s, flags=re.I).strip().split()[0])
            elif re.match(r"#\s*ifdef", s, re.I):
                stack.append(re.sub(r"#\s*ifdef\s+", "", s, flags=re.I).strip().split()[0])
            elif re.match(r"#\s*if\s+defined", s, re.I):
                syms = re.findall(r"defined\s*\(\s*(\w+)\s*\)|defined\s+(\w+)", s)
                names = [a or b for a, b in syms]
                stack.append("+".join(names) if names else "IF")
            elif re.match(r"#\s*if\s+", s, re.I):
                body = re.sub(r"#\s*if\s+", "", s, flags=re.I).strip()[:60]
                stack.append("IF(" + body + ")")
            elif re.match(r"#\s*(?:else|elif)", s, re.I):
                if stack:
                    t = stack[-1]
                    stack[-1] = t[1:] if t.startswith("!") else "!" + t
            elif re.match(r"#\s*endif", s, re.I):
                if stack:
                    stack.pop()
        if i == lineno:
            return "+".join(stack)
    return "+".join(stack)


def main():
    db = sqlite3.connect(DB)
    fails = []

    print("== A. procedure definitions per file ==")
    print("   %-46s %5s %5s" % ("file", "raw", "db"))
    for p in SAMPLE:
        r = count_defs(p)
        d = db.execute("""SELECT COUNT(*) FROM symbols WHERE file=? AND kind IN
                          ('subroutine','function','program')""", (p,)).fetchone()[0]
        if r != d:
            fails.append(("defs", p, r, d))
        print("   %-46s %5d %5d%s" % (p, r, d, "" if r == d else "   <-- MISMATCH"))

    print("\n== B. `use` statements per file ==")
    print("   %-46s %5s %5s" % ("file", "raw", "db"))
    for p in SAMPLE:
        r = count_uses(p)
        d = db.execute("SELECT COUNT(*) FROM uses WHERE file=?", (p,)).fetchone()[0]
        if r != d:
            fails.append(("uses", p, r, d))
        print("   %-46s %5d %5d%s" % (p, r, d, "" if r == d else "   <-- MISMATCH"))

    print("\n== C. build layer recount ==")
    n_models = sum(1 for _d, _s, ns in os.walk(os.path.join(ROOT, "models"))
                   for n in ns if n.lower().endswith(".f90"))
    n_all = sum(1 for _d, _s, ns in os.walk(ROOT)
                for n in ns if n.lower().endswith(".f90"))
    db_all = db.execute("SELECT COUNT(*) FROM build_files").fetchone()[0]
    comp = db.execute("SELECT COUNT(*) FROM build_files WHERE compiled=1").fetchone()[0]
    print("   .f90 on disk            = %d   (db build_files = %d)" % (n_all, db_all))
    print("   .f90 under models/      = %d   (of which model600 = %d)"
          % (n_models, len([f for f in os.listdir(os.path.join(ROOT, "models", "model600"))
                            if f.lower().endswith(".f90")])))
    print("   compiled                = %d" % comp)
    if n_all != db_all:
        fails.append(("build_files total", n_all, db_all))

    print("\n== D. #if stack spot check (independent re-derivation) ==")
    p = "communication/mod_export_restart.f90"
    txt = lines(p)
    # Only lines that actually carry a call row can be compared.  Asking about
    # line 669 (an `#endif`) compares a real stack against "(no call row)" and
    # reports a mismatch that is the AUDIT's fault, not the index's.
    checked = 0
    for lineno in (640, 649, 652, 657, 660, 664, 672, 674):
        dbr = db.execute("""SELECT macro, callee FROM calls WHERE caller_file=? AND line=?""",
                         (p, lineno)).fetchone()
        if dbr is None:
            print("   %s:%d  (no call row -- not comparable, skipped)" % (p, lineno))
            continue
        mine = if_stack_at(txt, lineno)
        got = dbr[0] or ""
        checked += 1
        agree = (got == mine)
        print("   %s:%d  %s" % (p, lineno, dbr[1]))
        print("      raw stack: %r" % mine)
        print("      db  stack: %r   %s" % (got, "OK" if agree else "<-- MISMATCH"))
        if not agree:
            fails.append(("macro", p, lineno, mine, got))
    print("   (%d call lines compared)" % checked)

    print("\nAUDIT %s (%d mismatch%s)"
          % ("PASS" if not fails else "FAIL", len(fails), "" if len(fails) == 1 else "es"))
    for f in fails:
        print("   ", f)
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
