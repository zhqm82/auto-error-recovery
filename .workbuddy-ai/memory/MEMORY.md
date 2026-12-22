# auto-error-recovery · 项目长期笔记

> 只留**跨会话有价值**的内容；逐轮细节见 `.workbuddy-ai/memory/YYYY-MM-DD.md` 与 `CHANGELOG.md`（唯一权威）。

## ⛔ 工作目录（最高优先级 · 2026-12-22 用户再次明确「固定在记忆里」）
**所有工作必须在 `C:\Users\steven\Desktop\auto-error-recovery` 内完成**（2026-09-26 首次明确）。
- **例外 1（规定动作）**：完成后把工作目录**单向**同步到本地已安装技能；同步后 `diff -r --brief` 验证。
- **例外 2（用户批准）**：经用户指名的外部路径「**只读**分析」——仅读、禁写；结论只落盘在工作目录；收尾须验证被分析目录零改动（md5 + mtime + 文件数）并声明。

## 项目定位
`auto-error-recovery` —— WorkBuddy/Craft 技能包（错误捕获 → 根因归因 → 经验库 → 交付前自检 → 定期回顾）。
- **当前版本 `1.11.3`**（SSOT = `SKILL.md` frontmatter `version`，SemVer 三段式）；断言基线 **597/597**。
- 交付包 `Desktop/auto-error-recovery/auto-error-recovery/`（20 文件）；市场包 = 14 文件最小集。
- 镜像：**现行 `~/.workbuddy/skills/auto-error-recovery/`**（2026-10-22 起；旧 `~/.workbuddy-ai/skills/` 已停更在 1.10.9）。
  改动后必须 `diff -r --brief` = IDENTICAL。
- 记忆目录：本文件在 `.workbuddy-ai/memory/`；另有 `.workbuddy/memory/`（**每周健康巡检**的日志，只读巡检、不改源）。

### `.workbuddy-ai/` 的定性（用户裁决）
**是「项目资产」，不是工具缓存** → **不得删除**；版本控制**不得 gitignore 排除**（下游 qoder 排除它——我们不采纳）。

## 相关技能：`verification-discipline`（v1.2.0，用户级）
「验证」本身可信的纪律（反向证明 / 同类缺陷全库扫 / 矩阵探针含 CLI 层 / 确定性产物 / 装置时效）。
**每轮把新方法论沉淀进去**；⚠️ **未修改 `pre-listing-audit`**（用户策展技能）。

## 下游分支 qoder：**双向互审**（现 v1.7.8 / 728 断言 / 19 文件 / 已 git 化）
报告在 `_non_release/QODER_*.md`（最新 `QODER_VERSION_DRIFT_REVIEW_2026-10-10.md`）。
- ⭐ 它实证指出我们 4 条真缺陷 → **v1.9.4 全修** ✅；我们回馈其 4 类 6 处版本漂移（其迁移清单 / 验收清单仍指向 `1.0.0`）。
- ⭐ 已采纳其做法：**「≥5 模块必须带版本号」**防装饰性断言（我们 `58a` 加 `_nscript58 >= 5`，配 `M92` 反向证明）。
- 已收敛 / 维持不变：非 UTF-8 导入源；`args.X or N` 禁形闸（我们 `45e`）；打包脚本常驻、`.workbuddy-ai/` 是项目资产、`python -S`。

## 硬约束（任何改动都不得违反）
1. **版本号正常递增**（minor=新功能 / patch=修缺陷）；SSOT = `SKILL.md` frontmatter。⚠️ 作为**数值**的 `1.0`（如 `decay_weight` 回落值）**不是版本号**；历史标记（「v1.0.0 修复（M-4）」）也不得改。
   - 升版：`python -B _non_release/_bump.py --to <ver> --baseline <n> [--breakdown "…"]`（**两阶段**：预检不过则**零写入**；幂等 + 命中数校验）。⚠️ **拒绝同版本**，续跑用 `--from-version/--from-baseline`。
