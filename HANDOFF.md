# 交接文档 — JOREK 源码索引库（K:\JOREK_code_data）

> 写给**没有任何上下文的新会话**。上一轮会话（session-e44d800d）于 2026-12-10 18:33 因上下文超限（上游报 `requested 4,456,125 tokens > 1048576`）终止，无法续用。
> 本文件由 2026-12-10 18:47 的核查会话写成；凡标「实测」的，都是本轮亲自跑出来的，不是转述。

---

## 0. 30 秒上手

```powershell
cd K:\JOREK_code_data
chcp 65001                      # 不做这一步，README 和所有输出都是乱码（鈥?）
python jq.py                    # 无参数会打印全部 19 个 verb 的用法
python jq.py effective z_end    # 冒烟测试：应看到 21 个站点、19 COMPILED
```

先读 `README.md`（996 行 / 77,848 B，§0 三问三命令、§5 Traps、§6.1b 三十八个 parser bug、§7 重建流程），
再读 `FACTS.md`（源树版本 + 规模表）。**不要**从头读 335k 行 Fortran —— 这个库存在的唯一理由就是让你不读它。

---

## 1. 这个库是干什么的

用户的原始要求（2026-12-09 05:40 原话）：

> 「你可以把这个 jorek_dlut 中的 new_sputtering_lyl 里面从 kinetic_main 和从 jorek2_main 出发，弄成一个网状的，类似数据库一样的结构，放到本地，这样，就方便你后续理解代码了……注意，**不是改代码，而是阅读**」

次日的验收标准（10:16 原话）：

> 「我希望能细致到，比如我问一个 input 参数，外来 agent 可以快速通过这个索引知道这个参数的功能是什么？用的哪个路径。知道某个函数有什么用，知道如果想要更改，哪些地方可以作为切入点等。你可以多尝试几次让子 agent 进行调用检查，可以并行多来几个子 agent」

⇒ **这是给 LLM 用的查询工具，不是给文献用的文档。**验收方式是「一个不知道背景的 agent 拿它能不能答对问题」，所以每轮都用**冷启动子 agent**（不给任何背景）去审计它，让它自己找漏洞。项目里 `r14` 那一轮就是这么来的。

---

## 2. 关键路径

| 东西 | 路径 | 备注 |
|---|---|---|
| 查询入口 | `K:\JOREK_code_data\jq.py` | 238,722 B，19 个 verb |
| 索引库 | `K:\JOREK_code_data\db\jorek.db` | 93,671,424 B，SQLite |
| 源码树（只读） | `K:\JOREK_code_data\source\JOREK_sputoff_02e54861\` | `feature/sputtering_official_lyl` @ `02e548613` |
| 构建脚本 | `K:\JOREK_code_data\build\*.py` | 16 个阶段 + `sync_readme_numbers.py` |
| 一键重建 | `K:\JOREK_code_data\rebuild.ps1` | 19 步；**禁止手按任意顺序单跑构建脚本**（见 README §7） |
| 回归门 | `K:\JOREK_code_data\build\regress_all.py` | **45 例覆盖 20 个 verb**；每步改完必须全绿 |
| 最新重建日志 | `K:\JOREK_code_data\tmp\_rebuild_r16.log` | 339 行；19 步里第 19 步因 README prose 数字先红，修完后手跑 41/41 + POSTCHECK OK（见 §10.10）。**下一轮起门槛是 45/45**（§10.14 把回归加到 45 例） |
| 历史探针 | `K:\JOREK_code_data\tmp\`（123 个 `*.py`）+ `build\old_probes_*/`（294 个） | 一次性脚本，是各轮审计的证据，**别删** |

**当前版本戳**（实测）：`build_version = v5-20261211-162010`，`index_content_md5 = 65807995…`，
`build 2026-12-11 16:20:10`，`files=758 call_sites=20919`。★ 戳与行内容对不上 ⇒ `build/stamp_index.py`
没跑（§10.14 已把这条接进 `postcheck.py`，会直接 FAIL）。

**规模**（实测自 DB）：758 文件 / 337,843 行 Fortran / 449 模块 / 3,900 符号 / 20,919 call site
（15,316 解析到 file:line，3,870 外部库，1,179 未解析）/ 230,433 var_uses / 8,040 namelist 声明 / 808 key /
2,389 `parameter` 常量 / 1,536 组件行（1,274 field + 262 binding）/ 175 个派生类型。

---

## 3. 三个工作流（记住这三个，其余都是细节）

```
(A) 参数：这个 input 参数干什么、流到哪
    jq.py nml <key>        # 组、声明数、默认值、枚举提示
    jq.py use <key>        # 每个读写站点 + 套着它的 `when:` 条件 + 与它同门控的兄弟键
    jq.py effective <key>  # 这个键改了对当前 MODEL 到底有没有影响

(B) 函数：这个子过程干什么、谁调它
    jq.py find <name>      # 定义（含 model 目录下的同名副本）
    jq.py who  <name>      # 调用点，按调用者文件分组（type-bound 单独列 `%binding(...)`）
    jq.py call <name>      # 它调了谁（已解析的边）
    jq.py chain <A> <B>    # 最短调用路径，每一跳带门控
    jq.py knife <keyword>  # 改动切入点（见 C）

(C) 改行为：我想改 X，从哪切
    jq.py knife <keyword>  # 排序靠"调用者少 + 有 doc + 生产代码 + 有门控"的候选
