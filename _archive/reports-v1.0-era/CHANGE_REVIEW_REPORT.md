# auto-error-recovery · 外部改动审查报告

> 审查日期：2026-09-21 ｜ 被测版本：`1.0.0` ｜ 审查对象：**其他工具于 2026-09-21 08:16–11:30 对项目所做的改动**
>
> 基准：`~/.workbuddy-ai/skills/auto-error-recovery/`（2026-09-20 17:14 的已验收状态，263/263 全绿）
> 方法：逐文件二进制 + 文本差异比对（含行尾归一化），并以 `https://open.workbuddy.cn/docs/skill` 为规范依据。
>
> **总体结论：功能改动方向正确且质量高，但引入了 2 项阻断级问题（文档/产物三方矛盾、行尾约定破坏）
> 与 4 项重要问题。当前状态不应直接上架。**

---

## 一、改动概览

11 个文件被修改，全部为**净增长**（无删除代码），另新增 13 项断言（基线 263 → **276**）。

| 文件 | 旧字节 | 新字节 | 增量 | 行尾 |
|---|---|---|---|---|
| `test/run_all.py` | 153566 | 168556 | +14990 | CRLF ✓ |
| `scripts/knowledge_base.py` | 49544 | 55531 | +5987 | **CRLF ✗**（应 LF） |
| `scripts/common.py` | 42292 | 45903 | +3611 | **CRLF ✗**（应 LF） |
| `RELEASE.md` | 13988 | 16376 | +2388 | CRLF ✓ |
| `scripts/error_analyzer.py` | 15221 | 16906 | +1685 | **CRLF ✗**（应 LF） |
| `scripts/auto_fix.py` | 12655 | 14204 | +1549 | **CRLF ✗**（应 LF） |
| `scripts/error_logger.py` | 69531 | 70973 | +1442 | LF ✓ |
| `scripts/self_review.py` | 28535 | 29961 | +1426 | **CRLF ✗**（应 LF） |
| `SKILL.md` | 39297 | 40278 | +981 | CRLF ✓ |
| `references/version_notes.md` | 14698 | 15442 | +744 | **CRLF ✗**（应 LF） |
| `CHANGELOG.md` | 49740 | 50207 | +467 | LF ✓ |

未改动：`LICENSE.txt`、`scripts/aer_wrap.py`、`references/` 其余 4 份。

### 改动内容实质（正面评价）

这批改动的技术方向是**正确的**，多数为真实缺陷修复：

| 编号 | 位置 | 内容 |
|---|---|---|
| H-1 | `common.touch_lock` + `consult`/`cmd_import` 调用点 | 锁心跳：长任务中刷新活锁 mtime，避免被陈旧判据误抢 |
| H-2 | `knowledge_base.consult` | 重试幂等化：目标值只算一次，`>=` 判据替代 `==`，净增恒为 1（修「并发下命中计数注水」） |
| M-1 | `self_review.cmd_blind_spots` | 改走 `_load_kb_entries()` 规范化出口，脏库不再 AttributeError |
| M-2 | `error_analyzer` | 新增显式 `priority` 字段，取代「正则长度代理特异度」 |
| M-3 | `knowledge_base._tokenize_cached` | `lru_cache(2048)` 分词缓存，`frozenset` 防共享污染 |
| M-4 | `common.atomic_write_json/lines` | 写失败清理 `.tmp`，与 `cmd_export`/`cmd_report` 对齐 |
| L-9 | 套件 20l | 线程守卫：禁止引入 `threading`（`_LOCK_DEPTH` 是进程级全局） |
| — | `SKILL.md` | `references/` → `@references/`（**符合官方规范**，见 §四） |
| — | 版本号 | `1.0` → `1.0.0` 全局统一，并新增 SSOT 声明 |

新增断言的质量值得肯定：`20a` 的注释完整记录了「第一版是装饰性断言、反证时仍为绿、已废弃重写」的过程，
说明改动方执行了反向证明纪律，而非只写绿灯断言。

---

## 二、P0 阻断级问题

### P0-1 ｜ ZIP 产物与两份文档三方互相矛盾（同类缺陷复发）

**问题**

同一个版本存在**三处互相冲突**的陈述：

