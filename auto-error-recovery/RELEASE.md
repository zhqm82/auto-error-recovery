# auto-error-recovery · 上架发布说明

> **版本 `1.15.0`（正式发布版）** ｜ 发布日期 2026-11-29 ｜ 作者 steven
>
> 本文件是本技能**面向技能市场的上架信息**，包含：上架元信息、适用范围、使用说明、
> 注意事项，以及**测试版 → 1.0.0 的差异对照与迁移指引**。
>
> 历史版本的演进细节见 `CHANGELOG.md`；设计理由见 `references/version_notes.md`。

---

## 一、上架信息（Listing Information）

| 项 | 内容 |
|---|---|
| **名称** | 自我进化引擎 · 自动错误恢复 |
| **英文名** | Auto Error Recovery and Self-Evolution Engine |
| **技能标识** | `auto-error-recovery` |
| **版本号** | `1.15.0`（正式发布版，SSOT 见 `SKILL.md` frontmatter） |
| **版本状态** | **正式发布版**。1.0.0 定版前的 `0.x` / `1.4.x` ~ `1.9.x` 全部归类为**测试版**（非上架版本）；定版后重新编号，**同号不等于同版本** |
| **许可证** | MIT（frontmatter 声明 `license: MIT`，详见根目录 `LICENSE.txt`） |
| **分类** | `coding` |
| **作者** | steven |
| **发布日期** | 2026-11-29 |
| **依赖** | 无。脚本仅用 **Python 标准库**，无第三方包、无网络请求 |
| **数据存储** | 默认 `~/auto-error-recovery/`，可用环境变量 `AER_DATA_DIR` 覆盖 |
| **所需工具** | `Read`、`Write`、`Edit`、`Bash`、`Glob`、`Grep` |

> **版本号规范（唯一定义源）**：本技能版本号统一使用三段式语义化格式
> （major.minor.patch）。版本号以 `SKILL.md` frontmatter 的 `version` 字段为**唯一定义源（SSOT）**（当前 `1.15.0`），
> 本文件其余处、`CHANGELOG.md`、`references/version_notes.md` 与各脚本 docstring 的版本号
> **一律与其一致**。后续修订按 patch/minor 递增并记入 `CHANGELOG.md` 对应版本节；
> `1.0.0` 时代的「固定版本号」约定已废止，下文「测试版 → 1.0.0」各节属历史文档，按当时口径阅读。

### 描述（市场展示用）

> 自动捕获错误与用户反馈，做根因归因，沉淀可查询的修复经验库，交付前强制自检，
> 并定期回顾生成改进计划。当命令 / 工具 / API 失败、用户纠正、知识过时、发现更好方法
> 或本技能被显式启用时触发。铁律：会话开始先跑 preflight 与 blind-spots；出错先记录
> 再修复、不许跳过；交付前必须走自检清单。

### 一句话定位

把一个 Agent 的「自我改进」从**靠自觉**变成**有确定性引擎**：
捕获 → 归因 → 查库 → 反思 → 修复 → 验证 → 沉淀 → 自检 → 回顾，九步全链路闭环。

---

## 二、适用范围（Scope）

### 适用场景

- 需要**稳定复现**的自动错误记录与根因归类（而非让模型凭记忆随意总结）
- 需要**长期积累**可查询、可去重、带命中率的修复经验库
- 需要在交付前执行**可勾选的自检清单**，降低低级错误
- 需要**定期回顾**，把重复出现的问题沉淀成改进计划
- 多轮 / 多会话任务中，希望不重复犯同样的错

### 不适用场景

- 一次性的简单问答、问候、格式化等无需闭环的任务
- 需要实时性极高（不能承受落盘开销）的极高频调用
- 期望「自动改代码」的场景——本技能负责**记录与验证**，不替代人工判断根因

### 运行环境

| 项 | 要求 |
|---|---|
| 操作系统 | Windows / macOS / Linux（跨平台；请在目标平台自行运行验证套件） |
| Python | 3.8+（开发与验证环境为 Windows + Python 3.13） |
| 磁盘 | 数据目录需可写；不可写时**立即失败并提示**，不静默降级（瞬态共享冲突会重试，不误判为权限问题） |
| 并发 | 内置跨进程文件锁；同一数据目录可被多个进程安全串行访问。并发正确性由 `test/stress_concurrency.py` 实测（并发 4/8/16 各 10 轮，7 条不变式） |

---

## 三、使用说明（Usage）

### 3.1 安装

将技能目录放入技能根目录，使 `<skill_dir>/SKILL.md` 与 `<skill_dir>/scripts/` 就位即可，
无需 `pip install`、无需任何外部服务。

### 3.2 会话启动动作（铁律）

```bash
python "<skill_dir>/scripts/knowledge_base.py" preflight --n 5     # 任务前预检：高频经验
python "<skill_dir>/scripts/self_review.py" blind-spots            # 盲区检测：无覆盖的错误类别
python "<skill_dir>/scripts/self_review.py" checklist --task-type code   # 交付前自检清单
```

### 3.3 核心命令速查