```

其余 verb：`mod` `comp` `file` `entry` `dead` `hot` `search` `changed` `build` `builddirs`。

**`use` 的读法**：`=` 是赋值、空格是读；`when:` 行是包着它的 `if` —— 「这条线只有在 `grid_to_wall` 打开时才走」就是从这里读出来的；
末尾 `gated together with:` 是总在同一个条件里一起出现的 key，也就是"捆在一组里的旋钮"。

---

## 4. 已经做完的（不要重做）

上一会话建了 goal（`goal-55517d04`，40 轮上限）并跑完 11 个自动轮 + 14 轮冷审计，五件优先级**全部落地并实测有效**：

| # | 原文目标 | 现状（实测） |
|---|---|---|
| ④ | 每个 verb 输出索引版本戳 + 重建期告警 | 每个 verb 首行打印 `index: v4-…` ✅ |
| ① | `integer, parameter ::` 常量入索引（`params` 表 + `param` verb） | `params` 2,389 行，`param` 可用，带 `[ARRAY BOUND]` 标注 ✅ |
| ② | 派生类型 `%field` 的 use site 进 `var_uses` | `components` 1,536 行（含 262 binding），`comp` 可用 ✅ |
| ③ | gate 分层存储 | `var_uses.in_scope` + `gate` 列 ✅ |
| ⑤ | knife 结构化升级 | 排序 + `also defined in:` + 门控链 ✅ |

r14 冷审计（20,304 字符，全文存 `K:\deepseek-harness\tmp\session_inspect\r14_audit.md`）的结论是：
**"结构/导航可信，knob 级接线不可信"**，而它抓到的**唯一一个致命缺陷已经修好** ——

- 缺陷：`effective` / `use` 把活着的 namelist key 判成 `INERT by absence`（"设了也没用，没人消费它"）。
- 根因：`build\scope_var_uses.py` 第二遍把 `params.scope` 无条件塞进 host map，
  于是三个 **MPI 测试模块**里的同名 `parameter` 常量（`Z_end = 5.d-1` 之类）劫持了 host，
  `z_end` / `r_end` / `r_begin` / `z_begin` / `n_iter` / `phimax` / `r_init` / `z_init` 全被判死，另 13 个被截断（`r0` 2,578→2）。
- 修法：`params.scope` 降为**兜底**，只在 `nml_vars` 找不到宿主时才用；`effective` 遇到"有 in_scope 行但全被排除"时改说"无法分类"而非"INERT"。
- **实测已修**：`python jq.py effective z_end` → `21 in-scope site(s): 19 COMPILED / 2 not compiled`，`VERDICT: PARTIAL`；
  `use z_end` 正常列出 21 个站点；`changed <不存在的路径>` 现在正确 `exit 1`（r14 报告时是 exit 0）。

r14 的其余三项指控（README 版本号、181 vs 175、`1,536 fields`）**已在 19:32 那一轮全部修掉**，逐条证据在 §5.1 / §5.2。

### 4.1 这一轮新加的三道闸（都是"原本会静默失败"的那一类）

| 闸 | 在哪 | 抓什么 |
|---|---|---|
| header 版本号重写 | `build\sync_readme_numbers.py` | 原本 `re.subn()` 在 `if d.get('build_version')` 里（key 名错了），**永不执行**且 `--check` 永不失败；现在是 `d['version']` + 断言恰好替换 1 次 |
| `changed` 出处不变式 | `build\postcheck.py` | `_sput_vs_develop.txt` 被截断/过期会静默少报分支改动；现在断言 211 行、M/A∩索引 == `files.chg`、无 D 命中索引 |
| 版本戳自洽 | `rebuild.ps1`（post-check 段） | `stamp_index.py` 的 md5 排除 `build_meta` 自身 ⇒ 戳坏了也照样打印；现在 `verify_stamp.py` 进链，哈希不符即 `throw` |

> ⚠ 最后一条是**本轮新加、还没被一次完整 `rebuild.ps1` 跑过**的（加它时审计 agent 正在读 DB，不能中途重建）。
> 手动单跑 `python build\verify_stamp.py` = exit 0 / `STAMP OK`；`rebuild.ps1` 已过 PowerShell 语法解析（582 tokens）。
> 下次重建时确认它在 post-check 段打印 `STAMP OK` 而不抛异常。

---

## 5. 上一轮列的四个待办 —— 2026-12-10 19:32 这一轮已全部处理

> **结论先行**：5.1 / 5.2 已修并由一次完整重建实证；**5.3 是测量假象，代码本来就是对的**；
> 5.4 从"无法核实"变成"一条命令可复现"，并已收进 `postcheck.py`。
> 改动的文件：`build\sync_readme_numbers.py`、`build\postcheck.py`、`build\_sput_vs_develop.txt`（只加自描述头）、`README.md`。

### 5.1 README 版本号 —— 已修，根因比原诊断深一层

原诊断「18:19 修完还没再跑过」**不成立**。真因：`sync_readme_numbers.py` 的 header 重写是**死代码** ——
`counts()` 把戳存成 `d['version']`，`main()` 却判 `d.get('build_version')`（永远 `None`），
所以正则从不执行；而 `--check` 是拿"未经改动的文本"去和 README 比，永远相等 ⇒ **这个闸永远不会失败**。
修完再跑一百次也不会对齐。

修法：改读 `d['version']`，`re.subn()` 断言**恰好替换 1 次**、否则 `return 1`；顺带同步 header 的 `Last built: YYYY-MM-DD`。
实证：手动同步后 `--check` = 0；19:32 跑完整 `rebuild.ps1`（599.9 s，POSTCHECK OK）后，
header 与 §8 表内的 `index:` 行同为 **`v4-20261210-193248`**。

### 5.2 三处数字 —— 已修，并先把口径算清

| 位置 | 原来写的 | 实测（DB） | 现在写的 |
|---|---|---|---|
| `README.md:977` vs `:984` | 派生类型 **181** / 类型 **175** | `kind='type'` **181 行 = 175 个不同名字**，6 个名字被 per-model 重复声明（eckstein_* ×3、type_PASTIX_SOLVER、type_thread_eq 等） | 「181 declaration rows = 175 distinct names（6 declared twice）」 |
| `README.md:559` `:866` `:951` | 「1,536 **fields**」 | 1,536 = **1,274 field + 262 binding**；175 个宿主类型里 154 有 field、21 只有 binding；`dimension()` 394 行全是 field | 「1,536 component rows — 1,274 field + 262 binding」 |
| `README.md:8` | 旧版本号 | 见 5.1 | 已随重建更新 |

顺带查清的两个相邻疑点（都写进了 README 对应行，避免下一轮再被判成"矛盾"）：
`cards_procs.jsonl` 是 **3,293** = 2,609 sub + 588 func + **96 program**（所以"3,292 procedure cards"既过期又是错标签）；
`551 of 751` 与 `753 files` 不矛盾 —— **753 个里只有 751 个是 `.f90`**，`extract_build.py` 只扫 `.f90`，
漏掉的正是 `grids/grid_utils/RFT2.f`、`plots/ppplib.f` 两个 fixed-form 文件。

### 5.3 「`use` 无参退 -1」—— 推翻，这是测量假象

`python jq.py use > $null 2>&1` ⇒ **exit 2**（正确）。代码 `jq.py:3796` 就是 `sys.exit(2)`。
HANDOFF 里记的 `-1` 来自 `python jq.py use 2>&1 | Select-Object -First 2` —— 管道读两行后提前终止进程，
**正是本文件 §6.2 自己记的那个坑**。19 个 verb 无参全扫了一遍：11 个退 2、8 个退 0（无参本来合法），
没有第三个异常码。已把这条契约写进 `build\regress_all.py` 的 `NOARG_CASES`（否则它会再漂一次）。

### 5.4 `changed` 的出处 —— 已可复现，并加了闸

`build\_sput_vs_develop.txt` 现在自带头：`===BASE`(9b0a9ba3e) / `===HEAD`(bc53cc561) / `===REPRO`（原命令）/ `===VERIFIED`。
复核结果：集群上 `git -C ~/projects/gitee_JOREK/jorek_dlut diff --name-status --no-renames github/develop bc53cc561`
= **211 条（142 M / 64 A / 5 D）**，与本文件逐条 path+status 相同；其中落在索引 753 文件内的
= **111（97 M + 14 A）**，与 `files.chg` 的集合**完全相等**（已用集合比较，不是比计数）；没有 D 落在索引内。
`postcheck.py` 新增三条断言：列表必须解析出 211 行、M/A 行 ∩ 索引 == 已标记集合、如有 D 命中索引则失败。
**闸做过了负向测试**：把文件截断到 5 行 ⇒ `POSTCHECK FAILED` / exit 1；恢复后（md5 一致）⇒ OK。
⚠ 别拿本机 `develop`（4e6a86102）当基线，那是另一条血统，diff 出 741 条。

---

## 6. 坑（全部是实测撞过的，不是想象）

1. **控制台乱码**：PowerShell 读 UTF-8 会把 `—` 显示成 `鈥?`。**先 `chcp 65001`**，或者用支持 UTF-8 的读取工具。文件本身没坏。
2. **`$LASTEXITCODE` 不可靠**：经 `| Select-Object` 管线后可能被提前截断，出现假的 `EXIT=1` / `EXIT=-1`。
   要判退出码就 `command > $null; $LASTEXITCODE`，别接管线。
3. **pwsh 里内联 `python -c "..."` 的引号会被吃掉**（写 `count(*)` 直接报 `无法将"*"项识别`）。
   一律**写 .py 文件再跑**，`tmp\` 下那一堆 `_q_*.py` 就是这么来的。
4. **重建期间不要读 DB**：上一轮 `agent-6` 冷审计两次告警"DB IS MID-REBUILD / INCOMPLETE"。重建耗时约 3–10 分钟，期间任何 `effective`/`who` 的结论都不可信。
5. **重建必须走 `rebuild.ps1`**：19 步有严格顺序（16 构建 → 版本戳 → 读戳的 README 同步 → 回归门 → 两个 post-check）。手按任意顺序单跑构建脚本会让你得到一个"版本号比数据旧"的库 —— 现在这个 5.1 就是这么来的。
6. **多 frame zstd**：`C:\Users\dell\.dsh\sessions\*\session.v4.jsonl.zstd` 是**多帧追加**的，`zstdDecompressSync` 只解第一帧（会得到几百字节）。
   要全解必须逐帧扫（逻辑抄 meow-memory 的 `scanFrames`，我在 `K:\deepseek-harness\tmp\session_inspect\decompress.mjs` 留了一份）。
7. **冷启动审计才是真验收**：不要自己出题自己答（会自洽）。给子 agent 的 prompt 里**不要透露预期答案**，否则它复述你。
8. **`tmp\` 里那 100 个探针脚本别删**——它们是每轮审计的可复核证据。要清理就 `mv` 到 `tmp\archive_<日期>\`。

---

## 7. 红线

- ★ **`source\` 里的 Fortran 一行都不能改。**用户明确说「不是改代码，而是阅读」。只读。
- ★ **数据只许归档，不许删除**（DB、日志、探针脚本都算）。
- ★ **重建期间不要跑别的查询任务**；要改构建脚本，先确认改完准备跑一次完整 `rebuild.ps1`。
- 每步改完必须 `python build\regress_all.py` **全绿**（39 例 / 19 verb）再往下走。
- 源树语义基准是 `feature/sputtering_official_lyl`，`model600` 是编译中的 MODEL —— 判"死代码"就看这个。

---

## 8. 建议的下一步（给新会话）

1. **§5 四件 + r15 审计报的 param/effective/use/README/FACTS 已全部收口**（20:47 这一轮，见 §10）。
   不要再重做，也不要再"修"README 版本号 —— 它现在由 `sync_readme_numbers.py` 在重建链内自动对齐，
   重建后实测 `v4-20261210-204742`，`--check` 退 0。
2. **r16 三个冷启动审计已在跑**（分工：CLI 合同与管道 / 语义答案正确性 / 数字口径一致性）。
   判据不变：**"不知道背景的人挑不出错"**，不是"我觉得好了"；按它报的复现步骤先自己复验一遍再改。
3. **已知会答错的残留清单在 §10.7**，按"会不会让人做错决定"排序，最上面那条要动类型推断，是独立工程。

---

## 9. 上一会话为什么死（供参考，别重演）

- 17 个 turn、3,995 次 tool call、1,911 个后台 job、4,247 条消息；
- 最后一轮把上下文撑到 **4,456,125 tokens**（`4200125 in messages + 256000 in completion`），上游硬顶 1,048,576；
- 切官方 deepseek-flash 后仍是 400 `context_length_exceeded`。
- **教训**：这种"长跑 + 高频探针"的活，每轮结束要主动 `compress` 折叠已消费的探针输出；
  一次 `rw` 重活之后不要立刻起新的审计轮，先折一次上下文。

---

## 10. 2026-12-10 20:47 这一轮（r16）：改了什么、还差什么

### 10.1 重建被打断，以及现在怎么做重建
- 20:26 那次 `.\rebuild.ps1` 死在 `01/19 index`：**DSH 进程重启把子进程一起杀了**，`db\jorek.db` 只剩
  4,096 B + 20.9 MB WAL。旧现场移到 `tmp\_killed_rebuild_20261210_2026\`（没删）。
- 20:38 用**脱离 DSH 的独立进程**重跑，日志 `tmp\_rebuild_r16.log`，退出码哨兵 `tmp\_rebuild_r16.exit`：
  ```
  Start-Process C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe -NoProfile `
    -ExecutionPolicy Bypass -Command "<... .\rebuild.ps1 *> tmp\_rebuild_r16.log; $c=$LASTEXITCODE; $c | Out-File tmp\_rebuild_r16.exit>"
  ```
