# JOREK source index — read this first

A pre-parsed map of the JOREK source tree, built so an LLM (or a human) can walk the
code **without reading 335k lines of Fortran**. Everything here is generated from the
actual tree, not hand-written from memory; if a number here disagrees with the source,
the source wins and this file is stale.

Last built: **2026-12-10** (`build_version` = `v4-20261210-034505`, see
`jq.py build --meta` for the live value). Refresh with **`.\rebuild.ps1`** (18
ordered steps -- 17 build stages then a version stamp, followed by
`build/postcheck.py`). Do not hand-run the build scripts in arbitrary order — see §7.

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
       the line (~24k sites have these). Read them bottom-up: a read inside
       `if (restart)` -> `if (ierr /= 0)` looks unconditional until you see
       the outer layer. A trailing `(out of scope: N occurrence(s)...)` block
       is NOT part of the count above -- it says what was filtered and why.
       If the name is a DERIVED-TYPE field, a `-- receivers: ...` line appears
       when the same field name belongs to two types (`weight_factor` is
       `wall_act_configs(j)%weight_factor` in one place and `this%weight_factor`
       on `type wall_action` in another -- two unrelated knobs, not eight sites
       of one). Each row carries a `[qual%key]` tag naming its receiver.
       A final `★ ... WRITE this key as a string literal` block means some file
       EMITS this key into a namelist (`eqdsk2jorek.f90` writes
       `' grid_to_wall = .t.'`) -- a `use` row can never see that.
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
`use` for "how much does this really affect"; both now report the same filtered
number, which was not true before 2026-12-09.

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
  DECIDES ON corner_block -- 4 branch header(s):
       grids/grid_utils/define_extension_patch.f90:581   if (corner_block(i_ext) .eq. 1) then
       grids/grid_utils/define_extension_patch.f90:1216  if (corner_block(i_ext) .eq. 1) then
  CHEAPEST CUT: the default is set in preset_parameters (models/preset_parameters.f90:765)
     -- one line, no call site involved
  rank these by fan_in -- fan_in counts call sites of the BODY,
     so a high number here means "editing this body touches many callers",
     NOT "expensive to cut"
       fan_in=  1  elementary_matrix_build   matrix/construct_matrix_mod.f90:12  (2 site(s) reading grid_to_wall)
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

Namlist **declaration** lines (`namelist /in1/ a, b, &` and its comma continuation
lines in `initialise_parameters.f90`) are NOT sites and are not counted: they used to
inflate `dPSI_open` to 41 sites, 10 of which were just the declaration.

Scope is judged by the `only:` list, not by "this file imports the module" — a file
that does `use phys_module, only: n_limiter, ...` cannot read `n_ext`. Sites in such
files are reported separately as shadowed locals, never counted.

---

## 1. What tree this indexes

| | |
|---|---|
| Local copy | `K:\JOREK_code_data\source\JOREK_sputoff_bc53cc561` |
| Branch | `feature/sputtering_official_lyl` |
| Commit | `bc53cc561` |
| Remote | github `liuyiliang1/develop_lyl` |
| Fetched from | DLUT cluster `~/projects/gitee_JOREK/jorek_dlut` via `git archive` (no history) |

**Why this branch and not `feature/new_sputtering_lyl`** — measured, not assumed:
`git merge-base --is-ancestor 3e6cc8053 bc53cc561` ⇒ **true**. `new_sputtering_lyl`
(`3e6cc8053`, 2026-11-12) is an **ancestor** of `sputtering_official_lyl`
(`bc53cc561`, 2026-12-07), which also carries the official `develop` line
(`9b0a9ba3e`). So `sputtering_official` is the strict superset — indexing it covers
both. Also: `new_sputtering_lyl` is **not on github** (only on the gitee remote and
the cluster local branch), so "go through github" can only mean the official branch.

Scale: **753 Fortran files / 334,604 lines / 448 modules / 3,192 procedures**
(2,608 subroutines + 588 functions; 96 programs, 331 interfaces and 111 derived
types are indexed separately). All counts in this file were re-read from
`db/jorek.db` on 2026-12-10 -- **if any number here disagrees with `jq.py build
--meta`, the DB wins** (the meta row is written by the builder itself).

---

## 2. Which file do I want to read?

Most questions start with "where does behaviour X live". Read in this order:

1. **`FACTS.md`** (this folder, one level up) — build stats and the 25 most-called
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
python jq.py param <keyword>       # `integer, parameter ::` CONSTANTS (dimension limits live here)
                                   #   prints [ARRAY BOUND] rows FIRST, then says whether
                                   #   anything ENFORCES the cap (usually: nothing does)
