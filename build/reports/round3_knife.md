# Round 3 — `knife` verb 实测报告（外来 agent 视角）

被测：`K:\JOREK_code_data\jq.py knife <keyword>`；源码 `K:\JOREK_code_data\source\JOREK_sputoff_bc53cc561`
（commit bc53cc561，`feature/sputtering_official_lyl`）；索引 `K:\JOREK_code_data\db\jorek.db`。
当前编译模型 **MODEL=model600**（`jq.py builddirs`：`active MODEL = model600 | DIRS entries = 48`）。
除本文件外，未修改任何文件。

## 0. 先说一个过程性事实（影响可信度）

我这一轮跑的时候，库在**边跑边重建**：`jq.py` mtime `2026-12-09 19:41:23`，`jorek.db` 在 19:39→19:57
之间被重写过三次（`jorek.db.bak_before_rebuild` 44908544 B → 主库 4096 B/WAL 20 MB → 27 MB → 26 MB）。
期间 `knife` 间歇性崩溃，三种不同的 SQL 错误轮着来：

```
sqlite3.OperationalError: no such column: fan_in      (19:50)
sqlite3.OperationalError: no such table: var_uses     (19:52)
sqlite3.OperationalError: no such column: v.gate      (19:55)
```

而且**同一个查询在两次构建之间结果不同**：`knife xpoint` 从「28 routine(s) … 打印 14 条」变成
「9 routine(s) … 打印 9 条」；`knife boundary_conditions` 从 60 条变 23 条；`find_xpoint` 从「一条都没有」
变成「排第 8」。所以下面的引文全部取自一次性快照（`build/tmp_knife_snapshot.txt`，19:57，库健康时）。

这不只是我的运气问题——**索引没有版本号、没有 `build_meta` 表、`knife` 不检查 schema 是否就绪**，
外来 agent 在重建窗口里会拿到随机的、甚至崩溃的结果。见缺陷 D5。

---

## Q1: 我要改双零点网格的构建规则

```
命令: jq.py knife double_xpoint
工具答:
  2 routine(s) mention 'double_xpoint'; ranked modification entry points:
    grid_double_xpoint   grids/grid_double_xpoint.f90:1   [subroutine]  fan_in=2  [production]
        <- core/mod_flux_grid.f90:52  in flux_grid
        <- jorek2_main.f90:465  in JOREK2
    grid_double_xpoint_inside_wall   grids/grid_double_xpoint_inside_wall.f90:1   fan_in=2
        <- core/mod_flux_grid.f90:49  in flux_grid
```

候选排序：**两个都合理**，而且正好是用户在做的那两件事（`double_null` 双零点 + grid-to-wall）。
唯一的问题是：工具没说**哪一个才是你现在这条路径上的**。答案在 `core/mod_flux_grid.f90:42-52`：
`if ((xcase >= UPPER_XPOINT) .or. (grid_to_wall .and. n_wall_blocks > 0) .or. RZ_grid_inside_wall)` 进门，
`if (grid_to_wall)` 支里 `xcase == UPPER_XPOINT .and. n_wall_blocks == 0` 走 `grid_upper_xpoint_wall`(:45)，
否则走 `grid_double_xpoint_inside_wall`(:49)；不是 `grid_to_wall` 才走 `grid_double_xpoint`(:52)。
这两个调用点工具都列出来了，但**没有 `when:` 行**（旧库有，新库这条 ctx 丢了），所以外来 agent 得自己读 `flux_grid`。

我核对源码：`source/JOREK_sputoff_bc53cc561/grids/grid_double_xpoint_inside_wall.f90`（全文一个 subroutine）。
确认它就在做这件事：`:145-170` 读 `ES%psi_xpoint(1/2)`、按 `xcase == DOUBLE_NULL` 选 `psi_bnd`、
`ES%active_xpoint == SYMMETRIC_XPOINT` 时强制 `psi_xpoint(1)=(psi(1)+psi(2))/2`、`n_grids(3)=0`；
后面 `find_strategic_points_advanced:206`、`define_central_grid:244`、`define_leg_grid:252/258/282/288`、
`define_extension_patch:313`（`do i_ext=1,n_wall_blocks`）、`finish_grid:334`。**规则确实都在这里。**
`grid_double_xpoint.f90` 是同一套逻辑的无墙版本（`find_strategic_points:163`），也对。

