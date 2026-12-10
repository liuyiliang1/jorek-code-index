# JOREK source index — FACTS

**Source tree** `K:\JOREK_code_data\source\JOREK_sputoff_02e54861` = branch `feature/sputtering_official_lyl` @ `02e548613` (github `liuyiliang1/develop_lyl`).

| quantity | value |
|---|---|
| Fortran files | 758 |
| Fortran lines | 337,843 |
| modules | 449 |
| procedures (sub/function/program) | 3348 |
| call sites | 20,919 |
| call sites resolved to a file:line | 15,421 |
| call sites to external libs (MPI/HDF5/FFTW/MUMPS/...) | 4,164 |
| call sites still unresolved | 1,334 |
| entry points (programs) | 96 |
| files changed vs `github/develop` (`02e548613` vs `9b0a9ba3e`) | 115 indexed of 215 in the diff |

## Most-called procedures (fan-in)

Counted per NAME from the `calls` table (`name_calls`), exactly like `jq.py hot`:
unit-test framework (`tools/fruit/`), `*/tests/`, and the `tr_module` memory
wrappers are excluded as noise. **A generic interface reports the calls WRITTEN
against it**, which is why `interp_RZ` leads with 420 while its concrete members
individually read far less -- the source says `call interp_RZ(...)` and Fortran
picks the member. The `at` column is the compiled definition when one exists;
otherwise it is the first copy and is marked `[dead copy]`.

| procedure | at | call sites |
|---|---|---|
| `interp_RZ` | `elements/mod_interp.f90:29` | 420 |
| `interp` | `elements/mod_interp.f90:21` | 344 |
| `boundary_conditions_add_one_entry` | `models/mod_assembly.f90:23` | 287 |
| `cub1D` | `elements/cub1D.f90:1` | 233 |
| `add` | `diagnostics/new_diag/mod_expression.f90:358` | 228 |
| `HDF5_array1D_saving` | `diagnostics/hdf5_io_module.f90:1296` | 160 |
| `HDF5_array1D_reading` | `diagnostics/hdf5_io_module.f90:2759` | 128 |
| `my_fft` | `models/model600/mod_elt_matrix_fft.f90:5821` | 125 |
| `gnu_rng_interval` | `tools/mod_gnu_rng.f90:13` | 119 |
| `find_RZ` | `grids/grid_utils/find_RZ.f90:1` | 114 |
| `HDF5_close` | `diagnostics/hdf5_io_module.f90:143` | 110 |
| `Poisson` | `models/mod_poiss.f90:3` | 98 |
| `boundary_conditions_add_RHS` | `models/mod_assembly.f90:77` | 95 |
| `HDF5_integer_saving` | `diagnostics/hdf5_io_module.f90:524` | 88 |
| `corr_neg_temp` | `models/corr_neg.f90:13` | 86 |
| `LINCOL` | `plots/ppplib.f:5486` `[dead copy]` | 79 |
| `with` | `particles/mod_event.f90:79` | 79 |
| `density` | `models/density.f90:1` | 78 |
| `initialize` | `grids/grid_utils/mod_exchange_indices.f90:63` | 78 |
| `HDF5_open_or_create` | `diagnostics/hdf5_io_module.f90:264` | 75 |
| `probe_fail` | `diagnostics/element_rhs_spatial_probe.f90:725` | 75 |
| `interp_PRZ` | `elements/mod_interp.f90:33` | 71 |
| `var_value` | `diagnostics/jorek2_connection2.f90:1071` | 69 |
| `add_vtk_entry` | `diagnostics/jorek2vtk.f90:1993` | 67 |
| `DLCH` | `plots/ppplib.f:4237` `[dead copy]` | 67 |

## How to read this next

See `README.md` in this folder: it lists the files, the exact query recipes,
and the startup / time-loop / grid chain so you can jump straight in.