2. **断言套件 577/577**（`python test/run_all.py`）必须全绿。
3. 行为变更必须**双向锁死**（注入缺陷→转红）+ **反向证明**（还原后逐字节一致）。⚠️ 反向证明必须真的跑。
4. **行尾**：CRLF = `test/run_all.py` / `SKILL.md` / `RELEASE.md`；LF = 其余。新增文件登记进 `_verify_zip.py` 的 `_EOL_EXPECT`。⚠️ 给 LF 文件追加**必须 `newline=""`**。
5. **`#18` 是文档漂移元断言**：只校验总数一致；增删断言后须同步 4 处文档（同步前 `#18` 必红，设计如此）。
6. `AER_DATA_DIR` 只被套件 `run()` 的子进程环境设置，进程内 import 不设。
7. **镜像目录同时是回滚基准**：**只在验收通过后才同步。**

## 关键资产：套件是「契约锁」而非「测试」
判据锁**实现形态本身**（非行为）→ **任何行为变更 = 改契约，不是重构**。完整清单以 `test/run_all.py` 为权威；按族速查：
`reg#4`｜`15c`｜`16v/y/z/aa`｜`19c/i/j/k`｜`20l`｜`21f`｜`22c/d/f`｜`23`｜`32d`｜`37a–f`｜`39a–d`｜`42c/d/f`｜`43a–h`｜`44a–h`｜`45a–e`｜`46a–c`｜`47a–h`｜`48a–d`｜`49a/b`｜`50a–c`｜`51a–f`｜`52a–h`｜`53a–g`｜`54a–h`｜`55a–f`｜`56a–g`｜`57a–d`｜`58a`｜`59a`

> 五条元结构：**`20l`** 禁 `threading`；**`47h`/`39b`/`39c`** 结构锁（判据只许 `common.py` 一份）；**`51e`** 保留侧反向锁；**`52d`/`53g`** 交叉一致性锁（只锁「多处一致」，不锁「哪侧值对」）；**`55c`/`55f`** 普查自身的元守卫。

