# round3 —— 外来 agent 视角：README.md / FACTS.md 文档可用性审查

审查对象：`K:\JOREK_code_data\README.md`(36 KB, 635 行)、`K:\JOREK_code_data\FACTS.md`(80 行)
审查方式：只读文档 → 严格按文档执行每条示例 → 与源码/DB 实测核对
审查日期：2026-12-09　审查者：外来 agent（先前从未接触本工具与 JOREK 代码）
所有实测命令前缀：`& C:\Users\dell\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe -X utf8 K:\JOREK_code_data\jq.py <verb> ...`

> ⚠ **版本快照说明（重要）**：审查进行到 19:40 时，`jq.py` 被外部改动（945 行 / 11 个 verb → 1054 行 / 17 个 verb，`--help` 文档字符串重写）。`README.md`(18:12) 与 `FACTS.md`(18:10) **未同步改动**。
> 本报告凡是涉及 `jq.py` 行为的结论，都注明了它属于"开审版本"还是"改版后"。凡涉及 README/FACTS 的结论，两者全程未变，不受影响。

---

## 第一部分：只读文档后，外来 agent 脑中的模型

### 应该怎么开始（文档字面给出的路径）

README 给了明确的 5 步阅读序列（§2）：
1. 先读 `FACTS.md`（30 秒，build stats + top-25 被调用表）
2. 再读 `jsonl/cards_modules.jsonl`（一行一个模块，含被多少文件 import）
3. 再读 `jsonl/cards_procs.jsonl`（一行一个过程，含 `at`/`doc`/`calls`/`called_by`/`copies`/`scope`，按 fan-in 排序）
4. 再读 `jsonl/cards_files.jsonl`（一行一个文件，含 header/模块/uses/params/namelists/`reach_depth`）
5. 最后才打开 `at:` 坐标处的真实 `.f90`

同时 §2 的 "First choice is jq.py" 给出 14 条一行命令，覆盖 find/who/call/mod/file/chain/entry/hot/nml/comp/build/builddirs/changed/search。

### 读完文档后应该建立的模型（文档实际传达的）

**verb 与"答什么问题"**（文档列出的 14 个）：

| verb | 文档承诺回答 |
|---|---|
| `find <name>` | 这个名字在哪里定义；若多份定义带 model 重复警告 |
| `who <name>` | 谁调用它（按调用文件分组） |
| `call <name>` | 它调用了谁（已解析目标，带 file:line） |
| `mod <module>` | 模块文档、成员、被 import 次数 |
| `file <substr>` | 文件卡片：header、uses、定义的过程 |
| `chain <A> <B> [maxd]` | 最短已解析调用路径 |
| `entry` | 96 个 program/可执行 |
| `hot [n]` | 被调用最多的过程，噪音已折叠 |
| `nml [keyword]` | namelist 的 **key**（不只是组名） |
| `comp [keyword]` | 派生类型的**分量**（物理旋钮所在层） |
| `build [substr]` | 这个文件在不在二进制里 |
| `builddirs` | DIRS 列表 + basename 冲突 |
| `changed [keyword]` | 与 github/develop 不同的文件 |
| `search <text>` | 全文检索所有文档 |

**三条"你真正会用到"的链**（§3）：启动链（jorek2_main L246→L587）、每步时间循环、粒子 `kinetic_main` 独立可执行。

**模型层面的关键认知**：
- 树里有 21~203 个 model 目录，每个有自己的 `boundary_conditions`/`sources`/……，只有一份被编译 → 先解析 model（`Makefile.inc` 的 `MODEL=`）再读 `models/model<N>/`
- 物理旋钮（`weight_factor`/`diff_perp_alpha`/`supers_ratio_puff`/`nametag`）是**派生类型分量**，不是子过程 → `find`/`who`/`hot` 都查不到，必须用 `comp`
- 泛型接口（`interp_RZ`/`interp`）的 `called_by` 恒为 0，必须用 `name_calls` 计数
- `call` 与 `who` 是两个方向：`call` = 出边，`who` = 入边
- `build_*` 表是"在不在二进制"、`reach_depth` 是"能不能被 program 到达"，二者不同