| 脚本 | 子命令 | 作用 |
|---|---|---|
| `error_logger.py` | `log` / `feedback` / `self-review` | 记录错误 / 用户反馈 / 自检发现 |
| | `query` / `hotspots` / `stats` | 查询 / 失败热点 / 统计 |
| | `metrics` | 效果度量（不再重复犯错的量化口径；`--days` 与 `self_review report` 同一窗口语义） |
| | `resolve` | 标记已处理（含归因与知识库回填） |
| | `verify` | **重跑捕获命令，自动确认修复是否生效** |
| | `delete` / `purge` / `archive` | 删除 / 批量删除 / 归档（含安全护栏） |
| | `reclaim` | 回收主文件之外的旁路证据（五类；默认只盘点，删除须 `--yes` 且点名 `--category`） |
| `knowledge_base.py` | `add` / `query` / `list` / `top` | 经验库增查列榜 |
| | `preflight` / `mark-stale` / `prune` | 任务前预检 / 标记过时 / 清理 |
| | `stats` / `export` / `import` | 统计 / 导出 / 导入（merge 或 replace） |
| `error_analyzer.py` | `analyze` / `classify` | 错误分析 / 分类 |
| `self_review.py` | `checklist` / `review` / `stale-check` | 自检清单 / 复盘 / 过时检查 |
| | `improvement-plan` / `report` / `trend` / `blind-spots` | 改进计划 / 报告 / 趋势 / 盲区 |
| | `guardrails` / `session-start` | 护栏草稿查看 / 采纳 / 撤销（自定义判据叠加层，不改源码）/ 会话开场一次性聚合 |
| `auto_fix.py` | `fix` | 自动修复执行器（注入护栏 + 需 `--yes`） |
| `aer_wrap.py` | — | 命令包装器：失败自动记录、退出码透传 |
| `regression_proof.py` | `check` / `capture` | 检查结构化修复证明资格 / 采集树外候选；不执行 argv |
| `proof_assembly.py` | `assemble` | 从已审阅材料机械组装树外 `proof.json`；不执行 argv |
| `proof_assembly.py` | `diff` | 只读比较旧 proof、当前记录与真实材料；不写证明、不执行 argv |
| `proof_assembly.py` | `verify` | 只读核对仓库历史、补丁、证据与工作树；不执行、不写证明 |
| `proof_assembly.py` | `audit` | 批量只读体检多份证明，逐份给出仍真实/失效原因/无法判定；不执行、不覆盖 |
| `proof_assembly.py` | `index` | 多目录只读资产索引，按仓库与提交分组，点名重复、孤立与缺失；不执行、不覆盖 |

### 3.4 验证安装

```bash
python "<skill_dir>/test/run_all.py"      # 应输出 987/987 checks passed，退出码 0
python "<skill_dir>/test/stress_concurrency.py"   # 并发压测（可选，约 17 秒；加 --quick 跑 4×1）
```

---

## 四、注意事项（Cautions）

### 数据与隐私

- **绝不记录**：凭证 / 财务 / 医疗 / 生物特征 / 第三方隐私 / 位置权限类数据
- 所有数据仅落盘在 `~/auto-error-recovery/`（或 `AER_DATA_DIR`），**不联网、不外发**
- 日志可能包含命令文本与错误信息，**共享日志前请自行审阅**是否含敏感内容
- **主文件之外还有一圈旁路证据（v1.7.6 起可回收）**：坏行留证 `*.corrupt-lines`、损坏现场 `*.corrupt`、回滚副本 `*.replaced`、归档 `errors.archive.jsonl`、轮转与锁探测残留 `reports/*.tmp` + `.aer.lock.probe-*` 五类，历史上**只有本工具会创建、没有任何命令会删**。唯一的收尾出口是 `error_logger.py reclaim`（默认只盘点，删除须 `--yes` 且点名 `--category`，逐类代价见 `SKILL.md`）；交接整个数据目录前一律按「含明文」处理
- **落盘前自动脱敏（v1.6.9 口径）**：一条记录的**全部自由文本载体**（`message`/`context`/`command`/
  `evidence`/`resolution`/`reflection`/`task`/`project`/`tool`/`cwd`）在写盘前统一掩码口令、
  `Bearer` 头、`sk-`、`AKIA`、`ghp_` 等密钥（等长掩码，命中记 `redacted: true`）；
  **指纹在脱敏之后计算**，所以密钥不会以「小写后留在 `fingerprint` 里」的形态绕过清单。
  需要保留原文排查时加 `--no-redact`（记录标 `redact_skipped: true`，可审计）
