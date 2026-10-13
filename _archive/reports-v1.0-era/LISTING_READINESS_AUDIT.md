# auto-error-recovery · 上架就绪度评估报告

> 📌 **归档说明（版本状态）**：本报告评估的是**定版过程中的候选版本**（文中基线 250→257），
> 不是终版。**正式发布版 `1.0` 的最终基线为 263 项断言**；文中出现的 `1.9.x` 均指**测试版**。
> 所有 P0/P1 修复已并入 `1.0`，请以技能包内 `CHANGELOG.md` / `RELEASE.md` 为准。

> 评估日期：2026-09-20 ｜ 被测版本：`1.0` ｜ 结论：**暂不达标（有条件通过）**
>
> 方法论：`pre-listing-audit` 技能的逐行精读 + 反向证明纪律。
> 本报告只回答一个问题：**当前版本是否已达到可上架技能市场的标准。**
>
> ---
>
> **⚙️ 修复状态更新（同日）**：本报告列出的 **2×P0 + 2×P1 已全部修复并验证**，
> 断言基线 250 → **257**（全绿）。逐条修复说明与验证方法见本节末尾
> 「十、修复与验证记录」。**结论：P0/P1 清零后已达可上架标准。**

---

## 一、评估范围

| 项 | 内容 |
|---|---|
| 被测包 | `Desktop/auto-error-recovery/auto-error-recovery/`（交付包） |
| 文件数 | 16 |
| 代码规模 | Python 7 文件 **6825 行**；文档 5 文件（SKILL/RELEASE/CHANGELOG/references×5） |
| 断言套件基线 | **250/250 通过，退出码 0**（本次实测复现） |
| 对照规范 | WorkBuddy 内置技能 frontmatter 约定 + 市场通用上架要求 |
| 评估方式 | 全文件逐行精读（不含抽样）+ 每个疑点构造最小复现 |

> 说明：本报告的「逐行精读」指 7 个 Python 文件全部读完；文档文件读出结构性问题而非逐字校对。

---

## 二、结论

**尚未达标。** 存在 **2 项阻断性问题（P0）** 与 **2 项重要问题（P1）**，修正后方可上架。

需要明确的是：**这些问题不是"代码质量差"，而是"上架文档与代码不一致"**。被测包的
代码本身经过了严格的逐行审计（250 项断言、每处修复配双向锁死），工程质量明显高于
市场平均水平。真正的风险集中在**上架时对外宣称的内容与实际不符**——而这类问题在
审核阶段反而比代码 bug 更容易被直接拒收。

| 等级 | 数量 | 是否阻断上架 | 状态 |
|---|---|---|---|
| **P0 阻断** | 2 | ✅ 必须修 | ✅ 已修复（v1.0 第二轮） |
| **P1 重要** | 2 | ✅ 建议修 | ✅ 已修复（v1.0 第二轮） |
| P2 改进 | 2 | 可延后 | ✅ 已修复（v1.0 P2 收尾，见第十一节） |

---

## 三、P0 阻断性问题

### P0-1 ｜ 上架文档自相矛盾：RELEASE.md 声称"零代码改动"，实际改了 6 处

**位置**

- `RELEASE.md:155` — "`1.0` 与最后一个测试版 `1.9.19` 的**脚本代码逐字节一致**（零逻辑改动）"
- `RELEASE.md:191` — "**零成本**：脚本与数据格式完全兼容，升级不改代码"
- `RELEASE.md:203` — "**零代码改动、零数据迁移。** `1.0` 与 `1.9.19` 的脚本逐字节一致"
- `RELEASE.md:215` — "`scripts/` → 与 1.9.19 一致，可原样保留（无需改动）"

**问题原因**

定版后又执行了一轮全代码精读审查，实际修复了 6 项行为缺陷
（M-1 / M-2 / M-3 / L-1 / L-4 / L-5，见 `CHANGELOG.md` 的 `## v1.0` 段落）。
`CHANGELOG.md:59` 已明确写明"本版在'定版'之外**确实包含代码改动**"——
**同一版本的两份上架文档给出相反陈述。**

**可能的影响（最严重的一条）**