**组合方式**（文档暗示的）：`find` → 拿到 `at` → `file`/`mod` 看上下文 → `call`/`who` 看两侧 → `chain` 验证路径 → 最后打开源码。

---

## 第二部分：文档示例逐条核对

说明：README §2 给出 14 条 verb 示例；`--help` 给出 11 条 + 6 条 worked example。下表逐条跑，记录"文档说的" vs "实际"。

| # | 文档命令 | 实际输出 | 一致? |
|---|---|---|---|
| 1 | `jq.py find initialise_equilibrium` | `1 definition(s): models/model180/initialise_equilibrium.f90:5` | ✅ 一致（`--help` 与 README 都称"only 1 definition"） |
| 2 | `jq.py who grid_double_xpoint` | `2 call site(s)` → `core/mod_flux_grid.f90:52`、`jorek2_main.f90:465`，并注明后者在 `if(restart...)/if(regrid)` 下 | ✅ 一致（`--help` 的 worked example 完全吻合） |
| 3 | `jq.py call initialise_equilibrium` | `14 call sites, 14 resolved`，逐条 file:line + 解析方式 | ✅ 一致 |
| 4 | `jq.py mod mod_interp` | 模块坐标 + doc + `declares 28 symbols` + 每个成员行号 | ✅ 一致（`--help` 称 28 members） |
| 5 | `jq.py file mod_particle_wall_interaction` | `2632 lines reach_depth=1 changed=M` + modules/header/defines/uses；`defines:` 列出 25 项 | ✅ 一致；README §7b 称"23 procedures"，`file` 列 25 项（其中 `wrong_interaction_type` 等 guard/诊断项使计数口径不同），差 2 项文档未解释 |
| 6 | `jq.py chain JOREK2 grid_flux_surface 3` | `path in 1 hop(s): grid_flux_surface jorek2_main.f90:472 -> grids/grid_flux_surface.f90:1`，并附 when 条件 `if(restart)/if(regrid)` | ✅ 命令可跑通；⚠ **返回的这条路径落在 README 自己标注的"DOES NOT WORK CURRENTLY"死块里**，见问题 M3 |
| 7 | `jq.py entry` | `96 programs: diagnostic=44 main=2 other=9 test=39 tool=2`，分组列出 | ✅ 一致（96 与 README 一致） |
| 8 | `jq.py hot 5` | 三列 `n_calls / n_files / n_res`；顶部 `interp_RZ 420 69 12`（subroutine）与 `interp_RZ 420 69 408`（interface） | ✅ 可跑；⚠ 列语义文档未解释，见 M4 |
| 9 | `jq.py nml n_leg_out` | `1 distinct key(s) (17 declarations)` + meaning + default + `used at : 28 sites -> jq.py use n_leg_out`（改版后为 **25** sites） | ✅ 一致；⚠ 提示了一个**文档从未提及的 verb `use`**，见 U1 |
| 10 | `jq.py comp diff_perp_alpha` | `type_wall_act_config%diff_perp_alpha real*8 @ models/phys_module.f90:1077 = 0.2d0` + 中文注释 | ✅ 与 README §5 trap5 引用的输出逐字一致 |
| 11 | `jq.py build mod_particle` | `21 file(s); active MODEL = model600` + 每条 `[COMPILED]` + 行数 | ✅ 一致 |
| 12 | `jq.py builddirs` | `active MODEL = model600 | DIRS entries = 48 | missing on disk = 1` + 目录清单 | ✅ 一致 |
| 13 | `jq.py changed grid` | `111 files differ from github/develop; 10 match 'grid'` + 文件清单 + 40 个符号提示 | ✅ 一致（`--help` worked example 称 10 changed files） |
| 14 | `jq.py search <text>` | `25 hits:` 按 `[file]`/…… 分组，每条带 `@ path` 与摘要 | ✅ 一致（README 未给具体 query，行为符合描述） |
| 15 | `jq.py --help` | **开审时**只列 11 个 verb（无 `comp`/`build`/`builddirs`/`use`/`dead`/`knife`）；**19:40 工具被改版后**列全 **17** 个，并新增 "THE THREE WORKFLOWS" 三节 | ⚠ 开审时 ❌ 不一致；改版后 ✅。README 始终未同步（见 A1） |
| 16 | README §5 trap5 示例 `python jq.py comp diff_perp_alpha` 后的注释 `= 0.2d0` | 实际输出确有 `= 0.2d0` | ✅ |
| 17 | README §6 `grep -m1 '"name": "initialise_equilibrium"' cards_procs.jsonl \| python -m json.tool` | JSON 键格式为 `"name": "..."`（带空格），grep 模式吻合；但本机 **没有 `grep`**（PowerShell） | ⚠ 见 M2 |
| 18 | README §2 `grep '"module": "mod_interp"' edges_uses.jsonl` | `edges_uses.jsonl` 的键是 `{"from","to","module","only"}`，`"module": "mod_interp"` 可匹配 | ✅ 格式对；⚠ 同样受 M2 影响 |
| 19 | README §2 `grep '"to": "grids/grid_utils/find_RZ.f90' edges_calls.jsonl` | 实测 **120** 行匹配 | ✅ 格式对 |
| 20 | README §2 的 3 条 SQL 配方 | #2 `namelist_groups` ✅ 可执行；#3 `uses` ✅ 可执行；**#1 三跳递归查询 ❌ 报错 `no such column: tfile`** | ❌ 见 M5 |
| 21 | README §3b `grep -n 'MODEL' Makefile.inc` | 树里 **不存在 `Makefile.inc`**（`Test-Path` = False；README §6.1 自己也承认"not in this checkout"） | ❌ 见 M6 |
| 22 | README §3b `grep -m1 '"module": "mod_equations"' cards_modules.jsonl` | `mod_equations` 存在，**但 cards_modules 里只有 2 条**（`models/model180/` 与 `models/model183/`） | ⚠ 可跑但会误导：README 用它来"找出实际编译的 model"，而这条命令只命中 2 个 model180/183，与 `model600` 的活跃配置无关（见 M7） |
| 23 | README §7 `rebuild.ps1` | 文件存在（2512 B） | ✅（未执行，只读审查不动构建） |