## 设计纪律（改动前必读）
- **口径集中**：任何语义只有一个出口，全在 `common.py`。改阈值前先 grep 全库。**出口自身要自保**。
- **脏数据不得崩**：读路径容忍缺字段 / 非法类型 / 非 dict 行；失败返回 `{"ok":false,"error_type":...}` 而非栈。
- **原子写**：`path + ".tmp"` → `os.replace`；tmp 与**目标同目录**。
- **`.days` 截断是缺陷类**：时间窗一律走 `common.age_exceeds` / `age_in_days`。
- **输入不可信**：`safe_package_name` + `safe_create_dir_target`（逐段 `readlink`，**不用 `realpath`**）；校验失败时**既不产出命令也不产出建议文本**。
- **stdout 契约**：`stdout` 恒为带 `ok` 的 JSON（含出错），argparse 用法错误与裸调用 rc=2。修法 = `JsonArgumentParser` + `bare_invocation()`。元守卫 `47a`–`47c`。
- ⭐ **「表 + 逐项点亮 + 元守卫」只保证『表与测试不漂移』，不保证『表本身完整』**（「同一语义两处实现」已复发 9 次）：只读计数**宁可不依赖名单**；**写操作（脱敏）必须留表**。字段表要**两源合并**（源码推导 ∪ extra 键硬写）。普查要按**「到达被测那一行的参数组合」**设计；**写命令会改夹具，每条前必须重新铺现场**。
- ⚠️ **元守卫自身也有盲区**（v1.9.8：`45e` 只认 `Attribute`、看不见 `Call`）→ **不能假设「有了元守卫就不会再犯」**。
- ⚠️ **「看起来更保守」≠「更正确」**（v1.9.9）：`kb_outcome` 脏值「一律当 None」被**对照实验证伪**，只有**归一**对。**对照实验是唯一裁判。**
- ⚠️ **批量文本替换必须带「净变化上下界」自检**：索引式区间替换的 `j` 可能落到几十行之外（曾静默吞掉 `RELEASE.md` 90+ 行）；**锚点命中数校验挡不住**。→ 一律**精确锚点替换** + `assert 0 < delta < 上界`。
- **「显式 0 被当缺省」已复发 6 次**：`args.X or N` / `if not <数值>` / `v if v > 0 else default`。元守卫 `45e`。**新增数值参数先问「0 是什么意思」**。
- **清单类判据四条纪律**：① 逐项点亮；② 清单**硬写**在测试里；③ 夹具既能假绿也能假红；④ **判据必须落在它声称守护的路径上**。
- ⚠️ **编码口径也要单一出口**（v1.10.1）：`common.FILE_TEXT_ENCODING`（`utf-8-sig`），**5 处**读文件字节全走它；元守卫 `57d` 禁裸 `utf-8`。
- ⚠️ **「版本载体」必须全覆盖于 `_bump.py`，否则静默漂移**（v1.10.2）：**18 处**描述**当前版本**的表述硬编码 `1.0.0`（含一条**已被撤销 10 个版本**的政策陈述），漂移 10 个版本无人发现。根因 = `_bump.py` 锚点集不含 + 套件无版本一致性判据。→ 修法：能**版本无关**的就改版本无关表述；必须显示当前版本的补进 `_bump.py`；加元断言 `58a`（11 载体 ≠ SSOT 即红）。⚠️ **扫描要按语义类别逐类过**（现状声明 / 政策 / 指令 / 清单 / 标题 / 历史叙述），不能只扫「像版本位」的地方。⚠️ **改 `SKILL.md` 必须升版**；纯文档修正（不改 `SKILL.md`）无需升版。
- ⚠️ **「装置没报错」≠「覆盖了」**（v1.10.3 实证）：`sibling_module` 的「`sys.path` 去重插入」
  在 **CLI 下不可观测**（每次调用都是新进程，插一次与插两次无差别）→ **差分装置对它必然不敏感**。
  → **判据必须落在它声称守护的那一层**：这条纪律要的是**进程内状态**，故单独写进程内判据
  （连调两次数 `sys.path` 出现次数；注入后报 `BEFORE=1 AFTER=3`）。
- ⚠️ **注入/变异类脚本必须「每处注入后立即还原 + 校验 md5」**（v1.10.3 事故）：把还原留到脚本末尾
  → 脚本被 SIGTERM 杀掉 = **还原不发生** → 真脚本残留注入（`error_logger` 登记表漏掉 `stats`）。
  **靠「跑完必对快照做 md5」发现**。另：给真脚本做注入前必须先 `copytree` 快照。

## 已知不可动的处所（D 档陷阱）
- `classify_error` 按 `len(regex)` 排序 → **不可预计算**（会改等长正则相对序）。
- **不可合并** `knowledge_base` export 的 json/csv 两分支（破 CSV 往返无损，`19c` 反向锁）。
- **不可拆** `error_logger.py`（套件 4 处 `importlib.reload` + 2 处 monkeypatch 依赖）。
- **不可**把 `make_record` 改 dataclass（改缺字段默认值语义，`16v` 依赖）。
- **不可内联** `_env_float`/`_pid_alive`（`16aa` 靠环境变量触达其分支）。

## 关键设计契约（改动前必读）
1. **先算指纹、后脱敏**：`fingerprint` 基于**原始文本**算好再传 `make_record`（反过来历史指纹整体漂移）。断言 `21f`。
2. **脱敏掩码等长** + **幂等**（故 `resolve` 回写可再跑一次）。
3. **同义词不得并入 `tokenize`**（服务指纹与重复检测）；只走 `tokenize_for_match`。断言 `22c`/`22d`。
4. **同义词替换必须单次**（键按长度降序 + 单次 `re.sub`），否则级联。断言 `22f`。
5. **中文 bigram 已评估并否决**：会膨胀 `score_match` 分母 → 分数下降。
6. **锁语义**：`file_lock` = `O_EXCL` 原子创建 + 陈旧抢占（年龄 > 120s **或** pid 已死且过宽限期 30s）+ 进程内可重入（`_LOCK_DEPTH` 进程级全局）。三个 `AER_LOCK_*` 可覆盖。拿不到锁**宁可显式失败**（`LockTimeout`）。
7. **并发正确性不进套件** → 独立装置 `test/stress_concurrency.py`；套件内只放 `--quick` 冒烟（`42d`）。