`RELEASE.md:215` 的迁移步骤告诉用户 **"`scripts/` 可原样保留（无需改动）"**。
若用户照此操作，将**完整保留 6 处已修复的缺陷**（含 `--limit 0` 返回全部记录、
损坏归档报假条数、导出留半截文件），同时套件基线也不会是 250 项。
这不是文案瑕疵，而是一条**会把缺陷代码发给终端用户的误导性指令**。

**修复建议**

1. 删除/改写 `RELEASE.md` 中全部 4 处"逐字节一致 / 零代码改动"表述，改为
   "`1.0` 基于 `1.9.19`，并修复全代码审查发现的 6 项缺陷（见 CHANGELOG）"。
2. `RELEASE.md:215` 迁移步骤改为 **"`scripts/` 必须用 1.0 版覆盖"**，并说明
   不覆盖的后果。
3. 迁移核对清单增一条：`grep -c "v1.0 修复" scripts/*.py` 应为 6。

### P0-2 ｜ frontmatter 缺少 `license` 字段

**位置**：`SKILL.md:1-12` frontmatter 字段为
`name / display_name / display_name_en / description / description_zh / description_en / version / author / category / allowed-tools`

**问题原因**

对照 WorkBuddy 内置技能，5 个（`skill-creator` / `recommend-connectors` /
`recommend-experts` / `sites` / `marketplace-skill-installer`）均带 `license` 字段，
其中 `skill-creator` 还配套 `LICENSE.txt`。被测包**缺失该字段**。

**可能的影响**

- 上架审核通常要求明确授权条款；缺失 `license` 是最常见的**直接退回**原因之一。
- 使用者无法判断可否商业使用、可否二次分发。

**修复建议**

在 frontmatter 增加 `license` 字段（如 `license: MIT` 或市场要求的取值），
若采用标准开源许可则同时补充 `LICENSE.txt`。

---

## 四、P1 重要问题

### P1-1 ｜ `decay_weight` 仍用 `.days` 取整——v1.0 声称已修的那类缺陷的最后一处漏网

**位置**：`scripts/knowledge_base.py:219`

```python
age_days = (now - created_dt).days
...
return 0.5 ** (age_days / DECAY_HALF_LIFE_DAYS)
```

**问题原因**

这正是 `common.age_exceeds` 与 `common.stale_verdict` 已修复的那类缺陷
（`.days` 向下取整），而 `stale_verdict` 的修复注释
（`common.py:278-286`）明确写着"此处为**最后一处漏网**"——**该判断不成立**，
`decay_weight` 是另一处漏网。判定走的仍是取整天数，不是真实时间。

**复现（实测）**

```
age .days = 89              （真实年龄 89 天 21.6 小时）
decay_weight      = 0.503866
若用精确天数 89.9 = 0.500385   ← 正确值
若用取整天数 89   = 0.503866   ← 实际值 ✓ 证明用取整
```

**可能的影响**

`decay_weight` 决定 `preflight` / `top` 的**排序**。它直接影响"哪条经验被摆在
Agent 面前"，而排序错误会让**较老的经验被高估约 1 天的权重**。影响面小于
`stale_verdict`（只错排序、不错剔除），但性质相同——属于"判据与被判对象不是同一个东西"。

**修复建议**

改走真实时间比较，与 `age_exceeds` 同源。例如新增
`common.age_in_days(candidate, reference) -> float`（返回秒差 / 86400），
`decay_weight` 改用它；同步补双向锁死断言（89.9 天必须与精确值一致、
不得超过取整值）。

### P1-2 ｜ `_extract_file` 对真实 `FileNotFoundError` 消息仍提取错误路径

**位置**：`scripts/error_logger.py:228-261`（`_FILE_FALLBACK_RE` 与 `_extract_file`）

**问题原因**

v1.0 为 L-4 新增的 fallback 分支，其正则
`(?:FileNotFoundError\s*:|...)\s*([^\n\r]+?\.\w+)` 的捕获组是**非贪婪但无起点约束**，
会从消息开头一路吞到扩展名。对于最真实的报错文本，产出的是**整段前缀**而非路径。

**复现（实测）**

```
输入: FileNotFoundError: [Errno 2] No such file or directory: 'C:/Program Files/app/main.py'
输出: "[Errno 2] No such file or directory: 'C:/Program Files/app/main.py"
                                                        ↑ 整个消息前缀被当成了"路径"
期望: "C:/Program Files/app/main.py"
```

**可能的影响**