**小结：23 条里 14 条完全一致，5 条"能跑但有误导/需注意"，4 条明确不一致。**

---

## 第三部分：三类问题

### A. 说了但没用（文档提到、实际不存在或行为不同）—— 6 条

**A1. README 落后于工具：README 只讲 14 个 verb，工具实际 17 个（且 `--help` 已完整列出 17 个）**
⚠ **审查期间 `jq.py` 被改动过**：我开审时 mtime 18:xx、945 行、`--help` 只列 11 个 verb（无 `comp`/`build`/`builddirs`）；审查中途 19:40:18 被重写为 1054 行，`--help` 文档字符串重写为 "17 verbs"，补上了 `use`/`dead`/`knife`，并新增了 "THE THREE WORKFLOWS" 三节。
**README.md 未被同步修改**（mtime 18:12:31，635 行，仍只提 14 个 verb，`jq.py use`/`jq.py knife`/`jq.py dead` 各出现 **0** 次）。
因此问题的性质变了：不再是"help 不全"，而是**文档落后于工具**。一个外来 agent 若只看 README（用户交给他的就是这份），看不到 `use`/`knife`/`dead` 三个 verb —— 而这正是"查参数影响面"和"改行为切入点"两个工作流的唯一直接工具（详见 B1/B2/B3）。
⇒ 修法：README 的 verb 表应与 `jq.py` 的 `VERBS` dict / `_doc()` 由同一份数据生成，而不是手抄。

**A2. README §5 trap1 的 "203 model directories, not 21" 是错的**
原文："**203 model directories, not 21.** `models/model001 … model750`"
实测：`models/` 下只有 **21 个** `model*` 目录，且 `models/` 下再无其它目录；`build_models` 表 21 行；README 自己的 §6.1 也写 "models/ holds **21 model** directories"。
同一份文档前后矛盾，两处只隔约 80 行。这是全篇最容易被一眼识破、也最伤信任的一处。