- **结构化指纹（v1.8.6）**：不同模块、文件 basename、权限资源与普通异常参数在可靠识别时分开；文件不带目录，含路径的参数不进入摘要，无法可靠细分时仍保留家族键。`duplicate_of` 在明确区分值冲突时不再误报，但它仍是提示而非结论
- **小样本证据（v1.8.7）**：比例附事件数、样本量、95% Wilson 区间和 `0<n<5` 低样本提示，零样本不造区间；MTTR 只报有效耗时样本数。检索 score/hits 与修复可靠性分开，原始成功率排序与 `0/0 -> null` 不变；HTML 全局说明、知识库汇总与杠杆证据统一转义
- **修复证明资格（v1.9.0）**：`regression_proof.py check/capture` 只校验材料绑定与红绿证据，绝不执行候选命令；够格后只写显式树外 `case.json`，不自动生成或发布正式测试。严格 JSON、相对路径、哈希、runtime 与隐私检查缺一不可；来源真实性、仓库历史与实际执行仍未证明。
- **证据整理助手（v1.10.0）**：`proof_assembly.py assemble` 从人工审阅清单与真实字节机械组装 `proof.json`，仍过现有资格闸；只写证据根和发布树外的显式输出，绝不执行 argv、历史命令、测试或补丁。人工对修复位置、来源、夹具、环境、oracle 与红绿结论负责；材料改变后旧证明会失效，已有输出不覆盖。
- **分享前的探雷器（只数不改，v1.6.9 起，v1.7.2 补齐 `stats`，v1.7.5 接线面收口到 17 处调用点）**：读路径刻意**不改写数据**、**显示侧永不掩码**，因此更早版本入库的
  历史原文仍可能被原样打印/导出。`knowledge_base.py export` 报 `entries_with_raw_text`、
  `self_review.py report`（含 `--dry-run`）与 `error_logger.py stats` 报 `records_with_raw_text`，
  非 0 时附 `raw_text_hint` 写明补救动作：知识库走 `export` → `import --mode replace` 往返消毒（条目数/状态/计数不变），
  日志走 `error_logger.py purge` / `delete` 删除带原文的记录
  v1.7.5 接上的另外 16 处调用点（15 个出口）：`guardrails`（stdout **与** `reports/<日期>-guardrails.md` 正文同一句）、`log`（召回的 `known_fixes`）、`query` / `verify`（两处：cmd 与 cwd）/ `hotspots`、知识库 `list` / `query` / `top` / `preflight`、`auto_fix` 与 `aer_wrap` 的经验回喂、`--list-custom`、`stale-check`、`review`；`session-start` 第十二轮已在数、本轮改走同一出口；`kb export` / `stats` / `report` 按设计仍本地计数（单位是整库或全量聚合，判据函数与上面同一批）。三个数由断言 336 以 AST 实测钉死
- **同一族的第二把探雷器：容错替字也点名（v1.7.1 起，v1.7.2 补齐出口与判据作用域，只数不改）**：读侧遇到无法按 UTF-8 解码的字节时
  继续容错（二进制读 + 替换符解码，**不崩、不拒绝**），代价是那些位置落成 U+FFFD——
  **读不崩不等于没损失**。`knowledge_base.py import` 报 `replaced_chars`（`merge` 与 `replace`
  两个出口都带）、`export` 报 `entries_with_replaced_chars`、`self_review.py report`
  （含 `--dry-run`）与 `error_logger.py stats` 报 `records_with_replacement_chars`，非 0 时附 hint 写明补救动作
  （源文件另存 UTF-8 后重导 / 清洗后的文件走 `import --mode replace` / `mark-stale` 标记过时）。
  **报告正文自己也必须说**（v1.7.2）：`--output` 落盘的 md 逐条写「⚠️ 数据完整性（lossy / raw）」、
  html 在 `</body>` 前注入「数据完整性提醒」块——收件人拿到的是文件而不是 stdout，
  只在终端里点名等于没说。
  **两类判据现在同一作用域**（v1.7.5 收口）：都整条递归、都**不带字段表**——「有没有替字」按整条记录
  递归扫全部字符串（含字典键与嵌套列表；v1.7.2 实锤表本身漏掉 `type`/`root_cause`/`id`/`severity`/`status`
  五个被原样外写的字段），「还留着原文吗」也不再按表（v1.7.2 留在表上的理由是「整条扫会让脱敏规则
  命中自己的规则名」，探针 `_p13scope` 逐节点证伪：真产出记录命中数为 0；而表第三次漏字段——KB 的
  `id` 与四个时间戳）。隐私判据的限定作用域方式改成**显式豁免名单**：只有 6 个自描述键（`redacted`/`redact_rules`/`redact_skipped`/`_provided`/`_sanitized`/`path`）不扫。由断言 300/300r 与 332/332r 结构锁钉死。
  HTML 报告另报 `template_degraded` 三态：`file` 模板正常 / `file-mangled` 模板含坏字节按替换符渲染 /
  `skeleton` 模板读不到退内置骨架——**降级、干净与未判定三者不许长成同一个样子**
- **按设计的静态残留面**：坏行隔离侧车 `errors.jsonl.corrupt-lines` 为保留诊断保真度而存原文
  （无任何产品路径打印它）。**整体外发数据目录前一律按「含明文」处理**

### 安全护栏（内置，不可绕过）

`error_logger verify` 在**自动重跑**捕获命令前，会经**八类判据**拦截（任一命中即拒绝，需 `--force`）。
口径与 `SKILL.md` 自检节的「判据共八类」同源（1.0.0 时代这里是 4 层，v1.6.2 ~ v1.6.6 逐轮扩到八类——本节此前漏同步）：

1. 文本层破坏性模式（`rm -rf` / `mkfs` / `dd if=` / `shutdown` / `reboot`，含 Windows `del`/`rd` 把开关写在目标之后的形态）
2. `rm` 的 argv 层（拆写与引号旁路：`rm -r -f`、`"rm" -rf`）
3. `git` 危险子命令（`push -f` / `clean -fd` / `reset --hard`）
4. PowerShell 删除系（`ri` / `remove-item` + `-recurse`（含缩写 `-r`），含 `.exe` 宿主名）
5. shell / DB / sqlcmd 内联重执行（`sh -c` / `bash -c` / `cmd /c` / `powershell -Command` / `mysql -e` /
   `psql -c` / `sqlite3 <db> <sql>`），**位置感知**：开关出现在非首 token 才拦，`grep -c` 不误伤；PowerShell
   按**长选项前缀缩写**认 `-c`…`-command`、`-e`…`-encodedcommand`，`-Scope` 这类无害长选项不误伤
