# JOREK source index — read this first

A pre-parsed map of the JOREK source tree, built so an LLM (or a human) can walk the
code **without reading 335k lines of Fortran**. Everything here is generated from the
actual tree, not hand-written from memory; if a number here disagrees with the source,
the source wins and this file is stale.

Last built: **2026-12-11** (`build_version` = `v5-20261211-162010`, see
`jq.py build --meta` for the live value). Refresh with **`.\rebuild.ps1`** (19
numbered steps — 16 build stages, then the version stamp, the README sync that
reads that stamp, and the regression gate, plus two post-checks. Do not hand-run
the build scripts in arbitrary order — see §7.

---

## Quick start

Requires **Python 3.7+** (standard library only — no pip install) and, for the
refresh script, **Windows PowerShell 5.1**. The JOREK source tree itself is **not
included** (it is distributed under its own terms); the tooling points at a local
checkout.

```bash
# 1. unpack a JOREK tree (example: a git archive of one commit)
ssh <your-host> "cd <jorek-clone> && git archive <branch-or-sha>" \
  | tar -xz -C source/JOREK_sputoff_<commit>

# 2. record which files differ from the upstream baseline
git -C <jorek-clone> diff --name-status --no-renames <base> <commit> \
  > build/_sput_vs_develop.txt

# 3. rebuild everything (~11 min: 19 numbered steps, gates included)
./rebuild.ps1

# 4. ask questions
python jq.py --help
python jq.py nml fpol                     # what does this input parameter do
python jq.py chain jorek2_main tracer      # how does B get from A to B
```

No JOREK tree at hand? `FACTS.md` plus the tables in this file are a precomputed
read-only snapshot: still useful for orientation, but they cannot answer new
questions — that needs the tree and a rebuild.

Licence: MIT for the tooling and the generated statistics; JOREK itself is not
covered (see `LICENSE`).

**Using this from an agent session:** `skill/jorek-code-index/SKILL.md` is a
compact operational card (which verb answers which question, output conventions,
exit codes, the four-layers-of-one-name trap) — load it before grepping the tree
by hand.

---

## 0. Three questions, and the exact command for each

Almost every visitor arrives with one of these. Each is a **fallback chain**: if step 1
returns nothing, step 2 is where to go. Skipping the fallback is the single most common
way to get a wrong answer here, because a name in JOREK can live in four different
layers and each layer has a different verb.

### A. "What does this input parameter do, and where is it used?"

```
1. jq.py nml <name>
       -> meaning / default / used-at count
          (enumerated choices, when the source documents them, arrive inside
           `meaning` -- e.g. xcase prints "1->LowerXpoint. 2->UpperXpoint.
           3->doubleNull"; a plain real/integer has none, and that is correct)
2. jq.py nml returns nothing?
       the name is not a namelist key. Try  jq.py comp <name>
       -> it may be a component of a derived type (diff_perp_alpha,
          weight_factor are BOTH of this kind, not namelist keys)
3. jq.py use <name>
       -> every read/write site, with the enclosing routine and the
          `when:` guard ("only in effect when n_wall_blocks > 0"), plus
          `couples with:` (the other keys tested by the same if).
       Below that, one `inside if @NNN:` line per OUTER if that also encloses
       the line (~26k sites have these). Read them bottom-up: a read inside
       `if (restart)` -> `if (ierr /= 0)` looks unconditional until you see
       the outer layer. A trailing `(out of scope: N occurrence(s)...)` block
       is NOT part of the count above -- it says what was filtered and why.
       A `read in from the namelist:` block at the top names the line that
       loads the value from the input file (`read(42,in1)`). It cannot come
       from the site list: that statement names the GROUP, not the key, so
       without it the list starts at the preset default and never shows the
       load -- the first thing anyone asks when a key "does nothing".
       If the name is a DERIVED-TYPE field, `use` reports it in three lines:
       `of these, N are written as `obj%key``, `declared by: <type(s)>`, and a
       caveat that the OBJECT on each line is a local declaration this index
       does not resolve. When several types declare the same component name
       (`q` belongs to 7), the `declared by:` line names them all instead of
       picking one -- and `-- receivers:` / the `[qual%key]` tag appear when
       the receiver on the line distinguishes them (`weight_factor` is
       `wall_act_configs(j)%weight_factor` in one place and `this%weight_factor`
       on `type wall_action` in another -- two unrelated knobs, not eight sites
       of one).
       ⚠ 167 of 975 FIELD names are owned by more than one type (`components`
       holds 1,274 field rows plus 262 type-bound procedure bindings; the
       bindings are labelled `kind='binding'` and are NOT counted in either
       number), and the SITE COUNT above is the bare-name count: for `q` only 289 of 500
       rows are real `obj%q` (for `nsub`, 12 of 188). The `of these, N ...` line
       is the number to trust when you ask "where does this field really land".
       A final `★ ... WRITE this key as a string literal` block means some file
       EMITS this key into a namelist (`eqdsk2jorek.f90` writes
       `' grid_to_wall = .t.'`) -- a `use` row can never see that.
3b. jq.py path <key>
       -> the same question asked as a ROUTE instead of a site list:
          `set` (where the value is assigned / the preset default), `read`
          (consumer routines, compiled ones first, each with its gate), `calls`
          (what those consumers call, kept only when the call context mentions
          this key -- that is where the knob picks a branch), and `handed to`
          (subroutines that receive it as a dummy argument).
       `read` prints one line per (routine, GATE), not per routine: a routine
       whose five sites sit in `with_TiTe`, `NOT (with_TiTe)` and three
       threshold guards must not collapse into "5 site(s) when: with_TiTe" --
       a single-temperature run would read that as "the key needs TiTe", which
       is exactly backwards. `set` also prints the `[namelist read]` line(s).
       Two limits worth knowing before you trust it: for a grid key such as
       `grid_to_wall` there is no `set` line inside the reader's own routine --
       the value is written by `broadcast_phys` and by a preset default, so an
       empty `calls` section means "this key is read but never gates a call",
       not "the route is missing"; and the route is STATIC -- it proves the code
       path exists, never that a run took it.
       ⚠ Line numbers belong to THIS snapshot (`source/JOREK_sputoff_<sha>`),
       not to whatever branch the production binary was built from. Quote the
       snapshot SHA alongside any line number you hand to someone else.

4. jq.py knife <keyword>
       -> if you want to CHANGE the behaviour, not just find it: ranked
          entry points, best first (fan_in=1 means a single clean caller).
          A two-word query is an AND, not a fuzzy search: if no routine
          matches all words the tool says so and names the counts, rather
          than ranking 90 partial hits.
5. jq.py file <file>
       -> read the actual lines around each `at:`
```

`nml` and `use` also disagree in a harmless way: `nml` counts occurrences, `use`
counts in-scope sites after dummy arguments and import lines are filtered. Trust
`use` for "how much does this really affect". The two numbers are *not* meant to
be equal — they differ by exactly the rows `use` filtered out (`nml xcase` 428 vs
`use xcase` 427), which is the filter doing its job.

**`effective` answers a different question: is the knob wired into THIS build?**
`use` lists sites in every `models/modelNNN/` copy, and the Makefile compiles
one of them. `LIVE` = every live site is compiled; `INERT` = nothing compiled
reads it (setting it does nothing); `OTHER-BINARY ONLY` = compiled, but only
into a tool such as `jorek2_fast_camera`. Inert sites that are `[other MODEL
copy]` are normal, not a gap — the verdict says `LIVE (MODEL600)` and counts
them, rather than crying `PARTIAL` over code this build never compiles.

### B. "What does this routine do, and who calls it?"

```
1. jq.py find <name>     -> definition location + first doc sentence
                           (note: substring match, so `find boundary` is noisy)
2. jq.py who <name>      -> callers, each with TWO guards and a tier
                           (production / test / tool / model-copy):
                             `when:`  the enclosing `if (...)` conditions
                             `#if:`   the compile-time gate, e.g.
                                      `!IF(JOREK_MODEL == 180)` (= NOT compiled
                                      with 180). Without the second line a
                                      model-gated call looked identical to an
                                      unconditional one.
                           `external` functions (dlength, spwert, ...) are
                           called in EXPRESSIONS, not `call` statements, so
                           the `calls` table has no edge for them: `who` then
                           falls back to scanning for `name(` in live rows and
                           prints `N expression site(s)` instead of a bare 0.
3. jq.py call <name>     -> what IT calls
4. jq.py chain <a> <b>   -> shortest path, if you need to prove a connection.
                           If the answer crosses a block whose source comment
                           says "does not work", a `✔ A LIVE ROUTE ...` block
                           follows with the shortest path that avoids it.
5. jq.py file <file>     -> the lines
```

**A zero from `who` is not proof of dead code.** Type-bound calls are written
`obj%do(...)`, so the `calls` table holds a callee named `do`, not `do_jorek_timestep`.
`who` consults `type_bindings` for this; before that fix the main time loop reported
**0 callers** and looked unreachable.

★ **Two ways a `%binding` reaches a body, and `who` must tell them apart** (both fixed
2026-12-10 after a cold reader got a wrong answer):

1. **A type-bound binding on a concrete object** — `wall_act_groups(i)%do(sim)`. The
   receiver's declared type decides which `do` it is. ~19 types in this tree each declare
   a binding called `do`, so `who do_jorek_timestep` used to list `kinetic_main:306`
   (a `wall_act_group`) as a caller of the TIME LOOP. The index now records the receiver
   and its declared type (`tb_calls.recv` / `.obj_type`) and filters on it; each site is
   printed as `file:line in scope (receiver: type)`.
2. **A `deferred` binding** — `procedure(do_interface), deferred :: do`
   (`particles/mod_event.f90:28`). The implementation defines `do => do_jorek_timestep`
   for `jorek_timestep_action`, which EXTENDS `action`; the dispatch is
   `call this%do(sim)` (`mod_event.f90:496/498`) on a `class(action)` object. A concrete
   body reached this way has no direct caller at all, so `who` prints a
   `DEFERRED through type action :: do` block naming those sites. **This is the only
   honest path into `do_jorek_timestep`**: `kinetic_main` never calls it by name.

   ★ **`chain` follows deferred hops too** (fixed 2026-12-10). The `calls` table has
   no edge for a deferred dispatch, so `chain kinetic_main do_jorek_timestep` used to
   answer *"no path <= 6 hops"* — which reads as "the time loop is unreachable".
   It now resolves `<recv>%<bind>(...)` where the receiver's type declares `<bind>`
   deferred, and adds an edge to every subclass implementation, printed as
   `%do   DEFERRED dispatch`.
   ⚠ **BFS returns ONE shortest path, and that one is often misleading.** For the
   time loop the first hit was `kinetic_main.f90:117  when: if (restart) then`,
   which makes it look like the loop only runs on restart. `chain` therefore also
   lists the other paths of the same length with their own guards, and marks the
   unconditional ones as `(unconditional)`. **Read the `when:` before believing a
   hop** — a hop that exists is not a hop that runs.

### C. "I want to change behaviour X — where do I start?"

```
1. jq.py knife <keyword>  -> ranked candidates + the lines that DECIDE on the keyword
                              add --all to print the whole ranked list (default 18)
2. jq.py use <the key>    -> what else moves when you change it
3. jq.py dead             -> the 19 sites marked DOES NOT WORK / deprecated
                             (do not "fix" code inside one of these)
```

`knife` matches routine NAMES, so it cannot find a change that is a bare arithmetic
expression. For those, go to `jq.py use <variable>` and read the `at:` lines.

**If the keyword is a namelist KEY rather than a routine name** (`knife grid_to_wall`,
`knife regrid_from_wz`, ...) the verb says so and then answers the real question three
ways, because "make the grid reach the wall" is a switch, not a function:

```
  GATED BY grid_to_wall: call grid_double_xpoint_inside_wall   core/mod_flux_grid.f90:49  in flux_grid
     when: if (my_id == 0) then | ... | if (grid_to_wall) then | NOT ((xcase .eq. UPPER_XPOINT) ...
  DECIDES ON grid_to_wall -- 12 branch header(s):
       core/mod_flux_grid.f90:43   if (grid_to_wall) then
       ...
  CHEAPEST CUT: the default is set in preset_parameters (models/preset_parameters.f90:697)
     -- one line, no call site involved
  rank these by fan_in -- fan_in counts call sites of the BODY,
     so a high number here means "editing this body touches many callers",
     NOT "expensive to cut"
       fan_in=  1  elementary_matrix_build   matrix/construct_matrix_mod.f90:12  (1 site(s) reading grid_to_wall)
       fan_in=  2  flux_grid                 core/mod_flux_grid.f90:14  (3 site(s) reading grid_to_wall)
```

The first block is the seam — the call the switch turns on, with the same `when:` chain
`jq.py who` would print. The second is the list of routines that READ the key, ranked so
the least-called comes first. Pick a routine from the second list, then confirm the exact
line in the first.

★ **Why the ranking is sorted by "compiled first"** (fixed 2026-12-10). `fan_in=0` does
NOT mean "nobody calls it, so it's a clean seam". `models/` holds one copy of every module
per MODEL (model001 … model600) and only ONE is compiled, so the most common reason for a
zero `fan_in` in this tree is **that model is not built**. Before the fix, `knife
grid_to_wall` recommended `models/model001/mod_boundary_conditions.f90` first — a file that
(a) is not compiled and (b) does not contain the string `grid_to_wall` at all; its
"(21 site(s) reading grid_to_wall)" was the whole tree's count, credited to one file because
the query grouped by routine NAME and every model dir declares the same name. Grouping is
now by (routine, file), and rows from another model are tagged `[not compiled]`.

**Reading `jq.py use` correctly.** The site list is deliberately three-tiered:

| marker | kind | what it is |
|---|---|---|
| `D` | `default` | the value is SET here, in `models/preset_parameters.f90` — this is the answer to "what is the default and who decided it" |
| `=` | `assign` | some other code overwrites the key at run time |
| (blank) | `read` | a consumer, i.e. a place that will move when you change the key |

**Other markers you will see, and what they mean** — they are printed but were
once documented nowhere, which is its own kind of lie:

| marker | appears in | meaning |
|---|---|---|
| `[COMPILED]` | `who`/`find`/`file` | this copy is the one `build_files` says the active MODEL compiles |
| `[not compiled]` | `use`/`param` | a same-named copy from another `models/modelNNN/` — never built here, so it cannot reject anything; useful only as a diff reference |
| `[C]` | `nml` (after `meaning`, `default`) | **doc-source tier**, not a comment type: `A` = the same file AND the same scope (best), `B` = same file, another scope, `C` = fell back to `models/phys_module.f90` because the declaring file had no `!<` text. A `[C]` meaning is therefore the *canonical* description, not the local one — trust it, but read the physical declaration site separately |
| `[ARRAY BOUND]` | `param` | the constant is used as a dimension (`dimension(n_x)`), so changing it changes allocation, not just a branch |
| `[test]` / `[tool]` | `who` | call site lives in a test/utility tree rather than the production startup path |

Namlist **declaration** lines (`namelist /in1/ a, b, &` and its comma continuation
lines in `initialise_parameters.f90`) are NOT sites and are not counted: they used to
inflate `dPSI_open` to 41 sites, 10 of which were just the declaration.

Scope is judged by the `only:` list, not by "this file imports the module" — a file
that does `use phys_module, only: n_limiter, ...` cannot read `n_ext`. Sites in such
files are reported separately as shadowed locals, never counted.

---

### Global switches (every verb, parsed by the dispatcher)

Added 2026-12-11 for **agent callers** (the tool is consumed by LLM agents in
other sessions, not read by a human at a terminal). They are stripped from argv
before the verb sees its query, so `jq.py nml --compiled-only n_z` and
`jq.py nml n_z --compiled-only` are the same call.

| switch | effect | measured |
|---|---|---|
| `--compiled-only` | keep only rows whose file is in the ACTIVE MODEL's build — drops the other models' stale copies | `use neo` 96 → 26 sites, 24 → 10 routines; 6138 → 3656 chars |
| `--limit N` | per-scope row cap (default 14); `use` prints at most N rows per scope | `use neo --limit 2` → 2 rows/scope |
| `--json` | one JSON document on stdout instead of prose | 5 regression cases parse it |
| `--quiet-stamp` | suppress the `index: …` line (unchanged, for machine parsing) | — |

`--json` emits exactly one document per invocation — including when a verb
exits non-zero, because "not here" is a normal answer:

```json
{ "tool": "jq.py",
  "index": {"version": "...", "content_md5": "...", "built": "...",
            "files": "...", "call_sites": "...", "active_model": "..."},
  "verb": "use", "query": "tauIC",
  "flags": {"compiled_only": false, "limit": null},
  "exit": 0,
  "total": 794,
  "truncated": true,
  "rows": [ {"file": "models/model600/mod_elt_matrix_fft.f90", "line": 279, …} ],
  "text": ["…the same lines the text mode would print…"] }
```

`rows` is structured for **nml / use / path / find** (the four verbs other
sessions actually call). Every other verb answers through `text` only — that is
a declared limitation, not a silent one. `exit` mirrors the shell status, so a
wrapper that pipes through `jq` does not lose it.

**`total` / `truncated` — read them before counting rows.** `rows` is capped
**per scope** by `--limit` (default 14), and the cap used to be invisible in
JSON: `use tauIC --json` returned **99 rows for a key with 794 sites**, so an
agent that did `len(doc["rows"])` under-reported 8× with no way to notice
(2026-12-12 subagent audit). `total` is the uncapped match count; `truncated`
is `total > len(rows)`. When `total` is `null` the verb has no cap. Raise
`--limit` to get more rows — the count never lies about how many exist.

Progress notes (`loading index …`, and `took N s` when the first open is slow)
go to **stderr**; stdout stays parseable.

---

## 1. What tree this indexes

| | |
|---|---|
| Local copy | `K:\JOREK_code_data\source\JOREK_sputoff_02e54861` |
| Branch | `feature/sputtering_official_lyl` |
| Commit | `02e548613` (2026-12-10) |
| Remote | github `liuyiliang1/develop_lyl` |
| Fetched from | DLUT cluster `~/projects/gitee_JOREK/jorek_dlut` via `git archive` (no history) |

**Why this branch and not `feature/new_sputtering_lyl`** — measured, not assumed:
`git merge-base --is-ancestor 3e6cc8053 02e548613` ⇒ **true**. `new_sputtering_lyl`
(`3e6cc8053`, 2026-11-12) is an **ancestor** of `sputtering_official_lyl`
(`02e548613`, 2026-12-10), which also carries the official `develop` line
(`9b0a9ba3e`). So `sputtering_official` is the strict superset — indexing it covers
both. Also: `new_sputtering_lyl` is **not on github** (only on the gitee remote and
the cluster local branch), so "go through github" can only mean the official branch.

Scale: **758 Fortran files / 337,843 lines / 449 module declarations (326 distinct module names) / 3,252 procedures**
(756 free-form `.f90` + 2 fixed-form `.f`: `grids/grid_utils/RFT2.f`,
`plots/ppplib.f`; 2,663 subroutines + 589 functions; 96 programs, 371 interfaces (declaration rows; 90 and 287 distinct names)
and 181 derived-type declaration rows -- 175 distinct type names -- are indexed
separately). All counts in this file were re-read from
`db/jorek.db` on 2026-12-10 -- **if any number here disagrees with `jq.py build
--meta`, the DB wins** (the meta row is written by the builder itself).

---

## 2. Which file do I want to read?

Most questions start with "where does behaviour X live". Read in this order:

1. **`FACTS.md`** (same folder) — build stats and the 25 most-called
   procedures. 30 seconds, tells you the shape of the codebase.
2. **`jsonl/cards_modules.jsonl`** — one line per module: its doc, its members, and
   **how many files import it**. `phys_module` is imported by 408 files,
   `data_structure` by 392 — those two are the "types + globals" backbone you must
   know before anything else makes sense.
3. **`jsonl/cards_procs.jsonl`** — one line per procedure: `at` (file:line),
   `doc`, `calls` (resolved targets with their file:line), `called_by`,
   `copies` (other files defining the same name — see §5), `scope`.
   Sorted by fan-in, so the first lines are the load-bearing routines.
4. **`jsonl/cards_files.jsonl`** — one line per file: header doc, modules it
   declares, modules it imports, params/namelists it defines, `reach_depth`.
5. Only then open the actual `.f90` at the `at:` coordinates.

### Grep recipes (no sqlite client needed)

**First choice is `jq.py` — it already wraps every query below:**

```bash
python jq.py find  <name>          # every definition, with a model-duplicate warning
python jq.py who   <name>          # call sites grouped by calling file
python jq.py call  <name>          # resolved callees with file:line
python jq.py mod   <module>        # doc, members, importer count
python jq.py file  <substr>        # header doc, uses, defined procs
python jq.py chain <A> <B> [maxd]  # shortest resolved call path
python jq.py entry                 # 96 programs / executables
python jq.py hot   [n] [all]    # most-called, noise collapsed; a non-numeric
                                # argument filters by name (`hot interp`), and
                                # `all` keeps the tr_module/test wrappers
python jq.py nml   [keyword]       # namelist KEYS (not just groups)
python jq.py comp  [keyword]       # derived-type COMPONENTS (where the physics knobs live)
python jq.py param <keyword>       # `parameter` CONSTANTS -- integer/real/logical/
                                   #   character, not just integer (the `integer`
                                   #   ones are the majority: 1,312 of 2,392 rows;
                                   #   dimension limits are among them)
                                   #   prints [ARRAY BOUND] rows FIRST, then says whether
                                   #   anything ENFORCES the cap (usually: nothing does)
python jq.py build [substr]        # IS THIS FILE IN THE BINARY? (see §6.1)
python jq.py builddirs             # the DIRS list + basename collisions
python jq.py changed [keyword]     # files differing from github/develop
python jq.py search <text>         # FTS over all docs
python jq.py use   <name>          # every read/write site, with the `when:` gate
python jq.py effective <key>       # is this knob wired into THIS build? (LIVE/INERT)
python jq.py path  <key>           # the route: set -> read -> gated calls -> handed
python jq.py knife <keyword>       # where to CHANGE it: ranked entry points
```

Raw-JSONL fallbacks, when you want the whole record:

```bash
# What does this procedure call, and who calls it?
grep -m1 '"name": "initialise_equilibrium"' jsonl/cards_procs.jsonl | python -m json.tool

# Everything about one module
grep -m1 '"module": "mod_interp"' jsonl/cards_modules.jsonl

# Which files import module X  (the use-edge graph)
grep '"module": "mod_interp"' jsonl/edges_uses.jsonl

# All call edges that resolved INTO a given file
grep '"to": "grids/grid_utils/find_RZ.f90' jsonl/edges_calls.jsonl
```

### SQL recipes (if you have sqlite3)

```sql
-- 3-hop neighbourhood of one procedure.
-- NOTE: the second column is p.file (the target's file), not `tfile` -- that
-- column never existed, and quoting it made this recipe fail with
-- `no such column: tfile` for every reader who tried it.
WITH RECURSIVE nb(f,t,d) AS (
  SELECT c.caller_file, p.file, 1
    FROM calls c JOIN symbols p ON p.id=c.resolved_id
   WHERE lower(c.caller)='jorek2_main' AND c.line=505
  UNION ALL
  SELECT c.caller_file, p.file, d+1 FROM nb
    JOIN calls c ON c.caller_file=nb.t
    JOIN symbols p ON p.id=c.resolved_id WHERE d<3)
SELECT DISTINCT f,t,d FROM nb ORDER BY d;

-- every namelist group and the vars it reads
SELECT grp, file, line, vars FROM namelist_groups ORDER BY grp;

-- what `use`d modules does this file pull in
SELECT module, only_list FROM uses WHERE file='jorek2_main.f90';
```

---

## 3. The three chains you will actually need

These were traced from the index, and are the fastest way into the code. Line
numbers are the **call sites** in the caller.

### 3a. Startup — `jorek2_main.f90` (program `JOREK2`, L24–1378)

```
L246  jorek2help
L254  tr_meminit                     tools/tr_module.f90
L257  clck_init                      tools/mod_clock.f90
L278  initialise_and_broadcast_parameters   models/initialise_and_broadcast_parameters.f90
L317  vacuum_init                    vacuum/vacuum.f90
L320  init_live_data (+2,+3,+4)      communication/live_data{,2,3,4}.f90   (macroscopic_vars.dat writers)
L333  initialise_basis               elements/basis_at_gaussian.f90
L340  init_imp_adas                  models/mod_impurity.f90
L348  log_parameters                 models/mod_log_params.f90
L352  sanity_checks                  core/mod_startup_teardown.f90
L368  import_restart                 communication/mod_import_restart.f90
L458  ! --- Optional: Redo flux aligned grid (DOES NOT WORK CURRENTLY)
L459  if (regrid) then                      <-- dead block: only on restart+regrid
L463      grid_double_xpoint_inside_wall
L465      grid_double_xpoint
L468      grid_xpoint
L472      grid_flux_surface
L476  end if
L484  broadcast_phys                  communication/broadcast_phys.f90
L499  if_not_restart: if (.not. restart)
L504  #if JOREK_MODEL == 180
L505    initialise_equilibrium        models/model180/initialise_equilibrium.f90
L513  #else
L514  if_not_regrid_from_rz: if (.not. regrid_from_rz)
L518    initial_grid                  core/mod_initial_grid.f90:14
L528    get_vacuum_response           vacuum/vacuum_response.f90   (STARWALL coupling)
L541    plot_grid / L545 check_grid
L549    read_eqdsk_equil              models/equilibrium.f90:774  (NOT communication/)
L565  end if if_not_regrid_from_rz
L568  if (n_flux > 1) then
L570    flux_grid                     core/mod_flux_grid.f90:14
L587  boundary_from_grid              grids/mod_boundary.f90:25
```

**Key structural fact**: the grid is built **inside the main program at startup** —
but the four calls at L463/465/468/472 are **NOT** that path. They sit inside
`if (regrid)` (L459), which is nested in `if ( restart .and. (my_id == 0) )` (L480),
and L458 comments it `DOES NOT WORK CURRENTLY`. They only *rebuild* a grid on a
restart.

The startup path is:

1. `initial_grid` at **L518** — guarded by `if (.not. restart)` (L499) and
   `if (.not. regrid_from_rz)` (L514). This is the RZ/Bezier base grid, built on a
   cold start only. With `regrid_from_rz = .t.` this line is **skipped entirely**.
2. `flux_grid` at **L570** — guarded by `if (n_flux > 1)` (L568). This is the
   flux-surface-aligned grid, and it dispatches to `grid_double_xpoint*` /
   `grid_xpoint` / `grid_flux_surface` (see `core/mod_flux_grid.f90:45–72`).

There is no `jorek2_grid` executable in the tree. If you are asking "which routine
makes my grid", the answer is `core/mod_initial_grid.f90` for the base grid and
`core/mod_flux_grid.f90` for the flux-aligned one — the `grids/` routines are
*callees* of those two, not the entry.

### 3b. Per-step — where the time loop lives

The loop is in `jorek2_main.f90` after `boundary_from_grid`; the model-specific
physics hangs off `steps` / `calc_rhs*` / `sources` in `models/<model>/`.
Use this to find the model actually compiled:

```bash
jq.py build --meta        # -> active MODEL = model600 (551 compiled / 753 files)
```

⚠ **Do not** `grep Makefile.inc` — that file is **not in this checkout**. The
Makefile has `include Makefile.inc`, but the file itself is copied from
`Make.inc/Makefile.*.inc` or written by `util/config.sh` at configure time, so a
`grep: Makefile.inc: No such file` here is expected, not a broken tree. `jq.py
build --meta` reads the same information from the tree that *is* present and says
explicitly when it had to infer rather than read.


### 3c. Particles — `particles/kinetic_main.f90` (program `kinetic_main`, L14)

Separate executable, and **the model includes it as a library** — the same `models/`
and `elements/` tree is compiled in. `make` (default target) does **not** produce
`kinetic_main`; you must `make kinetic_main`.

---

## 4. Compile-time switches (they change what the parser sees)

`#ifdef` guards are recorded per symbol in the `guard` field. The five that actually
gate large regions, by occurrence — **definition: `#ifdef` lines only, whole tree**
(a symbol used inside a compound `#if defined(A) .and. defined(B)` is NOT counted
here; that is the other definition used in §6c, and the two must not be mixed):

| guard | occurrences | gates |
|---|---|---|
| `USE_FFTW` | 131 | FFT backend in `elements/mod_elt_matrix_fft.f90` |
| `WITH_TiTe` | 83 | separate Ti/Te transport |
| `fullmhd` | 67 | full-MHD vs reduced-MHD equation set |
| `WITH_Impurities` | 40 | `models/mod_impurity.f90` ADAS machinery |
| `USE_HDF5` | 40 | restart / export path |

`models/mod_settings.f90` holds the hard-coded `n_tor` / `n_period` / `n_plane`
values — those are **compile-time**, and a mismatch produces no error, just a
wrong-sized matrix (see the note in `FACTS.md` about MODEL vs the hub h5).

---

## 5. Traps — read before trusting any answer built from this index

1. **21 model directories, 203 per-model FILES.** `models/model001 … model750` is
   **21 directories** holding **257 files**; `build_files.model_required` is non-empty
   for **203** of them (the files that compile ONLY under their own model). 203 is a
   FILE count, never a directory count. Each model dir contains
   its own `setup`, `teardown`, `boundary_conditions`, `sources`,
   `element_matrix`, `initialise_parameters`, `element_matrix_fft`,
   `initial_conditions`, `boundary_matrix_open`, `my_fft`. Measured duplicate
   counts across `models/` (distinct defining files, `jq.py`-free count):
   `boundary_conditions` ×21, `boundary_matrix_open` ×21,
   `element_matrix` ×21, `element_matrix_fft` ×21, `initial_conditions` ×21,
   **`initialise_parameters` ×21**, `my_fft` ×20 (21 tree-wide -- the extra one is
   `particles/diagnostics/mod_coupled_projection.f90`), `init_live_data_model` ×17,
   `sources` ×17, `velocity` ×17, `boundary_matrix` ×10.
   Note `initialise_equilibrium` is **NOT** duplicated — only
   `models/model180/initialise_equilibrium.f90:5` defines it, and every other
   model uses it as-is. Do not assume every routine has 21 copies; check.
   ⇒ When you grep for `subroutine boundary_conditions` you get 21 answers and
   **only one is compiled**. Resolve the model first (`Makefile.inc` / `mod_settings.f90`),
   then read only `models/model<N>/`.
   The card field `copies` exists precisely to warn you about this.

2. **Caller attribution.** The index resolves calls *by scope*, honouring
   `use <mod>, only: ...` and generic `interface` blocks. Two bugs were found and
   fixed while building it, both of the same shape: **a declaration inside an
   anonymous `interface` block being mistaken for the current procedure**.
   `jorek2_main.f90` L124–142 declares `equilibrium` / `set_trap_sigterm` /
   `sigterm_called` this way. If `caller` ever looks empty or wrong, that is the
   class of bug to suspect first.

   ★ **Third bug, worse than the first two — fixed 2026-12-09.** Interface dispatch
   used to credit call counts to *the first candidate of each member name*, and 21
   model directories share those member names. Result: `interp_RZ_0` reported 408
   `called_by` while having **zero** resolved call sites, and `FACTS.md`'s top-25
   was 25 rows all reading 859. `symbols.called_by` is now recomputed as
   `COUNT(calls WHERE resolved_id=id)`, `symbols.fan_in` mirrors it, and a
   `name_calls` table holds the raw written-call count per name. **Never quote
   `called_by` for a generic interface; quote `name_calls`.**

   To read `name_calls` there is no verb for it — use SQL (the table is plain, with
   `name` and `n_calls`):

   ```sql
   SELECT name, n_calls FROM name_calls ORDER BY n_calls DESC LIMIT 25;
   -- one name:  SELECT n_calls FROM name_calls WHERE lower(name)='interp_rz';
   ```

   `jq.py hot` already ranks by this number, so for "what is called the most often"
   prefer `jq.py hot 25`; `name_calls` is what you reach for when you need the raw
   count for ONE specific name whose `symbols.called_by` you do not trust.


3. **Fake calls.** `RE_CALL` matches `call name(...)`. A bare `call` with a computed
   callee, or `call` inside a string, would be wrong — but the measured residue is
   small: 1,179 of 20,365 call sites (5.8%) stay unresolved, and most of those are
   intrinsic/external (`random_number`, `cpu_time`, `system_clock`,
   `get_command_argument`, `exit`, `system`, HDF5 `H5S*`) plus a handful of
   `only:`-restricted re-exports (e.g. `tr_allocate` is `public` in
   `tools/tr_module.f90` but a few files call it without importing it — that is a
   genuine property of the tree, not a parser fault).

   ★ **Type-bound calls — the fourth bug, fixed 2026-12-09.** Two separate mistakes:
   (a) `RE_CALL` matched only the OBJECT name, so `call puff_actions(i)%do(sim)`
   (`particles/kinetic_main.f90:321`) was recorded as a call to `puff_actions` — a
   variable — and resolved to nothing. The edge puffing → sputtering, i.e. the whole
   point of this tree, silently disappeared. (b) The first fix then resolved the
   BINDING name alone, and **19 different types declare a binding called `do`**
   (`do_wall_action`, `do_wall_act_group`, `do_particle_puffing`,
   `do_write_particle_diagnostics`, …), so `kinetic_main`'s three wall-action calls
   were confidently attributed to `do_particle_puffing` — a wrong edge, which is
   worse than a missing one because every chain downstream inherits it.
   Fix = resolve `(owning type, binding name)` together: `RE_CALL_TB` records the
   object, `var_t` maps the object to its declared `type(...)`, and the binding row
   carries `proc='%<type>'`. Result: 488 `type_bound` edges, and
   `jq.py chain kinetic_main calc_fluid_yield` now returns
   `kinetic_main:306 → mod_particle_wall_interaction:1011 → :1075 → :1648`.
   ⚠ Only objects **declared with `type(...)` in the same file** are resolved; a
   `%` reached through an argument is component access and must not match —
   `call MPI_PACK(part_group_configs(i)%wall_act_configs(j)%type, …)`
   (`communication/broadcast_phys.f90:981-985`) produced 64 phantom
   `wall_act_configs` callees before this guard.

   ⚠ **Known limit — re-export modules.** `particles/examples/ex1.f90` only does
   `use particle_tracer`, and `particle_tracer` re-exports `mod_event`, so the
   generic `with(...)` is unresolvable from that file (56 sites, all under
   `particles/examples/`). The index follows `use` one level, not re-export chains.

   ★ **The fifth bug in the same subsystem, fixed 2026-12-10 — the binding PARSER
   only saw 52 of 83 `procedure ::` lines.** `RE_PROC_DECL` allowed at most one
   parenthesised attribute and anchored on `$`, so `procedure, public :: initialize !< Initialize
   direction numbers` (`tools/mod_sobseq.f90:21`) matched neither the attribute list
   (attributes sit *between* `procedure` and `::`) nor the end (a `!<` doc comment
   follows the name). Consequence: `type_bindings` held 52 rows for 33 types, and
   `who initialize` could not see four of the five bindings that exist — while
   happily attributing the one it did see (`type_neutral_collision`) to all four
   same-named bodies, including the grid utility's. Fix = tolerate an arbitrary
   attribute run, and strip a trailing comment before matching.
   **Now 211 rows / 66 types, all 5 `initialize` bindings present and each body
   carries its own.** How to catch this class of defect: compare the table count
   against `grep -c 'procedure.*::' source/**/*.f90` (83 vs 52) — count first,
   read code second.

4. **`eqdsk2jorek` is in `communication/`, but `read_eqdsk_equil` is not.**
   The eqdsk *converter* is `communication/communication/eqdsk2jorek.f90:1`;
   the routine the main program calls at `jorek2_main.f90:549` is
   `models/equilibrium.f90:774`. Two different things with similar names — this
   cost me a wrong coordinate in an earlier draft. Verify with `jq.py find`.

5. **The physics knobs are components, not subroutines.** `weight_factor`,
   `diff_perp_alpha`, `supers_ratio_puff`, `nametag` are all fields of derived types
   in `models/phys_module.f90` (`type_wall_act_config:1073`, `type_puff_ctrl:1053`).
   `find` / `who` / `hot` index procedures only, so asking them about a knob returns
   **nothing** — and nothing reads exactly like "the parameter does not exist".
   Use `jq.py comp <keyword>`:
   ```
   python jq.py comp diff_perp_alpha
     type_wall_act_config%diff_perp_alpha
         real*8   @ models/phys_module.f90:1077   = 0.2d0  !< [2026-09-30] 朝壁垂直扩散返回的【幅度】
   ```
   Readings that matter when you audit a namelist against the source:
   `diff_perp_weight` (phys_module.f90:1080) is marked **★已弃用★** and does not
   enter the formula (kept only for old-namelist compatibility);
   `weight_factor` exists twice — `type_wall_act_config%weight_factor` (the namelist
   one, phys_module.f90:1076) and `wall_action%weight_factor` (the runtime one,
   `particles/mod_particle_wall_interaction.f90:129`, default `1.d0`).
   Components landed late: 1,536 component rows — 1,274 `field` + 262 type-bound
   procedure `binding` — across 175 types; 394 of the `field` rows are declared
   as arrays. Counts below are total rows per type, so bindings are included.
   The largest are `t_equil_state`(54), `type_strategic_points`(54),
   `t_starwall_response`(53), `type_PASTIX_SOLVER`(47), `type_PRECOND`(41),
   `wall_action`(41), `t_projection`(38).

5. **Two grids live in the restart file.** `open` and `close` are different meshes
   and the mesh is stored in `jorek_restart.h5`; the two must never be swapped.
   Wall-node counts: 2893 (open) / 2857 (close).

---

## 6. What this index does NOT contain

- No history (the tarball was made with `git archive`). Commit archaeology needs
  the cluster tree.
- No runtime behaviour, no physics validation, no units. It is a *structural* map.
- No Fortran `include` file expansion (`r3_info.h`, `fftw3.f03`) — those are C
  preprocessor includes, not Fortran text includes.
- The 54 files with `reach_depth = NULL` are **not** unreachable real code. Reachability
  now follows `use` edges **and** call edges, and for a call it also follows every
  file defining that name (because JOREK has 21 model copies of `initial_conditions`
  etc. and the compiled MODEL selects one). What is left in that set was checked
  individually:
  **entity `particles/tests`** + `elements/tests` + `grids/tests` +
  `communication/tests` + `core/tests` (the `fruit` unit-test fixtures),
  `particles/examples/`, and a small amount of genuine dead code —
  `models/model003|303|305|306|307|333|401|500|501|502/boundary_matrix.f90`
  (10 copies, `subroutine boundary_matrix(...)` defined but **never called anywhere
  in the tree**), `grids/grid_utils/high_resolution_wall.f90`,
  `elements/hermite_elements.f90`, and `sheets` under `models/corr_neg_include.f90`.
  Treat `reach_depth` as "distance from a `program`", never as a liveness test.

### 6.1 What is in the binary — and what is not (the `build_*` tables)

Reachability answers "can code reach this file"; it cannot answer "**is this file in
the binary**". Those two differ, and the gap is large: `models/` holds **21 model
directories** and `Makefile:136` compiles exactly **one** of them
(`DIRS += ... models/$(MODEL) ...`). For the build this workspace uses
(`MODEL=model600`), measured 2026-12-09:

| | count |
|---|---|
| Fortran sources on disk | 758 (756 `.f90` + 2 fixed-form `.f`) |
| in a `DIRS` search directory -> object goes into the binary | **551** |
| dead, only because of the selected model | **198** (of the 207 `model_required` files, all but model600's 9: the other 20 model dirs) |
| dead for another reason | 7 -- `util/` (5) and `particles/` (2) are not in `DIRS` |
| `models/model600` itself | 9 files / 8,688 lines |

Verify any single file with `python jq.py build <substr>`; the whole DIRS list with
`python jq.py builddirs`.

**Why the number is conditional, and how to change it.** `Makefile:12` does
`include Makefile.inc`, but **`Makefile.inc` is not in this checkout** -- it is copied
from one of 33 `Make.inc/Makefile.*.inc` fragments, or written by `util/config.sh`
(`sed -i` at line 52). The fragments disagree on MODEL:
`Makefile.linux.boost.mumps.fftw.hdf5.intel_oneapi.inc` -> model600,
`...szip.gnu11.inc` -> model600, `...gnu11.inc` / `Makefile.curie.inc` -> model500,
`Makefile.linux_gnu.inc` -> model303, `Makefile.poincare_linux_intel.inc` -> model302,
and the intel / marconi / hydra family -> model199.
So `build_meta.active_model` records the assumption used; rebuild for another model
with `python build/extract_build.py --model model600` (or `rebuild.ps1 -Model model600`).

⚠ The example above used to say `model601`. **There is no `model601` directory in
this tree** — models run `model001`, `002`, `003`, `004`, `180`, `183`, `199`,
`303`, `305`, `306`, `307`, `333`, `401`, `500`, `501`, `502`, **`600`**, `710`,
`711`, `712`, `750`. `model600` is what this workspace compiles (that is the
`MODEL = 600` in the active `Makefile.inc` fragment).

**One real build defect sits in this tree.** `Makefile:179` / `Makefile:248` key
object files by **basename only**, and `Makefile:182-187` *prints* duplicates but does
**not** fail the build. There is exactly one collision in the compiled set:

    particles/projection_functions/mod_radiation.f90  +  tools/mod_radiation.f90
    -> both declare `module mod_radiation`; both land in .obj/mod_radiation.f90.o

**Do not over-read `build_files.compiled`.** Preprocessor gates are a second,
independent death mechanism: **79 distinct symbols** appear in the preprocessor
conditions of the compiled directories (**80 tree-wide**), by occurrence in
`#ifdef` **or** `#if`/`#elif` (a compound `#if defined(A) .and. defined(B)` counts
once under **each** name, which is why these run higher than §4's `#ifdef`-only
counts): `STELLARATOR_MODEL` 86, `WITH_Impurities` 87, `WITH_TiTe` 83, `fullmhd` 76,
`USE_HDF5` 41, `_OPENMP` 39, `__GFORTRAN__` 33, `JECCD` 27, `UNIT_TESTS` 24.
The `guard` column only covers `#ifdef`-wrapped *declarations* (213 of 3,900 symbols,
1 of 449 modules) -- too thin to be joined to call sites. The `calls.macro` column is
the column to use instead: it records the `#if` stack at **every call site**
(3,740 of 20,919 rows sit under a gate, 577 of them inside a negated gate). A body
inside `#ifdef USE_HDF5` can still be compiled out while `build_files.compiled = 1`,
so the `build_*` tables are a necessary condition, not sufficient.

### 6.1b Thirty-nine parser bugs this index had (all fixed 2026-12-09 / 12-10 / 12-11)

An index is only worth what its parser catches, and a parser that silently skips a
construct still produces a plausible database -- the damage does not show up in row
counts. These were found by checking the DB against the raw source with an
independent implementation (`build/audit.py`, `build/probe_missing.py`), not by
inspecting the DB itself.

| # | construct | why it was invisible | what it hid |
|---|---|---|---|
| 1 | `function f(x) result(y)` with **no type prefix** (implicit real) | the type group was mandatory | 419 declarations in 122 files; `wall_actions_from_config` (`particles/mod_particle_wall_interaction.f90:552`) had no row at all |
| 2 | `integer pure function f(...)` -- attribute **before** the type | prefixes were hard-coded as `recursive? pure? elemental?` then type | `det_row_col` (`matrix/global_distributed_matrix.f90:29`) |
| 3 | `character(len=12) function f(...)` -- type with a **length specifier** | `character` was allowed only bare | `mode_to_str` (`vacuum/vacuum_response.f90:3161`), `real2str`, `step_range_string` |
| 4 | anything after `#ifndef` | `#ifndef` never pushed, so its `#endif` popped someone else's entry and the stack drifted for the rest of the file | 64 `#ifndef` in 28 files; `communication/mod_export_restart.f90:652` reported `IF+!WITH_TiTe` instead of `USE_HDF5+IF+!WITH_TiTe` |
| 5 | **expression-position call** `x = f(y)` | `RE_CALL` only matches `call NAME(...)` statements | the ONLY call site of `wall_actions_from_config` (`particles/kinetic_main.f90:210`), so `jq.py who` said **0 callers** while `call` (its outgoing edges) looked fine -- the two answers contradicted each other |
| 6 | array index read as a call (`f(i)`) | there was no local-declaration table, so `f(i)` and a function invocation were indistinguishable | fixing #5 without a veto invents edges: `f(1)` in `communication/eqdsk2jorek.f90:11` (`real*8,allocatable :: ... f(:) ...`); **19** array names collide with function names |
| 7 | fixed-form column-1 `C`/`*` comments | only `!` was stripped from lines | 14 phantom `f(...)` edges from header prose in `plots/ppplib.f`, plus 8 from `DIMENSION R(*),TH(*),F(NDIM,*)` at `:2591` (F77 declarations have no `::`) |
| 8 | **`use ... only:` import + its continuation lines counted as READS** | `namelist` groups got a `nml_block` guard; the identical `use` disease did not | 16 `mod_boundary_conditions.f90` copies listed the import as their only `grid_to_wall` row; one import statement produced two fake sites (the `:39` continuation line was a "read") |
| 9 | **word inside a string literal** counted as a use of that name | `strip_code` keeps literal contents on purpose (the doc reader needs them), and the word scan reused that text | 11,829 of 264,815 rows (4.5%) existed only inside `'...'`: `open(42, file='STOP_NOW')` made `stop_now` look consumed, format strings `'(A,I5,2A)'` invented `a`/`e`/`id` uses |
| 10 | **1–3 char derived-type component names** matched as bare words | `do` is a Fortran keyword, so `count_action%do` dragged in every `do i=1,n` loop | 9,594 rows for `do`, 13,785 for `i`, 6,858 for `v`, 5,016 for `x` -- `use do` looked like the busiest name in the tree. Short components now match only as `%field` |
| 11 | **`else` / `else if` branches not modelled in the gate walk** | walking upward recorded only the opener's condition; a branch marker changed nothing | the guards came out as the **inverse** of the truth. `define_extension_patch.f90:871` -- the one statement that makes a nonzero `n_ext_block` override the segment count -- was labelled `when: n_ext_block .le. n_seg_prev+2` and `inside if @861: .not. attached`; it actually runs under `.gt.` and `attached`. A reader checking "does my value take effect?" was sent to the wrong branch, twice |
| 12 | **library call that WRITES a key counted as a read** | assignments were detected only by a bare `name = ...`, so `MPI_UNPACK` was invisible as a write | `broadcast_phys.f90:1609` overwrites `n_ext_block` at run time (the only such write in the tree) yet sat in the consumer tier, and `use n_ext_block` said "1 assign, 8 read" instead of the truth "2 assign, 7 read" |
| 13 | **a consumer whose scope is a `program` silently dropped** | `knife` resolved each consumer through `symbols ... kind IN ('subroutine','function')` and `if not d: continue` | `jorek2_get_new_extension_patch_connections.f90:71` is a real reader inside a `program` and vanished. The totals still looked right because one genuine read was lost while a write was miscounted -- two errors cancelling, so nothing looked short |
| 14 | **`nml` cited a non-compiled copy, and the statement line instead of the token line** | `locs[0]` is file order (`model002` < `model600`), and `nml_vars.line` was the `namelist /in1/` line | `nml n_ext_block` pointed at `models/model002/...:21` -- a `[DEAD]` model -- while the live declaration is `model600:56`. Worse, the line was the statement start, 34 lines above the key |
| 15 | **`real*8 function` / `character*20 function` declarations were invisible** | `RE_FUNC` accepted `\w+` before `(` and a bare keyword before `function`, but the old-KIND spelling `real*8` stops both alternatives at the `*` | 71 declarations in this tree were never entered as routines. Because most of them sit AFTER `contains`, every call into them was dropped too: `ELM_build_variables` showed 3 out-edges instead of 38, `get_deriv_x` had no definition and `who` reported 0 call sites |
| 16 | **a site that IS an `else if (...) then` header reported the PREVIOUS branch's condition** | the gate walk starts one line ABOVE the site, so the site's own `elseif` was never read; the branch stack came back empty and `_resolve_branch` fell through to the opener's condition | 440 in-scope sites were given the condition of the branch they are the *alternative* to -- the truth inverted at the exact line an engineer edits. `core/mod_initial_grid.f90:52` (`n_radial > 0`) was labelled `when: ... RZ_grid_inside_wall`, telling the reader that changing `n_radial` has no effect on a wall grid. `couples with:` was computed from the same wrong text, so it named the wrong partner keys |
| 17 | **`%field` access treated as the key itself** | `var_uses` held only the bare name; the receiver written on the line was never stored | `weight_factor` looked like one knob with 8 sites, when it is `wall_act_configs(j)%weight_factor` (the yield albedo, 8 sites in `broadcast_phys` / `preset_parameters` / `mod_log_params`) **and** `this%weight_factor` on `type wall_action` (13 unrelated sites in `mod_particle_wall_interaction`). `var_uses.qual` now stores the receiver and `use` prints `-- receivers: ...` plus a `[qual%key]` tag per row |
| 18 | **a key WRITTEN into a namelist as a string literal was invisible** | every occurrence test needed a bare identifier; inside `'...'` the name is prose | `communication/eqdsk2jorek.f90:605/610/614` emit `' grid_to_wall = .t.'`, `' n_radial = 0'`, `' n_open = 15'` -- i.e. this tool FABRICATES a namelist with those keys pre-set. `use grid_to_wall` listed 22 read sites and never said so. `use` now ends with a `★ ... WRITE this key as a string literal` block, distinguished from ordinary log lines (`write(*,"(A)") 'n_radial= ', n_radial`) by inspecting the literal's own content |
| 19 | **`else if` branch reported its owner condition but not its EXCLUSIVITY** | `_resolve_branch` returned only the branch's own test | `core/mod_initial_grid.f90:52` said `when: n_radial > 0`, i.e. "this runs when you set n_radial" -- but it sits in the `else if` of `:48 RZ_grid_inside_wall`, so the two are mutually exclusive and a reader who sets `n_radial` while `RZ_grid_inside_wall=.t.` gets **no effect and no warning**. Now the guard is `NOT (base) .and. NOT (earlier branches) .and. (own test)`; a bare `else` gets every earlier branch negated. Chain mapping is `mk=[own, prev..., first]` over opener `C0`, and **`mk[0]` must never be negated** (that is the branch itself -- negating it is self-contradiction; an earlier attempt did exactly that and changed nothing) |
| 20 | **`who` on an `external` function counted only sites that happened to have a `var_uses` row** | `var_uses` is a KEY index (namelist keys + `params` constants), not a line index -- `extract_var_semantics_v2.py:160-181` builds `keys` from exactly those two sets | `si = spwert(...)` (`grids/grid_polar_bezier.f90:120`) produced NO `var_uses` row (its LHS is not a key), so `who spwert` listed **4 of its 5** expression sites and the missing one was silently absent -- the exact "answer disagrees with the source" failure this tool exists to prevent. Now the verb reads the **source files in full** (the file list still comes from the index as a cheap prefilter) and prints `(index gap: N site(s) ... found by reading the source, not the index)` |
| 21 | **a zero-result answer exited 0 and printed a heading with nothing under it** | `v_knife` returned normally from every path | `knife zzzznotathing` printed `0 routine(s) mention 'zzzznotathing'; ranked modification entry points:` and exited **0**, so a script or CI took "no seam to cut" as the answer. A refusal is now an explicit refusal (`no routine name or doc sentence matches ...`, plus what the word might have been -- key / constant / component / spelling), and both refusal paths `sys.exit(1)` |
| 22 | **`!<` / `!>` doc banners were not read at all** | `doc_block()` accepted only `!>`+`!!` and required a non-empty block; the `!<` style used throughout this tree and the banner placed *after* the signature were both skipped | **1,975 of 3,734 routines had an empty `doc`** (still 1,593 of 3,252 procedure rows after the fix), so `find flux_grid` answered `doc: (none -- this routine has no !> comment ...)` while `core/mod_flux_grid.f90:13` says `!< Create a grid from parameters n_flux, n_pol`. That is the first question the README promises to answer. Priority is now `!<`/`!` immediately above the signature, then a `!>`+`!!` banner, then a banner AFTER the signature; existing non-empty docs are never overwritten (`build/fix_doc_extraction.py`, 612 recovered) |
| 23 | **the `external ::` declaration list came from `locals_vars`, not from the source** | the index-side table happened to hold 3 of 5 rows and the code took that as the answer | `who spwert` said "declared `external` at A, B, C" while `D` and `E` existed (`grids/grid_xpoint_wall.f90:74`, `tools/mod_interp_splinear.f90:205`). Worse, two of the three it DID name (`grid_upper_xpoint_wall.f90:74`, `grid_xpoint_wall.f90:74`) declare it next to `root` and never evaluate it -- the list mixed "declares it" with "uses it" and got both wrong. Now the tree is read directly and a separate line reports *declaration only, no `NAME(` in that file* |
| 24 | **a continued `use ..., only:` list was cited at its statement line** | `uses.line` is where the statement STARTS | the name lives up to 5 lines lower: `models/model600/mod_boundary_conditions.f90:35 use phys_module, only: ... &` has `grid_to_wall` at **:39**. Telling a reader to open `:35` sends them to a line that does not contain the name. `_find_name_line()` now walks the `&` continuation and prints `(import only, no consumer; \`use\` starts at :35)` |
| 25 | **`knife` called a single-line `if (cond) stmt` a "branch header", and called a line a header when the word was only in the STATEMENT** | the test was `_BR.search(line)` over the whole line plus a `GROUP BY file,line` scan -- it never checked whether the keyword sat inside the tested condition, and never distinguished `if (...) then` from `if (...) action` | `knife eqdsk` printed exactly one "where behaviour changes": `grids/grid_utils/finish_grid.f90:614 if (RZ_grid_inside_wall .and. include_psi) deallocate(R_eqdsk, ...)` -- `eqdsk` appears ONLY in the deallocated names, the condition tests `RZ_grid_inside_wall`/`include_psi`, and it has no `then` so there is nothing to switch to. `_tested_cond()` now extracts the balanced condition and reports `is_block`; the `DECIDES ON` list drops single-line ifs into a separate `ALSO CONDITIONAL ... (a one-off action, not a switch)` block, and when no block tests the word at all the tool says so and names the condition variable to ask about instead |
| 26 | **a NAMED `if` construct (`if_not_restart: if (...) then`) was invisible to the gate walk** | `RE_IF` was anchored as `if\s*(...)` with `if` at column 0, so the `name:` label in front of the `if` made the whole block fail to match | every guard inside the two outermost blocks of `jorek2_main.f90` disappeared -- `:499 if_not_restart: if (.not. restart) then` and `:514 if_not_regrid_from_rz: if (.not. regrid_from_rz) then` contribute nothing, so `who initial_grid` printed **zero** `when:` clauses while `:518` is literally inside both, and `who flux_grid` lost the restart condition entirely. 21 named constructs exist in this tree; 895 calls sit inside them and only 209 had a context. `RE_IF` now accepts an optional `name:` prefix (the label is an ordinary identifier, so `my_loop: do` still does not match), and the fix has to be applied twice: `add_gates.py` for `var_uses.gate` **and** `fix_calls_ctx.py` for `calls.ctx` (105 rows changed). Live proof: `who initial_grid` now prints `when: if (.not. restart) then | if (.not. regrid_from_rz) then` plus `#else of JOREK_MODEL == 180` |

| 27 | **"the gate covers every verb" was false, and the banner said it** | the banner counted `CASES` and called them verbs | 41 cases / **19 verbs** / 19 covered / **0 never run** (`builddirs`, `call`, `comp`, `search`). A gate that never runs a verb cannot notice it breaking. Now the gate reads the verb table out of `jq.py` (`VERBS = {` brace-balance -- a hand-copied list is exactly how the count drifted), prints `M of N verbs covered`, names the untested ones, and the four missing cases were added (**41/41, 19 of 19**) |
| 28 | **`find` on a miss exited 0** | `_no_def()` returned `None` on every path, so "absent" and "here it is" looked identical to a script | `find zzzznotathing` printed one line and exited **0** while `nml`/`knife` exited 1. `_no_def()` now returns `True` only for a genuine miss -- the interface-member / external-decl / same-named-FILE branches return `False` because they DID answer -- and `main` does `if res is True: sys.exit(1)`. Measured: exact hit 0, file fallback 0 (`find jorek2_main`), miss 1. `effective` got the same rule for a key that is not in the tree at all |
| 29 | **`use` read its extra columns by HARD-CODED index, and printed a boolean as a receiver name** | `v_use` built `gcols` conditionally (`gate` / `qual` / `is_field`) but indexed with `row[9]` / `row[10]` literals | Two failures, both silent: (a) with `qual` absent, `i_qual` fell back to column 8 -- which later became `is_field` -- so the `[qual%key]` tag printed **`[1%rates]`**, a bool rendered where a receiver name belongs; (b) when `is_field` did arrive, `row[9]` pointed at the wrong column and the whole "declared by:" block never fired, which looked exactly like the feature had not been built. Indexes are now derived from `has_gate`/`has_qual`/`has_fld` (**`i_isfld = 5 + (3 if gate) + (1 if qual)`**), and every index is `None` when its column is absent |
| 30 | **two scripts that ALTER `var_uses` were missing from `rebuild.ps1`** | the pipeline header states the rule ("every column-adding step must run after the step that DROPs the table") but the list did not enforce it | `add_field_qual.py` (writes `var_uses.qual`, the receiver) and the new `add_scope_owner.py` (`is_field`/`field_owner`) were absent, so the first rebuild after adding them would have silently dropped both and `use` would stop naming owners with no error anywhere. Both are now wired as sub-steps **`10b/19`** and **`10c/19`** between `10 add_gates` and `11 scope_var_uses` (lettered rather than renumbered so numbers in old logs still point at the same script). `build/_q_pipeline_audit.py` derives the expected step set **from the scripts themselves** (scanning `build/*.py` for `CREATE/DROP/ALTER TABLE var_uses`) instead of a hand-copied list, and asserts each ALTERer runs after the recreator; current answer = 1 recreator, 6 ALTERers, 0 missing |
| 31 | **`--help` was missing a dispatchable verb, and `knife`'s list was silently truncated** | the verb table was hand-written (it dropped `effective`, the verb that answers "did my change do anything?"), and `v_knife` deduped by callee then hard-capped at 6 with no note | `--help` now prints `(20 verbs dispatchable, 20 listed above)` computed from `VERBS` + the docstring, so the two cannot drift. `knife` added `... N more callee(s) ..., and M extra site(s) ... \`jq.py use <key>\` lists every site`: `rz_grid_inside_wall` has 17 sites, printed 6, and dedupe-by-callee also hid the three `jorek2_main` restart+regrid sites behind their same-named twins |
| 32 | **the version stamp's md5 could never match the file** | `stamp_index.py` hashed `jorek.db`, **then** INSERTed `build_meta` into that same file, then closed it. A second defect hid behind the first: `index_md5` was computed *after* the INSERT loop, so it was never written at all — `jq.py` printed "⚠ INDEX IS NOT STAMPED" no matter how fresh the build was | measured: stamped `eda6c5d6a14f...`, actual `26408b73f0d8...`. A database cannot hold the md5 of the file containing it (self-reference), so the fix is a **content hash excluding `build_meta`** (`index_content_md5`, rows in fixed column order) plus `build/verify_stamp.py` to recompute it. `index_md5` is **removed** (a stale value is worse than none); the file hash now goes to the sidecar `db/jorek.db.md5`. Also cost one rebuild: `content_hash()` was first called after `db.close()` → `sqlite3.ProgrammingError: Cannot operate on a closed database` at step 17/19 |
| 33 | **component regex dropped ~90% of array declarations, so `declared by` was untrustworthy** | `COMP_RE`'s decl part was `[^:]*?`, which cannot match `dimension(:)` or `dimension(:,:)`, and it captured only the FIRST name | table had 1198 rows vs a true ~1536; `comp puff_ctrl` said "no component" though `particles/mod_particle_puffing.f90:36` declares it; `real*8 :: val_R, val_Z` (same file `:44`) lost `val_Z`. Since `declared by:` reads `components`, a second owner was invisible -- which is exactly the claim bug 34 is about. Now `DECL_RE` allows colons up to `::`, names split paren-aware, inline `!<` stripped before splitting (skipping that dropped 376 rows on the first attempt), and the dry-run asserts **LOST = 0** against the old table |
| 34 | **`field_owner` was one constant per name, so the "same name in several types" warning was dead code** | `add_scope_owner.py` wrote a joined owner string into every row of that name, and `v_use` tested `len(fieldowners) == 1` | measured: **0 of 844** field names had more than one owner string, so the warning never printed. `use q` (declared by 7 types) presented a flattened list as if there were one owner. `v_use` now queries `components` for the hosts and prints each `type name file:line` plus an explicit "SAME NAME IN N TYPES" line |
| 35 | **`use` blamed the out-of-scope remainder on "same-named locals" -- measurably false** | the note was hard-coded and printed unconditionally | for `n_tor`, `param` says 1751 lines and `use` says 1044; the 326-row gap holds `use mod_parameters, only: n_tor` import statements (`communication/live_data.f90:276`), names inside string literals (`communication/IMAS/jorek2_IDS.f90:249`), and real code (`communication/broadcast_nodes.f90:34-62`) -- none of them locals. The gap is now broken down (import / string / declaration / comment / unresolved code), and the output states that `param` and `use` count **different quantities** so they should not be compared |
| 36 | **`scope_var_uses.py` only looked one `use` hop, so transitive consumers were classified as locals** | `in_scope` matched the file's direct imports against the host module | Fortran `use` is transitive: `broadcast_nodes -> data_structure -> mod_parameters -> mod_settings` is how the compiled `n_tor` reaches the solver, and none of those appear in that file's own `use` list. Constants were also not treated as hosted at all (only `nml_vars` was consulted), so `n_tor` fell back to `phys_module` and lost 300+ real sites. Now the host map includes `params.scope`, and a BFS over the module graph decides reachability. Measured: `broadcast_nodes.f90:34/38/41/43` flipped `in_scope=0 -> 1` |

| 37 | **`strip_cont()` was defined and never called, and the shape of an array field was dropped** | `parse_decl` read `NAME_RE.group(3)` (the default value) but not `.group(2)` (the shape), and `parse_file` walked the raw lines instead of the joined ones | `real*8 :: Aspline(:,:)` was stored as a bare `real*8` -- an array field presented as a scalar, which is the worst kind of wrong for a code map. Measured before: 167 of ~228 array fields recognisable; after: 394. Also: a component whose declaration wrapped with `&` was dropped entirely, and every line number after it in that file drifted. First attempt at the join merged EVERY consecutive non-blank line (only 14 type bodies survived) because the loop tested `if buf:` instead of "does this line end with `&`" |
| 38 | **the regression gate ran two-argument verbs with ONE argument** | `for c in CASES: verb, arg = c[0], c[1]` | every `chain` case was a 3-tuple, so the second name was silently dropped, `chain` printed its own usage line, and the gate counted that as a passing case -- the verb with the most complex signature was the one never actually exercised. Now `c[1:]` is passed through, and a `USAGE_CASES` table pins exit 2 for malformed calls |
| 39 | **the FIRST key of every `namelist /grp/ ...` statement was dropped** | the statement line was re-split into continuation pieces and the piece preceding the first comma -- the one that holds the head key -- was never appended back, so only keys after a `&` or a later comma survived | measured on the 51 statements: 50 lost their head key and **24 key names vanished entirely** -- and they were the frequently-asked ones: `tstep` (`initialise_parameters.f90:22`), `nsub` (`jorek2vtk.f90:169`), `central_density`, `n_turns`, `n_pixels_hor`, `filename`, `no_zero`, `psi_theta`. The failure *looked* like knowledge, not absence: `nml nsub` answered `nsubstep_particles`, `nml tstep` answered `tstep_n` -- i.e. a near-miss spelling returned as if it were the only option. Fixed in `build/extract_nml_vars.py` by keeping the regex capture group `tail` (the text after `namelist /grp/`) as `pieces[start]` while continuations still read from their own physical lines; group count (51) and variable count (8040, 808 distinct names) are unchanged, so the fix added keys rather than rewriting rows |


**Exit codes are a contract.** `0` = answered (including a partial answer with a caveat), `1` = the thing you asked about is **not in this tree** (`find`/`nml`/`knife`/`effective`/`build` miss), `2` = a **usage error** (unknown verb, or a two-argument verb given one argument — a typo in a script must fail loudly, and "you called it wrong" must not look like "it does not exist"), `3` = **the index cannot decide** (the tables it needs are missing or stale, e.g. `build` before `extract_build.py` ran). A script must treat `3` as "rebuild, then ask again", never as "absent". Verbs that legitimately answer "nothing recorded" — `use` on a key with no sites, `hot` on an empty tree — exit 0 and say so in the text, because the absence is the answer. A CI step may rely on this.

The `macro` column used to collapse to the literal string `IF`, discarding the only information about
which build compiles that line. Now `#ifdef X` -> `X`, `#ifndef X` -> `!X`,
`#if <test>` -> `IF(<test>)`, and `#else`/`#elif` both flip the top of the stack.

**How bug 5 was fixed** (`RE_EXPRCALL` + the `locals_vars` table).
Calls are collected where they appear but accepted only after every file has been
parsed, because the acceptance test needs two whole-corpus facts: the name must be
a defined **function** (never a subroutine -- `sub` without `call` is illegal Fortran),
and the name must **not** be declared as an entity in that same file.
The veto is deliberately **per-file, not global**: `f` is an array in
`communication/eqdsk2jorek.f90` yet a genuine function in
`diagnostics/jorek2_SOLcurrent.f90:707`, and a global veto erased 23 real `f` calls
and all 37 `cross_product` calls. `locals_vars` (70,763 rows, 7,162 of them array
declarations) is the
table that makes this possible; it is separate from `params`, which holds only
`parameter` constants and therefore could never answer "is this name an array here?".
`public :: name` is an **attribute** statement using `::`, not a declaration --
treating it as one vetoed the very call site this bug was about.

**What stops these coming back.** Counts cannot catch them, so `build/postcheck.py`
asserts seven *named* procedures (one per declaration construct), plus three
**edges/shapes** that a count would miss: the `kinetic_main.f90:210` call row must
exist, `locals_vars` must be populated, and `plots/ppplib.f` must contribute **zero**
`f` edges. It also fails if `calls.macro` is empty.
`python jq.py find <name>` also no longer answers a bare "no definition": it
distinguishes a missing name from an `interface` member and from an anonymous
`interface` block's external `bind(C)` body (see §6.1c).
`build/regress_all.py` runs **45 verb×argument cases** covering **all 20 verbs**
(12-10 added the four that had zero coverage: `builddirs`, `call`, `comp`,
`search`). It fails on a traceback, empty output, or a `None`-shaped first line,
then runs `sync_readme_numbers.py --check` — the 12-10 fixes were each a "fixed A,
broke B" patch, and none of them showed up in the row counts.
⇒ Say "<N> cases / 20 verbs", never "<N> verbs": the case count is not a
capability count. The gate now reads the verb table out of `jq.py` and prints
`M of N verbs covered` plus any untested names, so the two cannot drift again.

**The lesson bugs 11–14 teach.** A tool that prints the *inverse* of a condition, or a
*silent* omission, is worse than one that prints nothing: the reader cannot tell
"no consumer" from "consumer filtered out", and a wrong branch reads exactly like a
right one. So the rule now is: every filter that can drop a row must say how many it
dropped, and every `else` must be resolved to the branch under which the line
actually runs. Bugs 11 and 13 are both that failure -- one in arithmetic (a negation
never taken), one in presentation (a `continue` with no message).

### 6.1c Why `find` can say "no source here" and still be right

Procedure declarations appear in three shapes that have no body in this tree, and
each needs a different next action from the reader:

| shape | where the name lives | what `find` answers |
|---|---|---|
| named interface (`interface foo ... end interface`) | `interfaces` table (`name`/`members`) | lists the interface(s) and their `file:line` |
| anonymous `interface` block + `function f() bind(C,...)` | nowhere in the DB, on purpose | scans the tree, reports `declared as an EXTERNAL function at <file>:<line>` |
| namelist key / module variable (`tauIC`) | `nml_vars` (declaration) + `var_uses` (default, consumers) | `BUT it IS a NAMELIST KEY (&in1)`, the ACTIVE MODEL's declaration line, and a pointer to `jq.py nml` — **exit 0** |
| genuinely absent / misspelt | nowhere | `no definition, and no interface declares it` — **exit 1** |

The middle case is why the index has 467 of the 470 function declarations in the
source: those 3 are `interface` members. 17 more names exist *only* as anonymous
`interface` bodies, and `build_index.py` skips the whole block deliberately -- the
`subroutine`/`function` lines inside it look exactly like bodies but are
declarations, and treating them as bodies silently mis-assigns the caller of every
following statement (this is what anonymised 600+ call rows in `jorek2_main.f90`
before it was handled).

<details><summary>older note, still true</summary>

The `guard` column being thin is not a bug to fix: it was never joined to call
sites. `calls.macro` supersedes it for that purpose and both are kept, because
`guard` answers "may this declaration exist at all" while `macro` answers "which
build compiles this line".

</details>



---

## 6b. What the index already answered (results worth keeping)

These came out of building the index and are facts, not guesses.

- **96 programs / executables.** `JOREK2` at `jorek2_main.f90:24`, `kinetic_main` at
  `particles/kinetic_main.f90:14`, plus `jorek2vtk`, `jorek2_target2vtkn`,
  `jorek2_poincare`, `find_axis3D`, `eqdsk` (at `communication/eqdsk2jorek.f90:1`),
  `process_hdf5_jorek`, `neo`, and a block of `particles/examples/ex1..ex9_jorek`.
- **111 indexed files differ from `github/develop`** — that is the actual sputtering/official
  feature delta. Includes all of `grids/grid_utils/` (`find_strategic_points.f90`
  1530 lines, `define_leg_grid.f90` 1360, `define_final_grid.f90` 1431),
  `grids/grid_xpoint_wall.f90` (2030) and `grid_xpoint.f90` (1576).
  ⇒ If you are asking "what did we change on top of official", this list is the answer.
  ⚠ Say **indexed** deliberately: `git diff --name-status github/develop` reports **211**
  paths (142 M / 64 A / 5 D), and only 111 of them are `.f90` files that reached this
  index. The other 100 are docs, deleted sources, and non-Fortran files — real changes
  that this index does not describe. `jq.py changed` answers "which indexed files
  changed"; use git when you need the whole delta.
- **The grid is built inside the main program**, but *not* at `jorek2_main.f90:463/465/468`
  — those are inside `if (regrid)` under `if (restart .and. my_id==0)`, and the line above
  them says `DOES NOT WORK CURRENTLY`. The startup path is
  **`initial_grid` at `:518`** (`core/mod_initial_grid.f90:14`, cold start only, skipped
  when `regrid_from_rz=.t.`) and **`flux_grid` at `:570`** (`core/mod_flux_grid.f90:14`,
  `if (n_flux > 1)`), which dispatch into `grids/`. There is no `jorek2_grid` executable.
- **`read_eqdsk_equil` is at `models/equilibrium.f90:774`, not in `communication/` or
  `diagnostics/`.** `boundary_from_grid` is `grids/mod_boundary.f90:25`.
  These two coordinates were wrong in an earlier draft of this file — the `find` verb
  is the authority, not prose.
- **`initialise_equilibrium` has exactly ONE definition**,
  `models/model180/initialise_equilibrium.f90:5`. It is *not* duplicated per model,
  unlike `initial_conditions` (×21) and `boundary_conditions` (×21).
- **Largest fan-in that is real structure** (written call sites from `name_calls`, test/memory noise excluded; a resolved-only count is quoted where it matters): `boundary_conditions_add_one_entry` (287, `models/mod_assembly.f90:23`),
  `cub1D` (233, `elements/cub1D.f90:1`), `add` (228,
  `diagnostics/new_diag/mod_expression.f90:358`), `HDF5_array1D_saving` (152) /
  `HDF5_array1D_reading` (128) (`diagnostics/hdf5_io_module.f90`), `my_fft` (125),
  `find_RZ` (114, `grids/grid_utils/find_RZ.f90:1`).
  **The generic interfaces are the most-called things in the tree, and they look
  empty in any per-symbol table** — that is not a bug, it is how Fortran works:
  `interp_RZ` (`elements/mod_interp.f90:29`) has **420 written call sites in 69 files**
  and 408 resolved to this INTERFACE row (0 to any member body), because calls are written against the generic name. Its three
  members (`interp_RZ_0/1/2` at `:1012/:1045/:1080`) each show 0. `interp`
  (`:21`) = 344 written sites, `tr_allocate` (`tools/tr_module.f90:17`) = 814,
  `assert_equals` (`tools/fruit/fruit.f90:357`) = 859.
  ⇒ **Rank by `name_calls` (written call sites) when the target is generic; rank by
  resolved `calls` when it is concrete.** `jq.py hot` reports both columns, and
  `jq.py who <generic>` prints the generic plus its members.
  ⚠ Two families are **pure noise** and are excluded everywhere: `tools/fruit/`
  unit-test assertions and `tools/tr_module.f90`'s `tr_allocate1d/2d/3d/4d_*` +
  `tr_deallocate*` wrappers.
- **Namelist keys are the practical control surface**: 784 distinct keys,
  `&in1` alone carries 7,788 declarations across the 21 model dirs. Query with
  `python jq.py nml <key>`; this is how you confirm a key name actually exists
  before hand-editing a namelist.

---

## 7. Rebuilding

**Use the script.** The pipeline has a hard ordering dependency that already bit me:
`build_index.py` *deletes and recreates* `jorek.db`, so any step that adds tables
(`extract_nml_vars.py`, `extract_components.py`) must run **after** it. Doing the
steps by hand let `nml_vars` vanish and `jq.py nml` crash with
`no such table: nml_vars` — while the earlier verbs still worked, so it looked fine.

```powershell
cd K:\JOREK_code_data
powershell -NoProfile -ExecutionPolicy Bypass -File .\rebuild.ps1
```

`rebuild.ps1` runs **19 steps in order**, then `build/postcheck.py`, which
asserts that every expected table exists **and is non-empty** and that all
five jsonl are non-empty. Two more checks run at the end of the same script:
`build/check_readme_prose.py` (the hand-written numbers in §0.A and §4 — the
ones `sync_readme_numbers.py` does **not** own — re-derived from the DB), and
`build/verify_goals.py` is the deeper check to run afterwards: it re-derives
each claimed capability from the DB and the source (array-field recount,
multi-owner count, gate shape, miss exits) and prints PASS/FAIL with the
measured number next to the claim.

`build/` holds only what the pipeline and this README name (30 scripts, plus
their sibling imports). Everything else — the one-off probes written to
answer a single question during a debug session (294 of them, in
`build/old_probes_<timestamp>/`, plus the current session's set in `tmp/`)
— stays out of `build/`, which is what makes "which of these runs on
rebuild?" answerable by looking. There is no aggregator script: an earlier
version of this README named `build/sweep_probes.py`, which was never
written. The live step list is `rebuild.ps1`.

| # | step | produces |
|---|---|---|
| 1 | `build_index.py` | `db/jorek.db` core tables + `jsonl/{files,symbols,calls,params,namelists,interfaces}.jsonl` |
| 2 | `extract_nml_vars.py` | `nml_vars` — 784 keys / 7,948 declarations |
| 3 | `extract_components.py` | `components` — 1,536 rows = 1,274 `field` + 262 `binding`, over 175 types (394 `field` rows are arrays) |
| 4 | `extract_build.py --model` | `build_files` / `build_dirs` (which files reach the binary) |
| 5 | `prefer_compiled_calls.py` | rewrites ambiguous `calls` to the copy the build actually compiles |
| 6 | `extract_typebind.py` | `type_bound` bindings (`resolve` step for `%method` calls) |
| 7 | `extract_var_semantics_v2.py` | `var_uses` + docs/defaults (this is the big one, ~198k rows) |
| 8 | `mark_dummies.py` | `var_uses.dummy_in` — same-named dummy arguments, so they are not read as namelist hits |
| 9 | `mark_noise.py` | import/string noise flags |
| 10 | `add_gates.py` | `var_uses.gate` + `gate_line` + `ancestor_gates` (enclosing-if stack) |
| 11 | `scope_var_uses.py` | `var_uses.in_scope` |
| 12 | `add_knife.py` | `knife` cut-point scoring |
| 13 | `export_cards.py` | `cards_*.jsonl`, `edges_*.jsonl`, `FACTS.md` |
| 14 | `clean_cards.py` | denoise passthrough over the cards |
| 15 | `classify_unreachable.py` | attribution report for the files with no entry path |
| 16 | `fix_build_meta.py` | meta fixups |
| 17 | `stamp_index.py` | `build_version` / `index_content_md5` — **must be last (just before the README sync)**, and the content hash must run while the connection is still open |
| 18 | `sync_readme_numbers.py` | rewrites the README numeric block **from** the stamp 17 wrote |
| 19 | `regress_all.py` | the 42-case regression gate (all 20 verbs) **plus** a `sync_readme_numbers.py --check` assertion |

Steps 17–19 are ordered by data dependency, not by taste: the stamp must be late
(it md5's the finished DB), the README sync reads `build_version` out of
`build_meta` so it must follow the stamp, and the gate checks both. Running
them in any other order makes a clean rebuild fail for a reason that has
nothing to do with the code.

Refreshing the source tree first (no history, from the cluster):

```bash
ssh -p <PORT> <user>@<cluster-host> \
  "cd ~/projects/gitee_JOREK/jorek_dlut && git archive feature/sputtering_official_lyl" \
  | tar -xz -C K:/JOREK_code_data/source/JOREK_sputoff_<commit>
```

`build/_sput_vs_develop.txt` is the `git diff --name-status` between the indexed
commit and `github/develop`; it feeds the `changed_vs_develop` column in
`cards_files.jsonl`. Pass it as the 4th argument to `build_index.py`.

⚠ `rebuild.ps1` is a **Windows PowerShell 5.1** script. Do not embed Python in it via
here-strings: PS 5.1 treats backslashes bash-style and mangles them, and the
post-check then dies with `SyntaxError` — which is indistinguishable from a broken
build. That is why `postcheck.py` is a separate file.

---

## 7b. Sputtering pipeline — the map you actually need

The feature this index was built for lives almost entirely in one module:
`particles/mod_particle_wall_interaction.f90` (23 procedures). Reading order for
"how does sputtering work here":

| line | procedure | role |
|---|---|---|
| :82 / :153 | `wall_action` / `wall_act_group` (types) | runtime wall-action records; `wall_action%weight_factor` default `1.d0` |
| :179 | `construct_wall_action` | builds from `type_wall_act_config` (the namelist type) |
| :897 | `load_eckstein_data` | reads the Eckstein sputter-yield tables |
| :935 | `do_wall_act_group` | driver over a group |
| :996 | `all_acts_in_group` | eligibility test |
| :1011 | `do_wall_action` | dispatch on `%type` (`self sputter` / `fluid sputter` / `other sputter` / `reflection` / `wall recomb`) |
| :1075 | `fluid2part_action` | fluid→kinetic sputtering |
| :1334 | `part2self_action` | kinetic→self sputtering |
| :1419 | `single_self_interaction` | one impact |
| :1648 | `calc_fluid_yield` | **yield formula**, `weight_factor` enters here |
| :1671 | `update_delta_t` | accumulates the fluid response of sputtering |
| :1797 | `setup_maxwellian_sput_table` | Maxwellian-averaged yield table |
| :2012 | `project_sputter_vars_on_edge` | projects sputtered flux back onto fluid edges — **the bridge from particles to the fluid solve** |
| :2244 | `sample_fluid_particle_energy` | energy of the born particle |
| :2319 / :2454 | `particle_projection_diagnostic` / `write_wall_project_vtk` | diagnostics |
| :2521–:2594 | `wrong_input`, `wrong_interaction_type`, `check_self_type`, `write_global_diag`, `reduce_global_diag` | guards + MPI reduction |

Only **one** call site in the whole tree matches `%sputter%`: `project_sputter_vars_on_edge`
at `particles/mod_particle_wall_interaction.f90:1661`. Everything else is reached
through `do_wall_action`'s `select case`, so a name-based search for "sputter"
under-reports badly — use `jq.py file mod_particle_wall_interaction` instead.


---

## 8. File inventory

| file | what it is |
|---|---|
| `jq.py` | **one query tool** — see §2; run `python jq.py --help` |
| `db/jorek.db` | SQLite: files, modules, symbols, interfaces, calls, uses, params, nml_vars, components, namelist_groups, globals, comments, changes, entries, docs_fts (FTS5) |
| `rebuild.ps1` | **one command to rebuild everything** — see §7 |
| `build/postcheck.py` | post-build assertions (table existence + row counts + jsonl non-empty) |
| `jsonl/cards_procs.jsonl` | one JSON line per subroutine/function **and** program — **start here** |
| `db/jorek.db` § `components` / `nml_vars` | derived-type component rows (`field` + `binding`) and namelist declarations, added by the two extract scripts |
| `jsonl/cards_modules.jsonl` | one line per module |
| `jsonl/cards_files.jsonl` | one line per file |
| `jsonl/edges_calls.jsonl` | resolved caller→callee edges |
| `jsonl/edges_uses.jsonl` | module dependency edges |
| `jsonl/symbols.jsonl`, `calls.jsonl`, `params.jsonl`, `namelists.jsonl`, `interfaces.jsonl`, `files.jsonl` | raw tables, for anything the cards do not cover |
| `FACTS.md` | build stats + most-called table + the parser bugs and their regression guards |
| `build/*.py` | `build_index.py` (parse) · `extract_build.py` (which files reach the binary) · `export_cards.py` (cards+graphs) · `clean_cards.py` (denoise) · `extract_nml_vars.py` (namelist keys) · `extract_components.py` (derived-type fields) · `classify_unreachable.py` · `postcheck.py` · `regress_all.py` (the 41-case / 19-verb gate) · `stamp_index.py` (version stamp) · `audit.py` (independent re-derivation) |
| `build/probe_*.py` | one-off probes kept as evidence for the numbers above — each prints what it measured; safe to re-run |

### Scale reference (measured, not estimated)

<!-- BEGIN SYNCED NUMBERS -->

★ **Every number below is generated from `db/jorek.db` by
`python build/sync_readme_numbers.py`.** Do not edit them by hand -- if a
count changes, re-run that script (`sync_readme_numbers.py --check` fails
when this block is out of date). Authority for the index
itself is the banner that `jq.py` prints: `index: v5-20261211-162010  65807995  built 2026-12-11 16:20:10  files=758 call_sites=20919`.

| | |
|---|---|
| Fortran files on disk | **758** |
| lines of Fortran | **337,843** = 337,817 newlines on disk + 26 files whose last line has no final LF |
| modules | 449 |
| procedures | **3,252** (2,663 subroutine + 589 function; `program`/96 and `interface`/371 are separate symbol kinds) |
| programs / interfaces / derived types | 96 / 371 / **181** declaration rows = **175** distinct names (6 names are declared twice, a production copy plus a per-model copy) |
| call sites | **20,919** → 15,421 resolved, 5,498 unresolved |
| call sites under a `#if` (of which negated) | 3,740 (577) |
| `var_uses` rows / in scope / under a gate | 231,354 / 126,077 / 43,637 |
| namelist declarations / distinct keys | **8,040** / 808 |
|   of which in `&in1` | 7,852 |
| `parameter` constants (all kinds) | **2,392** |
| derived-type components | **1,536** rows = 1,274 `field` + 262 `binding` (type-bound procedures), owned by **175** type names (154 of them declare fields; the other 21 carry only bindings) |
|   of which `field` rows declared as arrays (`dimension(...)`) | **394** |
| `use` statements | 6,583 |
| symbols with a doc sentence | 1,831 of 3,900 |
| symbols under an `#ifdef` guard | 213 |
| files reaching the compiled binary | **551** of 756 `.f90` files (the remaining 2 of 758 are fixed-format `.f` — `grids/grid_utils/RFT2.f`, `plots/ppplib.f` — and `extract_build.py` does not map them) |
| files differing from `github/develop` | 115 |
| entry programs / files reachable from one | 96 / 608 |
| files no entry can reach | 54 |
| `jsonl/cards_procs.jsonl` | 3,348 cards — one per subroutine/function **and** program |
| `jsonl/cards_modules.jsonl` | 449 module cards |
| `jsonl/cards_files.jsonl` | 758 file cards |
| `jsonl/edges_calls.jsonl` | 15,421 resolved caller→callee edges |
| `jsonl/edges_uses.jsonl` | 6,117 module dependency edges |

<!-- END SYNCED NUMBERS -->