| 来源 | 陈述 |
|---|---|
| **实际 ZIP** | 16 个条目，**不含** `test/run_all.py` |
| `SKILL.md:451` | 「确定性验证套件位于源仓库…（**市场包为精简发布，不含测试目录**）」 |
| `RELEASE.md:296` | 「额外含 4 项上架与工程所需内容：`CHANGELOG.md`、`RELEASE.md`、`LICENSE.txt`、**`test/run_all.py`**」 |
| `RELEASE.md:303` | 步骤 1 = 「**原样上传完整包（17 文件）**」、策略声明「**不预先删除任何文件**」 |
| `RELEASE.md:114 / 252 / 264 / 270 / 288` | 5 处要求用户运行 `test/run_all.py` 并期望 `276/276` |

即：`SKILL.md` 说包内无 `test/`，`RELEASE.md` 说包内有且必须原样上传 17 文件，而 ZIP 实际是 16 文件。
**`RELEASE.md` §八「不预先删除任何文件」与实际产物直接相反。**

**影响**

1. 用户按 `RELEASE.md` §三 / §六 操作会**必然失败**——包内没有 `test/run_all.py` 可运行；
2. `RELEASE.md` §6.4 的核对清单（「输出 276/276」）成为**不可执行的验收条件**；
3. 审核方若比对文档与产物，会看到「宣称 17 文件、实际 16 文件」的不一致——这正是本项目历史上
   被列为 **P0-1**（`RELEASE.md` 与 `CHANGELOG.md` 对同一版本给出相反陈述）的同类缺陷。

**根因**

`RELEASE.md` §八 的「先原样上传、失败再二分」策略中，**步骤 2 是「失败 → 移除 `test/`」**。
该步骤被**提前执行**（ZIP 已剔除 `test/`），但 `RELEASE.md` 与 `SKILL.md` 均未同步到「已执行步骤 2」的状态。

**修改建议（二选一，不可混用）**

- **方案 A（推荐，改动最小）**：把 `test/` 加回 ZIP，恢复 17 文件。
  项目根已有 `_pack_skill.py`，其完整性闸门**本就要求 17 项清单**（含 `test/run_all.py`），
  运行一次即可产出合规 ZIP；同时把 `SKILL.md:451` 改回「验证套件随包提供」。
- **方案 B**：维持「市场包精简（16 文件）」，
  则须同步：① `SKILL.md:451` 保留；② `RELEASE.md:296` 改为 3 项（删 `test/run_all.py`）；
  ③ `RELEASE.md` §八 表格改为「已执行步骤 2」并删除「不预先删除任何文件」表述；
  ④ 删除或改写 §3.4 / §6.4 中依赖包内 `test/` 的 5 处验收步骤，改为「在源仓库运行验证」。

> **规范依据**：官方《技能》文档的结构树仅列 `SKILL.md`（必须）+ `references/`、`scripts/`、`templates/`（可选），
> **未包含 `test/`**。故「精简发布」本身不违规；违规的是**文档与产物不一致**。

---

### P0-2 ｜ 6 个文件行尾由 LF 被改为 CRLF，破坏项目行尾约定

**问题**

| 文件 | 现 CRLF 行数 | 约定 |
|---|---|---|
| `scripts/common.py` | 904 | LF |
| `scripts/knowledge_base.py` | 1080 | LF |
| `scripts/self_review.py` | 657 | LF |
| `scripts/error_analyzer.py` | 338 | LF |
| `scripts/auto_fix.py` | 274 | LF |
| `references/version_notes.md` | 268 | LF |

**影响**

1. **约定破坏**：项目明确约定 `scripts/*.py` 与 `references/*.md` 为 LF，
   `SKILL.md` / `RELEASE.md` / `test/run_all.py` 为 CRLF；
2. **变更审查能力失效**：整文件逐行显示为「已修改」，
   `diff` 无法定位真实改动——本次审查必须先用 `replace(b'\r\n', b'\n')` 归一化才能读出实质差异，
   这正是行尾污染的直接代价；
3. **风险传导**：后续任何基于 `diff` 的变更审查、反向证明、镜像比对都会失真。
   （注：Python 解释器可正常执行 CRLF 的 `.py`，故**不是**功能缺陷，但属工程约定违规。）

**修改建议**

对上述 6 个文件执行行尾还原（保留其余文件不动）：

```python
for rel in ["scripts/common.py", "scripts/knowledge_base.py", "scripts/self_review.py",
            "scripts/error_analyzer.py", "scripts/auto_fix.py",
            "references/version_notes.md"]:
    b = open(rel, "rb").read()
    open(rel, "wb").write(b.replace(b"\r\n", b"\n"))
```

