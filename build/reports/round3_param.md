# Round 3 — 参数/namelist 场景审计：jq.py 到底能不能让外来 agent 回答"这个参数是干什么的"

审计对象：`K:\JOREK_code_data\jq.py`
索引：`K:\JOREK_code_data\db\jorek.db`
源码树：`K:\JOREK_code_data\source\JOREK_sputoff_bc53cc561`（branch `feature/sputtering_official_lyl` @ `bc53cc561`，751 个 .f90，334,604 行）
审计时间：2026-12-09 19:0x–20:2x
角 色：第一次接触这套代码的外来 agent；只用 jq.py 作答，怀疑时用 read/grep 回源码核对。
只读：除本报告外没有修改任何文件。

## 0. 一条必须先说的事：审计期间索引正在被重建

这不是工具的锅，但它直接决定了"外来 agent 能不能信任输出"，所以放在最前面。

| 时刻 | db\jorek.db | jq.py |
|---|---|---|
| 19:26 | index.sqlite 0 字节（残留） | — |
| 19:30 → 19:39 | `bak_p0fix` 44.4 MB → `bak_before_rebuild` 44.9 MB | 54118 B @19:41 |
| 19:52:29 | **4 KB**（重建中，表被清空） | — |
| 19:54:59 | 36.8 MB | — |
| 20:02:03 | 41.8 MB | **57831 B @20:05:44** |
| 20:20 | 41.8 MB + `-shm`/`-wal` | — |

同一条命令在重建期间给出的数字会变：
`use grid_to_wall` → 66 / 65 / 64 sites；`use tokamak_device` → 58 / 57 / 48；`use dPSI_private` → 41 / 36 / 38。
重建中的 `db` 里 `locals_vars` 一度为空、`var_docs` / `var_uses` 两张表一度不存在，而 jq.py 仍然照常吐答案——**没有任何一处输出告诉调用者"你读到的是半成品索引"**。

**重建稳定后（20:04 之后）`nml` 的 "used at" 与 `use` 的 "site(s)" 完全一致**（同一刻连测 8 个 key 全对：n_leg_out 28/28、dPSI_private 38/38、grid_to_wall 65/65、n_wall_blocks 67/67、tokamak_device 57/57、regrid_from_rz 24/24、dPSI_open 41/41、n_ext 96/96）。所以"两个 verb 自相矛盾"是重建期现象，不是永久 bug —— 但外来 agent 无法区分，这就是缺陷 #4。

**本报告所有 `工具答` 均取自 20:13 之后的稳定索引**（jq.py md5 `0A9750D9DACA93780038A5593F9C37B9`，57831 B）。早期漂移值只在需要说明时引用。

---

## Q1: 参数 `n_leg_out` 是干什么的？改它会影响哪些代码路径？它的默认值是多少？

**命令**
```
cd 'K:\JOREK_code_data'
& $py -X utf8 jq.py nml n_leg_out
& $py -X utf8 jq.py use n_leg_out
```

**工具答**（原样）
```
1 distinct namelist key(s) matching 'n_leg_out'  (17 declarations):
  n_leg_out                  &in1             17 decl(s)  e.g. models/model002/initialise_parameters.f90:21
      meaning : Number of 'poloidal' grid points along the divertor legs at the bottom on the LFS
                (models/phys_module.f90:619  [C])
      default : 0   (models/preset_parameters.f90:124)
      used at : 28 sites  ->  `jq.py use n_leg_out`
```
```
28 site(s) for 'n_leg_out'  (1 assign, 27 read)
  in flux_grid
      core/mod_flux_grid.f90:62   if(my_id == 0 ) call grid_xpoint_wall(...,n_leg,n_leg_out...)
        when: my_id == 0 | xpoint | (xcase .ge. UPPER_XPOINT) .or. (grid_to_wall .and. (n_wall_blocks .gt. 0)) .or. RZ_grid_inside_wall | .not. grid_to_wall
  in grid_xpoint_wall
      grids/grid_xpoint_wall.f90:187   n_leg_out_loc = n_leg_out
      grids/grid_xpoint_wall.f90:188   if (n_leg_out .eq. 0) n_leg_out_loc = n_leg
  this key is gated together with: xpoint(2), grid_to_wall(1), n_wall_blocks(1), rz_grid_inside_wall(1), xcase(1)
```

**我核对源码**
- `models/phys_module.f90:619`、`models/preset_parameters.f90:124   n_leg_out    = 0` —— meaning 与 default 都对。
- `grids/grid_xpoint_wall.f90:187-189` 原文逐行一致：
  `n_leg_out_loc = n_leg_out` / `if (n_leg_out .eq. 0) n_leg_out_loc = n_leg` / `n_leg_total = n_leg + n_leg_out_loc`
  → **默认值 0 的真实语义 = "不单独设外侧 leg 点数，回退成 n_leg"**，jq.py 把这两行原样打出来了，外来 agent 自己读得出来。
- `grids/grid_utils/define_leg_grid.f90:91  n_leg_out = n_grids(10)`、`:201 if (n_leg_out .gt. 0) n_seg = n_leg_out` 也都在输出里。
- **缺口**：`grid_xpoint_wall.f90` 里 `n_leg_out_loc` 出现 **46 次**（:196 write、:410 allocate、:414 meshac2、:437/:477/:516/:537/:551 do-loop、:1075/:1087/:1334 …）。`use` 只给了 :187/:188 两条，因为下游全是局部别名，索引不跟别名。
- `grid_xpoint_wall` 唯一的 production 调用就是 `core/mod_flux_grid.f90:62`，与输出一致。

**判定: CORRECT**
（meaning、default、默认 0 的回退语义、分支点、上游 gate 全部对，且核到源码逐字一致。)

**缺什么**：46 处 `n_leg_out_loc` 下游用法没有跟进；外来 agent 若想知道"改成 8 会动哪几条循环"，只能自己 grep 局部名。建议 `use` 增加一行提示：`→ 本文件另有 N 处经由局部别名 n_leg_out_loc 消费（`jq.py alias n_leg_out_loc`）`。

---

## Q2: 参数 `dPSI_private` 控制什么？在哪一层被消费？

**命令**
```
& $py -X utf8 jq.py nml dPSI_private
& $py -X utf8 jq.py use dPSI_private
```

