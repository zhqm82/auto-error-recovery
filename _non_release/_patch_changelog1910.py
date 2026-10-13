import os

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
P = os.path.join(ROOT, "auto-error-recovery", "CHANGELOG.md")
s = open(P, encoding="utf-8", newline="").read()

OLD_IDX = "| [v1.9.9](#v199) | 469 → **477**（v1.9.9 新增 8 项）"
NEW_IDX = (
    "| [v1.9.10](#v1910) | 477 → **483**（v1.9.10 新增 6 项） | **P2-2 写侧脏记录类级普查**："
    "按「**脏现场 × 写命令**」重扫（v1.9.2 的探针从不传时间过滤参数）→ 立刻扫出两条真缺陷："
    "**`_ts_ok` 对非字符串 `timestamp` 崩**（影响 5 个命令）、**`guardrails --accept` 对非字符串 "
    "`fingerprint` 崩**；另同族加固 3 处「单出口内部未自保」。新增类级锁 `55a`（5 现场 × 8 写命令）、"
    "第一铁律锁 `55b`、元守卫 `55c`/`55f` 与逐项点亮 `55d`/`55e` |\n"
    "| [v1.9.9](#v199) | 469 → **477**（v1.9.9 新增 8 项）")
assert s.count(OLD_IDX) == 1, "index anchor"
s = s.replace(OLD_IDX, NEW_IDX, 1)

