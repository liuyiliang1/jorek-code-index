"""Regression gate: run every read-only verb with known-good inputs and fail
loudly on traceback / empty output.  Run this after ANY patch to jq.py.

Why a separate script: I patched jq.py four times today and each patch broke a
verb that the previous test had not exercised (v_knife used `db`, then `calls.gate`).
A gate that touches every verb is cheaper than discovering it via a sub-agent.
"""
import io
import subprocess
import sys

PY = sys.executable
JQ = r'K:\JOREK_code_data\jq.py'

# ★ The verb list is READ FROM jq.py, never hand-copied: a hand-copied list is
# how the old banner came to print "33 verbs" when 33 was the number of CASES
# and only 19 verbs exist. Parsed from the `VERBS = {` table at import time.
VERB_LIST = []
try:
    _src = io.open(JQ, encoding='utf-8').read()
    _i = _src.index('VERBS = {')
    # Brace-balance, not `\n}`: the dict closer is `}` on its OWN line only
    # in some formatting; matching the first '\n}' found nothing and the
    # banner printed the embarrassing "(15 of 0 verbs covered)".
    _depth, _k = 0, _i + len('VERBS = ')
    for _k in range(_i + len('VERBS = '), len(_src)):
        if _src[_k] == '{':
            _depth += 1
        elif _src[_k] == '}':
            _depth -= 1
            if _depth == 0:
                break
    import re as _re
    VERB_LIST = _re.findall(r"['\"]([a-z_]+)['\"]\s*:\s*v_", _src[_i:_k + 1])
except Exception as _e:
    VERB_LIST = []
    print('WARN: could not read the verb table from jq.py:', _e)

CASES = [
    ('find', 'define_leg_grid'), ('find', 'wall_actions_from_config'),
    ('who', 'do_jorek_timestep'), ('who', 'initial_grid'),
    ('who', 'grid_double_xpoint_inside_wall'),
    ('nml', 'n_leg_out'), ('nml', 'dPSI_private'), ('nml', 'regrid_from_rz'),
    ('nml', 'n_wall_blocks'), ('nml', 'tokamak_device'),
    ('use', 'n_ext'), ('use', 'dpsi_private'), ('use', 'grid_to_wall'),
    ('knife', 'xpoint'), ('knife', 'puff'), ('knife', 'regrid'),
    # ★ added after the r5 audit: `knife eta` is the single most common real
    # question (a 3-letter key that substring-matches theta/beta) and it was
    # the case that blew up with 'tuple' object has no attribute 'lower'.
    ('knife', 'eta'), ('knife', 'grid_to_wall'), ('knife', 'rz_grid_inside_wall'),
    # ★ `knife 'grid rebuild'` and `effective not_a_key_zzz` used to live here.
    # They are deliberate MISSES (two-word AND matches nothing; that key is
    # absent) and now correctly exit 1 -- so they belong in MISS_CASES, not in
    # the must-hit table. They were a latent wrong contract, not a real case.
    # ★ `effective` answers "did my namelist change do anything at all?"
    ('effective', 'grid_to_wall'), ('effective', 'regrid_from_rz'),
    ('param', 'n_nodes_max'), ('param', 'n_tor'), ('param', 'n_wall_blocks_max'),
    ('chain', 'initial_grid', 'define_boundary'),
    ('chain', 'jorek2_SOLcurrent', 'find_RZ'),
    # ★ r16: a call to a GENERIC records resolved_id = the interface row, so
    # `chain ... interp_RZ_1` (a real member reached on the next hop) answered
    # "no path <= 6 hops". `_iface_out` adds the dispatch hop; this case fails
    # if that hop ever disappears again.
    ('chain', 'update_equil_state', 'interp_RZ_1'),
    ('chain', 'kinetic_main', 'interp_RZ_1'),
    ('mod', 'phys_module'), ('file', 'jorek2_main.f90'),
    ('build', '--meta'),
    ('hot', ''), ('entry', ''), ('dead', ''), ('changed', ''),
    ('path', 'n_wall_blocks'),
    # ★ 2026-12-11 (user acceptance run): the three answers that were WRONG in
    # ways exit codes cannot see -- `path` collapsed a routine's branches into
    # one gate, `effective` cried PARTIAL over other-MODEL copies, `use` never
    # showed the namelist read. They are hits; the strings are pinned below.
    ('path', 'use_zkperp_times_density'),
    ('effective', 'heatsource'),
    ('use', 'n_leg_mid_1'),
    # ★ The four verbs r10 found UNTESTED (builddirs / call / comp / search).
    # A gate that never runs a verb cannot notice it breaking; these were the
    # only four with zero coverage out of 19.
    ('builddirs', ''),
    # `call jorek2_main` was a bad case: `call` takes a PROCEDURE name, and
    # jorek2_main is a FILE (the program is JOREK2) -- so it correctly reported
    # "no definition" and now correctly exits 1. Cases must hit.
    ('call', 'flux_grid'), ('call', 'initial_grid'),
    ('comp', 'xpoint'), ('comp', 'weight_factor'),
    ('search', 'separatrix'),
]

