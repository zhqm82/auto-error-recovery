# auto-error-recovery · 技能市场上架合规性查验报告

> 查验日期：2026-09-21 ｜ 版本：`1.0.0` ｜ 结论：**已完全符合上架规范，市场包已生成**
>
> 规范依据：`https://open.workbuddy.cn/docs/skill`（开放文档《技能 · 技能市场》）
> ＋ 本机官方实现 `skill-creator/scripts/{quick_validate,package_skill}.py`
> ＋ 实测所有市场已安装技能的目录结构
>
> 查验方式：逐文件、逐行核对（17 个源文件），并对最终 ZIP 做解压级验证。

---

## 一、结论摘要

**发现 1 类不符合项（4 个子项），已全部修复；另复核确认 12 项合规。**

| 类别 | 不符合项 | 状态 |
|---|---|---|
| **目录结构** | 市场包含 4 个官方结构未定义的顶层项（`CHANGELOG.md` / `RELEASE.md` / `LICENSE.txt` / `test/`） | ✅ 已修复 |
| 元信息 | 1 项（`SKILL.md` 存在指向包外文件的悬空引用） | ✅ 已修复 |
| 代码 | 0 项 | ✅ 合规 |
| 依赖声明 | 0 项（零第三方依赖） | ✅ 合规 |
| 文档 | 0 项（正文无违规） | ✅ 合规 |

**最终市场包**：`auto-error-recovery.zip` — **13 个条目**、125009 字节、MD5 `979d0ec94c7202b3a243e3118d3c46d2`

---

## 二、官方规范要求（逐条摘录）

### 2.1 「技能基础结构」——只定义四类顶层项

```
{skill-name}/
    ├── SKILL.md              # ★ 技能定义（必须）
    ├── references/           # 参考资料（可选）
    ├── scripts/              # 可执行脚本（可选）
    └── templates/            # 模板文件（可选）
```

### 2.2 Frontmatter 字段表

| 字段 | 官方标注必填 | 说明 |
|---|---|---|
| `name` | 否* | 技能标识（*官方校验器实际要求必填） |
| `description` | **是** | 写清用途和触发词 |
| `description_zh` | **是** | 简短中文介绍 |
| `description_en` | **是** | 简短英文介绍 |
| `allowed-tools` | 否 | 工具白名单（逗号分隔） |
| `version` | **是** | 版本号 |
| `disable-model-invocation` | 否 | `true` 则 AI 不自动触发 |
| `user-invocable` | 否 | `false` 则隐藏菜单 |
| `author` | **是** | 合作方名称 |

### 2.3 引用语法

> 「使用方式：在 `SKILL.md` 中通过 **`@references/xxx.md`** 引用。」

### 2.4 平台级额外要求（官方 `quick_validate.py` 不查，但上传时会报错）

`version` 必须为 **SemVer 2.0.0 三段式**。实测报错原文：
`版本号 "1" 格式不合法，请使用 SemVer 2.0.0 格式（如 1.0.0）`

---

## 三、不符合项详述（修复前）

### 3.1 【目录结构】市场包含 4 个官方结构未定义的顶层项 —— 唯一的不符合项

**问题**

修复前的市场包（17 文件）顶层为：

```
auto-error-recovery/
├── SKILL.md          ✅ 官方定义
├── references/       ✅ 官方定义
├── scripts/          ✅ 官方定义
├── CHANGELOG.md      ❌ 官方结构树未定义
├── RELEASE.md        ❌ 官方结构树未定义
├── LICENSE.txt       ❌ 官方结构树未定义
└── test/             ❌ 官方结构树未定义
```

官方「技能基础结构」只定义 `SKILL.md` + `references/` + `scripts/` + `templates/` 四类，
上述 4 项均不在其中。

**判定依据（三重）**

1. **规范文本**：官方结构树未列出这 4 项；且开放文档明确「提交 zip 包后解析失败，
   可参考【技能基础结构】【子资源目录说明】定位问题」——即结构偏离是解析失败的已知诱因。
2. **实测市场技能**（本机 `~/.workbuddy-ai/skills/` 中从市场安装的技能）：

   | 技能 | 顶层项 |
   |---|---|
   | `ponytail` | **仅 `SKILL.md`** |
   | `ponytail-audit` | **仅 `SKILL.md`** |
   | `ponytail-debt` | **仅 `SKILL.md`** |
   | `ponytail-gain` | **仅 `SKILL.md`** |
   | `ponytail-help` | **仅 `SKILL.md`** |
   | `ponytail-review` | **仅 `SKILL.md`** |
   | `pre-listing-audit` | `SKILL.md` + `references/` + `scripts/` |

   **7 个市场技能全部为官方最小结构，无一携带额外顶层项。**