- **本机是 PowerShell 5.1，没有 `pwsh`**（`Start-Process pwsh` 报 "cannot find the file specified"）。
- **`[IO.File]::ReadAllText('相对路径')` 按进程 cwd 解析，不跟 `cd`** ⇒ 一律用绝对路径。

### 10.2 `jq.py` 五处"会答错"的修复
| verb | 现象 | 根因 | 修法 |
|---|---|---|---|
| `build` | 缺表仍 exit 0 | `v_build` 查不到就返回 None，分派器当成功 | 无匹配 → `True`(1)；缺表 → `INCOMPLETE`(3) |
| `param` | 报出假 bounds | `_isbound` 用"数组名作为子串出现"判界 | 改成括号配对，`volume` 的 13 个假 bounds 消失 |
| `param` | 同名站点被合并成一条 | 只按名字命中 | 加 name-level 提示行"also N site(s) named X" |
| `effective` | 把 plumbing 判成 "INERT by absence" | 只认"有调用点" | 新判词 `PLUMBING-ONLY`（只在 use 列表/赋值左边出现过）+ 列出"只在注释里出现"的位置 |
| `use` | 计数把声明也算进去 | `_isdecl` 按名字匹配 | 改按 `_signature_lines` 的行号判定（`use R_xpoint` 186→114，`use xpoint` 261→254，`use eta` 不变 144） |