**A3. README §1 的 "2,814 procedures" 是旧值**
原文（§1 末尾）："753 Fortran files / 334,604 lines / 448 modules / **2,814 procedures**"
实测：`symbols` 表中 `subroutine+function+program` = **3,221**；`cards_procs.jsonl` = 3,221 行。
README §8 与 §8 的 scale 表都写 3,221，并明确说 "procedures 2,814 → **3,221**"（是更新后的值）——但 §1 没同步。外来 agent 若从 §1 取数会取到旧值。

**A4. README §6 的 "104 files with `reach_depth = NULL`" 与 §8 的 "55" 矛盾**
实测：`files` 表 `reach_depth IS NULL` = **55**，`NOT NULL` = 698（合计 753）。
§6 说 104，§8 的 scale 表说 "reachable / unreachable = 698 / 55"。§6 的 104 是旧值。

**A5. README §8 的 "13,370 resolved edges" 是旧值**
原文（§8 表 + §8 scale 表两处）：`jsonl/edges_calls.jsonl` "13,370 resolved caller→callee edges"；scale 表 "call sites 18,348 → 13,370 resolved"。
实测：`edges_calls.jsonl` = **14,539** 行；`calls` 表 `resolved_id NOT NULL` = **14,539**。
与 FACTS.md 的 **14,539 resolved / 19,513 total** 一致。README 两处都停在旧值 13,370 / 18,348。

**A6. "753 / 751" 三处并列出现，却从不解释二者差在哪**
实测：`.f90` = **751**，`.f`（固定格式 Fortran）= **2** —— `grids/grid_utils/RFT2.f`(127 行) 与 `plots/ppplib.f`(5574 行)，合计 **753**。
§1 写 "753 Fortran files"、§6.1 写 "751 `.f90` on disk"、§8 写 "751 `.f90` / 334,604"，三处并列出现而无一句解释。数字都对，但外来 agent 容易误判为矛盾。

---

### B. 有用但没说（工具实际支持、文档完全没提）—— 7 条

**B1. `jq.py use <name>` —— 最重要的遗漏**
作用：查一个参数/全局变量**在哪些地方被读、被写**，逐条给 `file:line` + 源行文本 + 所在作用域 + `when` 条件 + `couples with` 关联变量。
实测 `use n_leg_out`：`25 site(s) (1 assign, 24 read)`，按 `broadcast_phys`/`define_leg_grid`/`flux_grid`/`grid_double_xpoint_inside_wall` 分组，每条附 `when:` 门条件。
这是回答"改这个参数会影响什么"的**唯一直接手段**，也是用户明确要求的第三个工作流（"想改某行为 → 切入点在哪"）的核心工具。
README **0 次**提到 `use`（grep 实测 0 匹配）。它只在 `nml` 输出的末尾以一句 `used at : 25 sites -> jq.py use n_leg_out` 露出——这是个"彩蛋式"发现路径，而 `comp` 的输出（物理旋钮所在层）**没有**这句提示，于是走 `comp` 路线的 agent 完全看不到它。
（工具改版后 `--help` 已补上 `use`，但 README 仍未补。）

**B2. `jq.py knife <keyword>` —— 直接对应"想改行为"工作流**
作用：`Where do I cut to change behaviour X? Ranked modification entry points.` 按 fan_in 排序列出提到该关键词的例程，每条附"谁在什么地方调用它（带 when 条件）"。
README **0 次**提到。文档里唯一接近的是 §7b 的手工表格（sputtering 管线 23 个过程逐行列出）——那是**一次性**答案，不是可复用方法。

**B3. `jq.py dead` —— 直接对应 §3a/§6b 反复强调的"死块"陷阱**
作用：列出所有坐在 `DOES NOT WORK / not working / deprecated` 注释下的调用点，并警告"a shortest-path search will happily route through these"。
实测 19 条，包括 `jorek2_main.f90:458` 那个 README 用了整整一节的篇幅去讲、却从不说"有个 verb 能一次列全"的死块。
README **0 次**提到。

