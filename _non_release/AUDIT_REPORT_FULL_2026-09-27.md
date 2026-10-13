# 全项目代码审计报告（2026-09-27）

> 审计方法：`pre-listing-audit` 技能（逐行精读 → 构造最小复现 → 独立复核）
> 审计范围：整个工作目录，**逐文件、逐行**
> 基线：`test/run_all.py` = **354/354**（但在干净环境是 353/354 —— 见缺陷 1）

---

## 一、审计范围与方式

| 范围 | 行数 | 此前是否审过 |
|---|---|---|
| `scripts/`（7 个脚本） | 5980 | 已审 3 轮（v1.0.0 案例 + v1.7.1 + v1.7.2） |
| **`test/run_all.py`** | **3681** | ❌ **从未作为代码被审** |
| `templates/report.html` | 93 | ❌ 从未 |
| 根工具（`_pack_skill.py` / `_verify_zip.py`） | 354 | ❌ 从未 |
| `_non_release/`（3 个工具） | ~390 | ❌ 从未（本轮新增） |
| `references/`（5 个文档） | 689 | 仅被断言 18 做漂移检查 |

**方式**：先机械扫描常见缺陷模式（裸 `except`、`eval`、`shell=True`、可变默认参数…）——
**全部 0 命中**；再把文件分 5 组**逐行通读**；最后**每一条发现都由我独立构造最小复现复核**
（不采信未经复现的结论）。

---

## 二、缺陷清单（按严重度）

### 🔴 严重（critical）

#### 缺陷 1 —— 断言 #23 在干净机器上必然失败

| 项 | 内容 |
|---|---|
| **位置** | `test/run_all.py:3631`（断言本身）、`3661+`（收尾清理） |
| **现象** | **干净环境跑套件 = 353/354，退出码 1**；只有设了 `PYTHONDONTWRITEBYTECODE=1` 才 354/354 |
| **根因** | 断言 #23 检查「交付包里没有 `.pyc`」，但它**在套件自己的收尾清理之前**执行；而套件自身有 **35 处顶层 `import`**，会先写出 `.pyc`。所以断言看到的是**自己造成的残留** |
| **影响** | **`RELEASE.md` 承诺的「354/354」在目标机器上不成立**。使用者第一次跑就见到失败，且失败理由与他无关 —— 这会直接损害可信度 |
| **性质** | **依赖环境，不依赖实现** —— 这正是审计方法论要抓的那类问题 |
| **复现** | 清掉 `__pycache__`，不设环境变量跑 `python test/run_all.py` → 353/354 |
| **建议** | 断言 #23 改为检查「**套件收尾后**」的状态（移到 `finally` 之后），或改为「本次运行新产生的 .pyc 是否为 0」；并在套件内**自己设** `sys.dont_write_bytecode = True`（不依赖调用方） |

#### 缺陷 2 —— 非 UTF-8 字节击穿 `knowledge_base` 的 4 个命令

| 项 | 内容 |
|---|---|
| **位置** | `scripts/knowledge_base.py:108-110`（`load_kb`） |
| **现象** | 库文件里出现一个非 UTF-8 字节 → `list` / `stats` / `top` / `preflight` **全部崩溃** |
| **根因** | `except (json.JSONDecodeError, OSError)` **接不住 `UnicodeDecodeError`**（它继承自 `ValueError`） |
| **影响** | 与 **v1.7.2 刚修过的 `read_records` 是同一缺陷类** —— 那次修了 `errors.jsonl`，**没推广到 `knowledge_base.json`**。用户在中文 Windows 上用 GBK 编辑器保存过库文件即可触发 |
| **复现** | 建库 → 往 `knowledge_base.json` 追加 `b'{"x": "\xd6\xd0"}'` → 跑 `list` |
| **建议** | 复用 `read_records` 的写法（二进制逐行 / `errors="replace"`），或抽成公共的「安全读 JSON」出口 |

---

### 🟠 高（high）

#### 缺陷 3 —— 非法包名被产出为「建议执行的命令」

| 项 | 内容 |
|---|---|
| **位置** | `scripts/error_analyzer.py:354`（`_build_suggestion`） |
| **现象** | `--message "ModuleNotFoundError: No module named '-r'"` → 输出 `"suggestion": "尝试运行: pip install -r"` |
| **根因** | 直接拼 `f"pip install {key_info['missing_module']}"`，**绕过了 `common.safe_package_name` 白名单** |
| **影响** | 项目自己在 `common.py` 里把「`-r` 这类输入」列为注入样本，并声明「**非法输入连建议文本都不能产出**」（因为人会复制粘贴）。守卫只加在 `auto_fix` 一个入口，**分析器这个兄弟入口没加** —— 又是「只修一个入口」 |
| **建议** | `_build_suggestion` 走 `safe_package_name`；非法时**不产出命令**，只给说明文字 |