# ★ Cases that MUST MISS. They exist to pin the exit-code contract in the
# other direction: a verb that stops refusing (because someone deleted the
# `return True`) would print something and exit 0 -- which the main loop above
# treats as success -- so the miss cases are the only thing that catches it.
# Each entry: (verb, arg) and the expectation that exit == 1.
MISS_CASES = [
    ('find', 'zzzznotathing'), ('who', 'zzzznotathing'),
    ('use', 'zzzznotathing'), ('nml', 'zzzznotathing'),
    ('param', 'zzzznotathing'), ('knife', 'zzzznotathing'),
    ('search', 'zzzznotathing'), ('call', 'zzzznotathing'),
    ('mod', 'zzzznotathing'), ('chain', 'zzzznotathing', 'flux_grid'),
    ('effective', 'zzzznotathing'), ('path', 'zzzznotathing'),
    ('knife', 'rebuild'),      # neither a routine nor a key; used to exit 0
]

# ★ 2026-12-11 (user acceptance run): content pins for answers that were wrong
# while still exiting 0. Each tuple is (verb, arg, string that MUST appear).
CONTENT_CASES = [
    # `path` printed one gate per ROUTINE, so 5 sites at :1255/1278/1296/1304/
    # 1313 appeared as "5 site(s) when: with_TiTe" -- the NOT(with_TiTe) branch
    # and three threshold guards vanished. Each gate is now its own line.
    ('path', 'use_zkperp_times_density', 'when: NOT (with_TiTe)'),
    # The input load: `read(42,in1)` names the group, so no var_uses row can
    # carry it -- both verbs used to start at the default and never show it.
    ('path', 'use_zkperp_times_density', '[namelist read]'),
    ('use', 'n_leg_mid_1', 'read in from the namelist'),
    # PARTIAL fired over 16 `[other MODEL copy]` sites and read like "half wired
    # up"; for heatsource every live site is in model600.
    ('effective', 'heatsource', 'VERDICT: LIVE (MODEL600)'),
    # `build --meta` must not let an inferred model look like a read one.
    ('build', '--meta', '[INFERRED from the tree]'),
    # ★★ 2026-11-11 (agent feedback): the namelist parser dropped the FIRST key
    # of every group (50 of 51 statements, 24 keys) because the first token on
    # `namelist /in1/ tstep, tstep_n, ...` was "namelist /in1/ tstep". `nsub`
    # and `tstep` are exactly two keys that existed only as the first key.
    ('nml', 'nsub', '&vtk_params'),
    ('nml', 'tstep', 'tstep'),
    # A standalone program's own declaration must be flagged, not silently
    # merged with the model's key of the same name.
    ('nml', 'central_density', '[STANDALONE -- separate executable'),
    # `use` now carries an orientation header (it had none while `path` had one).
    ('use', 'neo', 'compiled [C]'),
    # ★★ 2026-12-12 (subagent audit, tauIC): `find tauIC` said "no definition"
    # and exited 1 about a variable that IS declared -- the namelist branch
    # printed a hint but fell through to `return True`. A namelist key is a
    # module variable, so `find` must answer WHERE, name the active MODEL's
    # copy (not model002's dead one), and exit 0.
    ('find', 'tauIC', 'BUT it IS a NAMELIST KEY'),
    ('find', 'tauIC', 'models/model600/initialise_parameters.f90:87'),
]