**工具答**
```
1 distinct namelist key(s) matching 'dPSI_private'  (21 declarations):
  dpsi_private               &in1             21 decl(s)  e.g. models/model001/initialise_parameters.f90:19
      meaning : Delta Psi grid extends into the private flux region (for flux-aligned grid)
                (models/phys_module.f90:641  [C])
      default : 0.03   (models/preset_parameters.f90:163)
      used at : 38 sites  ->  `jq.py use dpsi_private`
```
```
  in grid_xpoint
      grids/grid_xpoint.f90:119   s_values(i+n_flux_2+n_open_2)  =  1.d0 - dPSI_private*s_tmp(i+1)
  in grid_xpoint_wall
      grids/grid_xpoint_wall.f90:163   s_values(i+n_flux-1+n_open)  =  1.d0 - dPSI_private*s_tmp(i+1)
  in equilibrium
      models/equilibrium.f90:612   sigmas(15) = dPSI_private; sigmas(16) = dPSI_up_priv
        when: xpoint2 .and. (n_flux .gt. 1)
  (3 further occurrence(s) ignored: same name declared locally in
   files that never `use` the host module -- e.g. program eqdsk's own n_ext)
```

**我核对源码**
- meaning / default 与 `phys_module.f90:641`、`preset_parameters.f90:163 dPSI_private = 0.03` 一致。
- `grid_xpoint.f90:119`、`grid_xpoint_wall.f90:163` 属实，是 `s_values` 的收缩因子 `1 - dPSI_private*s`。
- **被"3 further occurrence(s) ignored"整包丢掉的三行，恰好就是真正的消费层**：
  - `grids/grid_utils/define_flux_values.f90:50  dPSI_private = sigmas(15); dPSI_up_priv = sigmas(16)`
  - 同文件 `:154  flux_list%psi_values(i+j) = ES%psi_axis + (psi_xpoint(1) - ES%psi_axis) * (1.d0 - dPSI_private*s_tmp(i+1))**2`
  - （同文件夹里还有 erase 掉的 `:1` 形参表）
  原因查明：`define_flux_values.f90:5-12` 只 `use constants / tr_module / data_structure / grid_xpoint_data / mod_interp / equil_info`，**不 use phys_module**，所以 `:34 real*8 :: dPSI_private` 是局部的 → 被 in_scope=0 归入 shadow 桶，DB 里这两行明明在（`probe_dpsi_rows.py` 打印过），只是一句话带过。
- `define_flux_values` 本身是 fan_in=5 的 production routine（callers：`grid_double_xpoint.f90:147`、`grid_double_xpoint_inside_wall.f90:190`、`equilibrium.f90:650`、`bootstrap...:503`）。
- 语义核对：psi_values = psi_axis + (psi_xpoint-psi_axis)*(1-dPSI_private*s)^2 —— 这行才是"把 dPSI_private 变成磁面标注"的那一步；:119/:163 只是中间量 `s_values`。

**判定: MISLEADING**
（"在哪一层被消费"这个问题的正解在 `define_flux_values.f90:50/:154`，而 jq.py 用"(3 further occurrence(s) ignored)"一句话把它压掉了；调用者看到的是中间层，拿不到落地层。)

**缺什么**：shadow（同名局部）桶不应静默丢弃。建议 `use` 在末尾把 shadow 行**列出来**并标注 `[shadow: 本文件另有同名局部声明，可能是本 key 的透传副本]`，把 `:50`/`:154` 这类"接管名字"的行显式给出；或者加 `jq.py use <key> --shadow` 开关。

---

## Q3: 参数 `regrid_from_rz` 打开和关闭分别走什么分支？

**命令**
```
& $py -X utf8 jq.py nml regrid_from_rz
& $py -X utf8 jq.py use regrid_from_rz
& $py -X utf8 jq.py who import_restart
& $py -X utf8 jq.py chain JOREK2 import_restart
& $py -X utf8 jq.py who initial_grid
```

**工具答**
```
      meaning : Re-generate the flux-aligned grid from an rz equilibrium
                (models/phys_module.f90:78  [C])
      default : .false.   (models/preset_parameters.f90:63)
      used at : 24 sites  ->  `jq.py use regrid_from_rz`
```
```
  in JOREK2
      jorek2_main.f90:514   if_not_regrid_from_rz: if(.not. regrid_from_rz) then
  in broadcast_phys
      communication/broadcast_phys.f90:718   call MPI_PACK(regrid_from_rz, 1,MPI_LOGICAL,...)
```
```
== import_restart  (communication/mod_import_restart.f90:10)
   42 resolved call sites from 38 files  <- 2 production, 0 test, 36 tool
     jorek2_main.f90   (3) : JOREK2:368, JOREK2:371, JOREK2:563
         JOREK2:368 when: if ( restart .and. (my_id == 0) ) then
         JOREK2:371 when: if ( restart .and. (my_id == 0) ) then
```
```
path in 1 hop(s):
   import_restart               jorek2_main.f90:368  ->  communication/mod_import_restart.f90:10
       when: if ( restart .and. (my_id == 0) ) then
```

**我核对源码**（`jorek2_main.f90:499-583` 逐行）
- `:499 if_not_restart: if (.not. restart)` → `:505 initialise_equilibrium` → `:513 #else` → `:514 if_not_regrid_from_rz: if(.not. regrid_from_rz)`
- **打开（.f.→ 走正常建网格）**：`:518 call initial_grid`、`:541 plot_grid`、`:545 if (.not. RZ_grid_inside_wall) call check_grid`、`:548 if (equil)` → `:549 read_eqdsk_equil` → `:550 equilibrium` → `:554 update_equil_state` → **`:555 if (.not. freeboundary)` → `:556 fileout='jorek_equil_rz'` → `:557 export_restart**`
- **关闭（.t.→ else 分支）**：`:561 else` → `:562 write(*,*)'Restart from r/z grid equilibrium'` → `:563 call import_restart(node_list, element_list, 'jorek_equil_rz', rst_format, ierr)` → `:564 if ( ierr /= 0 ) stop`
- 之后汇合：`:568 if (n_flux > 1)` → `:570 call flux_grid` → `:583 equilibrium(...,.false.)`
- `who initial_grid` 的 `when` 链是对的：`JOREK2:518 when: if (.not. restart) then | if(.not. regrid_from_rz) then` —— 这条说明 q.py 有能力表达嵌套门。