还原后应复核：`scripts/` 与 `references/` 全部为纯 LF，`SKILL.md`/`RELEASE.md`/`test/run_all.py` 为纯 CRLF。

---

## 三、P1 重要问题

### P1-1 ｜ `SKILL.md:463` 存在事实错误：把数值 `1.0` 误改为 `1.0.0`

**问题**

`SKILL.md:463` 现为：

> `decay_weight` 半衰期去掉 `.days` 取整…（…空/脏/未来时间戳仍回落 **1.0.0**）

但 `decay_weight` 的回落值是**数值 `1.0`**，不是版本号。代码实证：

```python
# scripts/knowledge_base.py:237, 240
        return 1.0          # 无 created_at 时
        return 1.0          # age_days 为 None / <= 0 时
```

且套件自身注释（`test/run_all.py:2277`、`2293`）写的也是「回落 1.0」。

**根因**：全局替换 `1.0` → `1.0.0` 时未排除数值语境。

**影响**：文档描述与实现不符，读者会误以为回落值是 `1.0.0`。

**修改建议**：将 `SKILL.md:463` 的「回落 `1.0.0`」改回「回落 `1.0`」。

> 附带说明：已全库扫描确认**仅此 1 处**误替换。代码中的数值 `1.0` 均完好
> （`knowledge_base.py:200` 的 `min(base + tag_bonus, 1.0)`、`:237`、`:240`），未被污染。

---

### P1-2 ｜ 4 处代码注释出现 `v1.0.1`，与本次新增的 SSOT 规则自相矛盾

**问题**

本次改动在 `SKILL.md:26-31` 新增了版本号唯一来源（SSOT）声明：

> 版本号以本文件 frontmatter 的 `version` 字段为**唯一定义源（SSOT）**…
> **一律为 `1.0.0` 且必须与其一致**；升版时先改此处，再同步其余全部引用，**不得出现第二种写法**。

但同一批改动在代码注释中引入了 **4 处 `v1.0.1`**：

| 文件 | 行 | 内容 |
|---|---|---|
| `scripts/common.py` | 212 | `v1.0.1 补（M-4）：写入失败时清理 .tmp…` |
| `scripts/error_analyzer.py` | 143 | `v1.0.1（M-2）：排序主键改为每条规则显式的 priority…` |
| `scripts/knowledge_base.py` | 336 | `（v1.0.1 补充：校验失败后的重试必须是幂等的…）` |
| `scripts/knowledge_base.py` | 349 | `# v1.0.1 修复（H-2 数据正确性 + M-3 的 consult 部分）…` |

`v1.0.1` 即「第二种写法」，直接违反同批改动刚立下的规则。
（且项目硬约束为**版本号固定、不升级**，`v1.0.1` 也不应作为版本标识存在。）

**修改建议**：将 4 处 `v1.0.1` 统一为 `v1.0.0`；若想表达「本次修复」而不绑定版本号，
可改为「本次修复（M-4）」这类不带版本号的表述。

---

### P1-3 ｜ `license: MIT` 被移除，但 CHANGELOG/RELEASE 仍把它列为修复项

**问题**

- `SKILL.md` frontmatter 中 **`license: MIT` 已被删除**（旧版有，新版无）；
- 但 `CHANGELOG.md` 的 `P0-2` 行仍写：「`SKILL.md` | frontmatter 缺 `license` 字段（内置技能均有）| **补 `license: MIT`** + 新增 `LICENSE.txt`」；
- `RELEASE.md:192`（§5.3 第 0b 条②）同样写「补 `license`」。

即：**同一个文档集里，一处说「已补 license」，另一处把 license 删了。**

`RELEASE.md` 新增的「上架信息」表里另有一行「许可证 | MIT（详见根目录 `LICENSE.txt`；frontmatter 不再重复声明）」
——说明删除是**有意为之**，但 `CHANGELOG.md` 与 `RELEASE.md:192` 未同步。

**规范依据**：官方《技能》文档的 Frontmatter 字段表**未收录 `license`**，
故「不在 frontmatter 声明」本身不违规；但必须与变更记录一致。

**修改建议（二选一）**

- **方案 A**：恢复 `license: MIT`（内置技能多数带该字段，`skill-sites` 即为 `license: Internal`），
  保持与既有 CHANGELOG 记录一致；
- **方案 B**：维持移除，同步修改 `CHANGELOG.md` 的 `P0-2` 行与 `RELEASE.md:192`，
  改为「许可证经根目录 `LICENSE.txt` 声明，frontmatter 不重复声明」。