`hotspots.top_files` 的聚合键被整段消息污染，每条报错的"文件"都不同 →
**热点统计失去聚合能力**，而这正是该命令存在的唯一目的。
注意输入是 Python 最标准的 `FileNotFoundError` 格式，**不是构造的边界样例**。

**修复建议**

收紧 fallback 正则：捕获组改为从**引号内**或从**最后一个 `:" ` 之后**开始，
而非任意起点；对 `[Errno 2]` 这类方括号前缀做显式剥离。
并把现有断言 `19e` 的用例换成**真实报错文本**（见下）。

---

## 五、P2 改进项

### P2-1 ｜ `cmd_report` 报告写入非原子  ✅ 已修复

**位置**：`scripts/self_review.py:463` — `with open(out_path, "w", encoding="utf-8") as f:`

**问题原因**：与已修复的 `cmd_export`（M-3）同属一类——裸写非原子。
而 v1.0 的修复注释明确宣称"库内其余写路径一律 `.tmp + os.replace`，**唯此例外**"
（`knowledge_base.py:600`）——该"唯此例外"的说法已被 `cmd_report` 推翻。

**影响**：报告是"可再生的派生产物"，中断只留半截 md，危害低于导出（导出可能是唯一备份）。
故列为 P2。

**建议**：统一为 `.tmp + os.replace`，并修正 M-3 注释里"唯此例外"的绝对化表述。

**✅ 修复状态（v1.0 P2 收尾）**：`cmd_report` 已改为 `.tmp` + `os.replace`（tmp 落在
目标同目录以兼容数据目录外路径；失败清理 tmp 并返回 `ok:false`）。`knowledge_base.cmd_export`
中"唯此例外"的注释已一并更正。验证：断言 19i（正向锁：写入成功且不留 `.tmp`、内容完整）
+ 19j（反向锁：`--output` 指向已存在目录令 `os.replace` 抛 `OSError`，旧目标不受影响、
不残留 `.tmp`、返回 `ok:false`）。

### P2-2 ｜ `_read_lock_owner` 使用裸 `open()`，未关闭句柄  ✅ 已修复

**位置**：`scripts/common.py:754`

```python
raw = open(path, "r", encoding="utf-8", errors="replace").read().split()
```

**问题原因**：未用 `with` / 未显式 `close()`，依赖 CPython 引用计数即时回收。
实测 500 次调用后仅 3 个文件对象存活（CPython 下不构成实际泄漏），
但换 PyPy 或异常路径下会真泄漏。

**影响**：当前环境下**无实际危害**（诚实标注：属"代码卫生"而非"缺陷"）。

**建议**：改为 `with open(...) as fh: raw = fh.read().split()`。

**✅ 修复状态（v1.0 P2 收尾）**：已改为 `with` 显式作用域，行为契约 `(pid, age)` 不变。
验证：断言 19k（正向锁：仍返回 `(pid, age)`；反向锁：文件不存在时 pid 为 `None`，未过度收紧）。
全库 grep 确认这是**唯一**一处真正的裸 `open()` 读句柄。

---

## 六、未验证项（诚实声明）

| 项 | 状态 |
|---|---|
| **跨平台** | 仅 Windows + Python 3.13 实测。`os.kill` 的 Windows errno 分支已按注释实现，但 **Linux/macOS 未实测**（`RELEASE.md` 亦自认此点） |
| **并发正确性** | 套件**刻意不含**并发用例；本次评估**未做**独立压测，无法验证锁在 16+ 并发下的表现 |
| **`.days` 是否还有第三处** | 已全库 grep：除 `decay_weight`(P1-1) 与 `self_review.py:291`(仅展示，安全) 外无其他判定性用法 |
| **references/ 5 个文档** | 只核对与代码的一致性，未逐字校对 |
| **CHANGELOG 全部历史条目** | 只核查 `## v1.0` 段与真实改动的相符性 |

---

## 七、审计自身的可信度声明

依据 `pre-listing-audit` 的铁律，以下断言**未做反向证明**，故不主张其判别力：

- 本报告全部 P0/P1 项均由**直接复现**确认（输出已附），非推测。
- 但本次**未**为 P1-1 / P1-2 编写并反向验证新断言（因处于评估阶段、不改代码）。
  即：结论可靠，但**修复尚未被锁死**——实施修复时必须补双向锁死断言。