python jq.py build [substr]        # IS THIS FILE IN THE BINARY? (see §6.1)
python jq.py builddirs             # the DIRS list + basename collisions
python jq.py changed [keyword]     # files differing from github/develop
python jq.py search <text>         # FTS over all docs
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
gate large regions, by occurrence:

| guard | occurrences | gates |
|---|---|---|
| `USE_FFTW` | 131 | FFT backend in `elements/mod_elt_matrix_fft.f90` |
| `WITH_TiTe` | 83 | separate Ti/Te transport |
| `fullmhd` | 67 | full-MHD vs reduced-MHD equation set |
| `WITH_Impurities` | 40 | `models/mod_impurity.f90` ADAS machinery |
| `USE_HDF5` | 39 | restart / export path |

`models/mod_settings.f90` holds the hard-coded `n_tor` / `n_period` / `n_plane`
values — those are **compile-time**, and a mismatch produces no error, just a
wrong-sized matrix (see the note in `FACTS.md` about MODEL vs the hub h5).

---

## 5. Traps — read before trusting any answer built from this index

1. **203 model directories, not 21.** `models/model001 … model750` each contain
   their own `setup`, `teardown`, `boundary_conditions`, `sources`,
   `element_matrix`, `initialise_parameters`, `element_matrix_fft`,
   `initial_conditions`, `boundary_matrix_open`, `my_fft`. Measured duplicate
   counts across `models/`: `boundary_conditions` ×21, `boundary_matrix_open` ×21,
   `element_matrix` ×21, `element_matrix_fft` ×21, `initial_conditions` ×21,
   **`initialise_parameters` ×21**, `my_fft` ×20, `init_live_data_model` ×17,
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
   small: 1,101 of 18,212 call sites (6.0%) stay unresolved, and most of those are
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
   carries `proc='%<type>'`. Result: 388 `type_bound` edges, and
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
   Components landed late: 1,198 fields across 168 types. The largest are
   `t_equil_state`(54), `t_starwall_response`(53), `type_part_group_config`(32),
   `type_PASTIX_SOLVER`(32), `wall_action`(29), `type_strategic_points`(27).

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
- The 104 files with `reach_depth = NULL` are **not** unreachable real code. Reachability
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
| `.f90` on disk | 753 |
| in a `DIRS` search directory -> object goes into the binary | **551** |
| dead, only because of the selected model | **196** (every `models/modelNNN` except `model600`) |
| dead for another reason | 6 -- `util/` (4) and `particles/` (2) are not in `DIRS` |
| `models/model600` itself | 9 files / 7,492 lines |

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
independent death mechanism: 89 distinct `#if` symbols gate the compiled directories
(`STELLARATOR_MODEL` 85, `WITH_TiTe` 81, `fullmhd` 71, `USE_HDF5` 41,
`WITH_Impurities` 40, `_OPENMP` 39, `__GFORTRAN__` 33, `JECCD` 27, `UNIT_TESTS` 24).
The `guard` column only covers `#ifdef`-wrapped *declarations* (156 of 3,734 symbols,
0 of 448 modules) -- too thin to be joined to call sites. The `calls.macro` column is
the column to use instead: it records the `#if` stack at **every call site**
(3,216 of 20,365 rows sit under a gate, 577 of them inside a negated gate). A body
inside `#ifdef USE_HDF5` can still be compiled out while `build_files.compiled = 1`,
so the `build_*` tables are a necessary condition, not sufficient.

