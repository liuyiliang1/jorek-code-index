---
name: jorek-code-index
description: 加载时机——要在 JOREK 源码里"查东西"时（某个 namelist 参数是干嘛的/默认值多少/在哪被读、某个子程序谁调用/它调谁、某个 device 文件管什么、改某个行为该从哪下手、某个变量在哪些文件里出现、哪些文件跟 develop 不一样），而**不是**要通读或 grep 33 万行 Fortran。内容：`K:\JOREK_code_data\jq.py` 的 20 个 verb、三条标准工作流（参数 / 函数 / 改行为）、输出约定（interface vs 实现、compiled vs dead、name 级 vs 行级）、退出码语义、四层同名陷阱、以及索引自身怎么刷新的流程。不加载就动手，典型后果是在 20 万行里 grep 半天、或者把 `interp_RZ` 的接口当实现、把死副本当成编译进去的那份。
triggers: [jorek, 源码, 参数, namelist, 子程序, 函数, 调用, 谁调用, 干什么, 在哪, 默认值, 变量, 分量, 查代码, grep, 索引, jq.py, 接口, interface, model600, 编译, 文件卡片, 改动点, knife]
---

# JOREK 源码索引（jq.py）

> 一个已建好的索引库 + 一个 CLI，专门回答"JOREK 里这个东西是什么、在哪、谁用、改了会怎样"。
> 库在 `K:\JOREK_code_data\`（Windows 本机），`jq.py` 是纯标准库脚本（Python 3.7+）。
> 开源副本：<https://github.com/liuyiliang1/jorek-code-index>（不含 JOREK 源码）。

**为什么需要它**：JOREK 树 758 个 .f90 / 33.7 万行，同名符号横跨 4 个层次（namelist 键、派生类型分量、模块变量、`integer, parameter` 常量），
`grep` 会同时命中声明、注释、死代码和别的 model 的副本。索引把这些都分开了。

---

## 0. 动手前 10 秒：确认索引在、且知道它对应哪版源码

```bash
python K:\JOREK_code_data\jq.py build --meta
```

看三件事：

| 字段 | 含义 | 该怎么做 |
|---|---|---|
| `build_version` | 索引戳（如 `v5-20261211-162010`） | 报答案时带上，别人能复核 |
| `source/` 快照 | 当前索引对应 `JOREK_sputoff_02e54861`（`02e548613`） | **若用户当前工作树比它新**（`git rev-parse HEAD` 不同），先说"索引是 <旧 sha> 的"，再决定是否刷新 |
| `active_model` | 通常 `model600` | 所有 `[NOT compiled]` / C-D 标记都相对这个 MODEL |

- 索引**只含 `source/` 下的 Fortran 源代码**，不含 namelist、Makefile.inc、输入文件、h5。
- `db/jorek.db` 是生成物，**不要手改**；要改逻辑就改 `build/*.py` 再 `.\rebuild.ps1`（§6）。

---

## 1. 按问题选 verb（先想清楚问题属于哪一类，别乱试）

| 你想知道 | 命令 | 读输出里的什么 |
|---|---|---|
| namelist 键的含义/默认值/分组 | `jq.py nml <key>` | `meaning`、`default`、`groups`、`enum hints`（枚举会写在 meaning 里） |
| 它是不是 namelist 键 | `jq.py nml <key>` 无结果 → `jq.py comp <key>` | 很多"参数"其实是派生类型分量（`diff_perp_alpha`、`weight_factor` 都是） |
| 它在哪被读/写、受什么条件约束 | `jq.py use <key>` | 每处 `file:line` + `when:` 门 + "gated together with" |
| 这个参数把代码带向哪条路（比 `use` 更像物理链路） | `jq.py path <key>` | `set` → `read`(带门) → 被它门控的 `calls` → 当实参 `handed to` 的例程 |
| 我的 namelist 改动到底生效没 | `jq.py effective <key>` | `LIVE` / `PLUMBING-ONLY` / `OTHER-BINARY ONLY` / 无消费点 |
| 子程序定义在哪（含各 model 副本） | `jq.py find <name>` | 定义行、doc 注释、`also defined in:`；namelist 键/模块变量会报「声明在哪个 namelist + 活动 MODEL 的那一行」并 exit 0，别再当成"源码里没有" |
| 谁调用它 | `jq.py who <name>` | 调用点按 caller 文件分组，`%binding(...)` 是类型绑定调用 |
| 它调了谁 | `jq.py call <name>` | 已解析的 callee 边（未解析的看 `unresolved` 数） |
| A 怎么走到 B | `jq.py chain A B` | 最短调用路径，每跳带门 |
| 模块卡片 | `jq.py mod <module>` | doc、成员、导入者 |
| 文件卡片 | `jq.py file <substr>` | 头注释、uses、定义的符号 |
| 类型分量 | `jq.py comp <keyword>` | `t_xxx%field` + 文档 |
| 哪些文件跟 develop 不同 | `jq.py changed [keyword]` | M/A/D + `[NOT in this build]` |
| 改某个行为从哪切 | `jq.py knife <keyword>` | 候选按"调用者少 + 有文档 + 生产代码"排序 |
| 最常被调用的例程 | `jq.py hot [n]` | name 级去重，带 `(interface)` 与 `[+N other definition(s)]` |
| 哪个 model 编了什么 | `jq.py builddirs` | 每个 model 的编译目录布局、`missing on disk` |
| 全库全文检索 | `jq.py search <text>` | FTS 命中 + 逐行扫描 + `C`/`D` 标记（是否本 MODEL 编译） |

任一 verb 加 `--help` 都有独立说明：`jq.py use --help`。

---

## 2. 三条标准工作流（README §0 的浓缩版，照这个顺序走）

### A. 参数："这个输入参数干什么，流到哪"

```
nml <key>            # 有结果 = 是 namelist 键；无结果 = 转下面
  → comp <key>       # 派生类型分量
  → use <key>        # 所有读写点 + 门 + 同门兄弟键
  → path <key>       # 同一条信息按"路线"重排：设值 → 谁读(带门) → 被它门控的调用 → 实参移交
  → effective <key>  # 只留"真的进二进制"的消费点
```

- `use` 输出里 `=` 是赋值、空格是读；最上面一块 `read in from the namelist:` 是真正把输入文件读进来的那行（`read(42,in1)` 只提组名、不提键名，所以它不在 site 列表里），下面才是消费者。
- `when:` 那行就是"只有 `grid_to_wall` 打开时才有意义"这种判据来源。**同一例程的多个站点会按门分行**（`with_TiTe` / `NOT (with_TiTe)` / 阈值守卫各占一行）——看到一行写 "5 site(s) when: with_TiTe" 就以为"这键要 TiTe"，是读错方向了。
- `path` 的 `set` 段同样会打 `[namelist read]`；`effective` 的 inert 站点若全是 `[other MODEL copy]`，判 `LIVE (MODEL600)` 而不是 `PARTIAL`。
- 行号属于**当前快照**（`source/JOREK_sputoff_<sha>`），不等于生产二进制的分支；把行号交给别人时要连快照 SHA 一起给。
- 传给子程序的实参被标 `DUMMY ARGUMENTS`，**不计入**计数——否则会虚高。
- `path` 的 `calls` 段只保留「调用上下文里提到这个键」的边：那才是参数在选择分支的地方；`calls` 为空 = 这键被读但从没门控任何调用（`grid_to_wall` 就是），不是链断了。

### B. 函数："它做什么，谁调它，它调谁"

```
find <name>   # 定义 + doc；注意 also defined in: 各 model 副本
who  <name>   # 调用点；0 个调用者就真是 0（类型绑定会单列）
call <name>   # callee
chain A B     # 最短路径；dead 里的点会把路径带歪，先 dead 看一眼
```

### C. 改行为："我从哪切一刀"

```
knife <keyword>
```
排序偏好 `fan_in` 小（一个调用点 = 干净的缝）、有文档、生产代码；被大量调用的工具函数和测试文件会被压下去。

---

## 3. 输出约定（误读这几处就会给出错的结论）

| 记号 | 含义 |
|---|---|
| `(interface)` / `(subroutine)` / `(function)` / `(type)` | 这个定义是哪一类；`interface` 是泛型接口，**不是**实现 |
| `[+N other definition(s)]` | 同名还有 N 个定义（别的 model、data_extractor 里的死副本等） |
| `[NOT compiled]` / `C` / `D` | 该文件是否在 `active_model` 的编译集里；`D` = dead |
| `[STANDALONE -- separate executable, NOT jorek_model]` | 同名键的**另一份完整程序**（`util/`、`tools/` 下的独立可执行）里的声明，语义常与模型键不同 —— 必须当成"同名不同物"，不能合并解释 |
| `%binding(...)` | 类型绑定过程调用，调用文本里不出现例程名 |
| `unresolved` / `external` | 没解析到树内定义 / 树外（BLAS、MPI 等） |
| `--- hmm, no hits` | 没找到；换 `comp` / `use` / `find` 再试，或用 `search` |

**★ 最容易错的一条：fan-in 是 name 级还是行级。** `hot` 与 `who` 按名字聚合（`interp_RZ` = 接口 420），
但 FACTS/导出卡按符号**行**统计（实现体 12）。引用数字前先看输出头写的是哪种口径。

---

## 3b. 机器调用（给 agent 用）：四个全局开关

我是被 agent 调用的，不是人在终端读的。**输出长度就是 token**，所以默认带这两个：

| 开关 | 什么时候加 | 效果（实测） |
|---|---|---|
| `--json` | 任何要用脚本/自己解析结果的场合 | 恰好一份 JSON：`{tool, index{version,content_md5,built,active_model}, verb, query, flags, exit, total, truncated, rows, text}`。`rows` 只有 **nml / use / path / find** 四个 verb 结构化，其余只给 `text`（这是声明的边界，不是缺陷）。miss 也出 JSON，`exit` 一并给。★ **数站点先看 `total`**：`rows` 被 `--limit`（默认每 scope 14 行）截断，`use tauIC --json` 只给 99 行而真实是 794 个站点；`truncated=true` 就是被截了，别用 `len(rows)` 当总数 |
| `--compiled-only` | 只要 `model600` 真正跑的那份 | 砍掉其它 model 副本：`use neo` 96→26 sites、24→10 routines、6138→3656 chars |
| `--limit N` | 每个 scope 只想看前几条 | 默认每 scope 14 行 |
| `--quiet-stamp` | 管道解析，不想让首行 `index: …` 干扰 | 关掉版本戳行（**但正常看结果时别关**，见下） |

**两个必守**：① 第一行 `index: v5-<时间>  <content_md5>` 是"你拿到的是哪一代库"的唯一凭证 —— 对不上就说明库被动过没重打（`build/stamp_index.py`），此时所有数字都可能过时；② `loading index ...` 与 `took N s` 走 **stderr**，stdout 永远是纯结果，可以放心接 `jq`。

---

## 4. 退出码

| code | 含义 |
|---|---|
| 0 | 有结果 |
| 1 | 查了，没有这个东西（不是错误） |
| 2 | 用法错（参数、FTS 语法） |
| 3 | 索引不可判定（空库 / 表缺失 / 索引没建好）——**别当成"没有"** |

---

## 5. 四层同名陷阱（为什么不能直接 grep）

同一个词在 JOREK 里可能是：

1. **namelist 键** —— `nml <key>` 有结果；
2. **派生类型分量** —— `comp <key>`；`use` 能看到 `%field` 的读写；
3. **模块/局部变量** —— `use <key>` 有结果但 `nml`/`comp` 都没有；
4. **编译期常量** —— `param <key>`（`integer, parameter ::`），常用来定数组维数。

其它坑：

- **同名不同物**：`interp` 既是 FE 泛型接口（`elements/mod_interp.f90`），也是 Eckstein 溅射里的函数（`particles/...`）。看定义文件与 `(interface)` 标记。
- **死副本**：`util/data_extractor/` 下有很多 `#ifdef` 包住、实际不编进 `kinetic_main` 的同名子程序；`find` 会列出来，编译与否看 C/D。
- **model 副本**：`models/model*/` 里同名文件是各装置专属实现；改一个 model 不影响另一个，`knife` 的 `also defined in:` 就是提醒这个。
- **快照 vs 用户树**：索引永远落后于用户在集群上的最新改动；结论里写明"对应 02e548613"。

---

## 6. 刷新索引（换源码快照）

```powershell
cd K:\JOREK_code_data
# 1) 新树解到 source/JOREK_sputoff_<sha前8位>/
# 2) 更新 build/_sput_vs_develop.txt（git diff --name-status <develop> <sha>）
# 3) 全库替换路径（54 个 .py/.ps1 里的旧目录名）
# 4) 一次跑完 19 步
.\rebuild.ps1
```

- `rebuild.ps1` 的顺序**不能乱**：16 个 build 阶段 → `stamp_index.py` → `sync_readme_numbers.py` → 回归门 → 两个 postcheck。
- 三个门：`POSTCHECK OK`（含 stamp 校验）/ `45/45 cases (20 of 20 verbs)` / `README prose & lists in sync`；红一个就停下看日志（`tmp\_rebuild_r*.log`）。
- 换快照的三个已知坑（都已在脚本里处理，别再手改回去）：
  ① 门里的期望值必须从产物头行读（`CHG_EXPECT ← ===COUNT`、`export_cards` 的 `N indexed of M`）；
  ② 目录名不能用短 sha 拼（长度不固定），用前缀匹配 + `isdir`；
  ③ `non_regression_tests` 的 junction 要建好再跑 `extract_build`，否则 `builddirs` 报 `missing on disk`。

---

## 7. 索引回答不了的时候

- 要看**整段算法/注释/公式** ⇒ 直接 `read` 命中的 `file:line` 附近 40–80 行（索引只给坐标）。
- 要确认**某条边是不是真被执行** ⇒ 索引是静态的，配合 namelist + logfile（`jorek_diagnostics` 那套）。
- 要查**配置文件/输入** ⇒ 索引不管；去算例目录。
- 想知道"总体规模/热点/死代码比例" ⇒ `FACTS.md`（索引仓库根）与 `README.md` 的表格，都是生成物。

---

## 8. 交付答案时的习惯

1. 给 **`file:line`**，不只给文件名；行号来自索引，可直接 `read` 复核。
2. 标 **compiled / dead / not compiled**——用户改的是 `model600`，不是全树。
3. 数字带**口径**：name 级还是行级、含不含 interface、哪个 MODEL。
4. 索引与实测冲突时**以源码为准**，并把这条反馈写回（改脚本或记笔记），别下次还错。