6. 顶层 shell 元字符（管道 / 重定向 / `&&` / subshell / 换行）
7. 引号感知文本层（`git commit -m "rm -rf /"` 不误伤）
8. 引号不配对即 fail-closed（解析不了的残缺命令按最保守方向拒绝）

> 设计原则：**判据与执行事实同源**——护栏判的必须就是实际会被执行的东西。

### 修复证明资格检查（v1.9.0）

`check` 只读；`capture` 仅在资格通过后写显式的证据根外 `case.json`。两者都不执行证明中的历史命令，也不会把候选自动变成正式测试。退出码 0=够格、1=不够格、2=用法错误；候选始终未获执行授权。输入必须严格绑定 resolved 记录、补丁、命令来源、canonical argv、夹具、oracle、反向样本、红绿输出与 runtime；完整 schema 与拒绝语义见 `references/version_notes.md` 第 47 节。

### 证据整理助手（v1.10.0）

四个参数 `--review` / `--root` / `--data-dir` / `--output` 均必填。清单必须显式批准并给出修复位置、命令来源、夹具、环境、超时、oracle、反向预期与红绿结论；助手只读取证据根内真实字节并机械取哈希、大小和 runtime，不自行判断这些语义。输出 basename 必须为 `proof.json`，父目录已存在且位于证据根与发布树之外。组装后先过 `validate_proof()`，通过才独占写入；同字节幂等，不同字节 `ARTIFACT_COLLISION`。`execution_approved:false` 与 `executed:false` 不变。材料变化后再次组装会取当前真实字节；旧证明随后拒绝过时材料。完整输入契约见 `references/version_notes.md` 第 48 节。

### 证明差异体检（v1.11.0）

`proof_assembly.py diff --proof <旧proof> --review <当前清单> --root <证据根> --data-dir <隔离目录>`：四个参数均必填，没有 `--output`。旧证明、清单、记录与证据根只读，只向 stdout 发确定性 JSON，不生成或覆盖 proof/case。

报告分三层：`field_changes` 按 JSON Pointer 比较证明语义（键序、缩进与四类既有集合换序不算变化）；`record_changes` 独立比较当前唯一记录的 status、command、cwd、confirmed、evidence、resolution；`file_changes` 重读真实字节并列出安全相对路径、预期/实际大小与 SHA-256。六路证据逐项核对，缺一路仍继续其它诊断。

退出码 0 表示报告生成成功，即使发现漂移、当前证明不够格或材料部分缺失；无法开始比较为 1，argparse 用法错误为 2。`ok` 不等于 `eligible`；`same:true` 才表示完整、够格且未发现差异。敏感自由文本、argv、证据正文与宿主绝对路径不回显，只给类型和 canonical 哈希。旧 proof 没有 pre_fix/reverse 逐文件历史哈希时不伪造基线。完整契约见 `references/version_notes.md` 第 49 节。

### 证明真实性核验（v1.12.0）

`proof_assembly.py verify --proof <证明> --root <证据根> --repository <仓库> --data-dir <隔离目录>`：四个参数均必填，没有 `--output`。它只读检查 pre/post 提交是否真实存在且祖先关系正确，在内存中检查补丁能否把 pre-fix 文件精确变成 post-fix 文件，并核对文件集、六路证据、source/fixture/reverse/oracle artifact/manifest，以及工作树内容、mode 和文件类型。

`ok` 只表示报告生成成功；`authentic` 为真才表示所有可完成检查都通过且证明仍够格。已完成但不匹配进 `failures`，读不到、浅库、alternates 或超限进 `issues` 并把 `complete` 置假。退出码 0 仍可能发现漂移，1 表示无法开始，2 表示用法错误。报告固定声明仓库身份、历史 runtime 执行与历史输出因果未证明。完整契约见 `references/version_notes.md` 第 50 节。

### 证明过期体检（v1.13.0）

`proof_assembly.py audit --proof-dir <证明目录> --root <证据根> --repository <仓库> --data-dir <隔离目录>`：四个参数均必填，没有 `--output`。只扫描目录直接子级的 `*.json`（跳过符号链接、按文件名排序），每份复用单份真实性核验，并保留完整 `verification`。

结果分 `current`（仍真实）、`expired`（明确失效）、`ineligible`（材料结构不够格）、`invalid`（坏 JSON / 坏结构）、`indeterminate`（无法判定）。失效原因分仓库历史 `repository`、材料字节 `material`、工作树内容/mode/类型 `worktree`；仓库正常向前提交但原 post 提交仍是 HEAD 祖先不算过期，仓库缺失则属于无法判定。坏证明不阻断其它证明；批次 `ok:true` 只表示体检完成，不代表每份都真实。完整契约见 `references/version_notes.md` 第 51 节。

### 证明资产索引（v1.14.0）

`proof_assembly.py index --proof-dir <证明目录> --proof-dir <另一目录> --root <证据根>`：至少一个证明目录与证据根必填，没有 `--output`。它只读扫描直接子级 proof JSON，按仓库和提交分组，找出完全重复、孤立证据与缺失材料；不执行 Git、补丁、argv、历史命令、测试或哨兵，也不生成或覆盖 proof/case。

`ok`、`complete`、`scan_complete` 分开：能处理输入、没有缺失或问题、目录确实扫完是三件事。坏 JSON、坏结构、坏目录和资源上限分别点名；目录别名避免回显绝对输入路径，敏感内容不过隐私检查则整份拒绝。完整契约见 `references/version_notes.md` 第 52 节。

### 四站端到端交接验收（v1.14.1）