### 6.1b Twenty-five parser bugs this index had (all fixed 2026-12-09 / 12-10)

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
| 22 | **`!<` / `!>` doc banners were not read at all** | `doc_block()` accepted only `!>`+`!!` and required a non-empty block; the `!<` style used throughout this tree and the banner placed *after* the signature were both skipped | **1,975 of 3,734 routines had an empty `doc`**, so `find flux_grid` answered `doc: (none -- this routine has no !> comment ...)` while `core/mod_flux_grid.f90:13` says `!< Create a grid from parameters n_flux, n_pol`. That is the first question the README promises to answer. Priority is now `!<`/`!` immediately above the signature, then a `!>`+`!!` banner, then a banner AFTER the signature; existing non-empty docs are never overwritten (`build/fix_doc_extraction.py`, 612 recovered) |
| 23 | **the `external ::` declaration list came from `locals_vars`, not from the source** | the index-side table happened to hold 3 of 5 rows and the code took that as the answer | `who spwert` said "declared `external` at A, B, C" while `D` and `E` existed (`grids/grid_xpoint_wall.f90:74`, `tools/mod_interp_splinear.f90:205`). Worse, two of the three it DID name (`grid_upper_xpoint_wall.f90:74`, `grid_xpoint_wall.f90:74`) declare it next to `root` and never evaluate it -- the list mixed "declares it" with "uses it" and got both wrong. Now the tree is read directly and a separate line reports *declaration only, no `NAME(` in that file* |
| 24 | **a continued `use ..., only:` list was cited at its statement line** | `uses.line` is where the statement STARTS | the name lives up to 5 lines lower: `models/model600/mod_boundary_conditions.f90:35 use phys_module, only: ... &` has `grid_to_wall` at **:39**. Telling a reader to open `:35` sends them to a line that does not contain the name. `_find_name_line()` now walks the `&` continuation and prints `(import only, no consumer; \`use\` starts at :35)` |
| 25 | **`knife` called a single-line `if (cond) stmt` a "branch header", and called a line a header when the word was only in the STATEMENT** | the test was `_BR.search(line)` over the whole line plus a `GROUP BY file,line` scan -- it never checked whether the keyword sat inside the tested condition, and never distinguished `if (...) then` from `if (...) action` | `knife eqdsk` printed exactly one "where behaviour changes": `grids/grid_utils/finish_grid.f90:614 if (RZ_grid_inside_wall .and. include_psi) deallocate(R_eqdsk, ...)` -- `eqdsk` appears ONLY in the deallocated names, the condition tests `RZ_grid_inside_wall`/`include_psi`, and it has no `then` so there is nothing to switch to. `_tested_cond()` now extracts the balanced condition and reports `is_block`; the `DECIDES ON` list drops single-line ifs into a separate `ALSO CONDITIONAL ... (a one-off action, not a switch)` block, and when no block tests the word at all the tool says so and names the condition variable to ask about instead |

Bug 4 also changed what the index *said*: `#if A && B` and `#if JOREK_MODEL == 180`
used to collapse to the literal string `IF`, discarding the only information about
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
and all 37 `cross_product` calls. `locals_vars` (66,362 rows, 5,497 arrays) is the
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
`build/regress_all.py` runs 24 verb×argument combinations and fails on a traceback,
empty output, or a `None`-shaped first line -- the 12-10 fixes were each a "fixed A,
broke B" patch, and none of them showed up in the row counts.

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
| genuinely absent / misspelt | nowhere | `no definition, and no interface declares it` |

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
- **111 files differ from `github/develop`** — that is the actual sputtering/official
  feature delta. Includes all of `grids/grid_utils/` (`find_strategic_points.f90`
  1530 lines, `define_leg_grid.f90` 1360, `define_final_grid.f90` 1431),
  `grids/grid_xpoint_wall.f90` (2031) and `grid_xpoint.f90` (1577).
  ⇒ If you are asking "what did we change on top of official", this list is the answer.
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
- **Largest fan-in that is real structure** (counted from resolved `calls`, test/memory
  noise excluded): `boundary_conditions_add_one_entry` (287, `models/mod_assembly.f90:23`),
  `cub1D` (232, `elements/cub1D.f90:1`), `add` (228,
  `diagnostics/new_diag/mod_expression.f90:358`), `HDF5_array1D_saving` (152) /
  `HDF5_array1D_reading` (128) (`diagnostics/hdf5_io_module.f90`), `my_fft` (117),
  `find_RZ` (111, `grids/grid_utils/find_RZ.f90:1`).
  **The generic interfaces are the most-called things in the tree, and they look
  empty in any per-symbol table** — that is not a bug, it is how Fortran works:
  `interp_RZ` (`elements/mod_interp.f90:29`) has **420 written call sites in 69 files**
  and 0 resolved ones, because calls are written against the generic name. Its three
  members (`interp_RZ_0/1/2` at `:1012/:1045/:1080`) each show 0. `interp`
  (`:21`) = 304 sites, `tr_allocate` (`tools/tr_module.f90:17`) = 814,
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