判定：**CORRECT**（候选对，但选哪条路径缺门控）

缺什么：①`grid_to_wall`/`n_wall_blocks`/`xcase` 这个「三选一」的判定该直接印在候选下面
（`use n_wall_blocks` 能拿到，`knife` 却不用）；② 两条候选的 doc 在新库里是**空**的、旧库里是**同一句复制**
（"…inclduing a single x-point"，连拼错的 inclduing 都一样），等于没有区分度。

---

## Q2: 我要改 RZ 网格重建时怎么找 X 点

```
命令: jq.py knife find_RZ
工具答:
  11 routine(s) mention 'find_rz'; ranked modification entry points:
    verify_nearest_position   particles/initialisers/initialisers_ICS.f90:183  fan_in=1  [production]
        Verify that a particle placed by find_RZ can be re-located by find_RZ_nearby after a tiny perturbation…
    neutral_outer_domain_resolve   particles/mod_neutral_outer_domain.f90:385  fan_in=1  [production]
        Resolve the vacuum transit of one lost neutral marker…
    find_RZ_single   grids/grid_utils/find_RZ.f90:101  fan_in=1
```

候选排序：**不合理，前两名都是噪声**。
`verify_nearest_position` 的 doc 自己写着 "Verify that …"，它是初始化器里的自检函数；
`neutral_outer_domain_resolve` 是中性粒子穿真空，跟找 X 点毫无关系——它只因为 doc 里出现 "find_RZ" 三个字母被召回。
真正的旋钮 `find_xpoint`（`models/equil_info.f90:446`，fan_in=21）排在 6 名之后（被 `[:14]` 之外或末尾挤掉）。

我核对源码：
- `grids/grid_utils/finish_grid.f90:563-570`：`update_neighbours_basic:564` → `update_boundary_types:565` →
  `find_axis:569` → **`if (xpoint) call find_xpoint(my_id, node_list, element_list, psi_xpoint, R_xpoint, Z_xpoint,
  i_elm_xpoint, s_xpoint, t_xpoint, xcase, ifail)` :570**。
- `models/equil_info.f90:446` `find_xpoint(...15 args)`：`r_margin = 0.015*R_geo`、`fac_axis_xpoint = 4`，
  遍历所有单元 × `n_gauss²` 高斯点累积 `ps_s/ps_t`，有 `include_pt_lw/include_pt_up` 过滤和 `found_upper/found_lower`。
  **全树唯一一个从 psi 算出 X 点位置的地方。**
- `models/equil_info.f90:194`（`update_equil_state` 里）也调它，取到 `ES%psi_xpoint` 后
  `:210-218` 才定 `ES%active_xpoint = LOWER_XPOINT / UPPER_XPOINT`——这就是 Q1 里 `SYMMETRIC_XPOINT` 分支的上游。
- 另外 `find_RZ`（`grids/grid_utils/find_RZ.f90:1`，fan_in=111）是「(R,Z)→(element,s,t)」的通用几何工具，
  改它对「找 X 点」没用，改它会把 63 个文件一起带走。

判定：**MISLEADING**（把自检函数排第一，把唯一旋钮埋掉；且把通用工具 `find_RZ` 混在候选里）

缺什么：需要「谁真正算 X 点」这类语义锚点。工具手里有 `chain` / `hot` / `use`，`knife find_RZ` 却一句"这条链"
都没给；`find_xpoint` 的 doc 是 "Routine determines the position(s) of the xpoint(s)."——只要按 doc 做一次
"xp**point**"精确匹配（而不是 doc 里任意出现 `find_RZ` 字样）就能排到第一。