**B4. `jq.py chain` 的 `--live` 参数**
README 写 `chain <A> <B> [maxd]`，但源码 `main()` 里有 `live = '--live' in args` 分支。开审版本在 jq.py:923，改版后在 jq.py:50 的 `--help` 里被标为 "(--live optional)"——即工具已自我披露，README 仍未提。
实测 `chain kinetic_main calc_fluid_yield --live` 与不带 `--live` 输出相同（当前树该路径无死块），但**参数存在**且行为可切换（`--live` 会绕开 `dead` 列出的那些死块）。

**B5. 几个"无参/特殊参数"形态 README 没写**
- `build --meta`（或 `build` 无参）：输出 `active MODEL = model600 (551 compiled / 751 files)` + `Makefile.inc present in tree: False` + 重跑指令。README 只写 `build [substr]`。**这一条恰好是 M6/C7 那个"`Makefile.inc` 不存在"问题的正解**，却没被指向。
- `nml group [kw]`：开审版本的 `--help` 就写了 "`nml group [kw]` lists groups"，README §2 **完全没提**（只有 `nml [keyword]`）。实测 `nml group` 输出 51 个 namelist 组及每组变量数。
- `nml` 无参：输出全部 **806 个 key**（142 行）。README 未说。
- `comp` 无参 / `changed` 无参：均返回全量（`comp` 1198 个分量 / `changed` 111 个文件）。README 的 `[keyword]` 方括号形式暗示可选，但未说无参时给什么。

**B6. `hot` / `find` / `who` 的**语义细节**：`hot` 三列、`find` 子串匹配**
- `hot` 输出 `n_calls / n_files / n_res` 三列。README 只称 "most-called, noise collapsed"。`n_calls`（写出的调用点数，含未解析）、`n_res`（已解析数）的区分恰恰是 README §6b 大讲特讲的核心（"rank by name_calls when generic"），但**输出列名从未在文档里解释过**。
- `find <name>` 实际是 `lower(name)=? OR lower(name) LIKE '%…%'`（jq.py:202）——**子串匹配**。实测 `find boundary_matrix_open` 返回 22 条，其中 1 条是 `boundary_matrix_open_chi_correction`。README 只说"every definition"，外来 agent 会以为结果全是精确同名，从而**多读一个不相关的过程**或误判副本数。

**B7. `who` 的 tier 分类**
`who` 输出会把调用点分成 `production / test / tool / model-copy` 四档（jq.py:215 `_tier`），实测 `who interp_RZ` 输出 `<- 1 production, 1 test, 3 tool`。这个"别把测试脚手架当生产调用者"的区分是 README §6b 强调的重点之一，但**输出格式本身**（tier 字样）文档未描述。

---

### C. 说了但会误导（描述会让外来 agent 用错）—— 8 条

**C1. 把 `called_by` 当真实调用数（README 已自认此坑，但没给出可执行的替代）**
README §5 trap2 说："**Never quote `called_by` for a generic interface; quote `name_calls`.**"
问题：`name_calls` 是一张**数据库表**，**没有任何 verb 暴露它**。实测 `jq.py name_calls interp_RZ` → `unknown verb 'name_calls'`（开审版与改版后都是如此）。外来 agent 读完这句"正确指导"后的下一步动作是——**做不到**。实际可行路径只有 `hot`（恰好输出 `n_calls` 列）和 `who`（首行 "N call site(s) name this routine (raw count)"）。
文档把"要做的事"说清了，把"怎么做"留空了。

**C2. `find` 的输出块尾部会无条件打印 "resolve the model FIRST"**
只要 `len(r) > 1` 就打这段（jq.py:211）。实测 `call calc_fluid_yield` 的 `find` 只返回 2 条（1 个 subroutine + 1 个 interface，**同一文件同一名字的两种形态，并非 model 副本**），却照样打出：
```
=> resolve the model FIRST (Makefile.inc MODEL= / models/mod_settings.f90), then read only models/model<N>/.
```
这句话在这里**完全不适用**——`calc_fluid_yield` 不是 model 副本。外来 agent 会被引去查一个根本不存在的 model 差异。

