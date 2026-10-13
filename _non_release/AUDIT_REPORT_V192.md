# 全项目逐行审计报告（2026-10-03，v1.9.2）

> 审计方法：`pre-listing-audit` 技能（逐行精读 + 矩阵探针 + 双向锁 + 反向证明）。
> **阶段 0 已做**：查得 v1.7.3（2026-09-27）有过一次全项目逐行审计（35 条，见
> `AUDIT_REPORT_FULL_2026-09-27.md`）。此后代码大改（v1.7.4 → v1.9.1），故本轮做
> **完整逐行精读**，并对「上次审计后新增/改动的代码」加重审视。

---

## 1. 审计范围

| 文件 | 行数 |
|---|---|
| `scripts/common.py` | 1,580 |
| `scripts/self_review.py` | 1,476 |
| `scripts/error_logger.py` | 1,458 |
| `scripts/knowledge_base.py` | 1,145 |
| `scripts/error_analyzer.py` | 423 |
| `scripts/auto_fix.py` | 274 |
| `scripts/aer_wrap.py` | 154 |
| `templates/report.html` | 93 |
| **生产代码合计** | **6,603** |
| `test/run_all.py`（套件） | 5,203 |
| `test/stress_concurrency.py` + `test/_cleanup.py` | 559 |

**套件基线**：414/414，退出码 0。

**审计手段**（两层矩阵探针，均落盘可复跑）：

| 探针 | 规模 | 产出 |
|---|---|---|
| `_non_release/_matrix_probe_2026-10-03.py`（库层） | 31 字段 × 12 形态 × 27 入口 = **10,044 次调用** | 101 条崩溃路径 |
| `_non_release/_cli_probe_2026-10-03.py`（CLI 层） | 31 命令 × 30 字段 × 3 形态 = **2,697 次运行** | 剔除探针自身参数错误后，**真正可达 2 条** |

> **为什么必须做 CLI 层**：库层 101 条里绝大多数**不可达**。不做 CLI 层判定就会把
> 「防御纵深不足」误报成「缺陷」——报告失真会直接损害审计的可信度。

---

## 2. 缺陷清单（4 条，按严重度排序）

### F1 〔availability / data-integrity〕`tokenize` 对非字符串崩溃 → **击穿 `log`**

**位置**：`common.tokenize` / `common.tokenize_for_match`（根因）；
可达路径 `error_logger.cmd_log → _find_duplicate → _similarity → _tokenize(rec["message"])`。

**现象**：数据目录里存在一条 `message` 为非字符串的脏记录时，
`error_logger.py log --message "..."` **崩溃**（rc=1，裸栈打印）：

```
AttributeError: 'int' object has no attribute 'lower'
  File "scripts/common.py", line 176, in _tokenize_cached
    low = (text or "").lower()
```

**复现（逐形态）**：

| `message` 取值 | 修复前 | 异常 |
|---|---|---|
| `123` | rc=1 | `AttributeError: 'int' object has no attribute 'lower'` |
| `3.14` | rc=1 | `AttributeError: 'float' ...` |
| `true` | rc=1 | `AttributeError: 'bool' ...` |
| `["a","b"]` | rc=1 | `TypeError: unhashable type: 'list'` |
| `{"k":1}` | rc=1 | `TypeError: unhashable type: 'dict'` |
| `"abc"` / `null` | rc=0 | — |

**根因**：两层，缺一不可
1. `_tokenize_cached` 只兜住了 `None`（靠 `(text or "")`），对 int/list 等抛
   `AttributeError`；
2. `@functools.lru_cache` 要求参数**可哈希**——`tokenize(["a"])` 在**进入缓存函数之前**
   就抛 `TypeError`。

**并且：docstring 早已承诺相反的行为**——

> 「对 None / 非字符串入参返回空集……使脏数据不会让检索路径抛 AttributeError」

**承诺与实现不符**。这正是本技能最忌讳的「文档口径没有可执行兑现」。

**定级理由**：`log` 是**第一铁律「记录优先」的落点**——记录不下来，整个自进化闭环断链。
与 v1.7.1 审计发现的「一行脏数据击穿 6 个命令」**同一缺陷类**，本轮是**第五次复发**。

**修复**：在**分词单一出口**处挡类型（口径集中，一处修好全部调用方）：
```python
def tokenize(text):
    if not isinstance(text, str):
        return set()
    return set(_tokenize_cached(text))
```
`tokenize_for_match` 同理——它的 `(text or "").lower()` 在 tokenize 的守卫**之前**，
必须单独挡。

**反向证明**：`M9`（去掉守卫）→ `44a` 与 `44c` 转红 ✅

---

### F2 〔correctness〕sidecar 含坏字节时，**新的坏行被静默丢弃**

**位置**：`common.quarantine_corrupt_line`

**现象**：`errors.jsonl.corrupt-lines`（坏行留证 sidecar）含非 UTF-8 字节时，
主日志里**新出现的坏行不再被记录**：