### 10.3 `chain` 的泛型跳（原来会答"无路径"）
`call interp_RZ(...)` 的 `resolved_id` 记的是**接口行**，BFS 到接口就停 ⇒ `chain update_equil_state interp_RZ_1`
答 "no path <= 6 hops"，而真正的体就在下一跳。新增 `_iface_out()`：访问到接口节点时展开其成员（上限 40、
同文件优先），`v_chain` / `_alt_paths` / `_avoid_path` 三处 BFS 都接上。实测：
```
path in 2 hop(s):
   interp_RZ       at models/equil_info.f90:287  ->  elements/mod_interp.f90:29
   %interp_RZ_1    GENERIC member  ->  elements/mod_interp.f90:1045
```
回归加 2 条，`41/41 cases (19/19 verbs)`。

### 10.4 管道闸 + postcheck
- `build/_q_pipeline_audit.py` **原来不存在**（README §8 却拿它当"重建顺序"的权威）。现在补上：
  解析 `rebuild.ps1` 的步骤表，查 ①每个 ALTER 步骤都在其 recreator 之后 ②postcheck 的 4 个 gate 都被调用；
  实测三种破坏（删重建 / 挪 postcheck 到 ALTER 之前 / 换末步）都能报。
- `build/postcheck.py` 末尾接入它；另有 `_sput_vs_develop.txt` 三条不变式（211 行 / `M,A` ∩ 索引 == `files.chg` / 无 `D` 命中索引）。

### 10.5 `FACTS.md` 的扇入改成 name-level
原来同名多份按行各算各的，`interp_RZ` 只显示 model600 那份的 12 次，而 `hot` 说 420 —— 同一份文件里两个数打架。
现在按 `name_calls` 聚合、优先取 compiled 代表、死副本标 `[dead copy]`。实测 420 / 344 / 233 / 125 / 114 / 119。
`LINCOL`、`DLCH` 正确标为死副本（在 `plots/ppplib.f`）。

### 10.6 文档数字（r15 审计报的，逐条复核后改了这些）
- §0 规模：751 `.f90` + 2 固定格式 `.f`；2,609 sub + 588 func；**371** interfaces；**181 类型行 = 175 个类型名**。
- §5 trap#1：`203 model directories` → **21 目录 / 257 文件**，203 是"只在本 model 下编译的文件数"；`sources` ×17→×21。
- §4 守卫表：**原本是对的**（口径 = 只数 `#ifdef`、全树，131/83/67/40/39 全部重算一致）。r15 说它错，
  是拿"任意预处理行"口径去比。**表头已补口径**，省得下一轮再误判。
- §6c 守卫表：四个真错 —— 79 distinct(compiled) / 80(tree-wide)、STELLARATOR_MODEL 86、WITH_Impurities 87、
  WITH_TiTe 83、fullmhd 76；补 "162 of 3,845 symbols, 1 of 448 modules"。
- §6a build 表：753 = 551 compiled + 194 model-dead + 6 outside models + 2 不编译；model600 **8,687 行**（旧 7,492）。
- §6d `locals_vars`：**69,933 行 / 7,156 个数组声明**。
- 退出码段补 `3 = 索引无法判定`（`build` 缺表）。
- `FACTS.md` 的 `(this folder, one level up)` → `(same folder)`。
- 两道闸：`sync_readme_numbers.py` 原来读错键（`d['build_version']` vs `counts` 里的 `version`），
  **版本号重写是死代码、`--check` 永远过** —— 现在按正则 `subn` 回写并断言命中；
  `check_readme_prose.py` 扩到能重算文件扩展名、模块数、两张守卫表、build 表、`locals_vars` 与 `162/3,845/448`。

### 10.7 还没修的（按"会不会让人答错"排序）
1. **泛型接口的调用归属**：`who interp_RZ_0` 把 420 个调用点全算给"声明该接口的那个成员"，另两个成员 98/60/257，
   这是按**假参数个数**分发，不是按实际类型 —— 要修得做 actual-argument 类型推断，是独立工程。
2. **同名跨模块融合**：`who interp` 把 Eckstein 的 function 版与 FE generic 混成一个名字回答；同 `call`。
3. **链式分量接收者**：`this%yield%interp(...)` 只有 1/3 个活调用点被认出（`tb_calls` 只取单层 `%`）。
4. **`dead` 的判据是"注释相邻"**，不是可达性 ⇒ 不能当"死代码"结论；文档写了是启发式，但输出没标。
5. **`find` 把非 model 的同名副本标成 "model copy"**。
6. **`call <目标>` 不提示目标本身是 dead 副本**（`chain`/`who` 标了）。

### 10.9 r16 第二轮：CLI 语义 + README 数字（2026-12-10 夜）

按三份审计（CLI 契约 / 语义 / 数字）逐条修完并复验。改动都在 `jq.py`，DB 未变（版本戳仍 204742）。

**CLI 契约**
- 退出码成阶梯：`0` 有结果 · `1` 未命中 · `2` 用法错 · `3` 索引无法判定。`__main__` 现在接收 `main()` 的返回值（原来全被丢弃，空库 19 个 verb 全返 0）。空库实测 19/19 = 3。
- `build`：树里有、build 表没有 ⇒ 3 并说明原因（`ppplib`："indexed by extract_index, missing from the build table"）；树里也没有 ⇒ 1。README 补上 `3` 的含义。
- `search` 原来对 753 个源文件完全无用（只查 FTS 的 markdown/标题）⇒ 重写为"FTS + 逐源文件行扫描"，带 `C`/`D`（是否本 MODEL 编译）标注、上限 40 行、0.3 s 内返回。`search regrid_from_rz` 现能给出 `jorek2_main.f90:514` / `phys_module.f90:78` / `preset_parameters.f90:63`。FTS 语法错退 2。
- 每个 verb 认 `--help`（用函数 docstring，不需要建表）。