# ★★ 2026-11-11: `--json` is a contract of its own -- one parseable document,
# exit code mirrored inside it, and the global switches must not be eaten as a
# verb's query. Pin all three; text assertions cannot see any of them.
JSON_CASES = [
    ('nml', 'nsub', True),        # rows expected
    ('use', 'neo', True),
    ('path', 'grid_to_wall', True),
    ('find', 'interp_RZ', True),
    ('param', 'n_wall_blocks', False),   # text-only fallback is legal
]
COMPILED_ONLY_CASE = ('use', 'neo')

# ★ Cases where the CALL is malformed, not the query. These must exit 2 -- a
# distinct code from 1, because "you called it wrong" and "the thing does not
# exist" need different handling in a script. `chain` with one name used to
# exit 0 while printing its own usage message, which is exactly the incoherence
# the exit-code contract exists to kill.
USAGE_CASES = [
    ('chain', 'grid_xpoint_wall'),
]

# ★ 2026-12-10: the exit-code contract also covers "no argument at all", and
# only `chain` was pinned. Two legitimate shapes, and a verb must declare which
# one it is: an argument-requiring verb must REFUSE (2), while a verb whose bare
# form is a legitimate list/overview must ANSWER (0). Both halves are pinned
# here for all 19 verbs, so a new verb cannot slip in unpinned, and a verb that
# quietly flips from "refuses" to "prints a usage line and exits 0" fails here.
NOARG_CASES = [
    # requires an argument -> usage error
    ('find', 2), ('who', 2), ('call', 2), ('mod', 2), ('file', 2),
    ('use', 2), ('comp', 2), ('effective', 2), ('knife', 2),
    ('search', 2), ('chain', 2), ('path', 2),
    # bare form IS the answer (index overview or list mode) -> 0
    ('nml', 0), ('param', 0), ('hot', 0), ('changed', 0),
    ('dead', 0), ('entry', 0), ('build', 0), ('builddirs', 0),
]