#### 缺陷 4 —— 自定义规则缺字段 → 采纳后 `analyze` 崩溃

| 项 | 内容 |
|---|---|
| **位置** | `scripts/error_analyzer.py:171`（`load_custom_patterns`） |
| **现象** | 叠加层规则只写 `regex`+`category` 时，命中后 `analyze` 抛 `KeyError: 'auto_fixable'` |
| **根因** | 载入只校验两个键，但下游 `cmd_analyze` 与 `auto_fix` 都按「内置规则的完整 schema」取 `strategy` / `auto_fixable` |
| **影响** | 用户按文档手工编辑叠加层（文档只说必填 `regex`/`category`）→ 一条规则就能让 `analyze` 与 `fix` 崩溃吐栈 |
| **建议** | 载入时补默认值（`strategy` 空串、`auto_fixable=False`），或校验时要求完整 schema 并给出明确报错 |

#### 缺陷 5 —— `_unresolved_alerts` 有 48 条脏字段崩溃路径

| 项 | 内容 |
|---|---|
| **位置** | `scripts/self_review.py:1197, 1204` |
| **现象** | 12 个字段 × 4 种脏形态 → **48 条崩溃路径**（实测） |
| **根因** | 直接用 `severity` 原值做 `in order` 与 `order.get` 键；非字符串/不可哈希即抛 |
| **影响** | 该函数被 `cmd_session_start` **无保护直调** → **会话启动整体崩溃**。而「脏数据不得崩」是本项目硬纪律 |
| **建议** | 与 `_report_data` 一样走 `_as_str`（该项目已有单一出口，此处漏了） |

#### 缺陷 6 —— 归档文件用文本模式读 → 非 UTF-8 击穿 `stats` / `archive`

| 项 | 内容 |
|---|---|
| **位置** | `scripts/error_logger.py:95-114`（`_archived_count`）、`1213`（`cmd_archive`） |
| **现象** | 归档文件含非 UTF-8 字节 → `stats` 崩溃；`archive` 也崩 |
| **根因** | 同缺陷 2：文本模式读 + 只 `except OSError` |
| **影响** | `archive` 是**唯一在「移动记录」主链路上的崩溃点** |
| **建议** | 与 `read_records` 统一读法 |

#### 缺陷 7 —— `hotspots` 脏字段崩溃

| 项 | 内容 |
|---|---|
| **位置** | `scripts/error_logger.py:233`（`_extract_file`）、`587-596`（`cmd_hotspots`） |
| **现象** | `{"message": 123}` 或 `{"command": ["x"]}` → `hotspots` 崩溃 |
| **根因** | 对非字符串直接 `_URL_RE.sub(...)` / `.strip()` |
| **建议** | 同上，走 `common.as_str` |

#### 缺陷 8 —— 测试套件 `run()` 无超时

| 项 | 内容 |
|---|---|
| **位置** | `test/run_all.py:39-48` |
| **现象** | 被测命令一旦挂起，**整个套件永久阻塞** |
| **根因** | 同文件其它 `subprocess.run` 都设了 `timeout`（1990/2030/2063/2071 行），**唯独最常用的 `run()` 没有** |
| **建议** | 给 `run()` 加 `timeout`（如 120s），超时转成明确 FAIL |

#### 缺陷 9 —— 测试套件 40 处裸 `json.loads`，会让套件「红得说不清」

| 项 | 内容 |
|---|---|
| **位置** | `test/run_all.py` 约 40 处（842/848/868/…/3119） |
| **现象** | 被测命令失败或输出非 JSON → `JSONDecodeError` 未捕获 → **整个套件带 traceback 中止**，其后所有断言（含元断言 #18 与摘要行）**全都不跑** |
| **根因** | 文件里已有 `_json()` 辅助（用了 144 处），但这 40 处没用 |
| **影响** | 把「干净的 FAIL」退化成「说不清的崩溃」—— 文件注释里承认过这条教训，但只局部加固 |
| **建议** | 全量改用 `_json()` |

---

### 🟡 中（medium）