**语义（会让人读错数的地方）**
- `param`：`kind=`/`len=` 组不再被当成数组界 ⇒ `param int_all` 不再假报 145 个 "ARRAY BOUND"。
- `use`：dummy 行从代码行统计里剔除，分档写明"剩余行 = 值行/调用行…（合计 N）" ⇒ `use n_ext` 93→21，`use n_leg_out` 5→2。
- `effective`：读站点带 `when:` 门控；站点若属于另一个 program 明确提示（同一源码树里的独立可执行）；新增 `OTHER-BINARY ONLY` 判词——`angle_hor` → "只在 jorek2_fast_camera 里被读，JOREK 二进制从不读它"。
- `call`：优先显示本 MODEL 编译的定义，其余标 `[NOT compiled]`；泛型名字改走 GENERIC 分支（列成员 + 声明行），不再把 `util/data_extractor` 里的同名副本当主体；无匹配恢复"no symbol + find 建议"（这里一度被我改丢，回归抓到）。
- `who`：解析边按调用方文件是否编译拆分，不可达边单列一行；`who n_ext` 这类"不是子程序"的名字给指路（namelist 变量 → `use`，parameter → `param`）。
- `dead` 可带文件过滤；`changed` 标 `[NOT in this build]` 并给"93 编译 / 18 未编译"汇总；`nml` 对 parameter 常量指路 `param`；`_suggest` 不再把查询本身当建议。

**README 数字（22 条，全部由新探针复核后替换）**
- 行数 vs 不同名：448 modules（326 名）/ 371 interfaces（287）/ 96 programs（90）；`sources ×21`→`×17`。
- 扇入段：标题改成"written call sites from `name_calls`"；`my_fft` 117→125、`cub1D` 232→233、`find_RZ` 111→114、`interp` 304→344；`interp_RZ` 的"0 resolved"改成"408 resolved 到接口行、0 到成员体"。
- 未解析 1,101/18,212(6.0%) → 1,179/20,365(5.8%)；`type_bound` 388→488；`reach_depth NULL` 104→54；空 doc 补当前值 1,538/3,197 procedure 行。
- 回归口径 33→41、39/39→41/41（4 处）；脚本 28→30；探针 214→294；`build/sweep_probes.py` 其实从未写过（改成"用 jq.py 自己算"）；`grid_xpoint_wall` 2031→2030、`grid_xpoint` 1577→1576。

**复验**
```
41/41 cases (19/19 verbs) / 12 miss 退 1 / 19 bare 退对
README numeric block in sync
README prose numbers in sync
README ranked lists in sync
```
`who n_ext` 现在给 `models/model600/initialise_parameters.f90:31`（优先编译件）。

`find` 也按同一原则修了：本 MODEL 编译的定义排在第一（`find interp_RZ` 不再先给 data_extractor 里的死副本）；重复定义的提示改成按路径分类——"defined in 21 files: 21 under models/（只有编译的那份能跑）, 0 elsewhere; compiled copies: 1"，而不是一律叫"model copies"；"resolve the model FIRST"的建议也只在副本真的在 `models/` 下时才出。

Final: `POSTCHECK OK` / `41/41` / `README prose in sync` / `all verbs OK`。

仍开（§10.7）：泛型成员调用归属、跨模块同名融合、链式分量接收者、`dead` 的"注释相邻"判据、`find` 的 "model copy" 标签、`call` 不提示目标本身是死副本。这六项都要改 `extract_index.py` 的模型，不是改措辞。

### 10.8 版本戳（判断你有没有拿到这一份）
```
index: v4-20261210-204742  b26758c1  built 2026-12-10 20:47:42  files=753 call_sites=20365
POSTCHECK OK / STAMP OK / 41-41 cases / README prose numbers agree with the DB
```


### 10.10 换快照：`bc53cc561` → `02e548613`（2026-12-10 22:13–23:09）

用户 m01900：「远端github里面的sputtering-official更新了，你看看。然后跟着更新一下库」。

- **新 HEAD `02e548613`**（2026-12-10）比旧 `bc53cc561` 多 3 个提交，25 文件 +181/−94：
  `965a4ced3` grid per-leg 中间转折点 `n_leg_mid_1/_2`；`dc64bc71b` 腿名标签；
  `02e548613` 腿锚点排序 + 拒绝私有通量折返点。`git merge-base --is-ancestor
  3e6cc8053 02e548613` 仍为 **true**（§1 那段论证不变，只换 sha/日期）。
- **diff vs `develop`（`9b0a9ba3e`）：215 行 = M146 / A64 / D5**，存
  `build/_sput_vs_develop.txt`，头四行 `===BASE/===HEAD/===COUNT/===REPRO`；
  旧 211 版备份成 `.bak_bc53cc561`。`build/postcheck.py` 现在从 `===COUNT`
  读期望行数（不再写死 211），截断/手改仍会被头行与行数不一致抓到。
- **快照解包**：`source/JOREK_sputoff_02e54861/`（1810 文件 / 768 `.f90`）。
  Windows `tar` 建不了符号链接（10 个链接 + 目录链接 `non_regression_tests`
  → `reg_tests`，报 `Can't create '\\?\K:\...'`，不是空间问题）⇒
  `tmp/_extract_snapshot.py` 解析目标成员写实体、目录链接建成到 `reg_tests`
  的 junction。`non_regression_tests/unit_tests` 报过的 "missing 1" 随 junction
  消失；`os.walk` 实测仍只看到 **758** 个 Fortran 文件，没有重复遍历。
- **全库换路径**：54 个 `.py`/`.ps1` 的 `JOREK_sputoff_bc53cc561` →
  `JOREK_sputoff_02e54861`（`jq.py:116`、`rebuild.ps1:20` 已断言）。旧快照目录
  **仍在 `source/`、未删**（它不再是任何脚本的默认值）。
- **重建结果**（`v4-20261210-224717` / `fb323876` / `files=758 call_sites=20919`）：
  758 文件 / 337,843 行 / 449 模块声明 / 3,900 符号 / 20,919 call site；
  light 551 编译 + 205 死（model-only 198 + 其他 7）；`changed` 115（215 里
  100 个 D/未索引行不进 `files`），其中 93 编译、22 不在本 build。
- **数字漂移**：新 DB 让 14 项手写数字过期，`check_readme_prose.py` 全部点出
  （scale 行、`USE_HDF5` §4 表、guard 覆盖 162→213/3,845→3,900/448→449、
  dead 194→198、6→7、`util/` 4→5、model600 8,687→8,688、宏 3,216/20,365→
  3,740/20,919、`param` 1,309/2,389→1,312/2,392、空 doc 1,538/3,197→
  1,593/3,252、9 文件表 753→758、`locals_vars` 69,933/7,156→70,763/7,162）。
  其中三处**改的是工具本身**，不是文案：
  - `check_readme_prose.py` 的 §4 冻结表 `USE_HDF5 39 → 40`（新树多一处 `#ifdef`）。
  - `export_cards.py` 的 HEAD/sha/分支说明改成从 `_sput_vs_develop.txt` 头读
    （原来硬编码 `bc53cc561` 与 "111 indexed of 211"）；目录名不能由 sha 拼出来
    （短 sha 长度不固定：`bc53cc561` 9 位、`02e54861` 8 位），改成在 `source/`
    里找含 `head[:8]` 的目录。
  - `check_readme_prose.py` 的 `_SRC` 随全库替换指向新目录（否则拿旧树比数）。