---

## Q3: 我要改喷气阀门的位置判定

```
命令: jq.py knife puff   （另跑 jq.py knife valve，结果只有一条，同一个函数）
工具答:
  5 routine(s) mention 'puff'; ranked modification entry points:
    initialize_settings_from_puff_ctrl   particles/mod_particle_puffing.f90:65  fan_in=1
        <- particles/mod_particle_puffing.f90:281  in new_particle_puffing
    initialize_puff_valve   particles/mod_particle_puffing.f90:210  fan_in=1
        1. checks whether a specific valve has been initialized properly, i.e. whether it has a valid type, and if it is within the domain 2. if initialized properly, determine i…
        <- particles/mod_particle_puffing.f90:272  in new_particle_puffing
    do_particle_puffing   particles/mod_particle_puffing.f90:358  fan_in=1
        <- particles/kinetic_main.f90:321  in kinetic_main
```

候选排序：**合理**。`initialize_puff_valve` 就是「位置判定」，doc 也把它讲清楚了，调用点直接指到
`new_particle_puffing`。`knife valve` 单独搜只返回它这一条，交叉验证成立。

我核对源码：`source/.../particles/mod_particle_puffing.f90:210-249`。确认：
`:218 valve = valves(valve_num)`；`:220 select case (trim(valve%type))`；
`case ('none')` :222 报错停；**`case ('circ')` :228 → `call find_RZ(..., valve%R_valve_loc, valve%Z_valve_loc,
new%val_R, new%val_Z, new%val_i_elm, new%val_s, new%val_t, ifail)` :229-230**；
**`case ('poly')` :232 → 取前两点中点 `sum(valve%poly_R(1:2))/2.d0, sum(valve%poly_Z(1:2))/2.d0` :233-234**；
`:242-247 ifail/=0 → "maybe it was placed outside of the grid?" + stop`；
`:249 new%vector_normal = wall_normal_vector(..., new%val_i_elm, new%val_s, new%val_t)`。
**位置判定 + 法向全在这一个函数里，改它就对了。**

判定：**CORRECT**

缺什么：这个函数的 doc 说了"有 type 分支"，但没说 `circ` 用 `R_valve_loc/Z_valve_loc`、
`poly` 用 `poly_R/poly_Z` 的中点、而且**只取中点**（多段 poly 只认前两点）。外来 agent 想改"多边形阀门的判定"，
必须知道 `select case` 在 :220、`poly` 分支只用了 `1:2` 这一点——工具只说"determine its location"，不够。

---

## Q4: 我要改边界条件在壁面上的施加方式

```
命令: jq.py knife boundary_conditions
工具答:
  23 routine(s) mention 'boundary_conditions'; ranked modification entry points:
    boundary_conditions   models/model001/mod_boundary_conditions.f90:24   fan_in=1  [model-copy]
        <- matrix/construct_matrix_mod.f90:775  in construct_matrix
    boundary_conditions   models/model002/mod_boundary_conditions.f90:26   fan_in=0  [model-copy]
        <- nothing calls this by name (dead or callback-only)
    boundary_conditions   models/model003/mod_boundary_conditions.f90:26   fan_in=0  [model-copy]
        …（后面还有 model004/180/183/199/303/305/306/307/333/401/500 …，共 14 条打印）
```

候选排序：**严重不合理，而且危险**。打印出来的 14 条**全是 model 副本**，而
`grep model600` 在整段输出里 **0 命中**；`jq.py build mod_boundary_conditions` 明确写着
`[COMPILED] models/model600/mod_boundary_conditions.f90 806 lines (model=model600)`，其余 `[DEAD]`。
更糟：排第一的 `models/model001` 是**死副本**，却挂着一条真实生产调用点 `construct_matrix_mod.f90:775`——
外来 agent 照它去改 model001，**编出来的二进制不会变（模型 600 编译的是另一份）**。