| # | 位置 | 问题 | 影响 |
|---|---|---|---|
| 10 | `error_logger.py:258` | `_FP_TOKEN_RE` 的 `E[A-Z]{2,}` 带 `re.I`，会匹配普通英文词 | 实测 `"some error happened"` → 指纹 `code_error:error`；`echo` / `exit` 同理 → **指纹塌缩成"大杂烩桶"**，`hotspots` 与 `repeat_rate` 失去区分力 |
| 11 | `common.py:764,771`（`stale_verdict`） | `entry.get("hit_count", 0)` 只兜「键缺失」，不兜「键在但值脏」 | 实测 `"many"` / `None` / `[1]` / `{}` → **4 类 TypeError**；`prune` / `stale-check` 崩 |
| 12 | `common.py:1159`（`_read_lock_pid`） | 用 `encoding="utf-8"` 且只 `except OSError` | 非 UTF-8 锁文件 → `UnicodeDecodeError` 逃逸；**同文件 `_read_lock_owner`（1216）已用 `errors="replace"`** → **两处口径不一致** |
| 13 | `_verify_zip.py:11,13` | 硬编码本机路径（`ROOT`、`quick_validate.py` 位置） | 换机器/换目录直接失效；`QV` 无存在性检查，会抛 `FileNotFoundError` 而非 FAIL |
| 14 | `_non_release/_probe.py:184` | 传错探针名 → `sel=[]` | 实测 `_probe.py P99` → 输出「**0/0 全部 OK —— 修复在位**」exit 0 → **探针静默失灵**（最危险的失败方式） |
| 15 | `_non_release/_bump.py:197-208` | 出错后不 `break`，继续逐条改 | 与 docstring「立刻停下报错」矛盾；中途报错会留下**半改状态且无回滚** |
| 16 | `_pack_skill.py:209` / `_pack_dist.py:84` | 只固定 `date_time`，**未固定 `ZipInfo.create_system`** | 该值在 Windows 取 0、其他平台取 3 → **「指纹只取决于内容」的承诺跨平台不成立** |
| 17 | 全工具链 | **没有任何一处**校验「`SKILL.md`/`RELEASE.md`/`test/run_all.py` 必须是 CRLF」 | 本项目有 CRLF 硬纪律，但工具链只比对「zip == 源字节」，源头被编辑器转成 LF 也照常打包成功 |
| 18 | `self_review.py:264-272` | `_load_kb_entries` 降级分支只补 `id`/`pattern`/`fix`，未归一计数器 | 与 245 行自述纪律矛盾；脏计数器仍会让 `_kb_summary` 的 `sum()` 抛错 |
| 19 | `knowledge_base.py:194` + `516` + `448` | `find_duplicate` 跳过 stale 条目 → `add --force` 永远找不到已过时条目 | 用户按 `query` 的指引（"若已恢复请 add --force 更新"）操作，得到的是**重复条目而非复活**；`dup["status"]="active"` 对 stale 是死代码 |
| 20 | `error_logger.py:708,1114,1156` | `resolve`/`delete`/`purge` 直调 `_atomic_write_lines` 未捕获 `OSError` | 磁盘满/只读时原始 traceback 泄到 stderr，违反「失败返回结构化 JSON」 |

---

### 🟢 低（low）

| # | 位置 | 问题 |
|---|---|---|
| 21 | `test/run_all.py:1396,1409` | 两条 `check(..., True, ...)` **恒真占位断言** —— 任何实现都通过，却被计入 354 基线 |
| 22 | `test/run_all.py:216-219` | 断言名写 "no execute, no resolve"，实际只校验 `dry_run` 与 `ok` —— **名实不符** |
| 23 | `self_review.py:1039` | `report --dry-run` **仍写报告文件**（只不删轮转），与 `guardrails --dry-run` 语义不一致 |
| 24 | `self_review.py:355` | `_looks_static` **死代码**（全文件 0 次调用），判据已由 `bool(regex_draft)` 承担 → 双份易漂移 |
| 25 | `_pack_skill.py:151,156` | `leaked` / `bad_top` 是在**两个写死的常量之间**比对 → 除非手改常量否则**永不为真**（零约束） |
| 26 | `_pack_dist.py:50-67` | 完整性只靠 `len(files)==18` + 4 个源仓库文件存在 → 「删 1 加 1」总数不变即可蒙混过关 |
| 27 | `_verify_zip.py:31-44` | 只校验「顶层 ⊆ 官方结构」，**不校验 14 个文件是否齐全** → 缺 `templates/report.html` 也能满分 |
| 28 | `_verify_zip.py:86-94` | E 段只看 stdout 文本，**完全没用 `returncode`** → 摘要打印后崩溃（rc=1）仍判通过 |
| 29 | `_verify_zip.py:32,20,47` | 三处 `ZipFile` / `open` 都**未关闭、无 `with`** → 句柄泄漏（Windows 下锁住 zip） |
| 30 | `error_logger.py:1128,1174` | `archive` 强制「至少一个过滤条件」，`purge` **无此护栏** → 两个破坏性命令护栏不对称 |
| 31 | `error_logger.py:1060-1077` | `verify` 在子进程 `resolve` 失败时仍输出 `"ok": true, "resolved": false` → 程序化调用方易误判 |
| 32 | `_bump.py:61` | `crlf = b"\r\n" in raw` 作为**全文**判据 → 混行尾文件会被整体改写成 CRLF |
| 33 | `_probe.py:9-10` | 依赖用户手打 `-B`，自身未设 `PYTHONDONTWRITEBYTECODE` → 忘加就在真包里留 `.pyc`，正好触发 `_pack_skill` 的闸门 |
| 34 | `_probe.py:172-175` | `p11` 只断言 `all_patterns()` 长度 ≥ 内置 → 把实现改成 `return ERROR_PATTERNS` 也通过 → **该探针无判别力** |
| 35 | `_pack_skill.py:194-195` | 先删旧 zip 再重建 → 打包中途异常会**同时失去新旧产物** |