**判定: MISLEADING**
（`use` 只给了一行 `:514 if(.not. regrid_from_rz)`；关闭分支的落地动作（`:561-565` 读 `jorek_equil_rz`）**在整份输出里一次都没出现**。`who import_restart` 明明列出了 `JOREK2:563`，却只对 `:368/:371` 打 `when`，`:563` 那行后面是空的 —— 外来 agent 看不出这是 `regrid_from_rz=.t.` 的 else 分支；`chain JOREK2 import_restart` 也直接走 `:368`，走不到 :563。)

**缺什么**：两个具体缺口。① `who` 对同一 routine 的多个 site 门禁标注不一致（3 个 site 只标 2 个），且没有 "这个 site 属于哪个 `if/else` 的另一半" 的信息 —— 建议 `who` 的 when 行末尾补 `branch: else-of <label>`（源码里 `:514` 已经有命名标签 `if_not_regrid_from_rz:`，白给的结构没用上）。② 打开了 `.t.` 需要**别的运行先生成 `jorek_equil_rz`**（`:555` 还附加 `.not. freeboundary`），这条硬约束 jq.py 完全没提；建议 `nml` 对该 key 打一行 `⚠ .t. 依赖外部文件 jorek_equil_rz（由 jorek2_main.f90:557 在 .not. freeboundary 时导出）`，或给 `nml` 加 `--traps` 显示同文件里与该 key 同名的 write/fileout 字符串。

---

## Q4: 参数 `n_wall_blocks` 是怎么被用的？它和哪些别的参数耦合？

**命令**
```
& $py -X utf8 jq.py nml n_wall_blocks
& $py -X utf8 jq.py use n_wall_blocks
& $py -X utf8 jq.py nml n_wall_blocks_max
& $py -X utf8 jq.py comp n_wall_blocks_max
& $py -X utf8 jq.py find n_wall_blocks_max
```

**工具答**
```
  n_wall_blocks              &in1             17 decl(s)  e.g. models/model002/initialise_parameters.f90:21
      meaning : Number of blocks
                (models/phys_module.f90:239  [C])
      default : 0   (models/preset_parameters.f90:764)
      used at : 67 sites  ->  `jq.py use n_wall_blocks`
```
```
      models/model333/mod_boundary_conditions.f90:195   if ( (grid_to_wall) .and. (n_wall_blocks .gt. 0) ) then
      matrix/construct_matrix_mod.f90:111   if ( (grid_to_wall) .and. (n_wall_blocks .gt. 0) ) then
  this key is gated together with: no_mach1_bc(4), grid_to_wall(3), xpoint(2), extend_existing_grid(2), rz_grid_inside_wall(1), xcase(1)
```
```
no namelist variable matching 'n_wall_blocks_max'
no component matching 'n_wall_blocks_max'
n_wall_blocks_max: no definition, and no interface declares it
```

**我核对源码**
- meaning/default 与 `phys_module.f90:239`、`preset_parameters.f90:764 n_wall_blocks = 0` 一致；真 gate 四处在输出里（model333 `:195`/`:268`/`:507`、construct_matrix `:111`、mod_flux_grid `:42`、mod_log_params `:334`）。
- **耦合列表里的 `no_mach1_bc(4)` 是假的**。全树 grep `no_mach1_bc`（65 处）→ **同时含 `grid_to_wall` 的行只有 1 行**（`models/model501/mod_boundary_conditions.f90:34`，而且是 `use phys_module, only:` 列表）。污染机制查到了：
  `models/model303/initial_conditions.f90:211 if (.not. no_mach1_bc) then`
  → `:218 if ((...%boundary .eq. 1) .or. (...%boundary .eq. 3)) then`
  → `:235 if (grid_to_wall) direction = 0.d0`
  jq.py 把这**两层祖先 if**不加区分地拼成一条 `when: .not. no_mach1_bc | (... .eq. 1) .or. (... .eq. 3)`，于是 `grid_to_wall` / `n_wall_blocks` 的耦合清单里凭空多出 `no_mach1_bc`（grid_to_wall 那份还标了 6 次）。同型副本：`model307/initial_conditions.f90:260`、`model500:256`、`model501:256`。
- **真正该说的硬上限全被藏起来**：`models/phys_module.f90:238-249`
  `integer, parameter :: n_wall_blocks_max = 30   !< Maximum number of blocks (30 should be enough)`
  `integer, parameter :: n_wall_block_points_max = 20`
  然后 `corner_block(n_wall_blocks_max)`、`n_ext_block(n_wall_blocks_max)`、`n_ext_equidistant(...)`、`n_block_points_left(...)`、`R/Z_block_points_left(n_wall_blocks_max,n_wall_block_points_max)`、right 同款。
  → `nml` / `comp` / `find` 三个 verb 对 `n_wall_blocks_max` **全部返回 "no"**。对照实验证明这不是"名字没被索引"的偶发：`nml n_ext_block`（17 decls, default 0）与 `use n_ext_block`（25 sites，含 `define_extension_patch.f90:862/:866/:871`）都正常 → **缺的正是 `integer, parameter ::` 这一类**。

**判定: MISLEADING**
（67 个 use site 与 4 个真 gate 是对的，但耦合清单里混进了可证伪的 `no_mach1_bc(4)`；而"能不能设到 31"这个问题（=30 的硬上限 + 6 个同维数组）在工具里完全查不到。）

**缺什么**：① 耦合列表要标真假来源（见缺陷 #3）。② `parameter ::` 常量必须能查（见缺陷 #1）；`n_wall_blocks` 的 `nml` 输出末尾应自动带一行 `cap: n_wall_blocks_max = 30 (phys_module.f90:238, 由 6 个同维数组共享)`。

---

## Q5: 参数 `tokamak_device` 有哪几个合法取值？

**命令**
```
& $py -X utf8 jq.py nml tokamak_device      # 连跑 4 次核对确定性
& $py -X utf8 jq.py use tokamak_device
& $py -X utf8 jq.py search tokamak_device
```