```
sidecar 初始字节： b'old bad line \xd6\xd0\xce\xc4\n'
sidecar 之后字节： b'old bad line \xd6\xd0\xce\xc4\n'      ← 没有变化
新坏行是否被留证： False
```

**根因**：读侧去重（`fh.read().splitlines()`）与追加写（`open(..., "a")`）
**包在同一个 `try` 里**，读一失败就整块跳过。而 docstring 明确承诺：

> 「读取失败时退回『无条件追加』，保证『留证』这一本职不会因去重而丢失」

**代码里根本没有那条退路**——又一次「承诺与实现不符」。

**定级理由**：留证是**唯一**的损坏证据来源，静默丢弃等于让损坏原因永久不可追查。
不阻塞主流程，故低于 F1。

**修复**：把读与写**拆成两个 `try`**，读失败时退回无条件追加。

**反向证明**：`M13`（读失败时整块跳过）→ `44f` 转红 ✅

---

### F3 〔availability〕`_timeout_message` 抛 **TypeError 而非 LockTimeout**

**位置**：`common._timeout_message`

**现象**：锁文件在「读 pid」与「stat 文件」之间被另一个进程抢占删除时，
`age` 为 `None`，`f"{age:.0f}"` 抛：

```
TypeError: unsupported format string passed to NoneType.__format__
```

**为什么后果比看上去严重**：调用点是
```python
raise LockTimeout(_timeout_message(self.path, self.timeout, self.stale))
```
异常在**构造参数**里就被求值 → 抛出的**不是 `LockTimeout` 而是 `TypeError`** →
主入口的 `except LockTimeout` 接不住 → 结构化 JSON 降级成裸栈，
**「拿不到锁时显式报错」这条契约被打破**。

**复现**：`_read_lock_owner` 返回 `("4242", None)`（真实竞态：read 成功、stat 失败）。

**修复**：`age_txt = ("%.0fs" % age) if age is not None else "未知"`。

**反向证明**：`M12` → `44e` 转红 ✅

---

### F4 〔availability〕`verify` 对非字符串 `command` 崩溃

**位置**：`error_logger.cmd_verify`

**现象**：
```python
cmd = (rec.get("command") or "").strip()   # 旧实现
```
`command` 为 `123` / `["dirty"]` / `{"k":1}` 时抛
`AttributeError: 'X' object has no attribute 'strip'`，`verify` rc=1。

**根因**：`command` 是**手工可编辑**的库字段，而此处是**唯一**没有经 `as_str` 归一的
取值点——`hotspots` / `stats` / `metrics` 等入口早已归一（v1.7.3），此处漏网。
**「同一缺陷类在别处漏网」的又一例。**

**修复**：`cmd = as_str(rec.get("command"), "").strip()`

**反向证明**：`M11` → `44d` 与 `44h` 转红 ✅

---

## 3. 未验证项 / 判定为**非缺陷**（诚实登记）

### 3.1 库层探针报出但**不可达**的路径（防御纵深，非缺陷）

| 入口 | 路径数 | 为何不可达 |
|---|---|---|
| `EA.classify_error` / `extract_key_info` / `infer_root_cause` | 9 + 9 + 9 | 三个调用点（`auto_fix:181-185`、`error_logger:394-397`）**全部**传 `args.message`（CLI 字符串）。实测 `auto_fix` / `aer_wrap` 对脏数据 rc=0 |
| `KB.score_match` / `KB.bump_hits_to` | 12 + 12 | KB 侧**读路径**已由 `load_kb → _normalize_entries` 归一（`id`/`pattern`/`fix`/`error_type` 走 `txt()` 强转 str，`tags` 展开逐项 str）。实测 `kb query` 对 `pattern=["a"]` 正常输出 |
| `C.datetime_fromiso` | 12 | **抛 `ValueError` 是它的书面契约**（docstring 明写「失败一律抛 ValueError」），调用方按契约捕获。这是**正确设计**，不是缺陷 |
| `EL._fingerprint` | 6 | 只吃 `args.message` / `args.type`（CLI 字符串） |

> 报告里**不把它们写成缺陷**——「无法复现的一律标疑点（未证实），不写进缺陷清单」。

### 3.2 ⚠️ 覆盖盲区（本轮发现并已修补）

套件原有的脏字段扫描（`32d`，`_CLI32` 列表）**只覆盖 20 个命令**。
`log` / `verify` / `resolve` / `delete` / `purge` / `archive` / `feedback` / `self-review`
**一个都没扫**——而 **F1 与 F4 两条真缺陷恰好都长在没扫的那一批上**。

这是「测试通过 ≠ 代码正确，只证明测试恰好没覆盖到缺陷」的又一实例。
已由断言 `44h` 补上（8 个命令 × 部分脏夹具）。

### 3.3 探针自身的两处错误（不计入缺陷）

