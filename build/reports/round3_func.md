# Round 3 — "what is this function / who calls it / what's the path"

Tester role: an outside agent meeting this tree for the first time, allowed **only** `jq.py`
for answering, then required to check every answer against `source/` with `read`/`grep`.

- Tool: `C:\Users\dell\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe -X utf8 K:\JOREK_code_data\jq.py`
- Tree: `K:\JOREK_code_data\source\JOREK_sputoff_bc53cc561` (branch `feature/sputtering_official_lyl` @ `bc53cc561`)
- Read-only on `source/` and `jq.py`/`db/`/`jsonl/` except this file.

Verdict legend: **CORRECT** (answer matches source) · **MISLEADING** (facts individually true,
answer to the question wrong or traps the reader) · **MISSING** (right data exists but is not
delivered) · **WRONG** (contradicted by source).

Score: **CORRECT 2 / MISLEADING 4 / MISSING 1 / WRONG 0** (Q1, Q4, Q5, Q6, Q7, Q8 lose points;
Q2 and Q3 are clean).

---

## Q1: is `jorek2_main` the program entry, and what is the first layer it calls?

**Command**
```
jq.py find jorek2_main
jq.py call jorek2_main
```

**Tool said**
```
jorek2_main: no definition, and no interface declares it
jorek2_main: no definition
```
after re-asking with the program unit name:
```
jq.py find JOREK2   ->  program JOREK2   jorek2_main.f90:24   scope=JOREK2
jq.py call JOREK2   ->  == JOREK2  (jorek2_main.f90:24)
                          258 call sites, 215 resolved
     L213    init_expr             -> diagnostics/new_diag/mod_expression.f90:101
     L246    jorek2help            -> diagnostics/jorek2help.f90:21
     L278    initialise_and_broadcast_parameters -> models/...:2
     L518    initial_grid         -> core/mod_initial_grid.f90:14
     L570    flux_grid            -> core/mod_flux_grid.f90:14
```

**Checked in source** — `jorek2_main.f90:24` is literally `program JOREK2`; `:1378` is
`end program JOREK2`; a `Select-String` for `contains|subroutine|end program` finds only two
`subroutine` hits at `:125` `equilibrium(...)` and `:137` `set_trap_trampoline...` — both are
**anonymous `interface` block declarations**, not bodies (confirming README §6.1c). So the file
contains exactly one unit, the program, and `jorek2_main` is only the **filename**.
Yes it is the entry: `jq.py entry` prints it under `--- MAIN EXECUTABLES (make targets)`
together with `kinetic_main`.

**Verdict: MISLEADING**
The `find`/`call`/`who`/`chain` verbs all key on the **unit name**, and the user's question (and
every ordinary reading of the tree, where files are named after their contents) supplies the
**file basename**. The tool's reply is a flat dead end with no hint that the same object exists
under another name — even though `entry` and `jq.py file jorek2_main` both know the mapping
(`jq.py file` even prints `defines: JOREK2(:24)`).

**Missing** — a `find`/`call` miss on `X` should fall back to "`X` is a file; the unit it defines
is `Y` at `file:line`", which is one `SELECT` away from the `files` table's `defined_procs`
(that column already exists in `cards_files.jsonl`). Without it an outsider burns a turn and
may conclude the entry point is not indexed at all.

---

## Q2: what is `initial_grid`, and who calls it?

**Command**
```
jq.py find initial_grid
jq.py who  initial_grid
jq.py call initial_grid
```

**Tool said**
```
1 definition(s):
  subroutine  initial_grid   core/mod_initial_grid.f90:14   scope=mod_initial_grid
              doc: Create a grid from parameters n_R, n_Z, n_radial, n_pol

4 call site(s) name this routine (raw count, regardless of resolution)
   4 resolved call sites from 2 files  <- 1 production, 1 test, 0 tool
     jorek2_main.f90   (1) : JOREK2:518
         JOREK2:518 when: if (.not. restart) then | if(.not. regrid_from_rz) then
     particles/tests/mod_projection_helpers_test_tools.f90  [test]   (3) : ...

== initial_grid  (core/mod_initial_grid.f90:14)
   15 call sites, 11 resolved
     L46     define_boundary       -> grids/define_boundary.f90:1
     L50     grid_inside_wall      -> grids/grid_inside_wall.f90:2
     L54     grid_bezier_square_polar -> grids/grid_bezier_square_polar.f90:2
     L80     boundary_from_grid    -> grids/mod_boundary.f90:25
   unresolved (4): MPI_Abort, tr_debug_write
```