**工具答**
```
  tokamak_device             &in1             21 decl(s)  e.g. models/model001/initialise_parameters.f90:19
      meaning : Name of the tokamak device we are simulating
                (models/phys_module.f90:374  [C])
      default : 'none'   (models/preset_parameters.f90:599)
      VALUES  : 'COMPASS', 'JET', 'MAST', 'MAST-U', 'STEP'
                (harvested from string comparisons against this
                 key -- these are the values the code tests for)
      used at : 57 sites  ->  `jq.py use tokamak_device`
```
```
  in find_xpoint
      models/equil_info.f90:553   if ( (((tokamak_device(1:4) .ne. 'MAST') .and. (tokamak_device(1:7) .ne. 'COMPASS') .and. (Z .lt
  in boundary_conditions
      models/model333/mod_boundary_conditions.f90:508   if (tokamak_device(1:4) .eq. 'MAST') then
no full-text hit for 'tokamak_device'
```

**我核对源码**
- `phys_module.f90:374`：`character(len=512) :: tokamak_device <TAB>!< Name of the tokamak device we are simulating` —— doc 存在（早期 jq.py 曾报 `(no !< doc on the declaration)`，说明 TAB 分隔曾经是个坑，重建后已修好）。
- 5 个取值逐个核到源码，**全部为真**：
  `'JET'` → `diagnostics/jorek2_find_Icoils.f90:54 if (tokamak_device == 'JET')`；
  `'MAST-U'` → `grids/grid_inside_wall.f90:162,301`；`'STEP'` → `grid_inside_wall.f90:165`；
  `'MAST'` → `models/equil_info.f90:554/:563`；`'COMPASS'` → `equil_info.f90:553/:555`。
- **第 6 个值 `'none'` 不在 VALUES 里**：`preset_parameters.f90:599 tokamak_device = 'none'`。全树没有任何 `tokamak_device == 'none'` 的比较 → 不设这个 namelist key 就落进一个**代码从不测试的分支**。jq.py 把 default 与 VALUES 分两行打，不做交叉校验（`'none' ∉ VALUES` 这个矛盾没被指出）。
- `use` 的 scope 列表里 `in (file scope)` 指向 `models/equil_info.f90:17`——那是**声明行本身**被算成一次 use，属于计数噪音。

**判定: CORRECT**
（问的就是"有哪几个合法取值"，5 个全对、且 VALUES 行自带免责说明 "these are the values the code tests for"，口径诚实。默认值 `'none'` 也单独打出来了。)

**缺什么**：`'none'` 与枚举不自洽没被提示。建议 `nml` 在 `default` 与 `VALUES` 都有值时自动加一行：`⚠ default 'none' 不在 VALUES 集合内（代码无从比较，等价于"未设置"）`；这行是纯逻辑，不需要额外索引。

---

## Q6: 参数 `grid_to_wall` 在哪里被读、在哪里被判断？

**命令**
```
& $py -X utf8 jq.py nml grid_to_wall
& $py -X utf8 jq.py use grid_to_wall
& $py -X utf8 jq.py who grid_xpoint_wall
& $py -X utf8 jq.py who grid_double_xpoint_inside_wall
```

**工具答**
```
      meaning : extend the grid to a physical wall
                (models/phys_module.f90:93  [C])
      default : .false.   (models/preset_parameters.f90:697)
      used at : 65 sites  ->  `jq.py use grid_to_wall`
```
```
      jorek2_main.f90:462   if (grid_to_wall) then
        when: regrid | xpoint | (xcase .ge. UPPER_XPOINT) .or. (RZ_grid_inside_wall)
      core/mod_flux_grid.f90:42   if ( (xcase .ge. UPPER_XPOINT) .or. (grid_to_wall .and. (n_wall_blocks .gt. 0)) .or. RZ_grid_inside_wall )
      core/mod_flux_grid.f90:56   if (.not. grid_to_wall) then
  this key is gated together with: no_mach1_bc(6), xpoint(4), rz_grid_inside_wall(3), xcase(3), n_wall_blocks(2), regrid(1)
```
```
== grid_xpoint_wall  (grids/grid_xpoint_wall.f90:1)
   1 resolved call sites from 1 files
     core/mod_flux_grid.f90   (1) : flux_grid:62
         flux_grid:62 when: if (my_id == 0) then | if (xpoint)  then | else-of: else | else-of: else
```

**我核对源码**（`core/mod_flux_grid.f90:38-74` 逐行）
- `:38 if (my_id == 0)` → `:40 if (xpoint)` → `:42 三分支` → `:43 if (grid_to_wall)` → `:44 if (xcase==UPPER .and. n_wall_blocks==0)` → `:45 grid_upper_xpoint_wall`；`:48 else` → `:49 grid_double_xpoint_inside_wall`；`:51 else` → `:52 grid_double_xpoint`；`:54 else` → `:56 if (.not. grid_to_wall)` → `:57 grid_xpoint`；`:59 else` → `:62 grid_xpoint_wall`；`:70 else(非 xpoint)` → `:72 grid_flux_surface`。
- `use` 给出的 `:42`/`:43`/`:56` 三条与源码逐字一致 —— **"哪里被判断"这一半答对了**。
- **`who grid_xpoint_wall` 把最关键的那层条件弄丢了**：`when: ... | else-of: else | else-of: else`，而决定它跑不跑的是 `:59 else` 对应的 `:56 if (.not. grid_to_wall)`。对照 `who grid_double_xpoint_inside_wall` 却能把 5 层 when 全列出来（含 `if (grid_to_wall) then`）→ 同一个 verb 两个 routine 详略不一致。
- **`no_mach1_bc(6)` 仍是假耦合**（同 Q4，根因见缺陷 #3）。
- 噪音实测：`use grid_to_wall` 打印 39 行 site，回源码逐行向上找最近的 `use` 语句 → **4 行是 use-association**（约 10%）。同类：n_wall_blocks 49 行里 8 行、n_leg_out 21 行里 1 行、tokamak_device 46 行里 9 行。

**判定: MISLEADING**
（"在哪里被读、在哪里被判断"基本答对（三条真 gate 全中）；但 `who` 那条分支描述把 `if (grid_to_wall)` 丢了、耦合清单多出 6 次 `no_mach1_bc`，两处都会把外来 agent 带偏。)