**C3. `chain` 会穿过已知死块，且输出不警告**
实测 `chain JOREK2 grid_flux_surface 3` 返回 `jorek2_main.f90:472` 这条路径，附 `when: if (restart .and. (my_id == 0)) then | if (regrid) then`——这正是 README §3a 花大篇幅说明"**DOES NOT WORK CURRENTLY**、只在 restart 且 regrid 时才走到"的那个块。
README 讲了这个坑（§3a、§6b 各一遍），但**没告诉读者 `chain` 的输出里哪些是死路径**。工具其实有 `dead` verb 能回答，两者之间没有交叉引用。

**C4. `hot` 的"most-called"容易被当成"最重要"**
README 只说 "most-called, noise collapsed"。实测 `hot 5` 前 5 行里 4 行是 `interp_RZ` / `interp` 的**同一个泛型的多个副本**（subroutine 形态、interface 形态、另一个文件的同名 function……），`n_calls` 都是 420 或 344。一个 agent 会以为"树里有 8 个热函数"，实际是 2 个泛型 × 若干形态。
README §6b 确实解释了"泛型的成员 in per-symbol table look empty"，但没提醒 `hot` 的输出**本身**会为同一个泛型重复刷屏。

**C5. `nml <key>` 说得像"查 namelist 变量"，实际只覆盖 `&in1` 一类**
实测 `nml diff_perp_alpha` → `no namelist variable matching 'diff_perp_alpha'`；而 `comp diff_perp_alpha` 有结果。
README §5 trap5 解释了"物理旋钮是分量不是子过程"，但**没说"是分量也不一定是 namelist key"**。`diff_perp_alpha` 作为 `type_wall_act_config` 的分量存在，`nml` 查不到它。外来 agent 若按 README §6b 的 "Namelist keys are the practical control surface" 直接去 `nml` 找旋钮，会得到"这个参数不存在"的错误结论。

**C6. `use` 输出对"分量"失效，但 `nml` 的提示不区分**
实测 `use diff_perp_alpha` → `no recorded use of 'diff_perp_alpha'`，并提示 "try `jq.py nml ...` or `jq.py find ...`"——两个**都查不到它**的建议。
真实答案在 `comp`（给出定义处 `phys_module.f90:1077`）→ 然后手工读源码。这条路径文档没写成工作流。

**C7. §3b 的 `grep -n 'MODEL' Makefile.inc` 是必失败命令**
README §6.1 自己写 "`Makefile.inc` is **not in this checkout**"，§3b 却把它列为"用这个来查实际编译的是哪个 model"的**首选第一条**。实测 `Test-Path` = False。
正确做法在 §6.1 里（看 `Make.inc/Makefile.*.inc` 片段或 `jq.py build --meta`），但 §3b 的指令性语气（"Use this to find the model actually compiled"）会先让人撞墙。

**C8. README §6.1 举例 `--model model601`，但树里没有 model601**
原文："rebuild for another model with `python build/extract_build.py --model model601`"
实测：`models/model601` 不存在，`build_models` 的 21 个 model 是 001…750，无 601。
同样，§6.1 说"33 个 `Make.inc/Makefile.*.inc` 片段"——实测 `Make.inc/` 下 34 个文件、其中 33 个含 `MODEL=`（数字对，但"34 个文件 / 33 个含 MODEL"没交代）。

---

### 三类问题合计：说了但没用 **6** 条、有用但没说 **7** 条、说了但会误导 **8** 条。

---

## 第四部分：三个工作流覆盖度

