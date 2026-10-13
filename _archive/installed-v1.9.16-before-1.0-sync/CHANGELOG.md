# 变更记录

> 本文件记录 auto-error-recovery 的版本演进。
>
> **能力与触发条件只写在 `SKILL.md` 的 `description` 字段**——那里是模型判断
> 「要不要启用本技能」时唯一会读到的东西。把版本历史堆进去会把触发信号稀释掉：
> 迁移前 `description_zh` 已达 **2920 字符**，而豆包版只有 197 字符，相差约 15 倍。
> 历史变更放这里，需要时再查。

## v1.9.16

**上架前最后一公里：字段形态实证核对**（不动任何逻辑代码，故断言基线不变）。

用脚本扫了本机 **713 份 SKILL.md**，把「写法到底该怎么填」从记忆改成实测：

| 核对项 | 实测结论 | 处置 |
|---|---|---|
| `allowed-tools` 写法 | array 22 / comma 16 / 其他 49 / 未写 626；**含 `scripts/` 前缀的样本数 = 0** | Skill开发助手所说的「数组 + `scripts/` 前缀」在本机**零样本**，且其自身挂载的 `skill-quality-audit` / `skill-dev-standard` 用的正是逗号式 → **维持逗号式**；若上传界面报错，改为**裸名数组** `[Read, Write, Edit, Bash, Glob, Grep]`，**不要**加 `scripts/` 前缀 |
| `description_en` 长度 | 86 份样本中位数 331、p90 550、最大 916，**47 份超 300** | 本技能 556 属常态，不动 |
| `description_zh` 长度 | 样本最大 238、无一超 300 | 本技能 152 ✓，不动 |
| **`description` 默认字段** | 本技能原 **93 字**，样本中位数 220 | 若平台按「100–300 字」校验则偏短 → **与 `description_zh` 对齐**（补上铁律句），现 152 字 |

`description` 是模型判断「要不要唤起本技能」时唯一会读到的字段，此次补充的是**触发条件**（会话开始先跑 preflight / blind-spots、出错先记录再修复、交付前走自检清单），属新增而非删改，不会收窄原有触发面。

代码零改动 → 关1 仍 213/213、关2 仍 A/100 UPLOAD GATE PASS、关3 镜像 MD5 0 不一致、发布包自测同绿。

## v1.9.15

对照豆包版 v0.14.0 后做**全文件逐行精读**：7 个脚本 3701 行 + 测试套件 1829 行，合计 **5730 行**逐行读完。按「可上架」标准收口，共改动 **16 处**（3 项借鉴豆包版 + 13 项精读自查）。

**借鉴豆包版（3 项，本版此前有缺口）**

- `auto_fix --analyze-json` **只验了能否 json.loads，没验是不是对象**：传 `[1,2]` 能通过第一关，随后 `analysis.get(...)` 抛栈；`key_info` 同样可能非对象。
- `knowledge_base import` 的 JSON 分支对外部文件**不做任何假设**：顶层列表不支持，畸形 JSON / 顶层非对象 / `entries` 非列表三种情况一律抛栈而非 `ok:false`（破坏「调用方以 ok 判断成败」的输出契约），导入条目也未经任何字段补齐。
- `error_logger query` 的时间排序按**裸字符串字典序**，与同文件 `_ts_ok`「混时区字典序≠时间先后」的结论自相矛盾——同一个文件里存在两套相反结论，实际会把旧记录当成最新错误推给用户。改为经 `common.ts_sort_key`（新增单一出口，实测调用点 3 处：error_logger query 排序、self_review report 时间线、kb list --sort date）。

**逐行精读抓出的缺陷（按严重度）**