**缺什么**：① `who`/`chain` 的 `when` 链必须保留分支条件本身，而不是只写 `else-of: else`；源码里 `:40/:43/:56` 都是有名/可定位的 if，建议在 when 里输出 `if (grid_to_wall) then @ :43 (branch A)` 这种带行号的标签。② association 行应在 `use` 输出里折叠成一行汇总（`+ N 处 use ... only: 关联噪声已折叠`），否则计数 65 里混着 4 个纯声明。

---

## Q7: 如果我想改"网格是怎么从 RZ 网格重建的"，切入点在哪几个函数？

**命令**
```
& $py -X utf8 jq.py knife grid
& $py -X utf8 jq.py knife initial_grid
& $py -X utf8 jq.py knife "grid rebuild"
& $py -X utf8 jq.py who initial_grid
& $py -X utf8 jq.py call initial_grid
```

**工具答**
```
96 routine(s) mention 'grid'; ranked modification entry points:
  (showing 18 of 96 -- refine the keyword to narrow)

  prepare_vtk_grid   communication/mod_vtk.f90:34   [subroutine]  fan_in=1  [production]
      Create a new 2D VTK grid from node_list and element_list, splitting elements nsub times ...
  grid_diagnostics   diagnostics/postproc/exec_commands.f90:4137   [subroutine]  fan_in=1  [tool]
      Output detailed information about the computational grid.
  grid_inside_wall   grids/grid_inside_wall.f90:2   [subroutine]  fan_in=1  [production]
      <- core/mod_initial_grid.f90:50  in initial_grid
         when: my_id == 0 | (n_R > 0) .and. (n_Z > 0) .and. RZ_grid_inside_wall
```
```
no routine name/doc matches 'grid rebuild'
```
```
  initial_grid   core/mod_initial_grid.f90:14   [subroutine] fan_in=4 [production]
```
```
== initial_grid  (core/mod_initial_grid.f90:14)
   15 call sites, 11 resolved
     L46     define_boundary                -> grids/define_boundary.f90:1   [global_unique]
     L50     grid_inside_wall               -> grids/grid_inside_wall.f90:2   [global_unique]
     L54     grid_bezier_square_polar       -> grids/grid_bezier_square_polar.f90:2   [global_unique]
     L59     grid_bezier_square             -> grids/grid_bezier_square.f90:2   [global_unique]
     L64     grid_polar_bezier              -> grids/grid_polar_bezier.f90:3   [global_unique]
```

**我核对源码**
- `knife grid` 的排序是**噪音优先**：前两条 `prepare_vtk_grid`（把结果写成 VTK 的绘图工具）、`grid_diagnostics`（后处理打印）都不是建网格的地方；真正的入口 `grid_inside_wall`（RZ→墙内方形网格）排到第 3，`grid_xpoint_wall`、`define_final_grid`、`define_new_grid_points` 散在后面。排序依据是 fan_in 1–2 + 有无 doc，**没有任何一条判据与"是否在重建链上"相关**。
- 多词查询直接失效：`knife "grid rebuild"` → `no routine name/doc matches 'grid rebuild'`（按整串匹配而不是按词 AND）。
- **真正有用的两条反而是别的 verb 给的**：
  `who initial_grid` → `4 resolved call sites from 2 files <- 1 production, 1 test, 0 tool`，`JOREK2:518 when: if (.not. restart) then | if(.not. regrid_from_rz) then`；
  `chain JOREK2 grid_xpoint_wall` → `2 hop(s): flux_grid jorek2_main.f90:570 -> core/mod_flux_grid.f90:14 (when: if (.not. restart) | if (n_flux > 1); gate: !IF(JOREK_MODEL == 180))` → `grid_xpoint_wall core/mod_flux_grid.f90:62 ...`。
- 源码核对（`core/mod_initial_grid.f90:43-77`）：`:48 (n_R>0 .and. n_Z>0 .and. RZ_grid_inside_wall)` → `:50 grid_inside_wall`；`:52 (+n_radial>0)` → `:54 grid_bezier_square_polar`；`:57 (n_R,n_Z)` → `:59 grid_bezier_square`；`:62 (n_radial,n_pol)` → `:64 grid_polar_bezier`；`:67 else` → `FATAL : no valid combination of grid-sizes specified` + MPI_Abort；`:74 extend_existing_grid .and. n_flux<=0` → `:75 grid_patches_on_existing_grid`。**这条 5 分支 chain 是 `call initial_grid` 才看得到的**，`knife grid` 里一条都没提。
- 实测下来，一个外来 agent 要答 Q7，正确路径是手工拼：`chain JOREK2 initial_grid`（5 分支）→ `call initial_grid`（4 分支）→ `chain JOREK2 flux_grid`（xpoint 7 分支）→ `call flux_grid`。这四步 `knife` 一步都没省。

**判定: MISSING**
（`knife` 是"该 verb 专门为这个任务而存在"的那种 verb，但它在 Q7 上给出的排序与答案无关；多词查询空手而归；真正的 4 层分发表要靠 `call`/`chain` 自己拼。)

**缺什么**：① `knife` 必须能给出**结构**而不是关键词列表：对 `initial_grid` / `flux_grid` 这种"分发型"routine，直接内联打印它的 `call` 分支表（`if 条件 → 被调 routine`），不必只给 `<- caller`。② 排序要加"是否在 `jorek2_main → initial_grid/flux_grid` 可达链上"这个加权，并显式剔除 `[tool]`/`plot_`/`postproc`/`_test`。③ 多词查询按词 AND 过滤，不要整串匹配。

---

## Q8: 如果我想改"粒子喷气的总量"，切入点在哪？

**命令**
```
& $py -X utf8 jq.py knife puff
& $py -X utf8 jq.py nml puff_ctrl
& $py -X utf8 jq.py nml rates
& $py -X utf8 jq.py comp rates
& $py -X utf8 jq.py use rates
& $py -X utf8 jq.py who new_particle_puffing
& $py -X utf8 jq.py who do_particle_puffing
```