**特别提示（本条本身即审计发现）**：现有断言 `19e` 对 P1-2 这一真实场景**零覆盖**——
它用 `"failed at /home/user/proj/main.py"` 这种**不含 `FileNotFoundError:` 前缀**的
合成输入，恰好绕开了 fallback 分支的缺陷。这正是 `pre-listing-audit` 所警告的
"断言可能在任何实现下都通过"的实例。

---

## 八、达标所需改动清单

| 优先级 | 项 | 文件 | 工作量 |
|---|---|---|---|
| **P0-1** | 改正 4 处"零代码改动"矛盾表述 + 迁移指令改为"必须覆盖 scripts/" | `RELEASE.md` | 小 |
| **P0-2** | 补 `license` 字段（必要时加 `LICENSE.txt`） | `SKILL.md` | 小 |
| **P1-1** | `decay_weight` 改走真实时间 + 双向锁死断言 | `knowledge_base.py`、`common.py`、`test/run_all.py` | 中 |
| **P1-2** | 收紧 `_FILE_FALLBACK_RE` + 用真实报错文本替换 19e 用例 | `error_logger.py`、`test/run_all.py` | 中 |
| P2-1 ✅ | `cmd_report` 改原子写 + 修正注释 | `self_review.py`、`knowledge_base.py` | 小 |
| P2-2 ✅ | `_read_lock_owner` 改 `with` | `common.py` | 极小 |

**改完后需同步**：断言基线（250 → 257 → 263）、`SKILL.md` 基线表、
`CHANGELOG.md` 的 `## v1.0` 段（版本保持 `1.0`，不新建版本段）、
`RELEASE.md` 的基线数字。并重跑 `test/run_all.py` 确认全绿 + 逐项做反向证明。

---

## 九、一句话总结

**代码是干净的，文档是不诚实的。** 阻断上架的是 RELEASE.md 那句
"scripts/ 可原样保留"——它会把 6 个已修复的缺陷重新发给用户。
修掉 2 个 P0 即可上架；4 个 P0+P1 全修后，本包的工程质量足以支撑"确定性引擎"的宣称。

---

## 十、修复与验证记录

已修复 P0-1、P0-2、P1-1、P1-2 四项（第二轮），随后修复 P2-1、P2-2 两项（P2 收尾）。
**六项全部闭环，基线 250 → 257 → 263。**

### P0-1 ｜ RELEASE.md 矛盾表述与误导性迁移指令

**改动**

| 位置 | 修复前 | 修复后 |
|---|---|---|
| `RELEASE.md` 第 155 行 | 「与 1.9.19 **脚本代码逐字节一致**（零逻辑改动）」 | 「以 1.9.19 为基础，**并修复了 6 项缺陷**……**不是零逻辑改动的纯定版**」 |
| `RELEASE.md` §5.2 表 | 无「审查修复」行 | 新增「定版后审查修复 \| 6 项缺陷，各配双向锁死断言」 |
| `RELEASE.md` §5.3 | 未提 6 项修复 | 新增第 0 条，逐项列出 6 个修复 |
| `RELEASE.md` §5.4 | 「**零成本**：升级不改代码」 | 「**零成本**：数据格式完全兼容，脚本用 1.0 版覆盖即可」 |
| `RELEASE.md` §6.1 | 「**零代码改动**、零数据迁移……逐字节一致」 | 「**零数据迁移，但必须替换 `scripts/`**」（并说明为何） |
| `RELEASE.md` §6.2 | 「`scripts/` → 与 1.9.19 一致，**可原样保留（无需改动）**」 | 「`scripts/` → **必须**用 1.0 版覆盖（保留旧版即保留缺陷）」 |
| `RELEASE.md` §6.4 | 无覆盖校验项 | 新增：套件应报 **263/263**（旧版只能跑出 232，据此判定是否真覆盖） |

**验证方法**

```bash
grep -n "逐字节\|零代码改动\|升级不改代码" RELEASE.md   # 应无匹配
grep -n "必须.*覆盖" RELEASE.md                          # 应命中迁移步骤
```

实测：矛盾表述已全部清除；与 `CHANGELOG.md`（声明「确实包含代码改动」）不再冲突。

### P0-2 ｜ frontmatter 补 `license`

