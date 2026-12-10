#!/usr/bin/env pwsh
# rebuild.ps1 -- one command to rebuild the whole JOREK index.
#
# The pipeline has TWO hard ordering rules that already bit me:
#   1. build_index.py DELETES and recreates jorek.db, so every table-adding step
#      must run AFTER it. Doing this by hand once let nml_vars disappear and
#      `jq.py nml` crashed with "no such table".
#   2. The post-processing steps MUTATE var_uses / var_docs in place, so their
#      order is also fixed: docs first (it DROPs and recreates the three var_*
#      tables), then the flags that add columns to them (dummies -> noise ->
#      gates), because each one only ADDS a column and would be wiped by the
#      step above it.
#
# Keeping this list complete matters: I once had 7 steps here while 6 more
# scripts existed in build/, so `.\rebuild.ps1` silently produced a DB without
# type bindings, gates or noise flags.
#
# Usage:  .\rebuild.ps1 [-Source <tree>] [-Model <modelNNN>]
param(
    [string]$Source = 'K:\JOREK_code_data\source\JOREK_sputoff_bc53cc561',
    [string]$Model  = 'model600'
)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$py   = 'C:\Users\dell\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe'
$env:PYTHONIOENCODING = 'utf-8'

if (-not (Test-Path $Source)) { throw "source tree not found: $Source" }

# -Model only affects the `build_*` tables: which model dir counts as compiled.
# The real value lives in Makefile.inc, which is NOT in the tree (it is copied
# from Make.inc/Makefile.*.inc, or written by util/config.sh).  Pass the MODEL
# your build actually uses; model600 is what this workspace compiles.
$steps = @(
    # Numbering: 19 top-level steps; `10b`/`10c` are SUB-steps of 10 (the three
    # column-adding passes over var_uses that must all follow `add_gates.py` and
    # precede `scope_var_uses.py`). The two additions on 2026-12-10 are lettered
    # rather than renumbered so the numbers in old logs and this header still
    # point at the same script.
    @{n='01/19 index (db + jsonl)';      a=@("$root\build\build_index.py",      $Source, "$root\db\jorek.db", "$root\jsonl", "$root\build\_sput_vs_develop.txt")},
    @{n='02/19 namelist variables';      a=@("$root\build\extract_nml_vars.py")},
    @{n='03/19 derived-type components'; a=@("$root\build\extract_components.py")},
    @{n='04/19 build layer (MODEL)';     a=@("$root\build\extract_build.py",    "--model", $Model)},
    @{n='05/19 prefer compiled copies'; a=@("$root\build\prefer_compiled_calls.py")},
  @{n='06/19 type-bound bindings';     a=@("$root\build\extract_typebind.py")},
    @{n='07/19 var docs/defaults/uses';  a=@("$root\build\extract_var_semantics_v2.py")},
    @{n='08/19 mark dummy-argument uses';a=@("$root\build\mark_dummies.py")},
    @{n='09/19 mark import/string noise';a=@("$root\build\mark_noise.py")},
    @{n='10/19 enclosing-if gates';      a=@("$root\build\add_gates.py")},
    # ★ 10b runs AFTER gates and BEFORE the scope filter. It reads `components`
    # and ALTERs var_uses with `is_field` / `field_owner`; without it here the
    # next rebuild DROPs var_uses (step 07) and `jq.py use q` stops saying which
    # type owns the field. Column-adding steps must precede scope_var_uses.py.
    @{n='10b/19 field-use ownership';     a=@("$root\build\add_scope_owner.py")},
    # ★ 10c was ALSO missing: add_field_qual.py writes `var_uses.qual` (the
    # RECEIVER on the line -- `this%weight_factor` vs `config%weight_factor`),
    # and `jq.py use` prints it as the `[qual%key]` tag plus the "same field
    # name, DIFFERENT types" warning. Not in $steps = the warning disappears
    # from the next rebuild onward, silently.
    @{n='10c/19 field receivers';         a=@("$root\build\add_field_qual.py")},
    @{n='11/19 routine scope filter';    a=@("$root\build\scope_var_uses.py")},
    @{n='12/19 modification entry points';a=@("$root\build\add_knife.py")},
    @{n='13/19 agent cards + graphs';    a=@("$root\build\export_cards.py",      "$root\db\jorek.db", "$root\jsonl")},
    @{n='14/19 denoise cards';           a=@("$root\build\clean_cards.py",        "$root\jsonl")},
    @{n='15/19 entry classification';    a=@("$root\build\classify_unreachable.py")},
    @{n='16/19 build meta fixups';       a=@("$root\build\fix_build_meta.py")},
    # 17 must be BEFORE the README sync (the sync reads build_version out of
    # build_meta), and the stamp must record the FINAL database -- it md5's the
    # file after closing the connection, so any earlier position would stamp a
    # half-built DB.
    @{n='17/19 version stamp';           a=@("$root\build\stamp_index.py")},
    # 18 rewrites the README numeric block from the DB it just stamped. Without
    # this, 19 would fail on every rebuild that legitimately changed a count.
    @{n='18/19 sync README numbers';     a=@("$root\build\sync_readme_numbers.py")},
    @{n='19/19 regression gate';         a=@("$root\build\regress_all.py")}
)

foreach ($s in $steps) {
    Write-Host ("=== {0} ===" -f $s.n) -ForegroundColor Cyan
    & $py @($s.a)
    if ($LASTEXITCODE -ne 0) { throw ("step failed: {0}" -f $s.n) }
}

# post-conditions: the things that silently went wrong before.
# Lives in build/postcheck.py -- PowerShell 5.1 here-strings mangle embedded
# Python (they treat backslashes bash-style), and a post-check that itself
# throws SyntaxError cannot distinguish "build broken" from "check broken".
Write-Host '=== post-check ===' -ForegroundColor Cyan
& $py "$root\build\postcheck.py"
if ($LASTEXITCODE -ne 0) { throw 'post-check failed' }
# The stamp must describe the database that is actually on disk. `stamp_index.py`
# hashes table rows EXCLUDING build_meta, so the hash is stable across re-stamps --
# which also means a stamp bug is invisible: the build prints a version banner
# either way. This is the only step that recomputes the hash and compares.
& $py "$root\build\verify_stamp.py"
if ($LASTEXITCODE -ne 0) { throw 'the stamp does not describe the database on disk' }
# `sync_readme_numbers.py` (step 18) only owns the BEGIN/END block. The rest of
# what a reader is told to trust -- "212 of 1,114 component names", "for `q`
# only 289 of 500 rows" -- is hand-written prose that went stale twice without
# any gate noticing. This re-derives those sentences from the DB and fails.
& $py "$root\build\check_readme_prose.py"
if ($LASTEXITCODE -ne 0) { throw 'README prose numbers are out of date' }
# The RANKED lists that ride beside those headline counts ("The largest are
# `t_equil_state`(54), ...", "1,292 of 2,347 rows"). A list is the easiest claim
# to leave half-updated -- the headline was fixed twice today while the names
# next to it still showed one that is not in the top six at all.
& $py "$root\build\check_readme_lists.py"
if ($LASTEXITCODE -ne 0) { throw 'README ranked lists do not match the DB' }
Write-Host 'rebuild complete' -ForegroundColor Green