- **收尾两处**（都因为换快照才暴露）：
  1. `builddirs` 报 `missing on disk = 1` —— 是 `non_regression_tests/unit_tests`
     在解包时还没有实体（junction 晚建于 build 层）。重跑 `extract_build.py`
     + `fix_build_meta.py` 后 `n_dirs_missing = 0`（48/48）。
  2. `jq.py hot` 仍按 symbols 行排，`interp_RZ` 的死副本（data_extractor 里的
     同名 subroutine）排在编译接口前面；改成按 NAME 去重 + `ORDER BY n_calls
     DESC, comp DESC`，其余定义数显示为 `[+N other definition(s)]`。
     现在 row1 = `interp_RZ (interface) elements/mod_interp.f90:29`。
- **最终**：`POSTCHECK OK` / `41/41` / `README prose in sync` / `lists in sync`
  / `all verbs OK`；`FACTS.md` 已用新 DB 重生成（头行 = `JOREK_sputoff_02e54861`
  @`02e548613`，changed 115 indexed of 215）。新戳 `v4-20261210-231535` /
  `2f60dc10`（build 层重算后内容哈希变了）。
- **回归门第一次跑是红的**：19/19 停在 README prose 的 `locals_vars` 一项，
  修完数字后手跑 41/41（`tmp/_rebuild_r16.log` 记着这次红与原因）。

---

### 10.12 新增 `jq.py path`（第 20 个 verb，2026-12-10 23:15–23:53）

用户 m02624：「可以，做一下吧」——批准了"参数 → 消费点 → 它门控的调用 → 实参移交"这条路线视图。

**动机**：`use` 给的是"名字出现在哪"，而实际问题是"我改了这个键，它把代码带向哪条分支"。
两者数据源相同（`var_uses`），只是把行序重排成路线。