def main():
    bad, ok = [], 0
    for c in CASES:
        verb = c[0]
        # ★ 2026-12-10: `arg` was never assigned in this loop, so an EXCEPTION
        # or EMPTY verdict raised NameError INSIDE the gate and the failure
        # escaped as a traceback instead of being reported. Fail-soft matters
        # most when something is already broken.
        arg = c[1] if len(c) > 1 else ''
        # ★ `c[1:]`, not `c[1]`. A two-argument verb (`chain <from> <to>`) is a
        # 3-tuple, and passing only c[1] handed the CLI ONE name -- so every
        # `chain` case printed "needs two names" and the gate could never have
        # caught a real regression in that verb. Same shape as a bug that hid
        # for two rounds because the case "produced output".
        args = [PY, '-X', 'utf8', JQ, verb] + [a for a in c[1:] if a]
        r = subprocess.run(args, capture_output=True, text=True, encoding='utf-8')
        out = (r.stdout or '').strip()
        err = (r.stderr or '').strip()
        if err and ('Traceback' in err or 'Error' in err):
            bad.append((verb, arg, 'EXCEPTION', err.splitlines()[-1][:160]))
            continue
        if not out:
            bad.append((verb, arg, 'EMPTY', ''))
            continue
        if 'None' in out.split('\n')[0] or out.startswith('no recorded'):
            bad.append((verb, arg, 'SUSPECT', out.split('\n')[0][:120]))
            continue
        # ★ EXIT-CODE CONTRACT. Every case above uses an argument that EXISTS,
        # so the expected code is 0. Checking it catches the failure mode that
        # `ok += 1` cannot: a verb that answers but happens to exit 1 (or that
        # silently started exiting 1 after a refactor would break every script
        # built on it). 2026-12-10: exit codes were incoherent across verbs
        # (7 of 10 exited 0 on a genuine miss), and no gate noticed.
        if r.returncode != 0:
            bad.append((verb, arg, 'EXIT %d (expected 0)' % r.returncode,
                        out.split('\n')[-1][:120]))
            continue
        ok += 1

    # ★ The other half of the contract: a genuine miss must exit 1 AND still
    # print something human-readable. A bare exit 1 with no explanation is just
    # as useless as a silent exit 0, and only the MISS_CASES can catch a verb
    # that stops refusing (it would print and exit 0, which the loop above
    # counts as success).
    for c in MISS_CASES:
        verb, arg = c[0], c[1]
        extra = [c[2]] if len(c) > 2 else []
        r = subprocess.run([PY, '-X', 'utf8', JQ, verb, arg] + extra,
                           capture_output=True, text=True, encoding='utf-8')
        body = [l for l in (r.stdout or '').strip().split('\n')
                if l and not l.startswith('index: v')]
        if r.returncode != 1:
            bad.append((verb, arg, 'MISS exited %d (expected 1)' % r.returncode,
                        (body[0][:110] if body else '(no output)')))
        elif not body:
            bad.append((verb, arg, 'MISSED SILENTLY', 'exit 1 with no message'))

    # ★ Content pins: an answer can be wrong while exiting 0 and printing text.
    for verb, arg, want in CONTENT_CASES:
        r = subprocess.run([PY, '-X', 'utf8', JQ, verb, arg],
                           capture_output=True, text=True, encoding='utf-8')
        if want not in (r.stdout or ''):
            bad.append((verb, arg, 'MISSING %r' % want,
                        (r.stdout or '').strip().split('\n')[-1][:110]))

    # ★★ 2026-11-11: `--json` contract. Three things a text assertion cannot
    # see: (1) stdout is ONE parseable document, (2) the exit code is mirrored
    # INSIDE it (a `| jq` wrapper loses the shell status), (3) the global
    # switch is not swallowed as the verb's query (`jq.py --json nml x` used to
    # be indistinguishable from `jq.py nml --json`).
    import json as _json
    for verb, arg, want_rows in JSON_CASES:
        r = subprocess.run([PY, '-X', 'utf8', JQ, '--json', verb, arg],
                           capture_output=True, text=True, encoding='utf-8')
        try:
            doc = _json.loads(r.stdout or '')
        except Exception as e:          # noqa: BLE001 - report, do not crash
            bad.append((verb, arg, 'JSON UNPARSABLE', str(e)[:110]))
            continue
        if doc.get('verb') != verb or doc.get('query') != arg:
            bad.append((verb, arg, 'JSON WRONG VERB/QUERY',
                        '%r / %r' % (doc.get('verb'), doc.get('query')))
            )
            continue
        if doc.get('exit') != r.returncode:
            bad.append((verb, arg, 'JSON EXIT != SHELL EXIT',
                        'doc %r shell %r' % (doc.get('exit'), r.returncode)))
        if want_rows and not doc.get('rows'):
            bad.append((verb, arg, 'JSON ROWS EMPTY', ''))
    # ★★ 2026-12-12 (subagent audit, tauIC): `rows` is capped PER SCOPE by
    # --limit (default 14) and the cap was invisible in JSON -- `use tauIC
    # --json` returned 99 rows for a key with 794 sites, so an agent that
    # counted rows under-reported 8x with no way to notice. `total` is the
    # uncapped count, `truncated` says whether rows is a subset. Pin both, and
    # pin that a verb with no cap reports truncated=false (not null/absent).
    for _v, _a in (('use', 'tauIC'), ('nml', 'nsub')):
        _r = subprocess.run([PY, '-X', 'utf8', JQ, '--json', _v, _a],
                            capture_output=True, text=True, encoding='utf-8')
        try:
            _d = _json.loads(_r.stdout or '')
        except Exception:
            continue                       # already reported by the loop above
        _tot, _rows = _d.get('total'), (_d.get('rows') or [])
        if _tot is None:
            if _d.get('truncated') is not False:
                bad.append((_v, _a, 'JSON truncated must be false when total is null',
                            repr(_d.get('truncated'))))
        else:
            if _tot < len(_rows):
                bad.append((_v, _a, 'JSON total < rows', '%r < %d' % (_tot, len(_rows))))
            if bool(_d.get('truncated')) != (_tot > len(_rows)):
                bad.append((_v, _a, 'JSON truncated disagrees with total/rows',
                            'total %r rows %d truncated %r'
                            % (_tot, len(_rows), _d.get('truncated'))))
    _r = subprocess.run([PY, '-X', 'utf8', JQ, '--json', 'use', 'tauIC'],
                        capture_output=True, text=True, encoding='utf-8')
    try:
        _d = _json.loads(_r.stdout or '')
        if not (_d.get('total') or 0) > len(_d.get('rows') or []):
            bad.append(('use', 'tauIC', 'JSON total must exceed the capped rows',
                        'total %r rows %d'
                        % (_d.get('total'), len(_d.get('rows') or []))))
    except Exception:
        pass
    # --compiled-only must actually ANSWER less, and say what it dropped.
    verb, arg = COMPILED_ONLY_CASE
    _co_verb = verb
    _full = subprocess.run([PY, '-X', 'utf8', JQ, verb, arg],
                           capture_output=True, text=True, encoding='utf-8')
    _only = subprocess.run([PY, '-X', 'utf8', JQ, verb, arg, '--compiled-only'],
                           capture_output=True, text=True, encoding='utf-8')
    if '[--compiled-only]' not in (_only.stdout or ''):
        bad.append((verb, arg, 'COMPILED-ONLY NOT ANNOUNCED', ''))
    if ('other MODEL copy -- not compiled' in (_only.stdout or '')):
        bad.append((verb, arg, 'COMPILED-ONLY STILL PRINTS DEAD COPIES', ''))
    if len(_only.stdout or '') >= len(_full.stdout or ''):
        bad.append((verb, arg, 'COMPILED-ONLY DID NOT CUT ANYTHING',
                    '%d -> %d chars' % (len(_full.stdout), len(_only.stdout))))

    # ★ Usage errors are their own contract: exit 2, never 0 and never 1.
    for c in USAGE_CASES:
        verb, arg = c[0], c[1]
        r = subprocess.run([PY, '-X', 'utf8', JQ, verb, arg],
                           capture_output=True, text=True, encoding='utf-8')
        if r.returncode != 2:
            bad.append((verb, arg, 'USAGE exited %d (expected 2)' % r.returncode,
                        (r.stdout or '').strip().split('\n')[-1][:110]))

    # ★ Bare invocation, for every verb. Without this, "refuses with 2" and
    # "prints a usage line and exits 0" look identical to the must-hit loop,
    # because a zero-argument call is not one of its cases.
    _noarg_seen = set()
    for verb, want in NOARG_CASES:
        _noarg_seen.add(verb)
        r = subprocess.run([PY, '-X', 'utf8', JQ, verb],
                           capture_output=True, text=True, encoding='utf-8')
        if r.returncode != want:
            bad.append((verb, '', 'BARE exited %d (expected %d)'
                        % (r.returncode, want),
                        (r.stdout or '').strip().split('\n')[-1][:110]))
    if VERB_LIST and _noarg_seen != set(VERB_LIST):
        bad.append(('-', '', 'NOARG_CASES does not cover the verb table',
                    'missing %s / extra %s'
                    % (sorted(set(VERB_LIST) - _noarg_seen),
                       sorted(_noarg_seen - set(VERB_LIST)))))

    _verbs = len(set(c[0] for c in CASES))
    # ★ N is the DECLARED verb count (VERB_LIST from jq.py), not the covered
    # one. r11 pointed out that printing "19 of 0" when the parse fails makes
    # the banner meaningless, and that counting covered-in-CASES could not
    # notice a verb added to VERBS but absent from CASES. Both are handled:
    # a failed parse says so explicitly, and a mismatch between the two sets
    # is a FAILURE rather than a footnote.
    if not VERB_LIST:
        print('FAILURE: could not parse the VERBS table out of jq.py -- '
              'the coverage claim below would be meaningless.')
        return 1
    print(f'{ok}/{len(CASES)} cases produced output '
          f'({_verbs} of {len(VERB_LIST)} verbs covered)')
    print(f'{len(MISS_CASES)} miss case(s) refused with exit 1')
    print(f'{len(NOARG_CASES)} bare-invocation case(s) honoured their exit code')
    print(f'{len(JSON_CASES)} --json case(s) parsed; --compiled-only cut '
          f'{_co_verb} {len(_full.stdout)} -> {len(_only.stdout)} chars')
    print(f'{len(CONTENT_CASES)} content pin(s) matched')
    if bad:
        print('\nFAILURES:')
        for v, a, k, d in bad:
            print(f'  {v} {a!r}  {k}  {d}')
        return 1
    _untested = sorted(set(VERB_LIST) - set(c[0] for c in CASES))
    if _untested:
        # ★ Say it out loud rather than letting "all verbs OK" imply coverage
        # that does not exist. r10 caught the old banner counting CASES as
        # verbs (33 cases / 19 verbs / 15 covered / 4 never run).
        print(f'  UNTESTED verbs (declared in jq.py, absent from CASES): '
              f'{", ".join(_untested)}')
        return 1

    # ★ README's numeric block must match the DB. It was hand-copied once and
    # drifted (751/3,221/13,370 in README vs 753/3,196/15,306 in the banner),
    # which is worse than being stale: two answers to one question.
    r = subprocess.run([PY, '-X', 'utf8',
                        r'K:\JOREK_code_data\build\sync_readme_numbers.py',
                        '--check'],
                       capture_output=True, text=True, encoding='utf-8')
    ro = (r.stdout or '').strip()
    if r.returncode != 0:
        print('\nFAILURE: ' + (ro or 'sync_readme_numbers.py --check failed'))
        return 1
    print('README numeric block in sync')

    # ★ The prose outside that block. `sync_readme_numbers.py` only owns the
    # BEGIN/END section; the sentences and RANKED LISTS around it are hand
    # written and went stale repeatedly ("The largest are ... `type_part_group_config`(32)",
    # which is not in the top six). Both gates re-derive them from the DB.
    for checker, label in (('check_readme_prose.py', 'README prose numbers'),
                           ('check_readme_lists.py', 'README ranked lists')):
        r = subprocess.run([PY, '-X', 'utf8',
                            r'K:\JOREK_code_data\build\%s' % checker],
                           capture_output=True, text=True, encoding='utf-8')
        if r.returncode != 0:
            print('\nFAILURE: %s -- %s' % (label,
                  (r.stdout or '').strip().splitlines()[-1:] or 'see %s' % checker))
            return 1
        print('%s in sync' % label)

    print('all verbs OK')
    return 0


if __name__ == '__main__':
    sys.exit(main())