| 工作流 | 文档有没有明确工作流 | 缺什么 |
|---|---|---|
| **查一个 input 参数** → 知道功能、走哪条路径 | **半个**：§5 trap5 给了"参数是分量 → 用 `comp`"这一步，§6b 给了"namelist key 用 `nml`" | ① **没有"先 A 再 B"的连贯序列**。实测走通需要 `nml`（若是 namelist key）→ 失败则 `comp`（若是类型分量）→ **再 `use`**（看谁读谁写）→ 最后 `file`/手读源码。`use` 这一关键第三跳 README 零提及。<br>② `comp` 输出**没有** `used at` 提示（`nml` 有），所以从 `comp` 进入的 agent 不知道下一步该干嘛。<br>③ 没有一张"这个名字属于哪一层"的判定表（namelist key / 类型分量 / 模块变量 / 子过程 —— 四种查法各不相同）。 |
| **查一个函数** → 知道它干什么 | **有，且质量不错**：`find` → `call` → `who` → `file`/打开源码，§2 的阅读序列 + §3 的三条链给了骨架 | ① 缺"先判泛型还是具体"的分诊（README §6b 讲了泛型陷阱，但**没放在 `find` 的工作流里**——`find calc_fluid_yield` 返回 2 条，其中 1 条是 interface，外来 agent 不知道要先看哪条）。<br>② `find` 后无条件打出的 "resolve the model FIRST" 在非 model 副本场景是噪音（C2）。<br>③ `who` 与 `call` 的方向差异文档说了，但**没有一句"想查影响面用 who，想查依赖用 call"** 的对照。 |
| **想改某行为** → 知道切入点在哪 | **最弱，只有一个一次性答案**：§7b 把 sputtering 管线的 23 个过程逐行列表（含 `calc_fluid_yield:1648` "yield formula, `weight_factor` enters here"） | ① 这是**针对 sputtering 这一条线的成品答案**，不是方法。换任何别的行为（网格、边界、源项）就没有对应表格。<br>② **`knife` verb 完全没写**——它正是为这个问题设计的（"Ranked modification entry points"）。<br>③ `use` 能回答"改这个变量影响哪些读点"，也没写。<br>④ 实测 `knife weight_factor` **效果很差**：返回 `fix_event_timestep`（时间步长工具），因为它是按"例程名/doc 里出现关键词"匹配，而 `weight_factor` 是个**分量名**，真正的乘法在 `mod_particle_wall_interaction.f90:962`（`total_yield = ... * this%wall_actions(i)%weight_factor`）。README 若补上 `knife`，必须同时说明"它对分量名无效，分量要用 `comp`"。 |

---

## 第五部分：总评

**外来 agent 只看文档，能不能独立上手？—— 能上手，但会走弯路；6.5 / 10 分。**

**给分的理由（正面）：**
- 三条"真正会用到的链"（§3a 启动 / §3b 时间循环 / §3c 粒子）是文档里最有价值的部分，**行号经我逐条核对全部正确**（L246/254/257/278/317/320/333/340/348/352/368/484/528/541/545/568/587 全部命中真实语句）。这是罕见的、可核验的高质量内容。
- §5 的 5 个 trap 全部是"会让你得出错误结论"级别的，且多半带实测数字；§7b 的 sputtering 管线表精确到行号。
- `find`/`who`/`call`/`mod`/`file`/`chain`/`entry`/`nml`/`change`/`search` 这 10 个 verb 的示例，**跑出来与文档描述一致**，可以直接照做。

**扣分的理由（负面）：**

1. **verb 覆盖率不足一半，且是最关键的一半被落下。** 工具实际 17 个 verb，README 只讲 14 个、`--help` 只列 11 个。落下的 `use`（查读写点）、`knife`（改行为入口）、`dead`（死块）**恰好是"查参数影响"和"改行为"两个工作流唯一的直接工具**。用户明确要求覆盖的三件事里，第三件基本没有方法层支撑。

2. **同一份文档内部数字打架，且都是"取数就会取错"的位置。** §1 说 2,814 procedures / §8 说 3,221（实测 3,221）；§6 说 104 个 NULL reach_depth / §8 说 55（实测 55）；§8 说 13,370 resolved edges（实测 14,539）；§5 trap1 说 203 个 model 目录 / §6.1 说 21（实测 21）。四处矛盾，全部集中在文档最前面、外来 agent 最先读到的位置。

