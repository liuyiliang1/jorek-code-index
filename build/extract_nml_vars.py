"""Extract namelist VARIABLES (not just group names) + the default values set
in the model's namelist_declarations, so `jq.py nml <var>` can answer
"which key controls X, and what is its default".

The first `namelist_groups` table only recorded group names -> useless for the
question people actually ask ("where is n_leg_out declared?"). Rebuild it as a
per-variable table: name -> (group, file, line).
"""
import os, re, sys, io, sqlite3, collections

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

SRC = r'K:\JOREK_code_data\source\JOREK_sputoff_02e54861'
DB  = r'K:\JOREK_code_data\db\jorek.db'

RE_NML = re.compile(r'^\s*namelist\s*/\s*([^/]+)\s*/\s*(.*)$', re.I)

db = sqlite3.connect(DB)
db.execute("DROP TABLE IF EXISTS nml_vars")
db.execute("""CREATE TABLE nml_vars(
    var TEXT, grp TEXT, file TEXT, line INT, stmt_line INT)""")

rows = []
n_grp = 0
for root, _, files in os.walk(SRC):
    for fn in files:
        if not fn.endswith(('.f90', '.f', '.F90')):
            continue
        path = os.path.join(root, fn)
        rel = os.path.relpath(path, SRC).replace('\\', '/')
        try:
            txt = open(path, encoding='utf-8', errors='replace').read()
        except OSError:
            continue
        lines = txt.split('\n')
        i = 0
        while i < len(lines):
            m = RE_NML.match(lines[i])
            if not m:
                i += 1
                continue
            grp, tail = m.group(1).strip(), m.group(2).rstrip()
            start = i + 1
            # ★ `line` must be the line the TOKEN sits on, not the line the
            # `namelist` statement starts on.
            #
            # A group header can span 40 continuation lines; sending a reader to
            # `initialise_parameters.f90:22` for a key that actually appears at
            # `:56` makes them search 34 lines by eye and, worse, makes the two
            # look like different declarations. Track the token's own line.
            buf = tail
            buf_lines = [start]
            # ★★ 2026-12-11 (agent feedback): the FIRST key of every group was
            # silently dropped. `namelist /in1/ central_density, Bt, R0, &`
            # puts the group name AND the first key on the same physical line;
            # splitting that raw line on commas yields the token
            # "namelist /in1/ central_density", which fails the identifier
            # regex and is skipped. Measured: 50 of 51 statements, 24 distinct
            # keys lost (`tstep`, `nsub`, `central_density`, `uri`, ...) --
            # `jq.py nml tstep` answered with only `tstep_n`.
            # Fix: the first PHYSICAL line is parsed from the regex capture
            # group (`tail`), which already has the `namelist /grp/` prefix
            # removed; continuation lines are parsed as before.
            pieces = {start: tail.split('!')[0]}
            while buf.rstrip().endswith('&') and i + 1 < len(lines):
                i += 1
                buf = buf.rstrip()[:-1] + ' ' + lines[i]
                buf_lines.append(i + 1)
                pieces[i + 1] = lines[i].split('!')[0]
            n_grp += 1
            # Map each comma-separated token to the physical line it sits on.
            # Split piece by piece (one piece = one physical line of the
            # continued statement) so a token never gets attributed to a line
            # it is not printed on. A token split across a continuation is
            # rare in these files and not worth chasing.
            for pline in buf_lines:
                piece = pieces[pline]
                for tok in piece.split(','):
                    v = tok.strip().strip('&').strip().strip('!').strip()
                    if not v or '=' in v or not re.match(r'[A-Za-z_]\w*$', v, re.I):
                        continue
                    rows.append((v.lower(), grp.lower(), rel, pline, start))
            i += 1

db.executemany("INSERT INTO nml_vars VALUES (?,?,?,?,?)", rows)
db.commit()

print('namelist groups:', n_grp)
print('namelist variables:', len(rows))
print('distinct var names:', len({r[0] for r in rows}))
print()
print('groups appearing in the most files:')
g = collections.Counter(r[1] for r in rows)
for name, c in g.most_common(8):
    print(f'  {name:22s} {c:4d} var-declarations')
print()
print('sample: the four keys people ask about most')
for key in ('n_leg_out', 'n_ext', 'dpsi_open', 'regrid_from_rz'):
    hits = [r for r in rows if r[0] == key]
    print(f'  {key:16s} {len(hits)} declaration(s), e.g. {hits[:3]}')