`assemble → verify → audit → index` 已用真实 CLI 串联验收：同一份 proof 的原始字节 SHA-256 必须逐站一致；audit 内嵌的 verify 详情必须与单份 verify 对得上；index 只盘点资产，不把“材料存在”说成“证明真实或未过期”。坏 JSON 保留真实文件哈希并逐份隔离，坏结构与补丁语义失败归 `invalid`；材料或工作树恢复后，整条链必须同时回到干净结论。四站全程不执行材料中的命令，除 assemble 独占新建 `proof.json` 外不改写任何输入。

### 证明目录迁移验收（v1.14.2）

证明与证据目录保持相对布局整体搬迁后，`verify/audit/index` 仍按材料与 proof 原始字节核验，不绑定旧绝对路径；`diff` 额外比较当前记录，因此旧 `cwd` 只造成 `/cwd` 漂移，不影响真实性。绝对材料路径、根外 realpath 联接与缺失材料都必须拒绝且不回退旧目录；根内硬链接按内容接受，根外同字节联接仍拒绝。`assemble` 不向证据根内写证明，但四条只读命令可读取根内证明；`repository_id` 不绑定 `--repository`，完全重复证明只按原始字节哈希判定。全程不执行证明中记录的命令，不覆盖旧证明。

### 发布恢复检查（源仓库维护工具，v1.15.0）

`tools/release_restore.py` 只随源仓库发布包与本地维护副本分发，**不进入市场包**。它是证明恢复包的创建与检查工具，不是技能 ZIP 打包器，也不改变技能的日常运行时。

```bash
python "<skill_dir>/tools/release_restore.py" create \
  --repo <repo> --data-dir <data> --review <review.json> \
  --evidence <evidence> --proofs <proofs> \
  --proof proofs/<proof-file>.json --output-dir <existing-output-dir> \
  --name proof-bundle --format both

python "<skill_dir>/tools/release_restore.py" check \
  --archive <proof-bundle.zip> --manifest <proof-bundle.manifest.json> \
  --package-root <skill-root> --work-root <existing-private-work-root> \
  --report <new-report.json>
```

`create` 只快照固定布局并输出 ZIP、TAR 与归档外 manifest，已有输出一律拒绝。`check` 用 manifest 的字节数和 SHA-256 唯一匹配归档种类，严格恢复到私有暂存区，检查 Git 自包含性，再跑 assemble → verify → audit → index → diff 五道语义闸门；成功或失败都清理暂存区。退出码 0 表示通过，1 表示检查完成但未通过，2 表示参数、路径、环境或工装错误。

manifest 是调用者声明的期望值，**不是数字签名**；`check` **不是沙箱**，`package-root` 内的 Python 与宿主 `PATH` 上的 Python/Git 必须可信。它不执行 proof、review 或证据中记录的命令，只运行固定 argv 模板且不经 shell。独立测试 `test/release_restore.py` 固定报告 64/64，与 987 项主回归分层；源包解包验收必须同时运行两者。真实产物恢复试用：源包与市场包各 1 轮，ZIP/TAR 均通过五道语义闸门，误报 0；正式包按同一闸门复验

### 不可逆操作

- `delete` / `purge` 删除数据**不可恢复**，必须显式 `--yes`（或先 `--dry-run` 预览）
- 缺 `--yes` 时返回 `ok:false` 并给出将影响的 id 清单，**不实际删除**

### 已知限制

- 并发正确性以**独立压测**为准（`test/stress_concurrency.py`，v1.6.8 起随源仓库提供），
  不纳入常规套件（套件刻意不含并发用例，以保证速度）
- 跨平台仅保证「POSIX 语义已按平台差异处理」，**未在 Linux / macOS 实测**；
  请在目标平台运行 `test/run_all.py` 复核

### 运行时无 Python 时

脚本不可用，但闭环不中断：按 SKILL.md 描述在回复中**手动**记录与反思，
并提示用户安装 Python 后可恢复全自动运行。

---

## 五、测试版 → 1.0.0 对照（Test vs. Release）

### 5.1 版本状态总览

| 状态 | 版本范围 | 是否上架 | 建议 |
|---|---|---|---|
| **正式发布版** | **`1.0.0`** | ✅ 可上架 | 生产可用 |
| 测试版 | 定版前的 `0.x`、`1.4.x` ~ `1.9.x`（含 `alpha` / `beta` / `RC` 等；`1.0.0` 起重编号，同号不等于同版本） | ❌ 非上架版本 | **仅供测试，不建议生产部署** |

> `1.0.0` 以最后一个测试版 `1.9.19` 为基础，**并修复了全代码逐行审查发现的 6 项缺陷**
> （M-1 / M-2 / M-3 / L-1 / L-4 / L-5，详见 `CHANGELOG.md` 的 `## v1.0.0` 段）。
> `1.0.0` 的实质是「发布级定版 + 上架文档 + 审查修复」，**不是零逻辑改动的纯定版**。

### 5.2 功能差异对照