**输出四段**（实测 `path n_wall_blocks`）：
```
set     broadcast_phys communication/broadcast_phys.f90:1608 [assign] C
        preset_parameters models/preset_parameters.f90:764 [default] C
read    26 site(s) in 16 routine(s); 10 compiled
        log_parameters ... when: ( (grid_to_wall) .or. (extend_existing_grid) ) .and. (n_wall_blocks .gt. 0)
        flux_grid core/mod_flux_grid.f90:42  2 site(s)  when: xpoint
calls from flux_grid                      ← 只保留"调用上下文里提到这个键"的边
        -> grid_double_xpoint_inside_wall  core/mod_flux_grid.f90:49
           when: (xcase .ge. UPPER_XPOINT) .or. (grid_to_wall .and. (n_wall_blocks .gt. 0)) ...
handed to (dummy argument of):            ← 只有 `path central_density` 这类会被当实参传的键才有
```
- 实现要点：`calls.ctx` 已经是完整 if 上下文（`|` 分隔），所以"这个键门控了哪次调用"直接从 ctx 过滤，不再重新解析源码。
- 两处刻意的取舍：① 不允许 ungated 的调用块出现（否则 `broadcast_phys` 里 `get_pellet_derived_type` 这种噪声会挤掉真信号）；② `_wrap()` 按词边界截断并去掉开头的 `if `，避免门串被切成 `... (n_wall_blocks .g`。
- 静态边界写进 docstring 与 `--help`：空 `calls` = "这键被读但从不门控调用"（`grid_to_wall` 就是），不是链断；`set` 为空是正常的（`grid_to_wall` 的值由 `broadcast_phys` + preset 给，读它的例程自己不赋值）。
- 回归 +3：`('path','n_wall_blocks')` 0 / `('path','zzzznotathing')` 1 / `('path',2)` 用法错误 2 ⇒ **42/42 cases，20/20 verbs**。README §A 加 `3b.` 段、verb 表加一行、三处"19 verbs"改 20、§8 工具表改 `42-case / 20 verbs`。
- 三份 SKILL.md 同步（全局 `C:\Users\dell\.dsh\skills\`、工作区 `.dsh\skills\`、仓库 `skill/`），md5 均为 `7F10F11E53397212A61C4B0F2B81FF68`（10,611 B）。

**门**：`POSTCHECK OK` / `42/42 cases (20 of 20 verbs)` / `prose agree` / `lists agree`；提交 `path: 参数路线视图（第 20 个 verb）`。

## §10.13 实测验收驱动的三处修正（2026-12-11）

用户拿刚手工查过的五件事去对账（`nml n_leg_mid_1` / `path use_zkperp_times_density` / `effective heatsource` / `find interp` / `nml diff_perp_alpha`），结论"对得上"，但点出三处会误读的输出，以及两条引用时必须带着的前提。

**三处修正（都是"退出码 0、文字却错"这一类，回归改成字符串钉死）**

| # | 现象 | 根因 | 改法 |
|---|---|---|---|
| 1 | `path` 把同一例程的 5 个读点折成一行 `:1255 5 site(s) when: with_TiTe` | 分组键是 `(scope, file)`，`when:` 只取第一行 | 分组键改 `(scope, file, gate)`，每门一行（同例程最多 6 行）；`element_matrix_fft` 现打印 `with_TiTe` / `NOT (with_TiTe)` / 三个阈值守卫 |
| 2 | `effective heatsource` 判 `PARTIAL`，读起来像"参数没接上" | 只要有一个站点不在编译集就 PARTIAL，而 16 个 inert 全是 `models/modelNNN/` 的其它模型副本 | inert 全为 `[other MODEL copy]` ⇒ `LIVE (MODEL600)`，并写明"正常，不是缺口"；只有 `models/` 之外的死站点才算 PARTIAL |
| 3 | `use <key>` 里没有 namelist 读入点 | `read(42,in1)` 只提组名不提键名，`var_uses` 结构上不可能有这行 | 新增 `_nml_read_sites()`：由 `nml_vars` 取组 → 在该组的**已编译**副本里扫 `read(<unit>,<grp>)`；`use` 打 `read in from the namelist:`、`path` 打 `[namelist read]` |

**两条前提写进输出/文档**：`build --meta` 的 `active MODEL` 加 `[INFERRED from the tree]`（树里没有 `Makefile.inc`，是推断的）；README §A 3b 与 SKILL 加一条"行号属于当前快照 `source/JOREK_sputoff_<sha>`，不等于生产二进制的分支，引用行号必须连 SHA 一起给"。

**验证**：`use n_leg_mid_1` 现首行 `read in from the namelist: models/model600/initialise_parameters.f90:262 read(<unit>,in1)`（另 :265 `read(5,in1)`）；`path use_zkperp_times_density` 5 个门分行 + 两条 `[namelist read]`；`effective heatsource` → `VERDICT: LIVE (MODEL600)`。

**回归**：新增 `CONTENT_CASES`（字符串钉死 5 条：`when: NOT (with_TiTe)` / `[namelist read]` / `read in from the namelist` / `VERDICT: LIVE (MODEL600)` / `[INFERRED from the tree]`），hit 表 +3 ⇒ **45/45 cases，20/20 verbs**；门全绿。


## §10.14 按「另一会话的 agent 实测反馈」改造 jq.py（2026-12-11 15:40–16:20）

用户 m03403：**「就是根据反馈，改进一下。毕竟，我只需要让 agent 调用，我本人是不会调用这个的。所以 ai 的反馈挺重要的」**
⇒ 这条把验收口径钉死了：**jq.py 的用户是另一些会话里的 agent，不是终端前的人**。判据因此从"信息全不全"变成三件事：**输出多长（token 预算）、能不能机读、常见键查不到时会不会假装没有**。

反馈原文（m03388，另一会话实查 neoclassical 后写的）给了 **4 处卡点 + 1 个小毛病 + 3 个最想要的**，逐条处理如下（每行都带改前/改后）：

| # | 反馈原话（压缩） | 根因（我自己查出来的，比反馈深一层） | 改后实测 |
|---|---|---|---|
| 1 | 冷启动 9.0 s 才出字，版本号要到查询结束才打 ⇒ 首次查询看着像卡死 | 版本戳在查询末尾才拼 | `loading index ...` 首行进 **stderr**、查询结束若 >2 s 再打 `took N s`；`--quiet-stamp` 可关 |
| 2 | `nml central_density` 完全没提 `util/neoclass_program/neoclassical_program.f90:48` 的另一个 `/in1/ central_density`（语义还不同） | **不是"util 没进索引"，是 README bug 39**：`namelist /grp/` 语句的**首个物理行的头键在重组续行片段时被丢掉** —— 51 条语句里 50 条丢头键、24 个键名整个消失，正好都是最常问的（`tstep` `nsub` `central_density` `n_turns` `n_pixels_hor` `filename` `no_zero` `psi_theta`）。表现是**像知识一样的假答案**：`nml nsub` 只回 `nsubstep_particles`、`nml tstep` 只回 `tstep_n` | `nml central_density` 现 21 decl：`1 compiled [C] · 1 STANDALONE · 19 other-MODEL/dead`，并打 `also : &in1 util/neoclass_program/...:48 [STANDALONE -- separate executable, NOT jorek_model]`；`nml nsub` 2 键、`nml tstep` 出现 `tstep &in1 21 decl(s) e.g. initialise_parameters.f90:22`。组数 51、变量 8040、distinct 808 不变 ⇒ **是补键不是重写行** |
| 3 | `use` 与 `path` 信息密度不对称：`path` 有 "94 sites / 9 compiled"，`use` 只有平铺 121 行 | 汇总行和过滤开关都缺 | `use neo` 第 2 行起：`= 24 routine(s) / 24 file(s); 10 compiled [C], 68 other-MODEL copy`；`--compiled-only` ⇒ 96 → **26 sites / 10 routines**、`0 other-MODEL copy`；`--limit N` 每 scope 截断 |
| 4 | 没有机器可读输出；12 KB 里只要 2 KB（file+line+when） | 20 个 verb 只有 `--meta`/`--live` | `--json` 一次调用**恰好一个 JSON**：`{tool, index{version,content_md5,built,active_model}, verb, query, flags, exit, rows, text}`。`rows` 结构化覆盖 **nml / use / path / find**（agent 真正常调的四条），其余 verb 只给 `text` 并**声明**这是已知边界。`exit` 同时进 JSON 和 shell 状态；miss 也输出 JSON（"不在这里"是正常答案） |
| 5 | 小毛病：`VALUES :` 无校验时打 3 行套话，5 个键 15 行≈输出 1/3 | — | 压成一行 `VALUES : unchecked (real; integer; logical; ...)` |
| 想 1 | `util/` `tools/` 独立程序 namelist 进索引并标 standalone | 键其实在库里，是 bug 39 让它没露出来 | 已（见表第 2 行）；`nml` 每键一行计数 `N decl(s) · K compiled [C] · S STANDALONE · M other-MODEL/dead` |
| 想 2 | `--compiled-only` / `--limit N` / `--json` | — | 全上，见第 3、4 行 |
| 想 3 | 冷启动提示（或常驻缓存） | — | 提示已上；**常驻缓冲没做**（会给"索引更新了但守护进程还拿旧库"的新故障模式，agent 侧最难发现，收益不值） |

**没做的两项及理由（写给下一个会话，别再当待办捡起来）**
- **verb 别名**（`who`↔`callers` 之类）：`regress_all.py` 的 45 case 与 usage 错误文案都是按 verb 名钉死的，加别名会让 `--help` 的 "20 verbs dispatchable, 20 listed" 锚点失效，收益远小于门禁成本。
- **`--help` 的机器可读 schema**：`--json` 的 `rows` 字段表已进 README；再维护一层 CLI schema 属重复真源。

**顺带修掉一个门禁漏洞（这条比上面几条更重要）**：`postcheck.py` 只查表、**从不校验版本戳**。这次我只重跑了 `extract_nml_vars.py`（没跑 `stamp_index.py`），DB 多出 11 行、`index_content_md5` 变了，而 **POSTCHECK 照样打 OK**；`jq.py` 只把它当警告。⇒ `postcheck.py` 现在调用 `build/verify_stamp.py`，不一致就 `POSTCHECK FAILED`。实测它确实先抓住了这次未重打的库（`stamped 2f60dc10 / actual 65807995`），重打后转 OK。

**版本戳**：`v4-20261210-231535` → **`v5-20261211-162010`**（`stamp_index.py` 常量一并改 `v5-`，好让 agent 一眼看出拿到的是哪一代）。

**验证（全绿）**
```
POSTCHECK OK                       (含新加的 stamp 校验段)
45/45 cases produced output (20 of 20 verbs covered)
13 miss case(s) refused with exit 1
5 --json case(s) parsed; --compiled-only cut use 6138 -> 3656 chars
9 content pin(s) matched
README numeric block / prose / ranked lists in sync
```
新增回归钉子 4 条（`nml nsub` 现 `&vtk_params`、`nml tstep` 现 `tstep`、`nml central_density` 现 `[STANDALONE -- separate executable`、`use neo` 现 `compiled [C]`）+ JSON 5 case + `--compiled-only` 字符数严格下降断言。

**给下一个会话的读法**：拿到库先看 `jq.py <verb>` 第一行 `index: v5-…` 的版本号与 `content_md5`；对不上就是库被动过没重打，跑 `build/stamp_index.py`。agent 侧调用优先 `--json --compiled-only`，四个结构化 verb 之外别指望 `rows`。

**执行备忘**（逐项勾选式，中断回来照着续）：`build/v5_plan_20261211.md`。

## §10.15 tauIC 审计：索引准不准，以及被查出来的五处（2026-12-12 21:25–21:53）

**触发**：用户 m04102「建造一个子agent，检查 tauIC 这个参数，使用 index 先查一遍，然后去源代码全文搜索一遍，对比，看看。以此审查目前 index 准不准」。
做法 = 子 agent `tauic-audit` 只读审计 + 我另做一套**不依赖它**的独立对账，两边结论再合并。

**源码侧基准（我算的，可复现）**：case-insensitive 全文扫 `source/JOREK_sputoff_02e54861` → 1055 行 / 64 文件 / 1065 次出现；整词 `\btauic\b` 且剥掉 `!` 注释后，索引 794 个站点**逐个回读源码行，0 个指错**；反向有 29 行整词 tauIC 没收录，逐条分类后**没有一条是消费行**（声明 `models/phys_module.f90:40`、`use ... only:` 清单、namelist 声明续行、字符串字面量 `communication/eqdsk2jorek.f90:718` / `core/mod_startup_teardown.f90:368-369`）。
索引侧同刻：`nml tauIC` = 2 键（`tauic` 21 decls / 1 compiled @ `models/model600/initialise_parameters.f90:87`，`tauic_araz_on` 4 decls / 0 compiled），meaning `models/phys_module.f90:40`，default `0.d0` @ `models/preset_parameters.f90:527`，used 794；`use tauIC` = 4 assign + 790 read，43 文件，10 compiled 文件，118 compiled site + 676 other-MODEL，读在 `model600/initialise_parameters.f90:262 read(42,in1)` 与 `:265 read(5,in1)`；`path tauIC` = set 6 / read 790，`calls from initial_conditions -> Poisson` when `tauIC .ne. 0.d0`。

**子 agent 的 8 项对照**：声明 / 默认值 / 794 消费点 / 行号 / 门控与源码零偏差；`find tauIC` 报 exit 1「no definition」、`comp tauIC` 同样退出 1；`effective tauIC` 把 17 个独立可执行程序的站点混进「every site is in this build」；`nml` 的「no validation anywhere」被 `models/model501/initialise_parameters.f90:263-265` 清零反例推翻；`use` 把两条互斥读并列；只索引 `.f90`（60+ 个 namelist 输入文件不在库内）；`tau_IC` 重命名后下游 60+ 行不追。总评「基本可信，问题集中在符号检索与编译/校验口径」。

**我另发现第 5 条（比上面几条更要紧）**：`--json` 的 `rows` 被 `--limit` 按 scope 截断且**没有任何提示** —— `use tauIC --json` 默认只回 99 行（真实 794），`--limit 50` 回 243 行。agent 拿 `len(rows)` 当总数会少报 8 倍。

**五处修正（都在 `jq.py`，逐条实测）**
1. JSON 信封加 `total`（未截断命中数）/ `truncated`（`total > len(rows)`）：新增全局 `_JSON_TOTAL`，`v_use` 在 `for row in r:` 之前 `global _JSON_TOTAL; _JSON_TOTAL = len(r)`。⇒ `use tauIC --json` = rows 99 / total 794 / truncated true。
2. `_no_def` 的 namelist 分支不再落空：打印 `BUT it IS a NAMELIST KEY (&in1) -- a module variable, not a procedure:` + 活动 MODEL 声明行 `models/model600/initialise_parameters.f90:87   [active MODEL]` + 声明计数，`return False`（exit 0）；`find zzzznope` 仍 exit 1。
3. `effective` 的 `LIVE (MODEL…)` 分支补一行 `-- but 17 of the 118 compiled site(s) belong to separate executable(s): jorek2vtk(6), jorek2vtk_GaussVortTerms(11)` + 「namelist 只影响 jorek_model600」。
4. `nml` 的 VALUES 行补 `; 2 other-MODEL copy(ies) OVERWRITE it at start-up (e.g. models/model501/initialise_parameters.f90:264)`。
5. `use` 的 namelist 读段补 `(two adjacent reads = the if/else arms of ONE read: a file or stdin -- only one runs)`。

**回归/文档**：`build/regress_all.py` +2 CONTENT_CASES（`BUT it IS a NAMELIST KEY`、`models/model600/initialise_parameters.f90:87`）+ JSON 不变式（`total`/`truncated` 与 `len(rows)` 自洽、`use tauIC` 的 total > rows）；README 的 JSON 示例换 `use tauIC` 并加说明段、§6.1c 表加「namelist key / module variable」行、散文 `42 → 45 verb×argument cases`；`build/check_readme_prose.py` 新增「从 `regress_all.py` 的 CASES 表 ast 解析条数，比对 README 散文」一条（阴性对照：把 README 改成 42 ⇒ `regress_all CASES count: README says 42, DB says 45`，exit 1）。
**门**：`45/45 cases (20 of 20 verbs)` / 13 miss / 20 bare / 5 JSON / 11 content pins / numeric+prose+lists in sync / all verbs OK。
**技能卡**：`skill/jorek-code-index/SKILL.md` 与 `C:\Users\dell\.dsh\skills\jorek-code-index\SKILL.md` 同步（find 行加「namelist 键别当没有」、`--json` 行加 total/truncated 警告），两份 md5 `B093B6B0972CBE322B3B02C6B78CE465`、13,195 B。

**这一轮确认的边界（不是缺陷，别再当 bug 追）**：① 索引只收 `.f90`，60+ 个 namelist 输入文件在库外（要查输入文件得自己 grep `source/` 或看 `JOREK_namelist`）；② 独立可执行程序（`jorek2vtk` 等）的站点仍算在 compiled 里，但抬头已点名，判"改了生效没"请看 `effective` 的那行 caveat；③ `tau_IC` 这类"变量改名"不产生调用边，要查改名后的传播得用 `search` 或手工 grep。

**一次性探针**（`tmp/`，可归档）：`_audit_tauic.py`、`_audit_tauic2.py`（双向对账）、`_probe_schema.py`、`_probe_prog.py`、`_negtest_prose.py`、`_tauic_sites.json`。
**踩坑**：PowerShell `>` 写 UTF-16（首字节 0xFF）⇒ python 读要 `utf-8-sig` 或改用 `Out-File -Encoding utf8`；`python -c` 里带 SQL 双引号会被 PS 5.1 撕碎 ⇒ 写成 `.py` 跑。