| # | 文件 | 缺陷 | 后果 |
|---|---|---|---|
| 1 | error_logger | `json.loads` 成功就 append，**没验是否为对象** | 日志里一行 `[1,2]` 即让 query / stats / hotspots / `log` 全线 `AttributeError`（连带 aer_wrap 记录失败） |
| 2 | knowledge_base | `load_kb` 未校验顶层是否 dict，`kb["version"]=2` 对列表/字符串抛 TypeError | 库文件一旦是第三方导出的裸列表，**全部子命令不可用**＝经验全部失忆 |
| 3 | knowledge_base | 条目 `tags` 元素未摊平，`score_match` 的 `tag.lower()` 对 int/dict 崩 | 脏 tags 让崩溃点落在 matcher，而数据是别处写入的 |
| 4 | knowledge_base | `add --force` 无条件把 tags 赋 `[]` | 更新已有经验静默抹掉标签，tags 参与 +0.1 加成 → 该经验在检索里悄悄降级 |
| 5 | common | `datetime_fromiso` 降级分支 `txt[-6]` 越界抛 IndexError（调用方只捕获 ValueError/TypeError） | 时间戳不足 6 字符的脏记录让 query / stats 整体崩溃 |
| 6 | self_review | `_kb_summary` 绕过 `load_kb` 自行 `json.load` 并对脏计数器求和 | 违反本文件自订的「不得各自 json.load」，脏计数器让 report 直接崩 |
| 7 | error_logger | 负数 `--limit` 走 `records[:-1]` 合法切片 | 静默返回「除最后一条以外的全部」——比崩溃更坏的「给错数据」 |
| 8 | auto_fix | `subprocess.run` 未指定 encoding | Windows cp936 下 UnicodeDecodeError，真正的 pip 报错被吞 |
| 9 | self_review | report 时间线裸字符串排序 | 同第 3 类：混时区排错，报告把旧事件当最新 |
| 10 | knowledge_base | `list --sort date` 裸字符串排序 | `created_at` 来自另一台机器的导出条目时（Z vs +08:00），「看最新沉淀」看反 |
| 11 | common | `safe_package_name` 直接 `(name or "").strip()` | 包名取自错误信息 / `--analyze-json`，非字符串时**安全闸门自己先崩** |
| 12 | error_logger | `suggested_kb_ids` 列表推导假定元素为 dict | KB 被改成混装结构时，崩在「记录错误」这条主线上——错误还没落盘，记录先丢 |
| 13 | 测试套件 | 软链回归在有无 symlink 权限的机器上断言数是 2 或 1 | 元断言 #18（基线对齐）在另一台机器上**误报漂移** |

**另一类缺陷：护栏自己不承重。** 新增的 16s 断言经反证发现**永远绿**——构造的两段 fix 文本 token 零重叠（相似度 0.5 未达 0.7 阈值），压根没走进被修的那条分支，于是「修复在或不在」它都绿。已重做用例，并把「确实走了 `action=="updated"` 分支」一并断言进去：**先证明走到了分支，再验证分支内的行为**。

护栏：+17 项断言（16i–16u 共 13 组标签、16 条断言，+ 套件侧 1 条）。基线 196 → 213。全部修复均通过**反证**（逐个还原成旧写法、确认对应断言确实转红），其中 16s 首版不承重、强化后复验转红。

## v1.9.13

闭环进化：新增 `error_logger verify` 子命令，**自动验证修复是否真的生效**——补上此前完全靠人工填 `--evidence` 的「验证」环节。

- **重跑捕获命令客观确认修复**：`aer_wrap` / `log --cmd` 已把失败命令存进记录；修复后 `verify --id <id> --yes` 重跑同一命令——
  - exit 0 → 确认修复生效，**自动 `resolve --success true`** 并附「重跑捕获命令 exit 0」为证据（复用 resolve 全链路，含 KB 成功率自动回填）；
  - 非 0 → 如实报告「仍未修复」，**绝不标记成功**，提示重新审视根因。
  闭环至此真正闭合：捕获 → 归因 → 查库 → 反思 → 修复 → **验证** → 沉淀 → 自检 → 回顾。