---

### P1-4 ｜ 3 个 `<!-- audit-ignore -->` 标记被删除，对应的破坏性命令样例仍保留

**问题**

| 文件 | 旧行 | 新行 |
|---|---|---|
| `SKILL.md` | 207 | 212 |
| `CHANGELOG.md` | 448 | 453 |
| `CHANGELOG.md` | 464 | 469 |

被删除标记的行内容均为**含破坏性命令样例的说明文本**（`rm -rf`、`git commit -m "rm -rf /"`、
`dd if=` 等）。标记删除后，这些破坏性字样**仍留在文档中**。

**影响**：若存在基于该标记的审计/扫描闸门（该标记的存在说明曾有此需求），
删除标记会使这些行重新被扫描命中，可能报出「文档含破坏性命令」类告警。

**修改建议**：确认该审计闸门是否仍生效——若仍生效，恢复 3 个标记；
若已废弃，应在 `CHANGELOG.md` 中说明「`audit-ignore` 机制已移除」，而非静默删除。

---

## 四、规范符合性核对（依据 `https://open.workbuddy.cn/docs/skill`）

| 官方要求 | 现状 | 结论 |
|---|---|---|
| `SKILL.md` 必须存在 | 存在 | ✅ |
| frontmatter `description` 必填 | 有（且含触发词） | ✅ |
| frontmatter `description_zh` 必填 | 有 | ✅ |
| frontmatter `description_en` 必填 | 有 | ✅ |
| frontmatter `version` 必填，且须 **SemVer 2.0.0 三段式** | `version: 1.0.0` | ✅ |
| frontmatter `author` 必填 | `author: steven` | ✅ |
| `name` hyphen-case | `auto-error-recovery` | ✅ |
| `description` 不含尖括号 | 无 | ✅ |
| 通过官方 `quick_validate.py` | `Skill is valid!` | ✅ |
| 子资源目录限 `references/` `scripts/` `templates/` | 有 `references/`、`scripts/` | ✅ |
| 引用语法 `@references/xxx.md` | `SKILL.md` 内 17 处**全部**带 `@`，0 处遗漏；5 个被引用文件均存在 | ✅ |

**唯一与规范相关的争议点**：包内含 `test/`、`CHANGELOG.md`、`RELEASE.md`、`LICENSE.txt` 四项
非结构树所列内容。官方文档**未声明**是否允许附加顶层项，故属「未知」而非「违规」——
但 `RELEASE.md` 对此的描述与实际产物不符（见 P0-1）。

---

## 五、已核实**无问题**的项（避免过度修改）

| 核查项 | 结论 |
|---|---|
| 断言套件 | **276/276 全绿，退出码 0** |
| 代码中的数值 `1.0` | 完好（`min(..., 1.0)`、`return 1.0` ×2 均未被误改） |
| `touch_lock()` 是否死代码 | **否**。其两个调用点 `consult`（`knowledge_base.py:320-321`）与 `cmd_import`（`:807-808`）均在 `@locked` 内，`_LOCK_DEPTH["n"] > 0` 成立 |
| `_lock_path()` 是否存在 | 是（`common.py:568`） |
| `consult` 重试逻辑 | 目标值只算一次 + `bump_hits_to` 幂等 + `>=` 判据，逻辑自洽；空 `picked` / 空 `ents` 分支均返回 `[]`，与旧实现等价 |
| `_tokenize_cached` 的 `lru_cache` | 入参经 `_normalize_entries` 保证为 `str`，无不可哈希入参风险；异常类型变化（`AttributeError`→`TypeError`）无调用方依赖 |
| 新增断言质量 | 高。`20a` 注释记录了「第一版为装饰性断言、反证仍绿、已废弃重写」的完整过程 |
| `20l` 线程守卫 | 有效——全库确认无 `threading` 实际使用（仅 1 处注释提及） |
| 官方校验器 | 通过（`Skill is valid!`） |

---

## 六、P2 改进项

### P2-1 ｜ `CHANGELOG.md` 新增 5 处行尾空白

| 行 | 末尾空格数 | 上下文 |
|---|---|---|
| L190 | 1 | `…那里引号内是**文案**，` |
| L196 | 1 | `…sqlite3 db.sqlite "drop table t"` |
| L231 | 1 | `捕获命令:  sh -c "rm -rf /tmp/x"` |
| L233 | 1 | `…真的执行 rm -rf ❌` |
| L246 | 1 | `…\| 1 \| 破坏性模式（去引号后匹配） \| …` |