**Checked in source** — `core/mod_initial_grid.f90:13-14` carries the identical doc comment and
the body branches exactly as the callee list implies: `:46 call define_boundary()`, `:48
if ((n_R > 0) .and. (n_Z > 0) .and. RZ_grid_inside_wall)`, `:50 grid_inside_wall`, `:52
else if (... n_radial > 0)`, `:54 grid_bezier_square_polar`, `:57 grid_bezier_square`.
`jorek2_main.f90:499 if_not_restart: if (.not. restart) then`, `:504 #if JOREK_MODEL == 180`,
`:514 if_not_regrid_from_rz: if(.not. regrid_from_rz) then`, `:518 call initial_grid(...)` —
the quoted guard is exact, including the `#if`. Correctly separates 1 production caller from 3
test-fixture callers.

**Verdict: CORRECT**
Guard stack verbatim, production/test split, callee fan-out with real `:line`s, and the 4
unresolved names are honestly labelled instead of silently dropped.

---

## Q3: who calls `define_boundary`, and under what condition?

**Command**
```
jq.py find define_boundary
jq.py who  define_boundary
jq.py chain JOREK2 define_boundary
```

**Tool said**
```
1 definition(s):
  subroutine  Define_Boundary   grids/define_boundary.f90:1   scope=(file)
              doc: subroutine to define the spline coefficients for the shape of the plasma boundary ...

2 call site(s) name this routine
   2 resolved call sites from 2 files  <- 1 production, 1 test
     core/mod_initial_grid.f90   (1) : initial_grid:46
         initial_grid:46 when: if (my_id == 0) then
     particles/benchmarks/projection/projection_helpers.f90  [test]

path in 2 hop(s):
   initial_grid   jorek2_main.f90:518  ->  core/mod_initial_grid.f90:14
       when: if (.not. restart) then | if(.not. regrid_from_rz) then
       gate: !IF(JOREK_MODEL == 180)
   define_boundary   core/mod_initial_grid.f90:46  ->  grids/define_boundary.f90:1
       when: if (my_id == 0) then
```

**Checked in source** — tree-wide grep for `define_boundary` returns exactly **3** lines:
`grids/define_boundary.f90:1` (the definition), `core/mod_initial_grid.f90:46` (the call), and
`particles/benchmarks/projection/projection_helpers.f90:217` (the test call). So "1 production
caller" is a genuine property of the tree, not a parser miss. The three enclosing guards are
`jorek2_main.f90:499 if (.not. restart)`, `:514 if(.not. regrid_from_rz)`, `:504
#if JOREK_MODEL == 180` (negated), then `core/mod_initial_grid.f90:43 if (my_id == 0) then`.

**Verdict: CORRECT**
Best answer of the eight. The `when:` + `gate:` chain reproduces the full 4-level guard, and
`!IF(JOREK_MODEL == 180)` is the corrected `#if` form README §6.1b-4 describes. A newcomer can
answer "under what condition" verbatim from this output.

---

## Q4: call path `jorek2_main` → `find_RZ`; who is in between?

**Command**
```
jq.py chain jorek2_main find_RZ        # natural spelling
jq.py chain JOREK2 find_RZ             # after the Q1 lesson
jq.py chain initial_grid find_RZ
```

**Tool said**
```
jorek2_main: no definition

path in 1 hop(s):
   find_RZ   jorek2_main.f90:1278  ->  grids/grid_utils/find_RZ.f90:1
       when: if (my_id .eq. 0)  then | if ( write_ps ) then
```
and with a different start:
```
path in 3 hop(s):
   grid_patches_on_existing_grid  core/mod_initial_grid.f90:74 -> grids/grid_patches_on_existing_grid.f90:1
   finish_grid                    grids/grid_patches_on_existing_grid.f90:133 -> grids/grid_utils/finish_grid.f90:1
   find_RZ                        grids/grid_utils/finish_grid.f90:193 -> grids/grid_utils/find_RZ.f90:1
       when: if (include_psi) then
```

**Checked in source** — there is exactly **one** `call find_RZ` in `jorek2_main.f90`, at `:1278`,
and its guards are `:1201 if (my_id .eq. 0)  then`, `:1206 if ( write_ps ) then`, closing at
`:1343 endif !  write_ps`. The 1-hop answer is therefore **factually exact**. But it is a
**plotting block**: `:1206` also guards `plot_solution` / `:1237 nframe` / `:1245 lplot`
(the energies plot), and it only runs when `write_ps = .t.`. The path a physics user means when
asking "the path from the entry to find_RZ" is the startup grid path
(`jorek2_main:518 initial_grid → :74 grid_patches_on_existing_grid → finish_grid:193 → find_RZ`),
which the tool returns only if you happen to start from `initial_grid`.

**Verdict: MISLEADING**
`chain` picks the *shortest* path and stops. Because the shortest one is 1 hop and lives inside a
`write_ps` plotting branch, the answer silently presents a diagnostic detail as "the" call path,
while the structurally important 3-hop grid path stays invisible — and `chain` reports **no
alternates**, so the reader has no signal that a second path exists. It is also the only verb
among the eight that refuses both spellings (`jorek2_main` *and* would-be variants).