**工具答**
```
5 routine(s) mention 'puff'; ranked modification entry points:

  initialize_settings_from_puff_ctrl   particles/mod_particle_puffing.f90:65   [subroutine]  fan_in=1  [production]
      validity checks for user input settings in puff_ctrl and set puffing settings based on these settings
  do_particle_puffing   particles/mod_particle_puffing.f90:358   [subroutine]  fan_in=1  [production]
      Actually puff gas
  calc_puff_rate_linear   particles/mod_particle_puffing.f90:301   [subroutine]  fan_in=1  [production]
  new_particle_puffing   particles/mod_particle_puffing.f90:254   [function]  fan_in=0  [production]
      <- nothing calls this by name (dead or callback-only)
```
```
no namelist variable matching 'puff_ctrl'
no namelist variable matching 'rates'
```
```
1 component(s) matching 'rates':
  type_puff_ctrl%rates
      real*8   @ models/phys_module.f90:1061
      !< array of specified puff rates (atoms/second) at given time checkpoints (requires a defined puff_ctrl(i)%times of the same length)
```
```
no recorded use of 'rates'
  (try `jq.py nml rates` for a namelist key, or `jq.py find` for a routine)
```
```
0 call site(s) name this routine (raw count, regardless of resolution)
== new_particle_puffing  (particles/mod_particle_puffing.f90:254)
   0 resolved call sites from 0 files
```

**我核对源码**
- `knife puff` 的四条 routine 定位**是对的**（initialize_settings_from_puff_ctrl / initialize_puff_valve / do_particle_puffing / calc_puff_rate_linear），但**"总量"那个旋钮一个都没指向**。
- **`new_particle_puffing` 被判死是硬错**：源码 `particles/mod_particle_puffing.f90:57-59` 是 generic interface
  `interface particle_puffing / module procedure new_particle_puffing / end interface`，
  真实调用是构造器写法 `particles/kinetic_main.f90:228 puff_actions(puff_counter) = particle_puffing(sim, group_num, valve_num, seed=seed)`。
  `who particle_puffing` 会诚实地打 `GENERIC interface ... 0 call sites dispatch through this generic`，但 `knife`/`who new_particle_puffing` 不知道这层，直接给 `fan_in=0 / nothing calls this by name`。
- **"总量"的真实链条**（`particles/mod_particle_puffing.f90:358-461` 逐行）：
  `:427 calc_puff_rate_linear(this, sim%time, puff_rate_0, puff_rate_1, puff_rate)`
  `:428 puff_rate_local = puff_rate / sim%n_mpi`
  `:431 supers_to_puff = this%create_scheme%supers_to_create(sim%my_id, tstep_fluid_si * puff_rate)`
  `:432 supers_to_puff_local = calc_n_particles_per_mpi(...)`
  `:438 to_puff = supers_to_puff_local`
  `:439-443 if (to_puff .ge. n_free) then to_puff = n_free ; WARNING "not enough free particles available to puff the requested amount"`
  → **总量 = ∫puff_rate(t)dt，由 `puff_ctrl(阀)%rates` + `%times` 决定**；此外还有 `%supers_num_puff / %supers_weight_puff / %supers_ratio_puff / %from_file` 四种互斥设置法（`initialize_settings_from_puff_ctrl` :99-130 有完整校验与报错文本）。
- **jq.py 在这条链条上断成三截**：
  ① `nml` 看不见这些字段（`nml rates`/`nml puff_ctrl`/`nml from_file`/`nml supers_num_puff` 全是 "no"）；
  ② `comp` 能看见（`type_puff_ctrl%rates @ models/phys_module.f90:1061`，doc 还挺完整），但 **`use rates` → `no recorded use`**，DB 里 `var_uses WHERE var='rates'` = **0 行**；
  ③ 但源码里这些字段是有 consumer 的：`communication/broadcast_phys.f90:969-975`（MPI_PACK 六个字段）、`models/mod_log_params.f90:1148-1154`（`count(...%rates /= -1)`、`%from_file /= "none"`）——**12+ 处 `%field` 访问，全都没进索引**。
- 硬上限同样不可见：`phys_module.f90:1050 integer, parameter :: n_puff_segment_max = 20`；`nml/comp/find n_puff_segment_max` 三个 verb 全部 "no"。

**判定: MISSING**
（"改粒子喷气总量"在 jq.py 里走不通：`nml` 那一半查不到字段，`comp` 那一半查到了 decl 却没有 use site，`knife` 把 generic 构造器当成死代码。外来 agent 能摸到 `mod_particle_puffing.f90` 这个文件，但拼不出 `part_group_configs(i)%puff_ctrl(j)%rates/times → calc_puff_rate_linear → supers_to_create(tstep*puff_rate)` 这条链。)

**缺什么**：见缺陷 #2 与 #1 —— 字段级 use 索引 + generic interface 的"构造器调用点"识别，两件缺一不可。

---

## 判定汇总

| # | 主题 | 判定 |
|---|---|---|
| Q1 | n_leg_out | **CORRECT** |
| Q2 | dPSI_private 消费层 | **MISLEADING** |
| Q3 | regrid_from_rz 分支 | **MISLEADING** |
| Q4 | n_wall_blocks 耦合/上限 | **MISLEADING** |
| Q5 | tokamak_device 枚举 | **CORRECT** |
| Q6 | grid_to_wall 读/判断 | **MISLEADING** |
| Q7 | 重建 RZ 网格的切入点 | **MISSING** |
| Q8 | 喷气总量的切入点 | **MISSING** |

**8 题里 2 对、4 误导、2 缺失，0 完全错。**
注：Q1/Q5 判 CORRECT 是收紧了标准的——两者都"核心事实对、口径诚实"，但各带一条小缺口（Q1 不跟局部别名；Q5 没指出 `'none'` 不在枚举内）。若按"外来 agent 能否不经源码直接落地"更严的口径，Q1 也要降成 MISLEADING。**宽松 2/8、严格 1/8。**

---

## 最重要的 5 条缺陷

### 缺陷 1 —— `integer, parameter ::` 常量完全不在索引里（Q4/Q8 都被它挡住）

**现象**：设上限的常量查不到。`n_wall_blocks` 的 30 上限、`n_puff_segment_max` 的 20、`n_wall_block_points_max` 的 20，三个 verb 全部返回 "no"。