ANCHOR = "## v1.9.9 〔正式版〕"
SECTION = """## v1.9.10 〔正式版〕

**待办路线图 P2-2：写侧脏记录普查扩到 5 种形态。基线 477 → 483（新增 6 项断言）。**

### ⭐ 方法：把普查的轴从「命令 × 字段」换成「**脏现场 × 写命令**」

v1.9.2 的两层探针按「命令 × 字段 × 形态」扫，看起来覆盖面很大 ——
但它**从不给命令传时间过滤参数**。于是 `if args.before and ...` 一短路，
`_ts_ok` **根本没被调用**，`timestamp` 这个字段等于没扫。

> **不是字段没扫，是「到达那一行的参数组合」没扫。**
> 本轮换成「**脏现场**（整个日志文件的形态）× **写命令**（含各自的过滤参数）」重扫，
> 立刻扫出两条真缺陷。

**5 种脏现场**（+ 控制组）：`junk-line`（非 JSON 行）/ `json-array`（合法 JSON 但非对象）/
`missing-fields`（对象但缺字段）/ `gbk-line`（非 UTF-8 字节）/ **`all-dirty-fields`**
（**被点名的那一条自己就是脏的** —— `id` 保持目标字符串，其余字段全部类型错）。

> 「被点名的那一条自己就是脏的」这一格是**关键**：没有它，普查只测了
> 「旁边躺着脏记录」，没测「**我要改的那条就是脏的**」。
> 本轮的 `_ts_ok` 缺陷正是长在这一格上。

**⚠️ 每条命令前必须重新铺现场**。实测踩到：`purge --status open --yes` 会把脏记录**删掉**，
后续命令便在**空库**上「通过」—— 一次典型假绿。

### 缺陷 ①〔availability〕`_ts_ok` 对非字符串 `timestamp` 崩 —— **5 个命令**

```python
raw = (ts or "").strip()          # ts 为 dict/list/int/bool 时：非空即真 → .strip() 抛
```

实测 `timestamp: {"a":1}` → `AttributeError: 'dict' object has no attribute 'strip'`
→ rc=1 + 裸栈。可达路径**逐项点亮**（修复前全部 rc=1）：

| 命令 | 修复前 | 修复后 |
|---|---|---|
| `archive --before …` | rc=1 裸栈 | rc=0 + JSON |
| `purge --before …` | rc=1 裸栈 | rc=0 + JSON |
| `query --since …` | rc=1 裸栈 | rc=0 + JSON |
| `stats --since …` | rc=1 裸栈 | rc=0 + JSON |
| `metrics --since …` | rc=1 裸栈 | rc=0 + JSON |

修法：`raw = as_str(ts, "").strip()`。**语义一字未改**（6 组对照用例全过，
含两组**混时区**用例与「不可解析 → 保守不删」）。

### 缺陷 ②〔availability〕`self_review._accept_guardrail` 对非字符串 `fingerprint` 崩

```python
samples = [r.get("message", "") for r in records
           if (r.get("fingerprint") or "").strip() == accept_fp]
```

可达路径（实测 rc=1 裸栈）：3 条**同脏指纹**的记录凑出 `static_rule` 草稿后
`guardrails --accept "<草稿指纹>" --reverse-lock <样例>`。
（草稿是 `checklist_item` 时会在「无法自动采纳」处早返回，**到不了被测那一行** ——
构造复现时必须先凑出 `static_rule`。）

> 本文件其余各处**都**用了 `_as_str`（`_guardrail_drafts` / `_report_data` / `compute_metrics`）——
> **这一处是漏网的唯一一处**，又是「同一缺陷类只修了一部分」。

### 同族加固 3 处（单出口内部未自保）

`common.reflection_quality` / `common._tokenize_cached` / `common.safe_package_name`
此前都写 `(X or "").strip()`。**当前调用方恰好都已归一**（`error_logger` 传 CLI 串、
`self_review` 传 `_as_str(...)`、`safe_package_name` 有前置 `isinstance`），
但**「口径集中」的出口不该依赖调用方守规矩** —— 判据只有一个出口，
就意味着**只有这里需要自保**。三处改为 `_text_or_empty(...)` / 直接 `name.strip()`。

另加 `self_review._accept_guardrail` 的 `reverse_lock` 归一：
它是 `_validate_guardrail` 的入参，非字符串会一路走到 `rx.search(reverse_lock)` 抛
`TypeError: expected string or bytes-like object`；且断言 30 **进程内直接调用**它。

### 新增断言（6 项）

| 断言 | 类型 | 内容 |
|---|---|---|
| `55a` | **正向锁 · 类级锁** | 5 种脏现场（+ 控制组）× 8 条写命令：都不得裸栈，且 stdout 必须可解析为 JSON **并带 `ok` 键**（「不崩」不够，契约是「stdout 恒为带 ok 的合法 JSON」） |
| `55b` | **第一铁律锁** | 最脏现场下 `log` 必须**真的把新记录写进去**（不崩只是底线） |
| `55c` | **元守卫** | 「被点名的那一条自己就是脏的」这一格必须真的存在（全字段脏现场的 `id` == resolve/delete 点名的 id） |
| `55d` | **正向锁 · 逐项点亮** | 带时间过滤的 **5 个**命令在脏 `timestamp` 下都不得崩（不抽一个代表） |
| `55e` | **正向锁** | `guardrails --accept` 在脏 `fingerprint` 下不得崩（夹具须先凑出 `static_rule` 草稿，否则早返回 = 假绿） |
| `55f` | **元守卫** | 全库不得再有「库字段未归一就做字符串操作」（AST 两条规则，见下） |

`55f` 的两条规则（**独立实现**一份在套件里，以免扫描器搬家后判据跟着失效）：
- **规则 A（裸变量形态）**：`(X or "")` 后直接调字符串方法，`X` 是**普通 Name**
  —— 命中 `_ts_ok` 的 `(ts or "").strip()`；
- **规则 B（字段形态）**：`RECV.get("...")` 后直接调字符串方法，`RECV` 是**记录类变量名**
  —— 命中 `self_review` 的 `(r.get("fingerprint") or "").strip()`。

### 反向证明（8 变异 × 全套件）

| 变异 | 期望转红 | 实测 |
|---|---|---|
| `M71` `_ts_ok` 回裸取 | `55d` | 见 `_non_release/_mut55_results.txt` |
| `M72` `guardrails --accept` 的 fingerprint 回裸取 | `55e` | 同上 |
| `M73` `reflection_quality` 回裸取 | `55f`（规则 A） | 同上 |
| `M74` `_tokenize_cached` 回裸取 | `55f`（规则 A） | 同上 |
| `M75` `safe_package_name` 回 `(name or "")` | `55f`（规则 A） | 同上 |
| `M76` `reverse_lock` 回裸取 | `55f`（规则 A） | 同上 |
| `M77` `read_records` 去掉非对象行过滤 | `55a`（`json-array` 现场） | 同上 |
| `M78` **测试侧**：全字段脏现场的 `id` 改成非目标值 | `55c` | 同上 |

> `M78` 是**测试侧**变异 —— 元守卫的主题就是「夹具自己」，故只能从夹具侧变异。
> 与 v1.9.5 的 `M23`（从 `SKILL.md` 删掉载体声明）同类。

### ⚠️ 诚实记账：**扫描器自己写出了一条零覆盖判据**

本轮的同类扫描器（`_non_release/_scan_raw_field_strops.py`）初版把规则 A 写成：

```python
if isinstance(inner, ast.BoolOp) and inner.op is ast.Or:      # ❌
```

`inner.op` 是**实例**，`ast.Or` 是**类** —— `实例 is 类` 恒为假，
于是**规则 A 永远不触发**。修复后第一次跑仍报「0 违规」，
是「**注入旧写法 → 应转红**」这条反向证明把它当场抓出来的
（注入后仍报 0，才发现判据根本没在工作）。

> **这正是「零覆盖断言」的教科书形态**：判据读起来完全正确，
> 但它**没有任何可能为真**。若只跑「干净树 → 绿」，它永远看不出问题 ——
> **反向证明（注入缺陷 → 必须转红）是唯一能发现它的手段。**
> 教训：**新写的扫描器/元守卫，必须先用一次注入证明它会红**，再相信它的绿。

## v1.9.9 〔正式版〕"""

assert s.count(ANCHOR) == 1, "section anchor"
s = s.replace(ANCHOR, SECTION, 1)
open(P, "w", encoding="utf-8", newline="").write(s)
print("CHANGELOG v1.9.10 已写入")