- **安全护栏（与 auto_fix 输入不信任同族）**：
  - 缺 `--yes` 仅预览，绝不顺手把命令又跑一遍；
  - 捕获命令含破坏性模式（`rm -rf` / `git push --force` / `git reset --hard` / `dd if=` / `mkfs` / `drop table` 等）或 shell 特性（管道 `|` / 重定向 `>` `<` / `&&` `;` 等）默认拒绝自动重跑，需 `--force` 才放行；<!-- audit-ignore -->
  - shell 元字符判定用引号感知的状态机，避免误拒 `python -c "import sys; sys.exit(0)"` 这类引号内含 `;` 的合法命令；
  - 还原用 `shlex.split(cmd, posix=False)` 忠实重建 argv、保留 Windows 反斜杠路径（默认 posix 模式会把 `C:\Users\...` 的反斜杠吃掉导致路径损坏）；
  - `cmd_verify` 自身**不加文件锁**，改以子进程方式调用 `resolve`，让 resolve 自己的锁生效，规避「锁内再取锁」的死锁。
- 未解决方向（留作后续进化候选，本轮未做）：① 相似错误自动归纳成方法论补丁（self-organizing 的真正闭环）；② preflight 按 task-type 预测「下一步最可能踩的坑」。

护栏：+4 断言（verify 无 --yes 仅预览 / 重跑仍失败不标记成功 / 重跑成功自动 resolve / 破坏性命令默认拒绝）。基线 188 → 192。审计 A/100，镜像 MD5 0 不一致。

## v1.9.14

上架前代码体检（`error_logger verify` 是闭环里最新、最少实战打磨的环节）修掉 4 个真实低级缺陷，均为全局陌生用户会踩的坑：