## CHANGELOG 有**两条并行版本号线**（勿当 bug）
`〔正式版〕`（`1.0.0` → `1.10.2`，SemVer）与 `〔测试版〕`（`0.x` / `1.4.x`~`1.9.19`）。**号段本就重叠**，靠**章节标题**区分，**不跳号**。

## 上架打包规范（官方权威，勿再猜）
**唯一强制文件 = `SKILL.md`**（frontmatter 含 `name`/`description`；`name` hyphen-case；`description` 不含尖括号；`version` 须 SemVer 三段式）。
**⚠️ 市场包 = 严格最小集（14 文件）**：仅 `SKILL.md` + `references/` + `scripts/` + `templates/`。工程文件不进包（`CHANGELOG.md`/`RELEASE.md`/`LICENSE.txt`/`test/*.py`，登记在 `_pack_skill.py` 的 `SOURCE_ONLY`）→ **`SKILL.md` 必须自包含**。不需要 icon / `plugin.json` / `requirements.txt`（零第三方依赖）。
**常驻工具（项目根，不入包）**：`_pack_skill.py`、`_verify_zip.py`（**25 项**合规）、`_non_release/{_pack_dist,_bump}.py`。
**验证装置**（`_non_release/`）：`_diff_check.py`（差分 —— 基线**自动取 dist 里低于当前版本的最高版本**，`--baseline <ver>` 可覆盖）、`_scan59a.py`（59a 原型）、`_refactor_revproof.py`、`_run_59a_proof.py`。**上架前必做**：`python _pack_skill.py` → `python _verify_zip.py`（须 25/25）。
**当前产物**：`auto-error-recovery.zip`（14 条目 / 218751 B / MD5 `ab541902513fa9c6fc3cddb0da3ef1f0` / `1.10.9`）。dist：`dist/auto-error-recovery-1.10.9.zip`（20 文件 / sha256 `6169d893393b7ae6`）。
⚠️ **`_verify_zip.py` 的官方校验器候选路径**（2026-10-13 修）：原**只写 1 条**（`AppData\Local\Programs\WorkBuddyAI`），
本机应用实际在 `C:\Program Files\WorkBuddyAI` → 恒 FAIL（24/25）。现按「`WORKBUDDY_HOME` 环境变量 > 常见安装根」展开候选。
**教训：注释里声明「按候选列表探测」不等于列表真的有内容 —— 声明的意图要与实现一致。**

## 口径集中台账（`common.py` 单一出口）
**语义类**：`reflection_quality`｜`ERROR_TYPES`/`ROOT_CAUSES`｜`stale_verdict`｜`datetime_fromiso`/`ts_sort_key`｜`make_record`｜`now_iso`｜`quarantine_corrupt_line`｜`error_log_path()` 系｜`age_exceeds`/`age_in_days`｜`tokenize`/`tokenize_for_match`｜`compute_metrics`｜`read_records`｜`redact_text`/`redact_record`｜`SEVERITIES`/`SEVERITY_ORDER`｜`as_str`/`as_bool`｜`success_rate`｜`extract_file_path`｜`nonneg_int`/`JsonArgumentParser`/`bare_invocation`｜`FILE_TEXT_ENCODING`｜**`sibling_module`**（同目录兄弟脚本懒导入 + `sys.path` 去重插入；v1.10.3 收敛 7 处样板）。
**命令内辅助出口**：`error_logger._records_since`（「读全部 + `--since` 过滤」；v1.10.3 收敛 3 处）。
**体检与点名类**（干净时不出键）：`REPLACEMENT_CHAR` + `count_lossy_*` + `lossy_*_note`｜`sanitize_unencodable` + `unencodable_note`｜`read_failure_note`。
**旁路载体回收**（v1.10.0）：`RECLAIM_CATEGORIES`/`RECLAIM_LOSS`/`data_dir_evidence()`/`remove_data_dir_evidence()`/`_reclaim_classify`。三闸门：默认只盘点 / 删除须 `--yes` + 点名类别 / 载荷永不读内容。⚠️ 活锁 `.aer.lock` 与主数据文件**永不列入**。

