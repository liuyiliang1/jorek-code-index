"""Insert a `knife` verb into jq.py -- "I want to change behaviour X, where do I cut?"

Distinct from `find`: `find` answers "where is routine R".  `knife` answers
"which routine OWNS this behaviour, and what is the cheapest place to modify
it" -- it ranks by how few callers the routine has (a routine called once has
one call site to reason about) plus a production/test tier from `_tier`.

Ranking rationale (this is the whole point of the verb):
  fan_in == 0  -> nothing calls it by name; either a type-bound impl or dead
  fan_in == 1  -> one call site: the cleanest knife point there is
  fan_in >= 6  -> a shared helper; changing it rewrites many behaviours
"""
import io
import re
import sys

sys.path.insert(0, r'K:\JOREK_code_data')


def build():
    main_py = r'K:\JOREK_code_data\jq.py'
    src = open(main_py, encoding='utf-8').read()
    if 'def v_knife' in src:
        print('v_knife already present -- no change')
        return

    block = '''
def v_knife(*kw):
    """Where do I cut to change behaviour X?  Ranked modification entry points."""
    if not kw:
        p('usage: jq.py knife <keyword>   e.g. knife xpoint | knife puff | knife regrid')
        return
    q = kw[0].lower()
    like = '%' + q + '%'
    # candidate routines: name OR doc mentions the keyword
    r = rows("""SELECT id,name,file,line,kind,fan_in,doc FROM symbols
                WHERE (lower(name) LIKE ? OR lower(COALESCE(doc,'')) LIKE ?)
                  AND kind IN ('subroutine','function')
                ORDER BY fan_in, file, line""", like, like)
    if not r:
        p(f'no routine name/doc matches {q!r}')
        return

    # file-level "who is reachable from production": a routine defined in a file
    # that a main program reaches is more likely to be live than a test helper.
    live_files = {f for (f,) in db.execute(
        """SELECT DISTINCT caller_file FROM calls""")}

    def score(fi, doc, f):
        # lower is better
        if fi is None or fi == 0:
            s = 40            # zero named callers: type-bound or truly dead
        elif fi <= 2:
            s = fi            # 1-2 callers: the knife points
        elif fi <= 5:
            s = 5 + (fi - 3)
        else:
            s = 20 + min(fi, 40)
        if not doc or len(doc) < 12:
            s += 4            # undocumented: probably plumbing, not a knob
        if 'test' in _tier(f):
            s += 6
        return s

    r2 = sorted(r, key=lambda x: score(x[5], x[6], x[2]))[:14]
    p(f'{len(r)} routine(s) mention {q!r}; ranked modification entry points:')
    for sid, nm, f, ln, kind, fi, doc in r2:
        tier = _tier(f)
        p('')
        p(f'  {nm}   {f}:{ln}   [{kind}]  fan_in={fi}  [{tier}]')
        if doc:
            d = ' '.join((doc or '').split())
            p(f'      {d[:170]}')
        # what fires it: the gates on its resolved call edges
        gs = rows("""SELECT caller_file, caller, line, COALESCE(gate,'') FROM calls
                      WHERE resolved_id=? AND gate IS NOT NULL AND gate<>''
                      LIMIT 3""", sid)
        if gs:
            for cf, ca, cl, g in gs:
                p(f'      <- {cf}:{cl}  in {ca}   when: {g[:110]}')
        else:
            c = rows("""SELECT caller_file, caller, line FROM calls
                         WHERE resolved_id=? LIMIT 3""", sid)
            if c:
                p('      <- ' + '; '.join('%s:%d in %s' % (a, b, cc) for a, cc, b in c))
            else:
                tb = rows("""SELECT type,binding FROM type_bindings
                              WHERE lower(impl)=lower(?)""", nm)
                if tb:
                    p('      <- type-bound only: ' + ', '.join('%s%%%s' % (t, b) for t, b in tb))
                else:
                    p('      <- nothing calls this by name (dead or callback-only)')
        # same-named siblings: pick the right copy (JOREK keeps modelXXX copies)
        tw = rows("""SELECT file,line,fan_in FROM symbols
                      WHERE name=? AND (file<>? OR line<>?)""", nm, f, ln)
        if tw:
            p('      also defined in: '
              + ', '.join('%s:%d(fan_in=%s)' % (a, b_, c_) for a, b_, c_ in tw[:4]))


'''

    anchor = "\ndef v_hot("
    assert anchor in src, 'anchor v_hot not found'
    src = src.replace(anchor, block + "\ndef v_hot(", 1)
    src = src.replace("'nml': v_nml,", "'nml': v_nml, 'knife': v_knife,", 1)
    open(main_py, 'w', encoding='utf-8').write(src)
    print('patched jq.py with v_knife')


if __name__ == '__main__':
    build()