**建议**：去掉行尾空白（旧版为 0 处，属本次新引入）。

### P2-2 ｜ 文档基线拆解算术不一致（4 处）

| 文件 | 行 | 拆解 | 相加 | 声明 |
|---|---|---|---|---|
| `CHANGELOG.md` | 33 | 222 + 28 + 7 | **257** | 276 ✗ |
| `CHANGELOG.md` | 59 | 222 + 28 + 7，合计 | **257** | 276 ✗ |
| `CHANGELOG.md` | 73 | 222 + 28 + 7 | **257** | 276 ✗ |
| `RELEASE.md` | 179 | 222 + 28 + 7 + 6 | **263** | 276 ✗ |

**对照**：`SKILL.md:454` 的拆解是**正确**的——
`222 + 28 + 7 + 6 + 2 + 3 + 1 + 2 + 2 + 2 + 1 = 276`。

**建议**：将上述 4 处补全为与 `SKILL.md` 一致的完整拆解（补入 H-2 2 / H-1 3 / M-1 1 / M-4 2 / M-3 2 / M-2 2 / L-9 1 共 13 项）。

> 注：断言 `#18` 只校验**总数**（276）而非拆解，故该问题不会被套件捕获，属纯文档缺陷。

---

## 七、修改优先级汇总

| 优先级 | 问题 | 位置 | 建议动作 |
|---|---|---|---|
| **P0-1** | ZIP(16) 与 SKILL.md、RELEASE.md 三方矛盾 | `*.zip` / `SKILL.md:451` / `RELEASE.md:296,303` | 二选一：加回 `test/`（推荐）或全面改写 RELEASE §八/§3.4/§6.4 |
| **P0-2** | 6 文件行尾 LF→CRLF | `scripts/*.py` ×5、`references/version_notes.md` | 还原为纯 LF |
| **P1-1** | 数值 `1.0` 误改为 `1.0.0` | `SKILL.md:463` | 改回 `1.0` |
| **P1-2** | `v1.0.1` 违反同批新增的 SSOT 规则 | `common.py:212`、`error_analyzer.py:143`、`knowledge_base.py:336,349` | 统一为 `v1.0.0` |
| **P1-3** | `license` 移除但变更记录未同步 | `SKILL.md` frontmatter / `CHANGELOG.md` P0-2 / `RELEASE.md:192` | 二选一：恢复字段，或同步改记录 |
| **P1-4** | 3 个 `audit-ignore` 标记被删、样例文本仍在 | `SKILL.md:212`、`CHANGELOG.md:453,469` | 恢复标记或说明机制废弃 |
| **P2-1** | 5 处行尾空白 | `CHANGELOG.md:190,196,231,233,246` | 去尾随空格 |
| **P2-2** | 基线拆解算术不一致 | `CHANGELOG.md:33,59,73`、`RELEASE.md:179` | 补全为 276 的完整拆解 |

---

## 八、审查方法说明（可复现）

1. **基准选取**：`~/.workbuddy-ai/skills/auto-error-recovery/` 保留着 2026-09-20 17:14 的已验收快照
   （当时 263/263 全绿），作为「改动前」基准；
2. **差异提取**：先做二进制比对定位变更文件，再以 `replace(b'\r\n', b'\n')` 归一化行尾后做 `difflib` 文本比对
   （否则行尾污染会让整文件显示为改动）；
3. **行尾审计**：逐文件统计 `\r\n` 与 `\n` 计数，判定纯 LF / 纯 CRLF / 混合；
4. **规范核对**：以官方《技能》文档的 Frontmatter 字段表与目录结构树为准绳；
5. **误替换排查**：以「旧版同行文本 + 数值语境关键词（回落/返回/值/权重/score）」双重条件
   定位盲目替换，确认仅 1 处；
6. **死代码排查**：对新增的 `touch_lock()` 反查其调用点是否处于 `@locked` 装饰器作用域内。

> 本报告**未修改任何文件**，全部结论基于只读比对。


---

## 九、修复执行记录（2026-09-21）

按本报告 §七 的建议顺序逐项执行，**8 项全部完成**。

### 执行顺序与结果