**改动**：`SKILL.md` 第 10 行插入 `license: MIT`；新增 `LICENSE.txt`（MIT 全文，
与内置 `skill-creator` 的「字段 + 文件」双配约定一致）。

**验证方法**：`sed -n '1,13p' SKILL.md` 应见 `license: MIT`；`ls LICENSE.txt` 存在。

### P1-1 ｜ `decay_weight` 去掉 `.days` 取整

**改动**

- `common.py` 新增 `age_in_days(candidate, reference)`：返回秒差 / 86400 的**连续浮点天数**，
  无法解析返回 `None`（刻意不返回 0——0 会把脏时间戳伪造成「刚刚创建」）。
- `knowledge_base.decay_weight` 由 `(now - created_dt).days` 改为 `age_in_days(...)`。
- 更正 `stale_verdict` docstring 中「此处为**最后一处漏网**」的绝对化表述，
  改为列出全部兄弟处并注明全库已 grep 确认。

**验证方法**

```bash
# 实测 89 天 21.6 小时：新值 = 精确值，旧值（取整）明显不同
decay_weight = 0.500385228   ← 修复后（= 真实天数）
               0.503865685   ← 修复前（= 取整 89 天）
```

断言 `19g`（3 条）锁死：正向锁要求 89 天 21.6 小时的权重等于真实天数算出的值
（旧实现 0.50386 ≠ 0.50039 → 转红）；反向锁要求空 / 脏 / 未来时间戳仍回落 1.0 不崩。

### P1-2 ｜ `_extract_file` 收紧

**改动**

- 新增 `_FILE_QUOTED_RE`：**引号内优先**（单/双引号），引号是天然边界。
- `_FILE_FALLBACK_RE` 捕获组前补 `(?:\[[^\]]*\]\s*:?\s*)?` 剥离 `[Errno 2]` 前缀。
- `_extract_file` 改为四步：剥 URL → 引号内 → 回退（含空格优先）→ 主正则兜底。

**验证方法**

```bash
_extract_file("FileNotFoundError: [Errno 2] No such file or directory: 'C:/Program Files/app/main.py'")
  修复前: "[Errno 2] No such file or directory: 'C:/Program Files/app/main.py"   ← 整段前缀
  修复后: "C:/Program Files/app/main.py"                                          ← 干净路径
```

8 个用例（含单引号/双引号/无引号/URL/含空格/`can't open`）全部通过。
断言 `19h`（4 条）锁死：正向锁用**真实报错原文**（此前 19e 用合成串恰好绕开该分支）；
反向锁确保 URL 仍不被当路径、普通绝对路径仍被提取。

### 反向证明（铁律，已执行）

同时注入 P1-1 / P1-2 缺陷后跑套件：

```
==== 253/257 checks passed ====
[FAIL] 19g decay_weight uses real elapsed time, not truncated .days
[FAIL] 19g decay_weight falls back to 1.0 on missing/garbage/future
[FAIL] 19h real FileNotFoundError text yields the clean path
[FAIL] 19h real FileNotFoundError with double quotes also yields the clean path
```

**4 条正向锁转红，3 条反向锁仍绿**（`19h URL` / `19h plain path` / `19g age_in_days`）
→ 证明锁"既抓得住缺陷、又没过度收紧"。还原后回到 **257/257**。

> 证明过程中的一条自我修正：注入缺陷后首次跑套件时，19g 的反向锁**抛异常中断了整个套件**
> （缺陷实现无 try/except），导致 19h 根本没跑。已给该断言套异常捕获转成明确失败值——
> 这正是 `pre-listing-audit` 警告的「断言缺陷会掩盖真实覆盖情况」。

### 基线变化

**250 → 257**（+7：19g×3、19h×4）。已同步：`SKILL.md` 基线表、`CHANGELOG.md`
（`## v1.0` 段 + 索引 + 定版依据）、`RELEASE.md`（6 处数字）。

### 文档与镜像一致性

- 16 → **17 文件**（新增 `LICENSE.txt`）
- 各文件行尾约定全部合规（脚本/CHANGELOG/LICENSE = LF；SKILL/RELEASE/test = CRLF）
- 已同步到 `~/.workbuddy-ai/skills/auto-error-recovery/`，`diff -r --brief` = **IDENTICAL**，
  镜像上套件同样 **257/257**

## 十一、P2 收尾修复与验证记录