| 能力维度 | 测试版（1.9.x 及更早） | **1.0.0 正式版** |
|---|---|---|
| 闭环九步（捕获→归因→查库→反思→修复→验证→沉淀→自检→回顾） | 已具备 | **同左，全量继承** |
| 错误 / 反馈 / 自检三类记录 | 已具备 | 同左 |
| 修复经验库（去重 / 命中率 / 过时标记） | 已具备 | 同左（`stale_verdict` 过时判定边界已修正，见 5.3） |
| `verify` 自动验证修复 | 已具备（v1.9.13 起） | 同左 |
| 安全护栏 | 1 层 → 逐步加固到 **4 层** | **4 层全量继承**（当前已扩至**八类**，与本文件第四节同源） |
| 跨进程文件锁 + 宽限期 | 已具备（v1.9.18 起） | 同左（v1.6.8 起：瞬态权限冲突重试、永久性不可写才快速失败；释放只删自己那一份且有界重试，不留孤儿锁） |
| 敏感信息脱敏 | 仅 `message` 等 6 个字段、且**先算指纹后脱敏** | 同左（v1.6.9 起：脱敏覆盖记录的**全部自由文本载体**（含 `task`/`project`/`tool`/`cwd`），顺序契约反转为**先脱敏后算指纹**；回显一律取落盘值；`export` / `report` 两道「只数不改」探雷器 + 可执行的清洗通道，见第四节） |
| 确定性断言套件 | 232 项 | **987 项（v1.14.2 第三十七轮证明目录迁移验收新增 10 项：504–508r；v1.14.1 第三十六轮端到端交接验收新增 8 项：497–503r；v1.14.0 第三十五轮只读证明资产索引新增 12 项：489–496r；v1.13.0 第三十四轮批量证明过期体检新增 8 项：483–488r；v1.12.0 第三十三轮只读证明真实性核验新增 19 项：473–482r；v1.11.0 第三十二轮只读证明差异体检新增 20 项：463–472r；v1.10.0 第三十一轮证据整理助手新增 19 项：454–462r 共 18 项与编译检查 1 项；v1.9.0 第三十轮结构化修复证明新增 33 项：438–453r 共 32 项与编译检查 1 项；v1.8.7 第二十八轮小样本统计新增 14 项 + v1.8.6 第二十七轮结构化指纹新增 12 项 + v1.8.5 第二十六轮落地轮新增 53 项 + v1.8.4 第二十四轮真实语料回放（知识库采纳口径单出口 + 发布物隐私外流面 + 真实语料只读回放装置）新增 4 项 + v1.8.3 第二十三轮优化轮（SKILL.md 渐进式披露 + 外移不丢信息实测 + 上下文预算锁）新增 4 项 + v1.8.2 第二十二轮自有审计（声明与代码的对账面 + 自比对元守卫）新增 9 项 + v1.8.1 第二十一轮性能优化（读侧脱敏判据加 search 闸门）新增 2 项 + v1.8.0 第二十轮自有审计新增 4 项 + v1.7.9 第十九轮移植落地新增 28 项 + v1.7.8 第十七轮自有审计新增 28 项 + v1.7.7 第十六轮移植落地新增 18 项 + v1.7.6 第十四轮临时产物与回收面新增 22 项 + v1.7.5 第十三轮读取侧回显面新增 34 项 + v1.7.4 第十二轮端到端演练新增 15 项 + v1.7.3 第十一轮数据规模与增长治理新增 21 项 + v1.7.2 对照上游 workbuddy v1.9.0 的第二轮移植轮新增 18 项 + v1.7.1 对照上游 workbuddy v1.7.4 的移植轮新增 10 项 + v1.7.0 第十轮时间与统计口径专项新增 40 项 + v1.6.9 第九轮隐私与数据外流面收口新增 19 项 + v1.6.8 第八轮并发锁修复、独立压测落地与文档命令实存锁新增 14 项 + v1.6.7 第七轮全链路端到端演练新增 21 项 + v1.6.6 第六轮自有全量逐行审计新增 42 项 + v1.6.5 第五轮自有全量逐行审计新增 41 项 + v1.6.4 移植上游 v1.7.3 审计新增 10 项 + v1.6.3 第四轮逐行审计新增 9 项 + v1.6.2 第三轮逐行审计新增 10 项 + v1.6.1 移植上游第二轮审计新增 7 项 + v1.6.0 workbuddy 审计移植新增 7 项 + v1.5.3 顶层兜底新增 2 项 + v1.5.2 统一读取器与缓存新增 2 项 + v1.5.1：第二批加固新增 3 项 + 编码兜底与注入加固新增 6 项 + 历史虚标漂移校正 8 项 + 继承 222 项 + 定版后新增 28 项 + 就绪度评估新增 7 项 + P2 收尾新增 6 项 + 后续修复新增 13 项 + v1.1.0 进化新增 18 项 + v1.2.0 再新增 7 项 + v1.3.0 再新增 7 项 + v1.4.0 再新增 7 项 + v1.5.0 再新增 6 项）** |
| 定版后审查修复 | — | **6 项缺陷（M-1/M-2/M-3/L-1/L-4/L-5）+ 就绪度评估 2×P0 + 2×P1 + 2×P2，各配双向锁死断言** |
| **版本定位** | 迭代中的测试版 | **正式发布版** |
| **上架状态** | 非上架 | **可上架** |
| **生产建议** | ⚠️ 不建议 | ✅ 建议 |
| **上架文档 `RELEASE.md`** | 无 | **新增** |
| **文档中的测试版警示** | 无 | **全版本标注** |

### 5.3 1.0.0 的优化点（相对测试版）

`1.0.0` 不新增功能，但在**继承 `1.9.19` 的基础上修复了 6 项审查缺陷**，加之相较
**早期测试版**累计的优化，集中在以下方面：

