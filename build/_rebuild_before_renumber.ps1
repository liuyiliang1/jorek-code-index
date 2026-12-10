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
    @{n='01/18 index (db + jsonl)';      a=@("$root\build\build_index.py",      $Source, "$root\db\jorek.db", "$root\jsonl", "$root\build\_sput_vs_develop.txt")},
    @{n='02/18 namelist variables';      a=@("$root\build\extract_nml_vars.py")},
    @{n='03/18 derived-type components'; a=@("$root\build\extract_components.py")},
    @{n='04/18 build layer (MODEL)';     a=@("$root\build\extract_build.py",    "--model", $Model)},
    @{n='05/18 prefer compiled copies'; a=@("$root\build\prefer_compiled_calls.py")},
  @{n='06/18 type-bound bindings';     a=@("$root\build\extract_typebind.py")},
    @{n='07/18 var docs/defaults/uses';  a=@("$root\build\extract_var_semantics_v2.py")},
    @{n='08/18 mark dummy-argument uses';a=@("$root\build\mark_dummies.py")},
    @{n='09/18 mark import/string noise';a=@("$root\build\mark_noise.py")},
    @{n='10/18 enclosing-if gates';      a=@("$root\build\add_gates.py")},
    @{n='11/18 routine scope filter';    a=@("$root\build\scope_var_uses.py")},
    @{n='12/18 modification entry points';a=@("$root\build\add_knife.py")},
    @{n='13/18 agent cards + graphs';    a=@("$root\build\export_cards.py",      "$root\db\jorek.db", "$root\jsonl")},
    @{n='14/18 denoise cards';           a=@("$root\build\clean_cards.py",        "$root\jsonl")},
    @{n='15/18 entry classification';    a=@("$root\build\classify_unreachable.py")},
    @{n='16/18 build meta fixups';       a=@("$root\build\fix_build_meta.py")},
    @{n='17/18 regression gate';         a=@("$root\build\regress_all.py")},
    # 17 LAST: the version stamp must record the FINAL database. It computes
    # the md5 after closing the connection, so any earlier position would
    # stamp a half-built file.
    @{n='18/18 version stamp';           a=@("$root\build\stamp_index.py")}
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
Write-Host 'rebuild complete' -ForegroundColor Green