在 P0/P1 修复之后，处理余下的 2 项 P2。

### P2-1 ｜ `cmd_report` 报告写入非原子 → 原子写

**任务范围**：`scripts/self_review.py` 的 `cmd_report`（报告落盘路径）；连带更正
`scripts/knowledge_base.py` 的 `cmd_export` docstring 中已失效的「库内其余写路径一律
`.tmp + os.replace`，唯此例外」表述。

**改动**

| 位置 | 修复前 | 修复后 |
|---|---|---|
| `self_review.py` `cmd_report` | `with open(out_path, "w", ...)` 裸写 | `open(out_path + ".tmp", "w")` → `os.replace(tmp, out_path)`；`OSError` 时清理 tmp 并返回 `ok:false` |
| `knowledge_base.py` `cmd_export` docstring | 「库内其余写路径一律原子，**唯此例外**」 | 删除该断言，注明 `cmd_report` 为同类缺陷且已一并修复 |

**为何不复用 `common.atomic_write_json`**：`out_path` 可能是用户指定的**数据目录外**路径，
tmp 必须落在目标同目录，否则跨卷 `os.replace` 会失败——与 `cmd_export`（M-3）同一理由。

### P2-2 ｜ `_read_lock_owner` 裸 `open()` → `with`

**任务范围**：`scripts/common.py` 的 `_read_lock_owner`。全库 grep 确认这是**唯一**
一处真正的裸 `open()` 读句柄（`common.py:784`）。

**改动**：`raw = open(path, ...).read().split()` → `with open(path, ...) as _f: raw = _f.read().split()`。
行为契约 `(pid, age)` 完全不变，代价为零。

### 验证步骤与结果

| 步骤 | 命令 / 方法 | 结果 |
|---|---|---|
| 新增断言 | `test/run_all.py` 加入 19i×2 / 19j×2 / 19k×2 | 新增 6 项，套件 257 → **263** |
| 全绿 | `python test/run_all.py` | **263/263 checks passed**，exit 0 |
| 反向证明（P2-1） | 把 `cmd_report` 退回裸写 → 重跑 | 19j 转红：`ok=None tmp_left=False`（未返回 `ok:false`） |
| 反向证明（P2-2） | 把 `with` 退回裸 `open()` → 重跑 | 19k 保持绿——见下方「诚实标注」 |
| 字节还原 | `cp` 回备份 + `md5sum` 比对 | `self_review.py` = `d5f8bbfe…`、`common.py` = `d67cf754…`，与注入前**逐字节一致** |
| 行尾合规 | CRLF / 裸 LF 统计 | 脚本与 CHANGELOG 全 LF；SKILL / RELEASE / test 全 CRLF，无混用 |
| 文档同步 | 基线 257 → 263 | `SKILL.md`（基线拆解 +1 段）、`CHANGELOG.md`（新增 P2 子表 + 10 处数字）、`RELEASE.md`（§5.2/§5.3/§6.1/§6.2 + 10 处数字） |
| 镜像一致性 | `diff -r --brief` + 镜像重跑套件 | **IDENTICAL**，镜像同样 **263/263**，17 文件 |

**诚实标注（19k 的判别力）**：19j 是 P2-1 的真反向锁，注入缺陷即转红。
而 19k（P2-2）**不是**判别 P2-2 缺陷的反向锁——它锁的是「改 `with` 时别把返回值改坏」
（契约不变），因此注入裸 `open()` 后它仍为绿（裸 `open()` 在 CPython 下行为与 `with` 一致，
这正是当初把 P2-2 定为「代码卫生而非缺陷」的原因）。P2-2 的判别力由此依赖
**代码级检查**（grep 确认全库已无裸 `open()` 读句柄），而非行为断言——此处如实披露，
不把「契约锁」冒充为「缺陷反向锁」。

### 结论更新

**P0 / P1 / P2 全部清零，六项缺陷闭环，已达可上架标准。**

- 基线 **250 → 257 → 263**，含文档漂移元断言（#18 在过程中如期捕获 `claimed=257 actual=263`）
- 累计修复 16 类缺陷（5 类安全旁路 + 全代码审查 6 项 + 就绪度评估 2×P0 + 2×P1 + 2×P2）
- 无剩余阻塞项；上架前建议再跑一次 `test/run_all.py` 复核 263/263