`rebuild.ps1` runs **18 steps in order** (17 build stages, then a version stamp
that must be last because it md5's the finished DB), then `build/postcheck.py`,
which asserts that every expected table exists **and is non-empty** and that all
five jsonl are non-empty:

| # | step | produces |
|---|---|---|
| 1 | `build_index.py` | `db/jorek.db` core tables + `jsonl/{files,symbols,calls,params,namelists,interfaces}.jsonl` |
| 2 | `extract_nml_vars.py` | `nml_vars` — 784 keys / 7,948 declarations |
| 3 | `extract_components.py` | `components` — 1,198 derived-type fields / 168 types |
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
| 17 | `regress_all.py` | the 33-verb regression gate (must be green before you trust the DB) |
| 18 | `stamp_index.py` | `build_version` / `index_md5` — **must be last**, it hashes the closed DB |

Refreshing the source tree first (no history, from the cluster):

```bash
ssh -p 20022 liuyiliang@10.8.128.179 \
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
| `jsonl/cards_procs.jsonl` | **3,292** procedure cards — start here |
| `db/jorek.db` § `components` / `nml_vars` | 1,198 derived-type fields · 7,948 namelist declarations, added by the two extract scripts |
| `jsonl/cards_modules.jsonl` | 448 module cards |
| `jsonl/cards_files.jsonl` | 753 file cards |
| `jsonl/edges_calls.jsonl` | 15,306 resolved caller→callee edges |
| `jsonl/edges_uses.jsonl` | 6,102 module dependency edges |
| `jsonl/symbols.jsonl`, `calls.jsonl`, `params.jsonl`, `namelists.jsonl`, `interfaces.jsonl`, `files.jsonl` | raw tables, for anything the cards do not cover |
| `FACTS.md` | build stats + most-called table + the parser bugs and their regression guards |
| `build/*.py` | `build_index.py` (parse) · `extract_build.py` (which files reach the binary) · `export_cards.py` (cards+graphs) · `clean_cards.py` (denoise) · `extract_nml_vars.py` (namelist keys) · `extract_components.py` (derived-type fields) · `classify_unreachable.py` · `postcheck.py` · `regress_all.py` (the 33-verb gate) · `stamp_index.py` (version stamp) · `audit.py` (independent re-derivation) |
| `build/probe_*.py` | one-off probes kept as evidence for the numbers above — each prints what it measured; safe to re-run |

### Scale reference (measured, not estimated)

★ Re-read from `db/jorek.db` on **2026-12-10** (`python build/_q_counts.py`). An
earlier revision of this table was hand-copied and had drifted out of date
(751 files, 3,221 procedures, 13,370 edges) -- a reader could find this table
contradicting the `index:` banner printed by `jq.py` itself. **The banner and
`jq.py build --meta` are authoritative; this table is a convenience copy that
is regenerated with `python build/_q_counts.py`.**

| | |
|---|---|
| Fortran files on disk / in index | 751 / **753** |
| lines of Fortran | **334,604** |
| modules | 448 |
| procedures | **3,192** (2,608 subroutine + 588 function) |
| programs / interfaces / types | 96 / 331 / 111 |
| call sites | **20,365** → 15,306 resolved, 5,059 unresolved (includes external) |
| `var_uses` rows / in scope / gated | 198,105 / 107,938 / 44,961 |
| namelist declarations | **7,948** |
| `integer, parameter` constants | **2,347** |
| derived-type components | **1,198** |
| procedures with a doc sentence | **2,371** of 3,734 symbols |

| programs (executables) | 96 |
| files differing from `github/develop` | **111** |
| reachable / unreachable from an entry | 698 / 55 |

The 5,059 unresolved call sites are **not** parser failures: they are Fortran
intrinsics (`random_number`, `cpu_time`, `system_clock`, `get_command_argument`,
`exit`, `system`), HDF5/BLAS/MUMPS entry points, and ~10 call sites in files that
call a routine without importing its module (a real property of this tree).

<!-- BEGIN SYNCED NUMBERS -->

★ **Every number below is generated from `db/jorek.db` by
`python build/sync_readme_numbers.py`.** Do not edit them by hand -- if a
count changes, re-run that script (`sync_readme_numbers.py --check` fails
when this block is out of date). Authority for the index
itself is the banner that `jq.py` prints: `index: v4-20261210-034505  d6e0cef3  built 2026-12-10 03:45:05  files=753 call_sites=20365`.

| | |
|---|---|
| Fortran files on disk | **753** |
| lines of Fortran | **333,877** |
| modules | 448 |
| procedures | **3,196** (2,608 subroutine + 588 function; `program`/96 and `interface`/331 are separate symbol kinds) |
| programs / interfaces / derived types | 96 / 331 / 111 |
| call sites | **20,365** → 15,306 resolved, 5,059 unresolved |
| call sites under a `#if` (of which negated) | 3,216 (577) |
| `var_uses` rows / in scope / under a gate | 198,105 / 107,938 / 44,961 |
| namelist declarations / distinct keys | **7,948** / 784 |
|   of which in `&in1` | 7,788 |
| `integer, parameter` constants | **2,347** |
| derived-type components / types | 1,198 / 168 |
| `use` statements | 6,518 |
| symbols with a doc sentence | 2,371 of 3,734 |
| symbols under an `#ifdef` guard | 156 |
| files reaching the compiled binary | **551** of 751 |
| `jsonl/cards_procs.jsonl` | 3,292 procedure cards |
| `jsonl/cards_modules.jsonl` | 448 module cards |
| `jsonl/cards_files.jsonl` | 753 file cards |
| `jsonl/edges_calls.jsonl` | 15,306 resolved caller→callee edges |
| `jsonl/edges_uses.jsonl` | 6,102 module dependency edges |

<!-- END SYNCED NUMBERS -->