**Missing** — `chain` should (a) list all paths up to maxd, or at least print "N other paths
exist, shortest alternative: initial_grid → grid_patches_on_existing_grid → finish_grid →
find_RZ", and (b) say when a path is inside an output/plot gate, since a `write_ps`-only edge is
not the answer to "how does the program reach this".

---

## Q5: `grid_flux_surface` vs `grid_xpoint_wall` — same layer, alternatives?

**Command**
```
jq.py find grid_flux_surface
jq.py find grid_xpoint_wall
jq.py who  grid_flux_surface
jq.py who  grid_xpoint_wall
jq.py call flux_grid
```

**Tool said**
```
subroutine grid_flux_surface  grids/grid_flux_surface.f90:1  scope=(file)
    doc: subroutine calculates a new flux surface grid (adapted from HELENA20)
subroutine grid_xpoint_wall   grids/grid_xpoint_wall.f90:1    scope=(file)
    doc: subroutine defines a flux surface aligned finite element grid including a single x-point.
         Add shape of external wall, align to wall close to it.

grid_flux_surface: 3 resolved call sites from 3 files <- 2 production, 1 test
     core/mod_flux_grid.f90  (1) : flux_grid:72    when: if (my_id == 0) then | else-of: else
     jorek2_main.f90         (1) : JOREK2:472      when: ... if (regrid) then | else-of: else
grid_xpoint_wall: 1 resolved call site
     core/mod_flux_grid.f90  (1) : flux_grid:62    when: if (my_id == 0) then | if (xpoint) then
                                                        | else-of: else | else-of: else

== flux_grid
   L45 grid_upper_xpoint_wall   L49 grid_double_xpoint_inside_wall
   L52 grid_double_xpoint       L57 grid_xpoint
   L62 grid_xpoint_wall         L72 grid_flux_surface
```

**Checked in source** — `core/mod_flux_grid.f90:38-75` is the dispatch:
```
38  if (my_id == 0) then
40    if (xpoint)  then
42      if ( (xcase .ge. UPPER_XPOINT) .or. (grid_to_wall .and. (n_wall_blocks .gt. 0)) .or. RZ_grid_inside_wall ) then
43        if (grid_to_wall) then
44          if ( (xcase .eq. UPPER_XPOINT) .and. (n_wall_blocks .eq. 0) ) then
45            if(my_id == 0 ) call grid_upper_xpoint_wall(...)
49          call grid_double_xpoint_inside_wall(node_list, element_list)
52        call grid_double_xpoint(node_list, element_list)
56        if (.not. grid_to_wall) then
57          call grid_xpoint(...)
59        else
60  !!rks only for ITER wall for the moment
62          if(my_id == 0 ) call grid_xpoint_wall(...)
70    else ! (if xpoint)
72      call grid_flux_surface(xpoint,xcase, node_list, element_list, ...)
```
So the two are **siblings in the same `select`**: same caller (`flux_grid`), same `my_id == 0`
gate, and `grid_flux_surface` is literally the `xpoint == .false.` arm while `grid_xpoint_wall`
needs `xpoint == .true.` **and** `grid_to_wall == .true.`. That is the whole answer to "are they
alternatives" — and the tool does not say it.

**Verdict: MISLEADING**
Both doc strings are correct, but the mutual exclusion has to be reconstructed by hand. Worse,
the `when:` stacks shown are **wrong** as nesting descriptions:
`grid_flux_surface @ flux_grid:72` is rendered `if (my_id == 0) | else-of: else`, i.e. an `else`
with no visible owner, and the `if (xpoint)  then` at `:40` is dropped; `grid_xpoint_wall @ :62`
keeps `if (xpoint)` but drops the `if ((xcase .ge. UPPER_XPOINT) .or. ...)` level at `:42` and
the `if (grid_to_wall)`/`else` at `:43/:51`. Nested ifs are therefore unrecoverable from `who`.