我核对源码：
- `models/model600/mod_boundary_conditions.f90:26-803`：整个文件就一个 `boundary_conditions(my_id, node_list,
  element_list, bnd_node_list, local_elms, ...)`；`:84` 声明 `apply_psi_BC / apply_current_BC / apply_cs /
  apply_dirichlet_1234 / apply_dirichlet_all`；Dirichlet 掩码 `:322-333` 逐分量判断
  `bcs(bnd_type)%dirichlet%psi/u/zj/w/rho/T/Ti/Te/Vpar/rhon/rho_imp/nre`；`:336` 注释
  "If special conditions apply (e.g. freeboundary, mach1), do not apply Dirichlet even if specified in the namelist"；
  `:337-339` 三个 `cycle` 门控。**壁面 BC 就是这里。**
- `matrix/construct_matrix_mod.f90:775` 的 `call boundary_conditions(...)` 是它唯一的调用点。
- model600 里**根本没有** `apply_Dirichlet_BCs / apply_Mach1_BCs / apply_U_sheath / apply_RMP_BCs`
  （那些只在 model333，而 model333 在 MODEL=600 下是死的）；同理 `boundary_matrix_open` 也是同一模式：
  `jq.py knife boundary_matrix_open` 把 `models/model001`（fan_in=3）排第 2，model600 那份不出现。

判定：**WRONG**（这是六个里最危险的一个：候选全对名字、全错文件）

缺什么：必须按**当前编译集合**过滤（DB 里就有 `build_files.compiled` 字段和 `build_models` 表），
同名副本只出编译的那一份 + 一行 `also defined in`；`fan_in` 对同名副本必须标 `ambiguous`（见 D2）。

---

## Q5: 我要改时间步进里粒子部分的一个步骤

```
命令: jq.py knife timestep
工具答:
  22 routine(s) mention 'timestep'; ranked modification entry points:
    timesteps   diagnostics/postproc/exec_commands.f90:780   [subroutine]  fan_in=1  [tool]
        List all existing restart files
    node_list_deltas_to_values   particles/mod_fields_hermite_birkhoff.f90:538  fan_in=1
        Subtract deltas from values to get the values at the previous timestep…
    do_read   particles/mod_fields_hermite_birkhoff.f90:297  fan_in=2
  …14 条里没有任何一条是时间步驱动，evolve_particle_group 也不在
```

候选排序：**不合理。第一名是后处理里「列 restart 文件」的命令（tools 类）**，其余是 pusher 和字段读取工具。
真正的两处切口都没出现：
- `do_jorek_timestep`（`core/mod_jorek_timestepping.f90:264`）——每步的驱动，`fan_in=0` → 直接沉底；
- `evolve_particle_group`（`particles/mod_particle_evolution.f90:30`，fan_in=1）——每步里粒子那一整段。

我核对源码：
- `core/mod_jorek_timestepping.f90:66` `procedure :: do => do_jorek_timestep`，`:264 subroutine do_jorek_timestep`
  （doc："Perform a single jorek timestep…"）。`who do_jorek_timestep` 说
  "0 call site(s) … reached through TYPE-BOUND binding(s)"，14 个 `%do(...)` 点，包括
  `particles/kinetic_main.f90:306/321/395/408`、`particles/mod_event.f90:496/498`。
  **它是活的，只是没名字调用。**
- `particles/mod_particle_evolution.f90:74 call with(sim,counter)`，`:80 select case (part_group%coupling_scheme)`
  → `'ncs'/'ics' → evolve_ncs_ics :82/:84`、`'rep' → evolve_REs :86`、`'epf' → evolve_epf :88`。
  这就是「粒子部分的一个步骤」的旋钮（按耦合方案分派）。
- 用准确名字再问才拿得到：`jq.py knife do_jorek_timestep` → 1 条，带
  `<- type-bound only: jorek_timestep_action%do`；`jq.py knife evolve` → `evolve_particle_group :30`
  排第 2，`<- particles/kinetic_main.f90:383`。