---

## 三、未验证项（诚实列出）

| 项 | 说明 |
|---|---|
| **跨平台** | 全部验证在 Windows + Python 3.13.12。`os.kill` / `os.replace` / 文件锁语义在 POSIX 上未实测 |
| **并发竞态** | `touch_lock` 的「刷新了别人的锁」、`_break_if_stale` 在「写入 >120s」时删活锁 —— **均无法稳定构造**，仅列为疑点 |
| **真实安装场景** | `auto_fix` 的 `importlib.import_module` 只捕 `ImportError`；包顶层抛 `SyntaxError` 等会逃逸 —— **需真实安装该包才能触发**，未验证 |
| **`os.environ.clear()` 路径** | `test/run_all.py:1460` 附近若 `update` 之间抛异常会清空进程环境 —— 未能触发 |
| **`rotate_reports` 竞态** | `listdir` 与 `getmtime` 之间文件被删 → `OSError` 未捕获 —— 未构造 |
| **多字段同时脏的组合** | 只测了「单字段脏 × 4 形态」与「全字段 int」，未穷举任意组合 |

---

## 四、值得肯定的地方

- 机械扫描的**高危模式全部 0 命中**（无裸 `except:`、无 `eval`/`exec`、无 `shell=True`、无可变默认参数）
- 大量**双向锁**（既证明缺陷被捕获、又证明没有过度收紧）
- **原子写 + `.tmp` 清理**在多数写路径上做得扎实
- `_report_data` / `_guardrail_drafts` 经本轮矩阵探针复核：**脏字段崩溃数为 0** ✓
- 元断言 #18（文档漂移）在昨天的真实事故中**当场抓住了假升版**

---

## 五、修复优先级建议

| 优先级 | 缺陷 | 理由 |
|---|---|---|
| **P0** | 1（#23 环境依赖） | 直接影响「能否交付」——目标机器上第一次跑就失败 |
| **P0** | 2 / 6（非 UTF-8 击穿 KB 与归档） | 同一缺陷类已修过一处，**另两处漏网**；中文 Windows 上真实可触发 |
| **P1** | 3 / 4（分析器白名单与缺键） | 前者产出**会被复制粘贴的错误命令**；后者用户按文档操作即可触发 |
| **P1** | 5 / 7（`_unresolved_alerts` / `hotspots`） | 违反「脏数据不得崩」硬纪律，且一个直通会话启动 |
| **P2** | 8 / 9（套件超时与裸 json.loads） | 让失败「说得清」，而不是崩掉整个套件 |
| **P2** | 10 / 11 / 12（指纹塌缩、脏 hit_count、锁口径不一致） | 静默降低数据质量 / 违反硬纪律 |
| **P3** | 其余 22 条 | 逐条修，多数是「口径不一致」与「零约束检查」 |

---

## 六、方法论上的两点提醒

1. **「同一缺陷类只修一个入口」是本项目最高频的复发模式。**
   本轮 5 条 high 里，有 **3 条**属于这一类（缺陷 2、6、7 与已修的 `read_records` 同族；
   缺陷 3 与已加守卫的 `auto_fix` 同族）。**修复时应主动 grep 全库找同类入口。**

2. **「零约束检查」与「依赖环境的断言」比「没有检查」更危险** ——
   它们给出虚假的安全感。本轮找到 4 处（缺陷 1、25、27、34）。