3. **"文档承诺"与"工具行为"之间有 4 处硬断裂**：`--help` 清单不全；README 给的 SQL 三跳查询直接报错（`no such column: tfile`）；§3b 的 `grep Makefile.inc` 目标文件不存在；§6.1 举例的 `model601` 不存在。每一处都足以让一个新 agent 怀疑"是不是我环境搭错了"。

4. **"正确指导 + 无法执行"的组合最伤。** "quote `name_calls`" 是文档里最有洞察的一句，但 `name_calls` 是裸表、无 verb 暴露（实测 `unknown verb`）。同类还有 trap5 的 `comp`：README 花了整节讲它，`--help` 却不列它。

5. **长 ≠ 清楚。** 634 行里，§6.1b（七个 parser bug）、§6.1c（find 的三种无体形态）、"older note"折叠块，合计约 120 行是**给建库者自己看的开发日志**，对外来 agent 回答"我该怎么查代码"没有增量价值；而回答这个问题的 `use`/`knife`/`dead` 却一行没有。信息密度分布明显错位。

**如果只让改三件事（投入产出比最高）：**
1. 把 `use`、`knife`、`dead` 补进 §2 的 verb 表并各给一条示例。**注意：工具的 `--help` 已于审查期间自行升级到 17 个 verb 并写好了 "THE THREE WORKFLOWS" 三节 —— README 只要把这三节搬过去（或直接引用），缺口的 70% 就补上了。** 长期做法是让 README 的 verb 表由 `jq.py` 的 `VERBS` dict / `_doc()` 生成，而不是手抄（根治 A1 那类不同步）。
2. 把 §1 的 2,814 / §6 的 104 / §8 的 13,370 / §5 的 203 四处旧数字，统一改成与 `FACTS.md` 和 DB 一致的 3,221 / 55 / 14,539 / 21。这四个数字都在文档前 1/3，是外来 agent 建立信任的第一道关口。
3. 把"三个工作流"写成显式的三步序列，特别是"参数查询"要写出**失败回退链**：`nml` 查不到 → `comp` 查不到 → `use` 查不到 → `build` 确认是否编译 → 手读 `at:` 坐标。现在的文档只有散落在 trap 里的碎片。（`--help` 里对新写的那三节已经给了骨架，但**没有写"查不到怎么办"**，而那正是外来 agent 最容易卡住的地方。）

---

## 附录：实测命令与证据索引

所有 probe 脚本落在 `C:\Users\dell\.dsh\remote-workspaces\wmuusdfwpr3rv\`（本 agent 的临时工作区，**不在 K 盘**，未污染被测目录）：
- `probe_doc.py` —— 源码文件计数、jsonl 行数 vs README 声明、sqlite schema、README 3 条 SQL 配方可执行性
- `probe_calls.py` —— calls 表 resolved/external/unresolved 分解、与 README/FACTS 对账
- `probe_guard_db.py` —— `symbols.guard` / `calls.macro` 分布、四个 README guard 在 DB 里的真实计数
- `probe_final.py` —— reach_depth NULL / procedures / modules / files / programs / nml_vars / components 逐项对账
- `probe_guards.py` —— 源码里 5 个 guard 宏的字面出现次数 vs `#if` 指令行数

关键实测数字速查：

| 量 | README/FACTS 声明 | 实测 |
|---|---|---|
| Fortran 文件 | 753 | 753（751 `.f90` + 2 `.f`） |
| procedures | §1: 2,814 / §8: 3,221 | **3,221** |
| modules | 448 | 448 |
| reach_depth NULL | §6: 104 / §8: 55 | **55** |
| edges_calls.jsonl | §8: 13,370 | **14,539** |
| calls 总行 | FACTS: 19,513 | 19,513（resolved 14,539 / external 3,870 / unresolved 1,104） |
| model 目录 | §5: 203 / §6.1: 21 | **21** |
| namelist keys / 声明 | 806 / 7,998 | 806 / 7,998 |
| components / types | 1,198 / 168 | 1,198 / 168 |
| programs | 96 | 96 |
| jq.py verb 数 | README: 14 / `--help`: 11 | **17**（`VERBS` dict: find who call mod file use dead chain entry hot nml knife changed search comp build builddirs） |