判定：**MISSING**（正确候选存在，但被 `fan_in=0 → 40 分` 和 `[:14]` 双重埋掉；只有「先知道名字」的人才能问出来）

缺什么：① `fan_in=0` 不等于死（`type_bindings`/`tb_calls` 表里明明有 388 条 type-bound 边，`knife` 不用）；
② 打印时说明「已截断，22 选 14」；③「时间步进」这种词该有一条 `hot`/`chain` 的**结构路径**，
   而不是把 14 个含 "timestep" 字样的工具函数按 fan_in 平铺。

---

## Q6: 我要改平衡态初始化的输入读取

```
命令: jq.py knife eqdsk      → 读 EQDSK 那一路（正确）
      jq.py knife initialise_parameters → 读 namelist 那一路（错误）
工具答:
  knife eqdsk:
    read_eqdsk_equil   models/equilibrium.f90:774   [subroutine]  fan_in=1  [production]
        <- jorek2_main.f90:549  in JOREK2
  knife initialise_parameters:
    setup_solvers   core/mod_jorek_timestepping.f90:86  fan_in=1
        Initialise parameters for the solvers used in JOREK…
    initialize_square_grid_parameters   particles/tests/mod_projection_helpers_test_tools.f90:60  fan_in=1  [test]
```

候选排序：**一半对一半错**。问 `eqdsk` 时给的 `read_eqdsk_equil :774` 完全正确；
但问 `initialise_parameters`（= 读 namelist）时，打印的 14 条里 **`models/model600/initialise_parameters.f90:2` 一条都没有**
——排在 19/25，被 `[:14]` 截掉；第一名是 `setup_solvers`（名字里带 "initialise parameters" 而已），
第二三名是两个 `particles/tests/` 的测试辅助函数。`knife equilibrium` 同病：真正的
`equilibrium`（`models/equilibrium.f90:1`，fan_in=5）被排在 15/15 的最后一条。

我核对源码：
- `models/equilibrium.f90:774-835` `read_eqdsk_equil(...)`：banner → `get_eqdsk_style :812`（err 就 `stop`）→
  `get_eqdsk_dimensions :818` → 分配壁 → `get_data_from_eqdsk :827`；`:837` 注释
  "Manipulate psi from eqdsk (same as in grid_inside_wall)"，`:838-843` 逐点 5 点 Taylor。
  主程序 `jorek2_main.f90:548-549`：`if (equil) then / call read_eqdsk_equil(...)`，在
  `if(.not. regrid_from_rz)` 里（`:514`）。**EQDSK 这一路正确。**
- `models/model600/initialise_parameters.f90`：`:1` doc "Initialise input parameters and read the input namelist"；
  `:21-22 namelist /in1/ tstep, nstep, ...`；`:254-265` 真正的读：
  `open(42,file=filename,status='old',action='read',iostat=ierr)` / "ERROR: COULD NOT OPEN NAMELIST FILE" /
  `read(42,in1)` / 否则 `read(5,in1)`；`:277-284` 另读 `R_Z_psi_bnd_file`。**namelist 这一路也在它里面。**
  但它 fan_in=0（编译副本无人按名调用；真正的 36 个调用点全被记在 model001 死副本上）。
- `jorek2_main.f90:504-505`：`#if JOREK_MODEL == 180 → initialise_equilibrium`，否则走 `regrid_from_rz` 分支。
  所以 `knife initialise_equilibrium` 给的那条 model180 副本对当前模型是死的。

判定：**MISLEADING**（EQDSK 路对，namelist 路给了彻底无关的东西）

缺什么：① 同 Q4 的编译集合过滤；② 名字里 "initialise" 的工具函数太多，应要求 **doc 里出现
   `namelist`/`read`** 才算候选（DB 里有 `nml_vars` 表，`knife` 不用）；③ 该在候选下直说
   「namelist 读在 `:254`，文件级开关是 `regrid_from_rz`（默认 `.false.`，`preset_parameters.f90:63`）」。