- **`verify` 重跑不还原工作目录**：`cmd_verify` 调 `subprocess.run` 时未传 `cwd`，相对路径命令（`./script.py` / `make` 等）会在「调用 verify 时的当前目录」而非「捕获命令时的目录」执行，给出误导性的「已修复 / 仍未修复」结论。现记录捕获命令时的 `cwd` 并忠实还原；`aer_wrap._record` 与 `log --cmd` 均落盘 `cwd` 字段，目录已不存在时回退当前目录并告警。
- **破坏性检测不引号感知**：`_looks_destructive` 对整条命令串跑正则，`git commit -m "rm -rf /"` 里的 `rm -rf` 只是提交信息文案，却会被当成真实破坏性命令拒绝重跑。新增引号感知的 `_strip_quoted`，只在「非引号内」出现破坏性模式时才拒绝——避免误伤本可安全验证的修复，同时保留对裸 `rm -rf` 的拒绝（不过度放松）。<!-- audit-ignore -->
- **shell 元字符漏判括号**：`_has_shell_meta` 的原字符集 `|&;><`$` 漏了 `(` `)`，导致 `$(...)` 命令替换与 `(ls)` subshell 这类 shell 特性未被识别，argv 重跑无法忠实还原却照常放行。现把 `(` `)` 纳入识别集（引号内不误判）。
- **重跑诊断输出污染 JSON 摘要**：`cmd_verify` 把重跑命令的 stdout/stderr 直接写进 `sys.stdout`，而本命令自身也往 stdout 打 JSON 摘要——一旦重跑的命令有任何打印（如 `python -c "print(...)"`），`json.loads(stdout)` 就被污染而解析失败，verfiy 被程序化消费时彻底不可用。现把重跑诊断输出改走 stderr，stdout 只留 JSON 摘要（诊断信息终端仍可见）。

护栏：+4 断言（捕获记录携带非空 cwd / verify 在原始 cwd 重跑落地标记文件 / 引号内 rm -rf 不被误拒且能自动 resolve / subshell 括号被 shell-meta 护栏拒绝）。基线 192 → 196。审计 A/100，镜像 MD5 0 不一致。

## v1.9.12

代码质量改进（对照全文件精读后的改进清单，经核验后落地的 2 项，另 2 项核实为已收敛不改动）：

- **`error_analyzer.extract_key_info` StopIteration 防御**：`line` / `missing_module` 两处原先用裸 `next(g for g in <match>.groups() if g)`，一旦正则匹配成功但所有捕获组均为 falsy 会抛 `StopIteration`。改为带默认值的 `next((g for g in <match>.groups() if g), None)`，取到值才写入 `info`，与同函数 `error_code` 处已有的安全写法对齐。当前两组正则（行号 / 模块名）实际捕获值均非空，该路径不可达，属防御性加固；护栏锁定「仍能正确抽取行号与缺失模块」。
- **`error_analyzer.cmd_analyze` 重复反射分支去重**：命中分支与未命中分支原先各构造一份 `result` 字典（9 个公共字段重复两遍），维护时漏改一处就会让两分支 schema 漂移。现把分支专属字段（category / auto_fixable / root_cause / reflection / strategy / all_matches / suggestion）在 `if/else` 内算好，公共字段在末尾**单一出口**统一构造 `result`。两条分支产出的关键字集合现保证完全一致。

未改动（经全文件精读核验为已收敛）：
1. `error_logger` 记录构造：记录构造早已收敛到 `common.make_record`（log / feedback / self-review 三处均调用），先前日志里记的「5 处内联 `"id":`」实为输出回显键，非记录构造点；若把 `append_record`/`write_records` 迁到 common 反而引入循环导入风险，故不动。
2. `allowed-tools` 格式：经核对 30+ WorkBuddy 技能，`Read, Write, Edit, Bash` 这类**逗号分隔裸工具名**是实证基线（数组 + `scripts/` 前缀属另一套约定），本版写法正确，改数组会破坏解析，故不动。

护栏：+5 断言（extract_key_info 行号/模块名抽取 ×2；cmd_analyze 命中/未命中分支 result schema 一致 ×2 + 未命中 ok/category ×1）。基线 183 → 188。审计 A/100，镜像 MD5 0 不一致。

## v1.9.11

全文件逐行代码精读发现的 1 处语义 bug：

- **`knowledge_base query` 默认 `min_score=0` 注水 `hit_count`**：旧实现只要 `score>=min_score` 就 `bump_hits`，而 `min_score` 默认 0.0——任意 query（哪怕一条毫不相关的消息）都会把 score 降序的 top-N 条目各 +1。这与 `consult`/`preflight` 的「纯榜单浏览不计命中」铁律直接冲突，且会让 `prune` 的「长期零命中」信号失真（被灌水的条目不会被判过时、迟迟不退出匹配）。修复：`cmd_query` 仅在用户显式设了相关性门槛（`min_score>0`，即真的定向检索）时才计命中；`min_score=0` 的「全量浏览」不计命中、不落盘。定向检索（`min_score>0`）行为不变。

护栏：+2 断言（默认 `min_score=0` 不注水 / `min_score>0` 仍计命中）。基线 181 → 183。审计 A/100，镜像 MD5 0 不一致。

## v1.9.10

修复两处数据保全缺口（对照豆包版更新映出，非借鉴其新能力）：

1. **CSV 导出/导入往返丢字段**：导出列原先缺 `last_hit_at`/`stale_reason`/`stale_at`（本版确实追踪），CSV 往返会静默丢失这 3 个字段；`cmd_import` 的 merge 更新也只复制内容字段+计数器，不复制这 3 个元数据。现导出、导入构造、merge 更新三处统一补齐，CSV 往返无损（replace + merge 均验证）。
2. **损坏读取行不留现场**：`error_logger._read_records` 遇到 `json.JSONDecodeError` 只 `continue`，无证据留存。新增 `common.quarantine_corrupt_line(path, raw)`，把坏行追加进 `errors.jsonl.corrupt-lines` sidecar 留证；主文件不动、好数据照常返回。**未采用 `backup_corrupt`**——后者会改名整个文件，在「逐行读取、多数行完好」场景会连好数据一起丢弃，反而丢数据。

护栏：+10 断言（CSV 往返保留三字段 ×3、csv export/import/re-export ok ×3；损坏行隔离 sidecar/主文件不动/好数据 2 条/读取不崩 ×4）。基线 171 → 181。审计 A/100，镜像 MD5 0 不一致。

## v1.9.9

借鉴豆包版（0.7.0）后落地的四项改进：

- **命令包装器 `scripts/aer_wrap.py`**：执行命令，非零退出时**自动**记录到错误库，
  并原样透传 stdout/stderr 与退出码。闭环第一步「捕获并记录」此前完全依赖使用者自觉，
  忘了跑 log 后面七步全是空谈；现在「命令失败」这件事本身就触发记录。
  支持 `--no-log`（预期内的失败不记账）、`--timeout`（超时可配，默认 300 秒）。
  刻意复用 `error_logger.cmd_log` 全链路（重复检测 / 自动归因 / 知识库回溯），
  而不是像豆包版那样在包装器内复制一份指纹实现。
- **路径解析函数化**：新增 `common.error_log_path()` / `archive_log_path()` /
  `kb_path()` / `reports_dir()`，取代 `LOG_DIR = data_dir()` 这类模块级固化常量。
  固化会让「先设 AER_DATA_DIR 还是先 import」变成无人声明的隐式依赖
  （v1.9.7 曾因此只能靠护栏兜底）。15c 的护栏相应升级为验证「不固化」这一属性本身。
- **记录构造单一出口**：新增 `common.make_record()`，收敛 error_logger 里
  log / feedback / self-review 三处重复字段表。此前新增字段要改三处，
  漏一处就造成同类记录字段不齐（v1.7.0 才发现 feedback 长期缺 severity/project）。
- **损坏留证统一出口**：新增 `common.backup_corrupt()`，把 knowledge_base 里
  内联的 `.corrupt` 改名逻辑收进来（此前只覆盖知识库一处）。
- **description 瘦身**：版本历史迁出到本文件。

## 历史（自 description_zh 迁移）

1.4.0 新增：可交付 Markdown 回顾报告、失败热点聚合、根因自动预填、复发趋势、盲区检测、按项目命名空间。1.5.0 新增：严重度分级（severity）、错误指纹（fingerprint）自动聚合、resolve 修复证据硬闸门、无责复盘（blameless）措辞与报告时间线、用户反馈先验证后实施的纪律。1.6.0 新增：会话启动预检纪律（preflight + blind-spots 铁律）、知识库 preflight 子命令与 decay 时间衰减排序（老高频条目自动降级，与硬 stale 形成软硬两层）。1.7.0 修复一致性缺陷：反思质量口径集中统一（杜绝双判断漂移）、严重度词表统一到 SEVERITIES（含 critical）、兼容无时区时间戳（避免 stale/prune 静默失效）、错误指纹支持中文回退、`--type`/`--error-type` 强制受控枚举、feedback 补齐 severity/project 字段、`--success` 严格校验、delete/purge 增加 `--yes` 不可逆操作护栏，1.8.0 新增：log 回溯知识库闭环、hit_count 语义边界、跨进程写锁（修正并发丢记录）、过时判定单一出口。1.9.0 新增：log 写入 suggested_kb_ids 且 resolve 自动回填 kb_id（修正 success_count 长期为 0）、auto_fix 输入不可信闸门（包名白名单与目录落点护栏）、archive 归档与 report --keep 报告轮转（数据增长治理）。1.9.1 修复：resolve 翻转成败结论现在回退旧计数再记新计数（KB 成功率不再虚高）；报告轮转正则由「任意日期 md」收窄为 weekly/monthly（杜绝误删用户手放文件）；同步修正 SKILL.md 断言基线。1.9.2 修复：safe_create_dir_target 改用逐段 readlink 解析符号链接，拦住「base 内软链指向 base 外」的 TOCTOU 逃逸（此前 commonpath 只做字符串比较，不解析软链）；archive 两步写改为全有或全无，主日志收缩失败时回滚归档，避免同一条记录同时存在于主日志与归档（stats 重复计数）；同步扩充断言基线。1.9.3 修复：resolve 显式 `--kb-id` 不存在时回退到 `log` 时命中的 `suggested_kb_ids`（而非把记录绑到一个知识库里并不存在的幽灵条目）；`knowledge_base` 新增 `entry_exists` 校验；同步扩充断言基线（151 项）。1.9.4 修复：query 与 consult/preflight 的 `--min-score` 阈值边界统一为 ≥（此前 query 用严格 >，恰为阈值的命中被排除、口径分裂）；import --mode merge 不再用导入快照的 hit_count/success_count/fail_count 覆盖 live 累计值（统计字段取 max，旧快照回导不再倒扣命中数）；log --auto-cause 未匹配任何已知错误模式时不再把 root_cause 标为受控枚举外的 unclassified 且谎报 auto_cause（保持默认值、不谎报自动归因成功）；同步扩充断言基线（154 项）。1.9.5 修复：时间过滤（query/stats/purge/archive 的 --since/--before）统一走 datetime_fromiso 单一出口（此前四处裸字符串比较时间戳，混时区时字典序与真实时间先后不一致，实测 purge 既会把与边界同一时刻的记录误删、也会把真实更早的记录漏删）；load_kb 出口统一规范化条目字段（此前 import replace 引入缺 id/缺 pattern 的脏数据会让 query 抛 KeyError:'id'、add 抛 KeyError:'pattern'，检索与写入全线崩溃而 import 自身却返回 ok:true）；自定义 error_type 原样保留（保证 preflight --task-type 定向检索可用，不再被静默改写成 other）；时间戳生成收敛到 common.now_iso（消除 7 处重复实现）；同步扩充断言基线（159 项）。1.9.6 修复：self_review 的时间窗口（review/report/trend/improvement-plan 的 --days）同样改走 datetime_fromiso——此前与 error_logger 同源的裸字符串比较在这里漏网，会把 UTC(Z) 时间戳、与边界同一天的记录错误排除，导致回顾少统计、自进化趋势失真；stale-check 不再绕过 load_kb 自行 json.load（此前缺 id/缺 pattern 的脏数据会让它 KeyError 崩溃，属同一崩溃点的第二个入口）；auto_fix --analyze-json 传入非法 JSON 时改为返回 ok:false 而非抛栈（此前违反本技能自订的『一律以 ok 字段判断成败』输出契约）；cmd_query 的命中累加复用 bump_hits 单一出口（此前另写一份双层循环按 id 回查，O(n²) 且在出现重复 id 时会加错条目）；import 的计数字段遇非数字不再崩溃（CSV 可人工编辑）；消除 self_review 中重复定义的 CST；同步扩充断言基线（163 项）。1.9.7 修复：参考文档口径纠错（`other` 是错误类型而非根因、需求变更归 `user_feedback`、命名空间前缀统一为 `domain/`）；测试套件补「进程内导入隔离护栏」——模块级路径在 import 时固化，行序一旦变动会把用户真实数据目录当成临时目录截断写入，现落盘前先断言落点在临时目录内，不在就改指向临时文件（宁可断言失败也绝不写真数据）；测试夹具不再注入非受控枚举的 root_cause；SKILL.md 覆盖面清单补齐此前漏记的 v1.9.1 / v1.9.2 两批；同步扩充断言基线（164 项）。1.9.8 重构（无行为变更）：验证套件把 58 处重复的「空字典 + try/except 解析 stdout」样板收敛为 `_json()` 辅助函数（1612 → 1386 行，-14%），并删除一处冗余的第二次 sys.path 插入；等价性以「165 条断言的名称序列与结果逐条一致」校验；另修正注释中因行号漂移而失真的引用，并写明 15c 块对 15b 块 sys.path 的隐式依赖。