**Missing** — (a) `who` must print the full `when:` stack (it truncates to ~2 levels and skips
intermediate ones); (b) the six `call flux_grid` targets at L45/49/52/57/62/72 are printed as a
flat list with **no branch structure**, so 6 mutually exclusive grid builders read like 6
sequential calls. A `call` verb that marked `if/else` arms (or an `alt` verb answering "which
routines are alternatives at the same site") would answer Q5 in one line.

---

## Q6: who calls `do_jorek_timestep`? (type-bound procedure)

**Command**
```
jq.py find do_jorek_timestep
jq.py who  do_jorek_timestep
jq.py chain kinetic_main do_jorek_timestep
jq.py chain JOREK2 do_jorek_timestep
jq.py mod  mod_jorek_timestepping
```

**Tool said**
```
subroutine do_jorek_timestep  core/mod_jorek_timestepping.f90:264  scope=mod_jorek_timestepping

== do_jorek_timestep
   0 call site(s) name this routine (raw count, regardless of resolution)
   reached through TYPE-BOUND binding(s):
     type jorek_timestep_action :: do => do_jorek_timestep   (core/mod_jorek_timestepping.f90:66)
   14 `%do(...)` call site(s), which the `calls` table
   cannot see (the callee there is just the binding name):
     particles/kinetic_main.f90:306  in kinetic_main
     particles/kinetic_main.f90:321  in kinetic_main
     particles/kinetic_main.f90:395  in kinetic_main
     particles/kinetic_main.f90:408  in kinetic_main
     particles/mod_event.f90:496  in run
     particles/mod_particle_wall_interaction.f90:1004  in all_acts_in_group
     particles/diagnostics/mod_neutral_density.f90:74  in get_neutral_density

chain kinetic_main do_jorek_timestep  ->  no path <= 6 hops
chain JOREK2       do_jorek_timestep  ->  no path <= 6 hops

mod_jorek_timestepping: imported by 2 files:
   particles/kinetic_main.f90
   particles/mod_particle_recomb.f90
```

**Checked in source**

The 14-site list is **wrong for this binding**. All four `%do` sites in `kinetic_main.f90` have
receivers of other types — verified declarations at `kinetic_main.f90:96-98`:
```
96  type(particle_puffing),        dimension(:), allocatable :: puff_actions
97  type(wall_act_group),           dimension(:), allocatable :: wall_act_groups
98  type(type_neutral_collision),   dimension(:), allocatable :: neutral_collisions
```
and `:75 type(projection) :: neutral_density_proj`. None is `jorek_timestep_action`.
Tree-wide grep for `%do(` returns exactly 17 sites, and `jorek_stepper%` appears only as
`%extra_event` in `particles/examples/*.f90_dep` — the object `jorek_stepper` is **never** used
with `%do` anywhere.

The real chain, from source:
```
kinetic_main.f90:76   type(jorek_timestep_action), target :: jorek_stepper
kinetic_main.f90:259  jorek_stepper = new_jorek_timestep_action(jorek_feedback%node_list)
kinetic_main.f90:262  jorek_stepper_event = new_event_ptr(jorek_stepper, start = sim%time)
kinetic_main.f90:426  call with(sim, jorek_stepper_event)
mod_event.f90:174     subroutine with_event_0D(sim, single_event)
mod_event.f90:177       call event_run(sim, single_event)
mod_event.f90:164       call ev%action%run(sim, ev)
mod_event.f90:73      type event -> procedure run_at ; mod_event.f90:458 subroutine run(this, sim, ev)
mod_event.f90:496       call this%do(sim, ev)          <-- polymorphic, class(action)
core/mod_jorek_timestepping.f90:24  type, extends(action) :: jorek_timestep_action
core/mod_jorek_timestepping.f90:66    procedure :: do => do_jorek_timestep
```
So there **is** a 5-edge path, and `chain ... -> no path <= 6 hops` is a false negative
(README §5's "fourth bug" fix claims `jq.py chain kinetic_main calc_fluid_yield` works, so the
graph parser is not blind in general — the failure is specific to going through the
`with`/`event_run`/`run` dispatcher). `chain JOREK2 do_jorek_timestep` returning nothing is
*correct and important*: grep for `mod_jorek_timestepping` over all `*.f90` finds importers only
`particles/kinetic_main.f90:28` and `particles/mod_particle_recomb.f90:16`, and
`jorek2_main.f90` never mentions it — so **JOREK2's own time loop does not use this stepper at
all**; it is kinetic-only machinery. That single load-bearing fact is never stated.

Also note `who do_jorek_timestep` opens with a clean, honest "0 call site(s) name this routine"
plus an explicit sentence about type-bound calls — this part is exactly the behaviour README §5
promises.

**Verdict: MISLEADING**
The zero is honest, but the follow-up list is a **confident wrong attribution** of 14 sites to a
binding they do not belong to (the receiver-type check that README says resolves
`(owning type, binding name)` jointly is not applied here), and `chain` then contradicts `who`
by finding no path at all. An outsider takes either the site list (wrong) or the "no path"
(wrong) as the answer.

**Missing** — `who` on a type-bound implementation must (a) drop `%do` sites whose declared
receiver type is a different type, and (b) show the *dispatch origin* instead: "14 nominal
`%do` sites exist, 4 in kinetic_main are `wall_act_group`/`particle_puffing`/`type_neutral_collision`
(not this binding); `class(action)` receivers at mod_event.f90:496/498 are the only possible
route, reached from kinetic_main.f90:426". And `chain` must traverse `with → event_run → run →
this%do` for polymorphic dispatch.

---

## Q7: what is in `mod_interp`, and who imports it?

**Command**
```
jq.py mod  mod_interp
jq.py use  mod_interp          # "who imports it" — does not mean that
grep '"module": "mod_interp"' jsonl/edges_uses.jsonl     # README's documented recipe
```

**Tool said**
```
mod_interp   elements/mod_interp.f90:2
  doc: Interpolation in the JOREK elements for values, deltas or x
  declares 28 symbols
    subroutine  interp_PRZ_0  (:48)  ... interp_RZ_0 (:1012) ...
    subroutine  sincosperiod_moivre  (:583)
    subroutine  sincosperiod_moivre  (:587)     <- same name twice
    subroutine  mode_moivre  (:662)
    subroutine  mode_moivre  (:666)             <- same name twice
  imported by 156 files:
    benchmarks/interp_PRZ_bench.f90  ... (15 shown) ... +141 more

jq.py use mod_interp  ->  no recorded use of 'mod_interp'
   (try `jq.py nml mod_interp` for a namelist key, or `jq.py find` for a routine)

edges_uses.jsonl rows for mod_interp: 227 rows / 156 distinct files
```

**Checked in source**

*Importer count is right.* 156 distinct `from` values in `edges_uses.jsonl`; a word-boundary grep
`^\s*use\s+mod_interp\s*(,|$|!)` finds 165 unique files, of which exactly **9** are
`particles/examples/*.f90_dep` files (dead `_dep` copies the index correctly excludes). An
earlier looser grep of mine returned 170 and looked like a 14-file gap — that was my own regex
matching `mod_interp_splinear` / `mod_interp_methods`, i.e. **the tool was right and the suspicious
human was wrong** (worth recording: this index's `use` edges are trustworthy here).

*"declares 28 symbols" is inflated and structurally incomplete.* `elements/mod_interp.f90:582-590`
and `:661-669` are `#ifdef UNIT_TESTS` / `#else` pairs defining **one** subroutine twice; the
member list prints them as separate rows (`sincosperiod_moivre` :583/:587,
`mode_moivre` :662/:666), so the "28" counts preprocessor alternatives — a reader concludes
there are overloads. And the 12 `public ::` generics that are the module's actual interface —
`:9 public :: interp`, `:10 interp_delta`, `:11-12 interp_0(/_delta)`, `:13 interp_RZ`,
`:14 interp_RZP`, `:15 interp_PRZ`, `:16 interp_PRZP`, `:17 interp_gvec`, `:18 sincosperiod_moivre,
mode_moivre`, `:19 interp_PRZ_combined`, plus interfaces at `:21/:25/:29/:33/:37/:41` — appear **not
at all** in `mod`'s member list. Those are precisely the names callers write: `jq.py who interp_RZ`
says "420 call site(s) name this routine", `interp` 304 (README §6b). So the one question a
newcomer asks ("what do I call from this module") is the one the verb omits.

The `use` verb is a different thing entirely: reading `jq.py` it queries the `var_uses` table
("where is this **variable** used") and its miss message suggests `nml`/`find`. `jq.py --help`
lists 13 verbs and does **not** list `use`, so the verb is undocumented and its name invites
exactly the Q7 reading.

**Verdict: MISLEADING**
Importer count correct (156), but the member inventory omits the interface a caller needs and
double-counts preprocessor alternates; the obvious verb for "who imports it" answers a
completely different question with a suggestion line that leads away from `edges_uses.jsonl`.

**Missing** — `mod` should split members into **public generics** (with their `module procedure`
lists, one line each: `interp_RZ -> interp_RZ_0/1/2`) and **concrete bodies**, collapse
`#ifdef`/`#else` duplicates into one row carrying both `at:` coordinates, and stop calling the
total "symbols". Also rename or document `use` (`grep '"module": ...' edges_uses.jsonl` is the
documented, working route for importers).

---

## Q8: is `kinetic_main` another executable entry, and how does it relate to `jorek2_main`?

**Command**
```
jq.py entry
jq.py find kinetic_main
jq.py call kinetic_main
jq.py who  kinetic_main
jq.py who  new_jorek_timestep_action
jq.py build kinetic_main
```

**Tool said**
```
96 programs: diagnostic=44  main=2  other=9  test=39  tool=2
  --- MAIN EXECUTABLES (make targets)
  JOREK2         jorek2_main.f90:24
  kinetic_main   particles/kinetic_main.f90:14

program kinetic_main  particles/kinetic_main.f90:14  scope=kinetic_main
   doc: > > To change to 3D recombination: ...

== kinetic_main  59 call sites, 54 resolved
  L117  with                  -> particles/mod_event.f90:79   [interface]
  L124  boundary_from_grid    -> grids/mod_boundary.f90:25
  L126  update_equil_state    -> models/equil_info.f90:116
  L140  allocate_particles_for_sim -> particles/mod_particle_allocation.f90:21
  L210  wall_actions_from_config   -> particles/mod_particle_wall_interaction.f90:552

jq.py who kinetic_main  ->  kinetic_main: no definition
jq.py build kinetic_main -> [COMPILED] particles/kinetic_main.f90  522 lines  (dir in DIRS)
```

**Checked in source** — `particles/kinetic_main.f90:14 program kinetic_main`, the same
`models/`/`grids/`/`elements/` entry points appear in its call list (`boundary_from_grid`,
`update_equil_state`, `broadcast_boundary`), matching `Makefile:127-175` where `DIRS +=`
contains both `.` (the main tree) and `particles` (`:140`). The relationship pieces exist
individually in the DB — `who new_jorek_timestep_action` → **1** site, `kinetic_main:259`;
`mod mod_jorek_timestepping` → imported by exactly `kinetic_main` + `mod_particle_recomb` —
i.e. the two executables share the whole physics/grid/element tree but have **independent time
loops**, and the kinetic one is the only user of the `jorek_timestep_action` stepper.

Checked the README claim while I was here: §3c states "`make` (default target) does **not**
produce `kinetic_main`; you must `make kinetic_main`". In this checkout `particles` **is** in
`DIRS` (`Makefile:140`), `Makefile:220` defines `all: $(basename $(notdir $(PROGRAM_SOURCES)))`,
and `PROGRAM_SOURCES` is populated only from generated `.dep` files — **none of which exist in
this archive** (my earlier `Get-ChildItem -Filter '*.dep'` found zero). So the README's claim
cannot be reproduced from what is shipped, while `jq.py build kinetic_main` says `[COMPILED] …
(dir in DIRS)`. Two different claims (belongs to the build set vs. is built by the default goal)
presented as one.

**Verdict: MISSING**
`entry` correctly identifies both as `main` targets and `find`/`call` answer the first half of
the question cleanly, but the *relationship* — the actual second half — is never delivered, and
`who kinetic_main` answers "no definition" instead of "it is a `program`; nothing calls it".

**Missing** — (a) `who`/`chain` should recognise program units and say "no callers by
construction (program unit)" plus "sibling executables: JOREK2"; (b) the "shared tree, separate
time loops, kinetic_main is the sole user of `new_jorek_timestep_action`" relation needs a
single `entry`-level or `mod`-level statement, or `who <program>` printing "defines/uses modules
also used by JOREK2"; (c) fix README §3c to separate "in `DIRS`" from "produced by the default
`all` goal", and note that `PROGRAM_SOURCES` is unavailable without generated `.dep` files.

---

# The five most important defects

Ordered by how badly they mislead a first-time agent, not by how hard they are to fix.

## D1 — A FILE name is a hard dead end (`find`/`call`/`who`/`chain`)

**Symptom** — answering with the file basename (the only name a newcomer has before they learn
Fortran unit names) returns a flat "no definition" and stops.
**Evidence**
```
$ jq.py find jorek2_main        -> jorek2_main: no definition, and no interface declares it
$ jq.py call jorek2_main        -> jorek2_main: no definition
$ jq.py chain jorek2_main find_RZ -> jorek2_main: no definition
$ jq.py who kinetic_main        -> kinetic_main: no definition
$ jq.py find jorek2_main.f90    -> jorek2_main.f90: no definition, and no interface declares it
```
while `jq.py file jorek2_main` prints `defines: JOREK2(:24)` and `jq.py entry` prints
`JOREK2  jorek2_main.f90:24`. Only `jq.py find JOREK2` / `call JOREK2` work.
**Cost** — hits Q1, Q4, Q8; the user's three questions were *all* phrased with file names.
**Fix** — on a miss, look the text up in the `files` table (`path` basename **and**
`defined_procs`), then print: "`jorek2_main` is a FILE, not a unit; it defines `program JOREK2`
at `jorek2_main.f90:24` — retry as `find JOREK2`". Same fallback for `who`/`call`/`chain`
(re-enter with the resolved name). Also make `find X.f90` strip the extension.

## D2 — Type-bound `who` attributes `%do` sites to the wrong binding, and `chain` denies the path

**Symptom** — for a polymorphic implementation the verb prints an honest "0 call sites", then
lists 14 `%do(...)` sites that belong to *other* types, and the graph verb reports no path at all.
**Evidence**
```
$ jq.py who do_jorek_timestep
   0 call site(s) name this routine
   reached through TYPE-BOUND binding(s):
     type jorek_timestep_action :: do => do_jorek_timestep
   14 `%do(...)` call site(s) ...
     particles/kinetic_main.f90:306 / :321 / :395 / :408
$ jq.py chain kinetic_main do_jorek_timestep  -> no path <= 6 hops
```
Source proof that the 14 sites are not this binding — `particles/kinetic_main.f90:96-98`:
```
96  type(particle_puffing),        dimension(:), allocatable :: puff_actions
97  type(wall_act_group),           dimension(:), allocatable :: wall_act_groups
98  type(type_neutral_collision),   dimension(:), allocatable :: neutral_collisions
```
`jorek_stepper` (declared `type(jorek_timestep_action)` at `kinetic_main.f90:76`) is never used
with `%do`; tree-wide `%do(` = 17 sites, none on a `jorek_timestep_action` object. The real
route is `kinetic_main.f90:426 call with(sim, jorek_stepper_event)` → `mod_event.f90:177`
`event_run` → `:164 ev%action%run` → `:458 run` → `:496/498 this%do(sim,ev)`.
**Cost** — Q6 loses both halves: the site list is wrong and the "no path" contradicts the truth.
This is exactly the failure class README §5-2/§5-3 says was fixed ("19 different types declare a
binding called `do` … a wrong edge, which is worse than a missing one").
**Fix** — apply the `(owning type, binding name)` joint test in `who` too (it is only applied
when *resolving calls*, not when *listing a binding's sites*): filter `%do` rows by the declared
type of the object in `var_t`/`locals_vars`, and when the receiver is `class(action)` say so
("possible targets: N `do` bindings") instead of asserting one. Make `chain` traverse
`with → event_run → run → this%do` for deferred bindings.

## D3 — `chain` returns one shortest path, so "the path" can be a plotting-only branch

**Symptom** — the single answer to "path from entry to X" is whichever path has fewest edges,
with no indication that a structurally more important path exists.
**Evidence**
```
$ jq.py chain JOREK2 find_RZ
path in 1 hop(s):
   find_RZ  jorek2_main.f90:1278 -> grids/grid_utils/find_RZ.f90:1
       when: if (my_id .eq. 0)  then | if ( write_ps ) then
```
and the path that matters for grid building is only reachable by guessing another start:
```
$ jq.py chain initial_grid find_RZ
   grid_patches_on_existing_grid  core/mod_initial_grid.f90:74
   finish_grid                    grids/grid_patches_on_existing_grid.f90:133
   find_RZ                        grids/grid_utils/finish_grid.f90:193
```
`jorek2_main.f90:1206 if ( write_ps ) then` … `:1343 endif !  write_ps` encloses `plot_solution`
and the `lplot`/`nframe` energies block — a diagnostic branch, not the startup path (that is
`jorek2_main.f90:518 initial_grid`).
**Cost** — Q4 reads as "find_RZ is called directly by the entry, when plotting", which is the
opposite of the useful answer.
**Fix** — print all simple paths up to `maxd` with hop counts ("1 hop: …(write_ps plot only);
3 hops: initial_grid → grid_patches_on_existing_grid → finish_grid → find_RZ"), or at least
"2 paths found; shortest shown; alternate via initial_grid (3 hops)". Mark edges that sit under
an output/plot `#if` or an `if (write_ps)`/`if (bench_without_plot)` gate.

## D4 — `who`'s `when:` guard stack drops nesting levels, so `if/else` arms look identical

**Symptom** — the guard stack is truncated to ~2 entries and intermediate `if`s are silently
skipped; an `else` can be printed with no visible owner.
**Evidence**
```
$ jq.py who grid_flux_surface
     flux_grid:72  when: if (my_id == 0) then | else-of: else
```
Source at `core/mod_flux_grid.f90:38-72` is three levels deep:
```
38  if (my_id == 0) then
40    if (xpoint)  then
...
70    else ! (if xpoint)
72      call grid_flux_surface(...)
```
The `if (xpoint)` level — the one that makes `grid_flux_surface` the `xpoint == .false.` arm —
is missing, so the printed `else-of: else` is unattributable. At `:62` the stack keeps
`if (xpoint)` but drops `if ((xcase .ge. UPPER_XPOINT) .or. …)` (`:42`) and the
`if (grid_to_wall)`/`else` pair (`:43/:51`) that is the real reason `grid_xpoint_wall` is
unreachable in an ordinary run (`:60 !!rks only for ITER wall for the moment`).
**Cost** — Q5 ("are they alternatives?") is *only* answerable from the guard structure, which is
precisely what this verb garbles. Contrast: `chain` prints the full stack correctly
(`if (.not. restart) | if(.not. regrid_from_rz) | gate: !IF(JOREK_MODEL == 180)` in Q3) — so the
two verbs disagree about what a guard stack is.
**Fix** — reuse `chain`'s stack builder in `who` (emit every enclosing `if`/`else`/`#if` level
with a 1-based depth marker), and render `#else`-of as `else-of: <owning condition>` using the
same `:40` text that `mod_flux_grid` prints.

## D5 — `mod` omits the public generics and double-counts `#ifdef` alternates; `use` is a different verb

**Symptom** — a module card answers "what is inside" with concrete bodies only, so the names
callers actually write are absent, and preprocessor `#ifdef`/`#else` twins are counted as
separate members. The verb named `use` answers a different question and is undocumented.
**Evidence**
```
$ jq.py mod mod_interp
  declares 28 symbols
    subroutine  sincosperiod_moivre  (:583)
    subroutine  sincosperiod_moivre  (:587)        <- same name, #ifdef twins
    subroutine  mode_moivre  (:662)
    subroutine  mode_moivre  (:666)               <- same
  imported by 156 files:  (15 listed, +141 more)
```
Source `elements/mod_interp.f90:9-19` declares **12** public generics
(`interp`, `interp_delta`, `interp_0`, `interp_0_delta`, `interp_RZ`, `interp_RZP`, `interp_PRZ`,
`interp_PRZP`, `interp_gvec`, `interp_PRZ_combined`, `sincosperiod_moivre`, `mode_moivre`) and
`:21/:25/:29/:33/:37/:41` give their `module procedure` lists — none of these 12 appears in the
card, yet `jq.py who interp_RZ` reports "420 call site(s)". The twins come from
`:582-590 #ifdef UNIT_TESTS / #else` and `:661-669` — one subroutine each, two coordinates.
```
$ jq.py use mod_interp  ->  no recorded use of 'mod_interp'
     (try `jq.py nml mod_interp` for a namelist key, or `jq.py find` for a routine)
```
`jq.py`'s `use` handler queries `var_uses` ("where is variable X used"); `--help` lists 13 verbs
and not this one. The working route for importers is README's
`grep '"module": "mod_interp"' jsonl/edges_uses.jsonl` (227 rows, **156** distinct files — the
count in the card is right; only the presentation and the missing generics are wrong).
**Cost** — Q7's first half ("what's in mod_interp") is answered with the wrong inventory, and
the natural verb for its second half actively points elsewhere.
**Fix** — in `mod`, split the member list into `PUBLIC GENERICS (12)` with
`interp_RZ -> interp_RZ_0/1/2` lines and `CONCRETE BODIES`, collapse `#ifdef`/`#else` pairs into
one row listing both coordinates, and rename the count to "N declarations (M public names)".
Undocument nothing: add `whoimports <module>` (or make `use` accept a module and fall through to
`edges_uses`) and show the full 156 with a paging note instead of silently truncating at 15.

---

# Doc drift found while checking (README was flagged as suspect, and it is)

| claim | source truth |
|---|---|
| §3c "`make` (default target) does **not** produce `kinetic_main`; you must `make kinetic_main`" | `particles` **is** in `DIRS` (`Makefile:140`) and `jq.py build kinetic_main` → `[COMPILED] … (dir in DIRS)`; `Makefile:220 all: $(basename $(notdir $(PROGRAM_SOURCES)))` pulls its program list from generated `.dep` files, **none of which exist in this archive** ⇒ the claim is not reproducible from what ships. Split it into "in DIRS" vs "produced by `all`". |
| §1 "448 modules / **2,814** procedures" | §8 and `FACTS.md` say **3,221** procedure cards; README contradicts itself. `find` counts are consistent with 3,221. |
| §6.1 "751 `.f90` on disk" | §1 says 753. |
| `jq.py changed` line counts (`grid_xpoint_wall.f90` 2031, `find_strategic_points.f90` 1530, `define_final_grid.f90` 1431) | exact `(Get-Content).Count` = 2030 / 1529 / 1430 — the stored count includes the trailing newline, so every `lines` value is +1. Cosmetic, but it means the field cannot be used to slice a file. |
| §5-3 claims the `(owning type, binding name)` fix removed the wrong-`%do` edges | Q6 shows `who` still lists 14 such sites (D2) — the fix landed in call *resolution*, not in `who`'s *listing*. |

# Bottom line

**2 of 8 answers are trustworthy as delivered (Q2, Q3); 5 mislead (Q1, Q4, Q5, Q6, Q7); 1 is
substantially missing (Q8); 0 are outright fabricated.**

The pattern is consistent: **the index's raw facts are almost always right, and the verbs' framing
is what fails.** Every count I could check at the file level held up — `find_RZ` 111 resolved,
`mod_interp` 156 importers, `define_boundary` 1 production caller, `initial_grid` 1 production
caller, `flux_grid` 2 sites. What broke was: name resolution (file ≠ unit), polymorphic
attribution (`%do` receiver types), path selection (shortest-only), guard-stack completeness
(nested `if/else`), and member inventory (public generics vs bodies). All five are presentation
+ one shared resolution bug, not corruption of the graph — and all five are cheap to fix, because
the data they need (`files.defined_procs`, `var_t` receiver types, full `when:` stacks, the
`interfaces` table) is **already in the database**.

For the specific scenario "what is this function / where is it / who calls it": **Q2 and Q3 are
answers you could hand a newcomer unchanged; Q1, Q4, Q5, Q6, Q7, Q8 would each send them to the
wrong file, the wrong line, or the wrong conclusion unless they cross-check the source.**