**证据**
```
$ jq.py nml  n_wall_blocks_max   → no namelist variable matching 'n_wall_blocks_max'
$ jq.py comp n_wall_blocks_max   → no component matching 'n_wall_blocks_max'
$ jq.py find n_wall_blocks_max   → n_wall_blocks_max: no definition, and no interface declares it
```
源码 `models/phys_module.f90:238-249`：
```
238:   integer, parameter :: n_wall_blocks_max = 30   !< Maximum number of blocks (30 should be enough)
240:   integer, parameter :: n_wall_block_points_max = 20
241:   integer  :: corner_block(n_wall_blocks_max)
242:   integer  :: n_ext_block(n_wall_blocks_max)
245:   real*8   :: R_block_points_left (n_wall_blocks_max,n_wall_block_points_max)
```
反证不是偶发：`nml n_ext_block`（17 decls, default 0）与 `use n_ext_block`（25 sites）都正常 → 缺的正是 `parameter ::` 这一类。DB 里 `params` 表**存在但没装这些东西**。

**修法**：`build/build_index.py` 增加 `parameter ::` 抽取（正则 `\bparameter\b.*::\s*(\w+)\s*=\s*(.+)`，连同 `!<` 注释与所属 module），写进现成的空表 `params`（列建议 `name, value, type, module, file, line, doc`）；`jq.py` 加第 18 个 verb `param <name>`；并在 `nml`/`comp` 输出末尾自动加一行联想：`cap: 同族 parameter 常量 3 个（jq.py param n_wall_blocks_max）`——实现上就是拿 key 的公共前缀（`n_wall_blocks`）去 `params` 做前缀匹配。

---

### 缺陷 2 —— derived-type 字段有声明、没有 use site（Q8 断链）

**现象**：`comp` 能查到字段，`use` 查不到任何消费点，`nml` 完全不认识字段名——三段各说各的，接不上。

**证据**
```
$ jq.py comp rates   → type_puff_ctrl%rates  real*8 @ models/phys_module.f90:1061
$ jq.py use  rates   → no recorded use of 'rates'
$ jq.py nml  rates   → no namelist variable matching 'rates'
$ jq.py comp puff_ctrl      → no component matching 'puff_ctrl'
$ jq.py comp part_group_configs → no component matching 'part_group_configs'
```
DB 直查（`probe_noise.py`）：`components` 表里有 `type_puff_ctrl%rates`@1061、`%times`@1060、`%supers_num_puff`@1054、`type_part_group_config%wall_act_configs`@1168；而 `SELECT COUNT(*) FROM var_uses WHERE var='rates'` = **0**。
源码里消费点其实很多：`communication/broadcast_phys.f90:969-975`（MPI_PACK `%supers_num_puff/%supers_weight_puff/%supers_ratio_puff/%times/%rates/%from_file`）、`models/mod_log_params.f90:1148-1154`（`count(...%rates /= -1)`）。这些 `%field` 写法一条都没进 `var_uses`。

**修法**：`build_index.py` 的变量扫描要把 `\w+%\w+` 与 `\w+\(\w+\)%\w+\(\w+\)%\w+`（数组元素后缀链）也解析成 `(type_component, operand)` 记录写入 `var_uses`，字段名归一化到 `puff_ctrl%rates` 与裸 `rates` 双 key；`jq.py comp` 的每个命中行后追加 `N 个 use site`（有则列出前 5 条 file:line，无则明确写 `0 use site（只有声明）`，别让调用者自己再去 `use` 撞空）；`use` 接受 `type%field` 与裸 `field` 两种入参；`nml` 在 key 命中 `components` 时给出 `也可能位于 part_group_configs(i)%puff_ctrl(j)%rates 这类嵌套字段，见 jq.py comp rates`。

---

### 缺陷 3 —— `use` 把多层祖先 `if` 拍平成一条，产生可证伪的假耦合

**现象**：`use` 的 `when:` / `couples with:` / `gated together with:` 把嵌套的 `if` 用 `|` 拼成一行，于是任何"外层 if 里的另一个变量"都会被记成"与本 key 耦合"。

**证据**
```
$ jq.py use grid_to_wall
      models/model303/initial_conditions.f90:235   if (grid_to_wall) direction = 0.d0
        when: .not. no_mach1_bc | (node_list%node(i)%boundary .eq. 1) .or. (node_list%node(i)%boundary .eq. 3)
        couples with: no_mach1_bc
  this key is gated together with: no_mach1_bc(6), xpoint(4), ...
```
反证：全树 65 处 `no_mach1_bc`，**同时含 `grid_to_wall` 的只有 1 行**（`models/model501/mod_boundary_conditions.f90:34`，而且那是 `use phys_module, only:` 列表）。
根因源码 `models/model303/initial_conditions.f90`：
```
211: if (.not. no_mach1_bc) then                 <- 第 1 层
218:   if ((...%boundary .eq. 1) .or. (... .eq. 3)) then   <- 第 2 层
235:     if (grid_to_wall) direction = 0.d0       <- 第 3 层（本条 site）
```
另有一处同族问题：`who grid_xpoint_wall` 输出 `when: if (my_id == 0) then | if (xpoint) then | else-of: else | else-of: else`，把真正决定它的 `:56 if (.not. grid_to_wall)` 丢了（对照 `who grid_double_xpoint_inside_wall` 却能列全 `if (grid_to_wall) then`）。

**修法**：`var_uses` 的 `gate` 列改为存**单条最近祖先 if 的原文**，`gate_keys` 只取这一条里的 key；多层条件另存 `ancestor_gates`（JSON 数组，外层→内层），打印时分层：
```
when(+1): if (.not. no_mach1_bc) then        @ model303/initial_conditions.f90:211
when(+2): if (boundary .eq. 1 .or. .eq. 3) then  @ :218
when(+3): if (grid_to_wall) then             @ :235   ← 本 site 的直接条件
```
`gated together with:` 的统计只允许来自 `when(+3)`（最近一层），并给二级条件单独一行 `outer-clause: no_mach1_bc(4) —— 常与共现但不是互斥条件`。同时 `who`/`chain` 的分支标签补行号（`else-of: else @ :59`），不要让 `else-of: else` 失去指向。

---

### 缺陷 4 —— 输出不带索引版本，索引在会话中途被重建时数字会漂

**现象**：同一命令几分钟后给不同数字，调用者无从判断哪次是陈旧的、哪次是半成品。