---

# 汇总

## 6 个需求的判定

| # | 需求 | 判定 | 一句话 |
|---|---|---|---|
| Q1 | 双零点网格构建规则 | **CORRECT** | 两条候选都对（两个 builder），只缺"走哪条"的门控 |
| Q2 | RZ 重建时怎么找 X 点 | **MISLEADING** | 第 1 名是自检函数，唯一旋钮 `find_xpoint`(fan_in=21) 被埋 |
| Q3 | 喷气阀门位置判定 | **CORRECT** | `initialize_puff_valve :210` 正中靶心，调用链也对 |
| Q4 | 壁面边界条件施加 | **WRONG** | 14 条候选全是死副本；唯一编译的 model600 版一条都没印 |
| Q5 | 时间步里粒子的一步 | **MISSING** | `do_jorek_timestep`/`evolve_particle_group` 都被 `fan_in=0→40` + 14 条截断埋掉 |
| Q6 | 平衡态初始化输入读取 | **MISLEADING** | EQDSK 路对；namelist 路（真正的那份 :254）没进榜 |

## 最重要的 5 条缺陷

**D1. 死模型副本淹没候选列表（最严重，Q4 全错的原因）**
- 现象：`knife boundary_conditions` 打印 14 条，**全是 `models/modelXXX` 副本**，唯一 `[COMPILED]` 的
  `models/model600/mod_boundary_conditions.f90:806 行` 一次都没出现；第 1 名是 `[DEAD]` 的 model001 副本。
- 证据：`jq.py build mod_boundary_conditions` → `[COMPILED] model600/… (model=model600)` / `[DEAD] model750,711,712,710…`；
  `knife boundary_conditions` 输出里 `model600` 命中 0 行。同一模式在 `knife boundary_matrix_open`、
  `knife initialise_parameters`、`knife initialise_equilibrium` 上重复（`model180` 副本被当成唯一候选）。
- 修法：knife 的候选查询 JOIN `build_files.compiled`（字段就叫 `compiled`，`jq.py build` 已经在用）；
  同名副本只输出编译的那一份，其余收进 `also defined in:`；没有任何编译副本时明确写
  "none of the copies is compiled for MODEL=xxx"。

**D2. 同名副本的 `fan_in` 是错配的（D1 的根，比 D1 更隐蔽）**
- 现象：model600 的 `boundary_conditions` `fan_in=0`，而真正调它的那 1 个生产调用点被记在 model001 死副本上。
- 证据：`calls` 表 `matrix/construct_matrix_mod.f90:775` 一条，`callee=boundary_conditions`、
  `resolved_id=945`、`how='ambiguous:21'`；id 945 = `models/model001/mod_boundary_conditions.f90:24`，
  而编译的 model600 = id **1179, fan_in=0**。`who initialise_parameters` 同样：36 个调用点全归 model001，
  model600 版 0。`README.md:238-245` 自己也承认过这一类 bug（"interface dispatch credits … the first candidate"）。
- 修法：build 阶段用 MODEL 变量做**模型消歧**（同名副本里只有一份进编译单元），或至少让 `fan_in`
  对 `how LIKE 'ambiguous%'` 的符号显示 `fan_in≈N(ambiguous)` 并在排序里按"最坏情况"处理（当成高扇入的公共旋钮）。

**D3. `fan_in=0` 被当成"死"，但这里是 type-bound / 泛型接口的天下**
- 现象：`score()` 对 `fi in (None,0)` 给 **40 分**（比 fan_in=8 的 28 还差），文案
  "nothing calls this by name (dead or callback-only)"。结果 `do_jorek_timestep`（每步驱动）、
  `new_particle_puffing`（喷气构造器）都被判"死"。
