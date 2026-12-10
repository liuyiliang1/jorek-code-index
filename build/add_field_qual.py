"""Record the RECEIVER of a derived-type field access.

Why: `var_uses` stores the bare field name, so `use weight_factor` mixes
   fluid_configs(i)%wall_act_configs(j)%weight_factor   (type_wall_act_config)
   this%weight_factor                                   (type wall_action)
   config%weight_factor                                 (constructor argument)
into one list of "8 sites". They are three different knobs on three different
types. The receiver is written on the line, so it can be recovered without
re-parsing the tree -- store it as `var_uses.qual` and let `use` group by it.

Run: python build/add_field_qual.py
Idempotent: adds the column if missing, then refills only rows where it is NULL.
"""
import re
import sqlite3
import sys

DB = r'K:\JOREK_code_data\db\jorek.db'

# `receiver%field` where receiver may be `this`, `config`, `a(i)%b(j)`, `obj%sub`,
# but NOT a longer identifier that merely ends with the same letters (`xweight_factor`).
def qualifier(text, var, comp_names):
    if not text:
        return ''
    m = re.search(r'((?:[A-Za-z_][A-Za-z0-9_]*\s*(?:\([^()]*\))?\s*%)\s*)'
                  + re.escape(var) + r'(?![A-Za-z0-9_])', text, re.I)
    if m:
        return m.group(1).replace(' ', '').rstrip('%')
    return ''


def main():
    con = sqlite3.connect(DB)
    c = con.cursor()
    have = [d[1] for d in c.execute("PRAGMA table_info(var_uses)")]
    if 'qual' not in have:
        c.execute("ALTER TABLE var_uses ADD COLUMN qual TEXT")
        print('added column var_uses.qual')
    comp_names = {r[0].lower() for r in c.execute("SELECT name FROM components")}
    print('component field names:', len(comp_names))

    todo = c.execute("""SELECT rowid, var, text FROM var_uses
                         WHERE qual IS NULL""").fetchall()
    print('rows to fill:', len(todo))
    upd, touched, cache = [], 0, {}
    for rowid, var, text in todo:
        v = (var or '').lower()
        if v not in comp_names:
            upd.append(('', rowid))
            continue
        touched += 1
        q = qualifier(text, var, comp_names)
        upd.append((q, rowid))
    c.executemany("UPDATE var_uses SET qual=? WHERE rowid=?", upd)
    con.commit()
    print('filled; rows whose var is a component:', touched)
    # Report the payoff on the one field the audits complained about.
    print('\nweight_factor receivers now:')
    for r in c.execute("""SELECT in_scope, qual, COUNT(*) FROM var_uses
                           WHERE var='weight_factor'
                             AND COALESCE(qual,'')<>''
                           GROUP BY in_scope, qual ORDER BY in_scope, qual"""):
        print(f'   in_scope={r[0]}  receiver={r[1]!r:38s} {r[2]} row(s)')
    con.close()


if __name__ == '__main__':
    sys.exit(main())