0. **定版后审查修复（6 项，见 `CHANGELOG.md` 的 `## v1.0.0` 段）**：
   ① `stale_verdict` 过时判定去掉 `.days` 取整（90 天 23 小时此前不判过时）；
   ② 损坏行 sidecar 行级去重（旧实现随读次数无界增长）；
   ③ `export` 改原子写（中断不再留半截导出文件）；
   ④ `query --limit 0` 返回 0 条而非全部记录；
   ⑤ `_extract_file` 不把 URL 当本地路径；
   ⑥ `_archived_count` 对损坏归档返回 `-1` 而非假条数。
   每项均配**双向锁死**断言（正向锁证明缺陷被捕获 + 反向锁证明未过度收紧）。

0b. **上架就绪度评估修复（4 + 2 项，见 `CHANGELOG.md` 的 `## v1.0.0` 段）**：
   P0/P1 四项 —— ① `RELEASE.md` 自相矛盾表述（说明 1.0.0 与 1.9.19 的关系）；② 补 `license`；
   ③ `decay_weight` 半衰期去掉 `.days` 取整（新增 `common.age_in_days`）；
   ④ `_extract_file` 对真实 `FileNotFoundError` 原文返回干净路径。
   P2 收尾两项 —— ⑤ `cmd_report` 报告写入改原子写（与 `cmd_export` 同类）；
   ⑥ `_read_lock_owner` 裸 `open()` 改 `with` 显式作用域。
   均配**反向证明**与**防过度收紧反向锁**。

1. **安全**：新增并加固 4 层护栏，堵住 5 类真实旁路
   （`sh -c` 引号旁路、`mysql -e` 内联 SQL、`sqlite3` 位置参数 SQL、
   `dd if=` 词边界漏判、破坏性模式漏判），每处均配**反向证明**。
2. **数据完整性**：修复 merge 导入静默抹 `stale` 状态、重复导入逐条翻倍、
   CSV 往返丢字段三类数据静默损坏。
3. **可用性**：崩溃进程遗留锁从「阻塞 120 秒」改为「按宽限期自动抢占」。
4. **可测性**：新增基线元断言（文档断言语与实际数漂移即红），
   修正「零覆盖的装饰性断言」。
5. **文档**：SKILL.md 瘦身、CHANGELOG 重排、新增 `version_notes.md`
   （设计理由）与本 `RELEASE.md`（上架信息）。

### 5.4 为什么建议从测试版升级到 1.0.0

- **安全**：4 层护栏 + 反向证明，已系统性排除已知旁路（判据现为**八类**，见本文件第四节）
- **稳定**：987 项确定性断言全绿，含文档漂移检测
- **合规**：具备完整上架信息与迁移指引，符合市场规范
- **零成本**：数据格式完全兼容，脚本用 `1.0.0` 版覆盖即可，无数据迁移

---

## 六、迁移指引（测试版 → 1.0.0）

### 6.1 迁移成本

**零数据迁移，但必须替换 `scripts/`。** `1.0.0` 在 `1.9.19` 基础上修复了 6 项审查缺陷，
并于上架就绪度评估再修复 4 项（P0/P1）与 2 项（P2）（见 `CHANGELOG.md` 的 `## v1.0.0` 段），
**保留旧 `scripts/` 会把已修复的缺陷一并保留**。
数据目录结构不变，历史数据双向可读。

### 6.2 迁移步骤

```
第 1 步：备份（可选，但推荐）
    cp -r ~/auto-error-recovery ~/auto-error-recovery.bak

第 2 步：替换技能文件
    - SKILL.md            → 用 1.0.0 版覆盖（版本号 1.0.0 + 上架区）
    - CHANGELOG.md        → 用 1.0.0 版覆盖（含测试版标注）
    - RELEASE.md          → 新增（上架信息 / 对照 / 迁移）
    - scripts/            → **必须**用 1.0.0 版覆盖（含 6 项审查修复 + 6 项就绪度评估修复；保留旧版即保留缺陷）
    - references/         → 保持一致即可

第 3 步：复核
    python "<skill_dir>/test/run_all.py"
    期望输出：==== 987/987 checks passed ====，退出码 0

第 4 步：确认数据可读
    python "<skill_dir>/scripts/knowledge_base.py" stats
    python "<skill_dir>/scripts/error_logger.py" stats
```

### 6.3 从更早测试版（定版前的 `0.x` / `1.4.x` ~ `1.9.18`）迁移

- 上述第 1 步**务必执行备份**（早期版本数据格式可能存在差异）
- 替换**全部** `scripts/` 与 `references/`，不要只替换部分文件
- 迁移后运行 `test/run_all.py`，确认 `987/987`
- 若既有数据出现解析告警，用 `knowledge_base.py import --mode merge` 重新并入，
  不要手工编辑 JSON

### 6.4 迁移后核对清单

- [ ] `test/run_all.py` 输出 987/987、退出码 0（旧版 `scripts/` 只能跑出 232 项——据此即可判定
      `scripts/` 是否真的用 1.0.0 版覆盖，而非保留了旧文件）
- [ ] `knowledge_base.py stats` / `error_logger.py stats` 可正常读取历史数据
- [ ] `SKILL.md` frontmatter `version` 为 `1.0.0`（SemVer 2.0.0 三段式；平台解析要求）
- [ ] 会话启动三命令（preflight / blind-spots / checklist）均可运行
- [ ] 确认已阅读本文件「注意事项」中的安全与隐私边界

### 6.5 回滚

`1.0.0` 未修改任何数据格式，回滚只需用备份覆盖回原技能文件即可，
历史数据可被任意测试版与 `1.0.0` 双向读取。