- 证据：`core/mod_jorek_timestepping.f90:66 procedure :: do => do_jorek_timestep`，`who` 报 14 个 `%do(...)`
  间接调用点（`kinetic_main.f90:306/321/395/408`、`mod_event.f90:496/498`）；
  `mod_particle_puffing.f90:57-59 interface particle_puffing; module procedure new_particle_puffing`，
  调用写成 `puff_actions(i) = particle_puffing(...)`（`kinetic_main.f90:228`）。DB 里已有 `type_bindings`/`tb_calls`，
  knife 不用。
- 修法：`fan_in=0` 时先查 `type_bindings`（`impl=name`）与 `interfaces` 成员，若有则改标
  `fan_in=0 (indirect: N type-bound + M interface)`，分数按间接数算，别直接扔 40。

**D4. 静默截断 14 条，`fan_in` 高的真旋钮被挤掉**
- 现象：`:570 r2 = sorted(r, key=score)[:14]`，header 只报总数（"22 routine(s) mention 'timestep'"），
  不说"已截断"。被挤掉的有：`find_xpoint`(fan_in=21, 在 `knife xpoint` 里第 8/9 才出现)、
  `equilibrium`(`models/equilibrium.f90:1`, fan_in=5, 在 `knife equilibrium` 里第 15/15)、
  `models/model600/initialise_parameters.f90:2`(第 19/25，直接没印)。
- 证据：上面各 Q 的原始输出；`knife xpoint` 报 "9 routine(s)" 却已包含 `find_xpoint` 第 8 位，
  而 `knife timestep` 报 22 条只印 14，`do_jorek_timestep` 完全不在。
- 修法：① 打 `showing 14 of N (score 1..44)`；② 加一节 **"高扇入的真旋钮"**（`fan_in>=8` 且 doc 讲行为），
  按 `fan_in` 降序单列 3 条；③ 排序键里加一个"是否被 `use`/`nml` 门控"的加分项。

**D5. 索引无版本、knife 不检查 schema，重建窗口里给出随机结果**
- 现象：本轮 `jq.py`/`jorek.db` 同时在被重写（19:39→19:57 三次），`knife` 先后抛出
  `no such column: fan_in`、`no such table: var_uses`、`no such column: v.gate`；同一查询 `knife xpoint`
  在两次构建间从「28 条/印 14」变成「9 条/印 9」。
- 证据：见本文 §0 的时间线与三段 traceback；`db/` 下 `jorek.db.bak_before_rebuild`(44908544 B)
  与重建中的 `jorek.db`(4096 B + WAL) 并存；`symbols` 表列从 `…fan_in…` 变回 `…called_by`，
  `build_meta` 表在新库里不存在。
- 修法：① 库里写入 `build_meta(build_id, git_commit, model, built_at)`，每个 verb 启动时打印一行版本；
  ② `v_knife` 入口先做一次 schema 自检（`PRAGMA table_info(symbols)` 里有没有 `fan_in`），缺什么就
  报"索引正在重建，请稍后重试"而不是抛 Python traceback；③ 重建走临时文件 + 原子 rename，别让读者看到半成品。

（附：第 6 条小缺陷——**doc 是唯一的行为信号，而这里 doc 是空的或复制错的**：
`grid_double_xpoint` 与 `grid_double_xpoint_inside_wall` 的 doc 在新库为空、旧库是同一句
"…inclduing a single x-point"，于是 `+4 无文档惩罚` 恰好把唯一有用的两条往下压。修法见 D4③。）

## 总评

**6 个需求里，候选完全对的只有 2 个（Q1、Q3）；半个对 2 个（Q2 的 `find_RZ` 家族、Q6 的 EQDSK 路）；
错 1 个（Q4）；漏 1 个（Q5）。**

按"外来 agent 拿着答案能不能直接下手"算：Q3 能（直接改 `initialize_puff_valve :210`）；
Q1 能但要自己读 `flux_grid` 判断走哪条；Q2/Q5/Q6 不能（要么改错文件，要么得先知道名字再问第二次）；
Q4 **危险**——会去改 `models/model001` 那份死副本，编出来的二进制毫无变化。