3. **官方校验器不覆盖**：`quick_validate.py` 只校验 `SKILL.md` 与 frontmatter，
   不检查多余文件——因此该项**不会被本地校验捕获，只会在平台上传时报错**。

**修复**

市场包收敛为 **13 个文件**（严格对齐官方结构）：

```
auto-error-recovery/
├── SKILL.md              # ★ 技能定义（必须）
├── references/           # 5 份方法论文档
│   ├── error_patterns.md
│   ├── error_recovery_methodology.md
│   ├── learning_framework.md
│   ├── proactivity_framework.md
│   └── version_notes.md
└── scripts/              # 7 个可执行脚本
    ├── aer_wrap.py  auto_fix.py  common.py  error_analyzer.py
    ├── error_logger.py  knowledge_base.py  self_review.py
```

4 个源仓库工程文件**保留在源目录**（供审计与回归），**不再打进市场包**：
`CHANGELOG.md`、`RELEASE.md`、`LICENSE.txt`、`test/run_all.py`。

### 3.2 【元信息】`SKILL.md` 存在 8 处指向包外文件的悬空引用

**问题**

结构收敛后，`SKILL.md` 中指向 `RELEASE.md` / `CHANGELOG.md` / `test/run_all.py` 的引用
将指向**包内不存在的文件**——AI 运行时读取会失败。

| 行 | 原文片段 | 处理 |
|---|---|---|
| 23 | 「…或 `CHANGELOG.md`（按版本）」 | 删除该分句 |
| 27–28 | 「完整上架信息…见 `RELEASE.md`」 | 删除该分句 |
| 32 | 「`CHANGELOG.md`、`RELEASE.md`、`@references/version_notes.md`…」 | 仅保留 `@references/` |
| 34 | 「修订内容记入 `CHANGELOG.md` 的…」 | 删除该分句 |
| 38 | 「（详见 `test/run_all.py` 的确定性断言）」 | 改为「（本技能的确定性断言套件）」 |
| 452–454 | ` ```bash` / `python "<skill_dir>/test/run_all.py"` / ` ``` ` | 改为「验证套件随源仓库提供」说明 |
| 462 | 「（完整说明见 `CHANGELOG.md` 的…）」 | 删除该分句 |

**修复后**：`SKILL.md` 对包外文件的引用数为 **0**；5 处 `@references/*.md` 引用**全部指向包内存在的文件**。

---

## 四、合规项复核（12 项，全部通过）

### 4.1 目录结构

| 检查项 | 结果 |
|---|---|
| 顶层仅含官方结构项（`SKILL.md` / `references/` / `scripts/` / `templates/`） | ✅ |
| `SKILL.md` 位于包根 | ✅ |
| 无源仓库专属文件混入 | ✅ |
| 无 `__pycache__` / `.pyc` / `.DS_Store` / `.tmp` 残留 | ✅ |
| 单层顶层目录（无重复套层 `x/x/`） | ✅ |
| ZIP 内 `arcname` 含顶层技能目录名（官方 `relative_to(skill_path.parent)` 约定） | ✅ |

### 4.2 Frontmatter 元信息

| 检查项 | 实测值 | 结果 |
|---|---|---|
| `name` 存在 | `auto-error-recovery` | ✅ |
| `name` 为 hyphen-case | 全小写 + 连字符，无首尾 `-`、无 `--` | ✅ |
| `name` 与顶层目录名一致 | 均为 `auto-error-recovery` | ✅ |
| `description` 存在（必填） | 有，含用途与触发词 | ✅ |
| `description_zh` 存在（必填） | 有 | ✅ |
| `description_en` 存在（必填） | 有 | ✅ |
| `version` 存在（必填） | `1.0.0` | ✅ |
| `version` 为 SemVer 2.0.0 三段式 | `1.0.0`（平台实测报错项，已合规） | ✅ |
| `author` 存在（必填） | `steven` | ✅ |
| `description` 不含尖括号 | 无 `<` / `>` | ✅ |
| 官方 `quick_validate.py` 通过 | `Skill is valid!`，exit 0 | ✅ |

> 附注：`display_name` / `display_name_en` / `category` / `license` / `allowed-tools`
> 属官方**示例**或**可选**字段（`license` 虽未列入字段表，但内置技能 `skill-sites` 即为
> `license: Internal`，实测被接受）。这些字段**保留**。

### 4.3 引用语法

| 检查项 | 结果 |
|---|---|
| `SKILL.md` 使用 `@references/xxx.md` 语法（官方指定） | ✅ 17 处全部带 `@`，0 处遗漏 |
| 5 个被引用文件均存在于包内 | ✅ |
| 无指向包外文件的引用 | ✅ |