| 序 | 项 | 动作 | 涉及文件 | 验证方式 | 结果 |
|---|---|---|---|---|---|
| 1 | **P0-2** | 行尾还原为 LF | `scripts/{common,knowledge_base,self_review,error_analyzer,auto_fix}.py`、`references/version_notes.md` | 全包行尾审计（逐文件 `\r\n` 计数） | 6 文件 CRLF→0，**违规数 0** |
| 2 | **P1-1** | 「回落 1.0.0」→「回落 1.0」 | `SKILL.md:463` | 文本比对 + 代码 `return 1.0` 对照 | 已修正，全库无残留 |
| 3 | **P1-2** | `v1.0.1` → `v1.0.0`（4 处） | `common.py:212`、`error_analyzer.py:143`、`knowledge_base.py:336,349` | `grep -rn v1.0.1` | **残留 0** |
| 4 | **P1-3** | 恢复 `license: MIT`（方案 A） | `SKILL.md` frontmatter、`RELEASE.md:21` | 官方校验器 + frontmatter 读取 | 已恢复；CHANGELOG P0-2 记录现与实现一致 |
| 5 | **P1-4** | 恢复 3 个 `<!-- audit-ignore -->` | `SKILL.md:213`、`CHANGELOG.md:453,469` | 标记计数 | **3/3 已恢复** |
| 6 | **P2-1** | 去行尾空白（5 处） | `CHANGELOG.md:190,196,231,233,246` | 尾随空白扫描 | **残留 0** |
| 7 | **P2-2** | 补全基线拆解（**5 处**） | `CHANGELOG.md:19,33,59,73`、`RELEASE.md:179` | 拆解各项相加 | 全部 = 276 |
| 8 | **P0-1** | 恢复 `test/` 引用并重建 ZIP（方案 A） | `SKILL.md:38,452`、`auto-error-recovery.zip` | 解压 → 官方校验 → 跑套件 | ZIP **17 条目**，套件 **276/276** |

> **P2-2 的实际范围大于报告初判**：报告列出 4 处，执行时发现 `CHANGELOG.md:19` 同属该问题
> （其行内不含 `222`/`232`，故初次扫描未命中），已一并修复，合计 **5 处**。

### 关键决策说明

| 项 | 决策 | 理由 |
|---|---|---|
| P0-1 | 采用**方案 A**（ZIP 恢复 17 文件） | ① 项目根 `_pack_skill.py` 的完整性闸门本就要求 17 项清单；② 方案 A 使 `RELEASE.md` §八「原样上传完整包（17 文件）／不预先删除任何文件」**自动恢复正确**，无需改写 RELEASE.md 的 5 处验收步骤；③ 方案 B 需改写 4 处文档且会削弱「解压即可验证」的能力 |
| P1-3 | 采用**方案 A**（恢复 `license: MIT`） | ① 官方字段表未禁止该字段，`skill-sites` 等内置技能即为 `license: Internal`；② 恢复后 `CHANGELOG.md` 的 P0-2 记录与实现一致，无需回改历史审计结论；③ 改动量最小（1 行 frontmatter + 1 行 RELEASE 表格） |
| P1-4 | 恢复标记（而非声明机制废弃） | 已确认项目内与 WorkBuddy 安装目录中**均无** `audit-ignore` 的消费方——该标记为惰性 HTML 注释，恢复零风险且保留原意 |

### 修复后验证（全部通过）

| 验证项 | 结果 |
|---|---|
| 行尾审计（17 文件） | **违规 0**（`scripts/`、`references/` 全 LF；`SKILL.md`、`RELEASE.md`、`test/run_all.py` 全 CRLF） |
| 断言套件（包内直跑） | **276/276 checks passed**，退出码 0 |
| 官方 `quick_validate.py` | `Skill is valid!`，退出码 0 |
| 端到端（解压 → 校验 → 套件） | 解压 **17 文件**；官方校验通过；**276/276**，退出码 0 |
| ZIP | **17 条目**，顶层目录 `auto-error-recovery/`，CRC 通过，200.3 KB，MD5 `f4ba84b685dc1b70c2355e0bac7feb8d` |
| 镜像同步 | `diff -r --brief` = **IDENTICAL** |

### 未处理项

**无。** §七 列出的 8 项（P0-1、P0-2、P1-1~P1-4、P2-1、P2-2）已全部完成并验证。

> 附注：`SKILL.md` 的基线元断言 `#18` 在全部改动过程中始终保持绿色（`claimed=276 actual=276`），
> 说明本轮修改**未触碰任何断言的计数或结构**，属纯文本/行尾/产物层面的修复。