1. **夹具没到达被测那一行**：CLI 探针第一版用「全字段脏」，把 `kind` 也弄脏了，
   而 `_find_duplicate` 首行 `if rec.get("kind") != "error": continue` **提前跳过**——
   得到的是「无崩溃」的**假绿**。改为**逐字段脏**（其余字段保持合法）后才复现。
2. **签名写错**：3 个库层入口（`_fingerprint` 需 2 参、`decay_weight` 需 2 参、
   `_data_integrity_notes` 不存在）产生 **1,116 条假路径**。修正后从 1,211 降到 101。

### 3.4 本轮**未做**的事

- **跨平台**：全部实测在 Windows 上完成。POSIX 语义（`os.kill` 的 ESRCH/EACCES、
  `os.rename` 覆盖语义）**未在 Linux/macOS 实测**。
- **并发**：并发正确性仍以独立装置为准（`test/stress_concurrency.py`，30/30 轮），
  本轮未新增并发用例。
- **`aer_wrap.py` 的 154 行**：只做了入口级脏数据检查（rc=0），未逐行精读其
  子进程超时/输出截断逻辑。
- **`templates/report.html`（93 行）**：只做了渲染路径检查（既有断言覆盖），未逐行精读。
- **`error_logger.py` / `self_review.py` 的完整逐行**：本轮以矩阵探针 + 关键路径精读为主，
  未做到与 `common.py` 同等的逐行覆盖。**这是本轮审计最大的未完成项。**

---

## 4. 遗留待办

| # | 事项 | 理由 |
|---|---|---|
| 1 | 逐行精读 `error_logger.py` / `self_review.py` / `knowledge_base.py` 全文 | 本轮以探针为主，这三份共 4,079 行的**逻辑分支**（非脏数据类）覆盖不足 |
| 2 | `common.read_records` 的 `except OSError: pass` | v1.9.1 已登记：`open()` 失败时静默返回空列表，各命令报「无记录」。属**读侧静默**，改动面广（多个命令需处理该错误形态），须单独一轮定口径 |
| 3 | `.tmp` 孤儿与「留证家族」回收 | v1.9.1 已登记；与下游分支第 14 轮同题 |
| 4 | 载体表 vs 整条递归扫描 | v1.9.0 已登记（路线级分歧，待裁决） |
| 5 | 在 Linux/macOS 跑一次 `test/run_all.py` | 跨平台语义未实测 |

---

## 5. 基线变化

| 项 | 值 |
|---|---|
| 断言基线 | **414 → 422**（新增 8 项） |
| 新增断言 | `44a`–`44h`（每条修复配**双向**：正向锁 + 反向锁/元守卫） |
| 版本 | `1.9.1` → `1.9.2` |

**新增断言一览**：

| 断言 | 类型 | 内容 |
|---|---|---|
| `44a` | **正向锁** | `tokenize` 对**每一种**非字符串脏形态（9 种）都返回空集 |
| `44b` | **反向锁** | 不得「一律返回空集」——正常字符串仍须切出正确 token（含中文与同义词） |
| `44c` | **正向锁·端到端** | 脏 `message` 记录存在时 `log` 仍须成功（5 种形态） |
| `44d` | **正向锁** | `verify` 对脏 `command` 须返回结构化 JSON |
| `44e` | **正向锁** | `_timeout_message` 在 `age=None` 时不得抛异常 |
| `44f` | **正向锁** | sidecar 含坏字节时新坏行仍须留证 |
| `44g` | **反向锁** | sidecar 干净时仍须去重（不得变成「每次都追加」） |
| `44h` | **覆盖补齐** | `32d` 未覆盖的 8 个命令在脏记录下不得崩 |

---

## 6. 反向证明（6 变异 × 全套件）

| 变异 | 期望转红 | 实测 |
|---|---|---|
| `M9` 去掉 `tokenize` 的非字符串守卫 | `44a` / `44c` | 见 `_non_release/_mut44_results.txt` |
| `M10` `tokenize` 一律返回空集 | `44b` | 同上 |
| `M11` `verify` 回到裸取值 | `44d` / `44h` | 同上 |
| `M12` 回到 `{age:.0f}` | `44e` | 同上 |
| `M13` sidecar 读失败时整块跳过 | `44f` | 同上 |
| `M14` 去掉 sidecar 去重 | `44g` | 同上 |

变异工具 `_non_release/_mut44.py` 自带**锚点命中数预检 + md5 变化校验**——
「锚点没命中 = 变异没生效 = 全绿是无效证据」这条教训已踩过三次。

---

## 7. 附件

| 文件 | 内容 |
|---|---|
| `_matrix_probe_2026-10-03.py` | 库层矩阵探针（10,044 次调用） |
| `_cli_probe_2026-10-03.py` | CLI 层矩阵探针（2,697 次运行） |
| `_mut44.py` + `_run_mut44.sh` + `_mut44_results.txt` | 反向证明的变异工具与账目 |