---

## 七、支持与反馈

- 设计理由与历史缺陷复盘：`CHANGELOG.md`、`references/version_notes.md`
- 逐行审计方法论（本技能自用）：本机 `pre-listing-audit` 技能
- 问题反馈：通过技能市场的反馈渠道提交，附 `test/run_all.py` 输出与最小复现命令

## 八、市场包构成与解析失败排查（ZIP Composition & Parse Failure）

> 依据：开放文档《技能 · 技能市场》明确——「提交 zip 包后解析失败，可参考【技能基础结构】
> 【子资源目录说明】定位问题，如定位问题失败，请发送邮件联系运营同学」。

**市场包严格对齐开放文档的「技能基础结构」**，市场包（仅含 `SKILL.md` + `references/` +
`scripts/` + `templates/`）共 16 个文件：

> 16 是正式文件数；随包 `PACKAGE-MANIFEST.txt` 另计 1 份，市场 zip 共 17 个条目。

```
auto-error-recovery/
├── SKILL.md              # ★ 技能定义（必须）
├── references/           # 5 份方法论文档
├── scripts/              # 9 个可执行脚本
└── templates/            # 1 份报告模板（report.html）
```

`templates/` **不能省**：`self_review.py` 运行时要解析 `templates/report.html`，模板缺失只会
静默降级成最小骨架——装上后不报错，报告却长期难看。这件事本轮之前写在 `SKILL.md` 的清单里是
**漏的**（那里写「仅含 `SKILL.md` + `references/` + `scripts/`」），现在由断言 260 锁住：两份
文档声明的集合必须相等、声明的每一项必须在发布树里真实存在、脚本按字面量解析的顶层目录必须在
声明里；反向锁 260r 喂一张「漏声明 + 虚构条目」的假清单，证明它真能报红。

**源仓库发布包**另加 7 个审计、回归与恢复检查文件（`CHANGELOG.md`、`RELEASE.md`、`LICENSE.txt`、
`test/run_all.py`、`test/stress_concurrency.py`、`tools/release_restore.py`、
`test/release_restore.py`）共 23 个文件，只在源仓库与 `dist/` 里流转，
**不打进市场包**——开放文档的结构树未定义这些顶层项。

23 是正式文件数；随包 `PACKAGE-MANIFEST.txt` 另计 1 份，源码 zip 共 24 个条目。

依据（实测所有市场已安装技能均为该最小结构）：`ponytail` / `ponytail-audit` /
`ponytail-debt` / `ponytail-gain` / `ponytail-help` / `ponytail-review` 整包**仅含 `SKILL.md`**；
`pre-listing-audit` 为 `SKILL.md` + `references/` + `scripts/`。

技能 ZIP 自身的打包与校验仍是**发版时的一次性动作**，不新增常驻 ZIP packager。
源交付中的 `tools/release_restore.py` 只创建和检查证明恢复包，不是技能 ZIP 打包器，也不进入市场包。
每轮技能 ZIP 发版的实际做法，四步，逐字可复放：

1. **官方 validate**：仅在已确认市场校验入口时执行；本轮本机未确认入口，因此只做本地 frontmatter 与结构检查，不声称通过平台校验；
2. **结构闸门**：按白名单逐项核对，**两个包各打一份**——市场包（仅含 `SKILL.md` + `references/` +
   `scripts/` + `templates/`）16 个文件、源仓库发布包另加 `CHANGELOG.md` / `RELEASE.md` /
   `LICENSE.txt` / `test/` / `tools/` 共 23 个文件；这里的正式文件数均不含 manifest，两包实际条目数分别为 17 与 24；包内条目集合必须与白名单**恰好相等**，多一个少一个都停。
   （v1.6.8 之前 `dist/` 里只有那个 19 文件的包，「市场包只收 14 个、多一个就停」这条闸门
   一直**没有对应实体**——与本轮标题缺陷同类。）
3. **打包**：打成 `dist/auto-error-recovery-<版本>-market.zip`（市场包）与
   `dist/auto-error-recovery-<版本>.zip`（源仓库发布包），各自附 `PACKAGE-MANIFEST.txt`
   （每个文件的 sha256 前 16 位 + 路径）。manifest 与解包结果**按路径为键**逐条比对，
   **绝不按写入顺序位置配对**，且同一路径还要与源文件逐字节相等：本轮实测「名字表排序、内容表
   不排序 + 位置配对」的写法会让包里的 `SKILL.md` 装进 `LICENSE.txt` 的字节，而两处位置式校验
   全都报「一致」；
4. **校验**：把源仓库发布包**解包到临时目录**，在解包结果里跑 `test/run_all.py`（期望 987/987、退出码 0）、
   `test/release_restore.py`（期望 64/64、退出码 0）与 `test/stress_concurrency.py --quick`，并确认解包目录里没有任何 `__pycache__` / `.pyc`；
   市场包只验条目集合与 `SKILL.md` frontmatter 版本（它按定义不含 `test/`）。
   **解包验收跑过，才算这一版发出去了**——上面那次内容错位，正是被这一步的套件抓出来的
   （`#18` / `#18b` / `#218` 三项同时报红：从包里读不到版本号与基线数）。

**定位失败时的官方兜底渠道**（开放文档《联系渠道》）：

- 邮箱：`openworkbuddy@tencent.com`
- 或扫描开放平台首页下方二维码，加入官方互助交流群