**证据**
```
19:47  $ jq.py use grid_to_wall   → 66 site(s)
20:01  $ jq.py use grid_to_wall   → 64 site(s)
20:13  $ jq.py use grid_to_wall   → 65 site(s)
19:22  $ jq.py use tokamak_device → 58 ; 19:48 → 57 ; 19:52 → 48
```
同期 `db\jorek.db`：19:39 44.9 MB → 19:52:29 **4 KB** → 19:54:59 36.8 MB → 20:02:03 41.8 MB；重建中 `locals_vars` 为 0 行、`var_docs`/`var_uses` 两表不存在（`probe_db_now.py` / `probe_q5b.py` 实测），而 jq.py 照常作答。
另有工具侧漂移：`jq.py` 本身 19:41（54118 B）→ 20:05:44（57831 B）中途被改。

**修法**：每个 verb 的首行前固定打一行索引戳（从 `build_meta` / DB 文件属性取，零成本）：
```
index: jorek.db 5f3e9a71  built 2026-12-09 20:02:03  files=751  call_sites=19513
```
并在检测到 `<db>-wal`/`<db>-shm` 存在、或 `build_meta.last_build_end` 缺失时，在那行前加 `⚠ INDEX MAY BE REBUILDING (wal present) -- numbers can drift, re-run after build finishes`。再加 `--quiet-stamp` 开关给脚本用。这一条比任何排序改进都重要：它把"答案漂移"从隐形变成显形。

---

### 缺陷 5 —— `knife` 是关键词排行，不是"改这里"的结构化入口

**现象**：Q7/Q8 都是 `knife` 直接负责的场景，两次都没给出可用答案；一次败在排序与粒度，一次败在 generic interface 误判。

**证据**
```
$ jq.py knife grid          → 96 routine(s)，前两条 prepare_vtk_grid(写VTK) / grid_diagnostics(后处理打印)
                              grid_inside_wall 排第 3，grid_xpoint_wall / define_final_grid 排在后面
$ jq.py knife "grid rebuild" → no routine name/doc matches 'grid rebuild'   （多词按整串匹配）
$ jq.py knife puff          → new_particle_puffing  [function] fan_in=0
                              <- nothing calls this by name (dead or callback-only)
```
而 `particles/mod_particle_puffing.f90:57-59` 是 generic interface（`module procedure new_particle_puffing`），真实调用在 `particles/kinetic_main.f90:228 particle_puffing(sim, group_num, valve_num, seed=seed)` —— 判死是硬错。同时 `who particle_puffing` 却知道：`GENERIC interface ... 0 call sites dispatch through this generic`，两个 verb 知识不同步。

**修法**：三件小事，按性价比排序。① 多词查询改按词 AND（`'grid rebuild'` → 同时含 grid 与 rebuild 的 routine，无命中时回落到任一词并提示）。② `knife` 命中"分发型/建链型" routine 时，内联该 routine 自己的 `call` 分支表（`if 条件 → 被调 name`，也就是把 `jq.py call <name>` 的结果嵌进来）——Q7 的四层分发表一次就能展开。③ `knife`/`who` 对 generic interface 名单共享同一份判断：若 routine 是某 `interface` 的 `module procedure`，则 `fan_in` 取该 interface 的 dispatch 计数，输出改成 `fan_in=N (经 generic <name> 构造器)`，并在 `knife` 排序里剔除 `plot_*`/`postproc`/`_test`/`[tool]`。

---

## 顺带记录的文档缺陷（不算在 5 条内，但外来 agent 会先踩）

- `README.md` §2 只列 **11 个 verb**，`--help` 实际是 **17 个**：缺 `use`、`knife`、`dead`。外来 agent 照 README 找不到最关键的 `use`。
- `FACTS.md` 说 call sites **19,513**，`README.md` §8 说 **18,348**；文件数 `751` / `753` 两处不一致。
- 正面的一笔：`README.md` §3a 已明确警告 `jorek2_main.f90:459-476` 那个 `if (regrid)` 块 `DOES NOT WORK CURRENTLY`（源码 `:458` 确有该注释），`dead` verb 也会标出来。这条散文 + `dead` 的组合是本工具最像"老师带徒弟"的地方。

---

## 一句总评

**不够用，而且不是"差一点"的差距 —— 8 个问题它只干净地回答了 2 个（宽松口径 2/8，严格口径 1/8），另外 2 个（正好是"我要改 X"这一类最有价值的问题）直接没有答案。**

它能可靠回答的是**单变量的"是什么/默认值/在哪读"**：`nml` 的 meaning+default+decl-count、`use` 的行级 site 列表（带 `when:` 与 `gated together with:`）、以及 `chain` 的 hop 级门（连 `!IF(JOREK_MODEL==180)` 都吐得出来）。这一档它比 grep 强得多，也确实是外来 agent 最省时间的第一层。

它答不了的是**"值的落地层"与"改动的结构"**：`parameter` 常量、derived-type 字段的 use site、shadow 副本（接管同名局部的那层）、generic 构造器、分支标签的极性 —— 这五样是"参数 → 物理量 → 改哪里"这条主线上的必经节点，而它们要么不在索引里，要么只在 `use` 的一行 "(N further occurrence(s) ignored)" 里。外来 agent 会以为已经查到答案（数字、默认值、几个 site 都有），实际拿到的是一张缺了中间节点的地图。

优先级：**先修缺陷 4（索引戳，让答案可被判新旧）**，再修缺陷 1/2（常量与字段进索引，Q4/Q8 立刻复活），再修缺陷 3（gate 分层，止住假耦合），最后修缺陷 5（knife 结构化）。

---

## 附：可复现

Python：`C:\Users\dell\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe`
工作目录：`cd 'K:\JOREK_code_data'`
jq.py：57831 B，md5 `0A9750D9DACA93780038A5593F9C37B9`
原始输出落盘（每条首行为 `$ jq.py <args>`，其后原样）：会话目录 `final\` 下
`q1_nml.txt q1_use.txt q2_nml.txt q2_use.txt q3_nml.txt q3_use.txt q3_chain.txt q3_who_initial_grid.txt q4_nml.txt q4_use.txt q5_nml.txt q5_use.txt q5_search.txt q6_nml.txt q6_use.txt q7_who.txt q7_knife_grid.txt q7_knife_initial_grid.txt q8_knife_puff.txt q8_who_npp.txt`
只读 DB 探针：`probe_db_now.py` `probe_dpsi_rows.py` `probe_rows2.py` `probe_noise.py` `probe_dummy.py` `probe_comp.py` `probe_counts.py` `probe_useassoc.py`