## 进度与待办
**`EVOLUTION_ROADMAP.md` D1–D6 已闭环**（仅历史参考）。**唯一权威 = `_non_release/TODO_ROADMAP_2026-10-08.md`**：
**P1-1~P3-1｜P4-1（`_bump.py` 两阶段 + 续跑）｜A-1（下游八条实锤复核）｜A-2（修 BOM 读路径 + 报告点名去重，v1.10.1）｜v1.10.2 版本号梳理 + `58a` 均已完成** ✅ —— **路线图可做项已全部闭环**，**仅剩 L-1 跨平台实测**（环境受限：本机 Windows only）。
**v1.10.3 纯重构（行为零变更，基线仍 495）**：三处形态级重复收敛（`sys.path` 守卫 7→1 / `--since` 过滤 3→1 / 分派链 32 分支→3 张表）+ 5 处死导入清除。
验证 = **41 条 CLI 差分逐字节一致** + **495/495** + **3 处注入反向证明**。常驻装置：`_non_release/_diff_check.py`（差分）、`_refactor_revproof.py`（注入）。
**v1.10.4 给新出口配锁（基线 495 → 496）**：`59a` 元守卫 —— 全库**函数内**裸 `sys.path.insert` 须走 `common.sibling_module`
（模块级放行：脚本顶部守卫必须在 `import common` 之前执行）；含**防「半装饰性断言」**的正向命中要求（AST 匹配式失效即转红）。
反向证明：注入第 8 处裸 insert → `495/496` + `[FAIL] 59a`；还原 → `496/496`。附带修 3 处 E303 3 连空行（原已存在）。
**同时完成 git 化**（首次提交 `a648369` + v1.10.4 提交 `87fb45e`）与**差分装置基线改造**（固定快照 → dist 发布包）。
**v1.10.5–v1.10.9（2026-10-13 · 外部工具产出，已独立验证）**：外部工具对 v1.10.4 做了**逐行代码审查**
（`_code_review_1.10.4.md`，81 条：P0×9 / P1×12 / P2×25 / P3×35），并实施 5 个版本的修复（基线 496 → **577**）。
⭐ **核心修法**：安全护栏从「**枚举危险写法**」改为「**识别危险能力**」——
`rm` 用前瞻断言任意顺序的递归选项、shell 名改**否定式**（`*sh` 结尾即拦）、内联开关前缀化、
补 `-f`/`dd of=`/PowerShell `-EncodedCommand` 与 `Remove-Item -Recurse`。
⭐ **本轮独立验证**（不采信自述）：套件 577/577；11 载体全 = 1.10.9；合规 25/25；
护栏独立复现 `_non_release/_probe_guards.py` —— 12 种绕过全 BLOCKED、2 条对照仍 ALLOWED（无过度收紧）。
⚠️ **本轮发现并修复的真缺陷**：新测试 `61r` 调 `auto_fix --analyze-json '{"…file":"sub/x/y.txt"}'`
**未给 `--root`**，而套件 `run()` 未设 `cwd` → 子进程 cwd = 技能目录 → **每次跑套件都在交付包内建出 `sub/x/`**。
判据盲区：`#23` 只查 `.pyc`、`_verify_zip.py` 查的是 zip —— 对**目录残留**均无感。
→ 修法：`61r` 补 `--root <TMP>/af61r`；`#23` 扩展为**顶层条目白名单**（源目录顶层只许 8 项）。
⚠️ **纪律**：凡**会落盘**的测试用例，必须把落点限定在 TMP 内 —— 与「同缺陷类只修一处 = 复发」同源。
逐版本细节见 `CHANGELOG.md`；断言轨迹：`276 → … → 490 → 494 → 495`。