### 4.4 代码与依赖

| 检查项 | 结果 |
|---|---|
| 代码逻辑本轮改动 | **0 行**（仅文档与打包脚本变动） |
| 第三方依赖 | **0 个**（纯 Python 标准库） |
| 需要依赖清单文件（`requirements.txt`） | 不需要（零依赖） |
| 需要 `plugin.json` | 不需要（`plugin.json` 属 plugin 层，单技能包不需要） |
| 需要图标 / 图像 | 不需要（官方结构树与全部市场技能均无图像文件） |
| 脚本可被 `Bash` 工具执行（官方 `scripts/` 用途） | ✅ 7 个 `.py`，`SKILL.md` 中声明了调用命令 |

---

## 五、修复后验证（解压级，23/23 通过）

| 组 | 检查项 | 结果 |
|---|---|---|
| **A. 结构** | 顶层合规 / `SKILL.md` 在根 / 无源仓库文件 / 无残留 / 单层目录 | ✅ 5/5 |
| **B. Frontmatter** | 6 个必填字段 / hyphen-case / 名称一致 / SemVer / 无尖括号 | ✅ 10/10 |
| **C. 官方校验器** | `quick_validate.py` | ✅ 1/1 |
| **D. 引用完整性** | 5 个 `@references/` 存在 / 无包外引用 | ✅ 6/6 |
| **E. 源仓库回归** | `test/run_all.py` → **276/276**，exit 0 | ✅ 1/1 |

**最终产物**

| 项 | 值 |
|---|---|
| 文件 | `Desktop/auto-error-recovery/auto-error-recovery.zip` |
| 条目数 | **13**（`SKILL.md` ×1 + `references/` ×5 + `scripts/` ×7） |
| 大小 | 125009 字节（122.1 KB） |
| MD5 | `979d0ec94c7202b3a243e3118d3c46d2` |
| 顶层目录 | `auto-error-recovery/`（单层，与 `name` 一致） |
| CRC | 通过；逐条目与源文件**字节一致** |
| 行尾 | 17 个源文件全部合规（`scripts/`、`references/` = LF；`SKILL.md`、`RELEASE.md`、`test/` = CRLF） |
| 镜像 | `diff -r --brief` = **IDENTICAL** |

---

## 六、连带修改清单

| 文件 | 修改内容 | 是否在包内 |
|---|---|---|
| `SKILL.md` | 自包含化：8 处包外引用移除/改写；验证段改为「套件随源仓库提供」 | ✅ 在包内 |
| `RELEASE.md` | §八 改写为「市场包构成」（13 文件 + 源仓库文件说明 + 实测依据） | ❌ 源仓库 |
| `CHANGELOG.md` | 新增「技能市场包结构合规化」小节 | ❌ 源仓库 |
| `_pack_skill.py` | 改为市场模式：显式 13 项清单 + 结构闸门（拒绝源仓库文件混入） | ❌ 工具 |
| `_verify_zip.py` | 新增合规性验证脚本（23 项检查） | ❌ 工具 |

**未改动**：`scripts/` 下 7 个文件、`references/` 下 5 份文档、`LICENSE.txt`、`test/run_all.py`
——**零代码改动**，断言基线仍为 **276/276**，版本号仍为 **`1.0.0`**。

---

## 七、上架操作步骤

1. 取用 `Desktop/auto-error-recovery/auto-error-recovery.zip`（无需任何改动）；
2. 在开放平台「添加技能 → 创建技能」，上传该 ZIP；
3. 平台配置页的版本号填 `1.0.0`（三段式；`1.0` 会被拒）；
4. 若仍报解析失败，按 `RELEASE.md` §八 的兜底渠道联系运营：
   邮箱 `openworkbuddy@tencent.com`，或扫描开放平台首页下方二维码加入官方互助群。

> **可复现验证**：项目根 `python _verify_zip.py`（23 项合规检查）
> 与 `python _pack_skill.py`（四步打包 + 结构闸门）均可随时重跑。

---

## 八、本轮发现的一个工程教训

**bash 双引号内的反引号会被命令替换。** 本轮向 `CHANGELOG.md` 插入含反引号的内容时，
使用 `python -c "...含 \`...\` ..."` 导致 bash 先执行了反引号内的 `test/run_all.py`，
把 283 行测试输出注入文档、并抹掉全部反引号。

**规避方法**：向文件写入含反引号的内容时，一律**写成脚本文件再执行**，
或使用带引号定界符的 heredoc（`<<'EOF'`），**不要**放进 `python -c "..."` 的双引号串里。
本轮的修复由 `_fix_changelog.py` 完成（已核对：0 处 `[PASS]` 残留，行数 835 → 551）。