根因不是排序公式，是**候选集本身**：name/doc 子串匹配 + 不看编译集合 + 不看类型绑定/接口 + 硬截断 14。
公式（`fan_in=0→40`、`+4 无文档`、`+6 test`）在候选集干净时基本合理，在 JOREK 这种树上是给噪声排序。

## 专门回答：`knife` 的 "fan_in 越小越好" 在真实代码上有反例吗？

**有，而且两个方向都有，不是偶发。**

### 反例 A — `fan_in=1` 但那是纯工具/自检/别的模型的死件，改它没用

| 函数 | fan_in | 它其实是什么 | 在哪被排到第几 |
|---|---|---|---|
| `verify_nearest_position` `particles/initialisers/initialisers_ICS.f90:183` | 1 | 自己的 doc 就是 "**Verify** that a particle placed by find_RZ can be re-located … after a tiny perturbation"，初始化器里的自检 | `knife find_RZ` **第 1** |
| `timesteps` `diagnostics/postproc/exec_commands.f90:780` | 1 `[tool]` | "**List** all existing restart files"，后处理命令 | `knife timestep` **第 1** |
| `node_list_deltas_to_values` `particles/mod_fields_hermite_birkhoff.f90:538` | 1 | "Subtract deltas from values"，纯算术工具 | `knife timestep` **第 2** |
| `boundary_matrix_open_chi_correction` `models/model180/…:192` | 1 `[model-copy]` | 只有 model180 用，MODEL=600 下是死代码 | `knife boundary_matrix_open` **第 1** |
| `initialize_square_grid_parameters` `particles/tests/…test_tools.f90:60` | 1 `[test]` | 测试辅助 | `knife initialise_parameters` **第 2** |

这五个"调用方只有 1 个"的函数，没有一个是"改行为要动的地方"：三个是工具/自检，两个是死模型/测试。

### 反例 B — `fan_in` 很高，但它才是唯一的旋钮

| 函数 | fan_in | 为什么它是旋钮 | 在 knife 里被排到 |
|---|---|---|---|
| `find_xpoint` `models/equil_info.f90:446` | **21** | 全树**唯一**从 psi 算 X 点位置的地方（`grids/grid_utils/finish_grid.f90:570` 与 `models/equil_info.f90:194` 调它），X 点坐标定了下游 `ES%active_xpoint` | `knife xpoint` **第 8/9** |
| `find_RZ` `grids/grid_utils/find_RZ.f90:1` | **111**（63 文件） | 「(R,Z)→(element,s,t)」的唯一实现；阀门落点、粒子定位全靠它 | `knife find_RZ` **前 6 名里没有** |
| `update_boundary_types` | **15** | 边界类型语义的单一入口 | `knife xpoint` 里排第 7 |
| `boundary_conditions`（model600 编译版） | 记为 **0** | 唯一的壁面 BC 施加点（`construct_matrix_mod.f90:775` 是它唯一调用方） | `knife boundary_conditions` **一条都不印** |

**结论**：`fan_in` 能区分的是「被 100 处调用的通用几何工具」和「叶子」，但它区分不了
「叶子但没用」和「叶子且唯一」。而 JOREK 这棵树恰好把这个盲区放到最大：
一个名字 21 份 model 副本（fan_in 归错副本）、type-bound `%do` 与 `interface` 让真实调用看不见、
`diagnostics/`+`particles/tests/`+`particles/examples/` 里有上百个 fan_in=1~2 的工具函数。
在这种树上，"fan_in 越小越好"会**系统性地**把 `verify_nearest_position` 排在 `find_xpoint` 前面。

要修，得把判据从"扇入"换成"**是不是旋钮**"：① 在不在当前编译集合里（`build_files.compiled`）；
② 是不是叶子（含类型绑定/接口间接）且 doc 讲的是**行为**而不是"list/verify/read"；
③ 有没有 nml/`use` 门控（`nml_vars`/`var_uses` 里现成）。
扇入只该用来**降权**（别再改那些 100 处调用的几何工具），不该用来**选**。