## 反证纪律
1. **反证脚本自报的「还原成功」不足为据**：反证后必须额外对镜像跑 `diff -r --brief`。
2. **锚点没命中 = 变异没生效 = 「全绿」无效**：替换前 `assert count(old)==N`，替换后 `assert md5 变了`。
3. **「变异没生效」还有第二种形态：改了代码但语义没变** → **只看「md5 变了」挡不住** → 必须**看它是否真的转红**。
4. **变异的爆炸半径必须有界**：动**共享单一出口**会让套件自身崩、整个中断 → 换外科式变异。
5. **套件必须能「报告」失败，而不是「中断」**。
6. **新写的扫描器 / 元守卫，必须先用一次注入证明它会红**（`inner.op is ast.Or` 恒假 → 零覆盖）。**只跑「干净树 → 绿」永远看不出问题。**

## 环境陷阱（会反复遇到，务必先看）
- **CRLF 陷阱**：`test/run_all.py` / `SKILL.md` / `RELEASE.md` 是 CRLF，其余 LF。读时**必须 `newline=""` + 归一化**再匹配 `\n` 锚点，写回还原——否则锚点**静默不命中**。批量插入须预检**插入点形态**。
- **⚠️ heredoc 会把替换文本里的 `\n` 破坏成字面 `/n`**：**语法检查未必拦得住** → 含转义换行的批量补丁**一律写成文件再执行**（`_non_release/_patch_*.py`）。
- **写「全库搜索」类脚本第一件事是排除脚本自身**（**已复发 5 次**）——用 **AST**：`if os.path.abspath(p) == os.path.abspath(__file__): continue`。
- **`py_compile.compile` 把 .pyc 写进 `<scripts>/__pycache__`**（`PYTHONDONTWRITEBYTECODE` 无效）；已把 `cfile` 指向套件临时目录（断言 `23`）。
- **临时区残留**：套件与压测收尾走 `test/_cleanup.py`（`rmtree_named`），删不掉**逐项点名**但不改退出码。

## 版本控制（2026-10-13 起 · git 化）
仓库根 `C:\Users\steven\Desktop\auto-error-recovery` 已是 git 仓库（首次提交 `a648369`）。
- ⚠️ **`.gitattributes` 设 `* -text` 是必须的**：本机全局 `core.autocrlf=true`，
  不加它 checkout 会把 LF 改成 CRLF，**破坏行尾硬约定**（`_verify_zip.py` 会校验）。
  另设仓库级 `core.autocrlf=false`。
- `.gitignore` 排除 `dist/`、`*.zip`、`__pycache__/`、`*.pyc`、`_refactor_bak/`；
  **刻意不排除 `.workbuddy-ai/`**（项目资产，用户裁决）。
- **回滚基准从此是 git**（此前靠手工 `cp -r` 快照 —— 一次 SIGTERM 就残留过注入）。
- **远端 GitHub（2026-12-22 用户提供）**：`https://github.com/zhqm82/auto-error-recovery`
  · 远端 `main` = **qoder 线**（公开产品版，1.15.0，29 文件，起点 `ec9aab7` 快照）—— 与本地**无共同祖先**；
  · 本地 `master`（WorkBuddy 线，1.11.3）已推到 **`origin/workbuddy`**（分支映射：`master -> workbuddy`，并设了 upstream）；
  · ⚠️ **不要对 `main` 做 force push**（会丢 1.15.x 历史与 `v1.15.0` 标签）。

## 工作流约定
- 报告类产出写在**项目根**，**不入交付包**。
- **镜像同步**：不可 `rm -rf <mirror>`（触发批量删除闸门）→ 先删 `scripts/__pycache__`，再逐项 `cp` 覆盖，最后 `diff -r --brief`。
- 一次性脚本用完即删；**常驻工具只有 `_pack_skill.py` / `_verify_zip.py` / `_non_release/{_pack_dist,_bump}.py`**。
