import os

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
P = os.path.join(ROOT, "auto-error-recovery", "CHANGELOG.md")
s = open(P, encoding="utf-8", newline="").read()

# ---------------- 索引行 ----------------
OLD_IDX = "| [v1.9.8](#v198) | 462 → **469**（v1.9.8 新增 7 项）"
NEW_IDX = (
    "| [v1.9.9](#v199) | 469 → **477**（v1.9.9 新增 8 项） | **P2-3 逐行精读第三份文件**（`error_logger.py` 1,449 行）："
    "**`--limit` 的负数拒绝出口与全库分裂**（同一参数两种非法取值两种 rc）、**`verify` 的 `cwd` 与 `resolve` 的 "
    "`suggested_kb_ids` 脏值 → 裸栈**（v1.9.2 修 `command` 时漏掉的兄弟字段）、**`archived_total` 同一事实两个答案**、"
    "**`kb_outcome` 脏值让真值语义决定回退方向**（成功率虚高）、指纹短语表的裸 `denied` 大杂烩桶。"
    "并揭出**方法层**的元发现：v1.9.2 探针的字段表**手抄不全**（漏 9 项） |\n"
    "| [v1.9.8](#v198) | 462 → **469**（v1.9.8 新增 7 项）")
assert s.count(OLD_IDX) == 1, "index anchor"
s = s.replace(OLD_IDX, NEW_IDX, 1)

# ---------------- 新节 ----------------
ANCHOR = "## v1.9.8 〔正式版〕"
SECTION = """## v1.9.9 〔正式版〕

**P2-3（逐行精读）第三份文件 `error_logger.py`（1,449 行）—— 本系列收官。
基线 469 → 477（新增 8 项断言，另改判 1 项）。**

### ⭐ 方法层的元发现：探针的字段表**手抄不全**，这是 v1.9.6 教训在**探针层**的重演

v1.9.2 的 CLI 脏数据探针用一张**手抄的 `REC_FIELDS`（19 项）**，而实际记录字段有 **29 项**：
`make_record` 的 18 个固定键 + 调用方经 `rec.update(extra)` 传入的 11 个键
（`cwd` / `suggested_kb_ids` / `kb_id` / `kb_adopted` / `kb_outcome` / `duplicate_of` /
`duplicate_similarity` / `auto_cause` / `redact_skipped` / `redact_rules` / `success`）。

**漏掉的 9 项里，恰有两项在写路径上**，各造成一条真缺陷 ——
**「覆盖盲区」再次证明：缺陷总是长在没扫的那一批上**（v1.9.2 的 `32d` 只覆盖 20/31 命令，两条缺陷全在没扫的 8 个命令里）。

> 这与 v1.9.6 的结论**同源**：**「表 + 逐项点亮 + 元守卫」只保证『表与测试不漂移』，
> 不保证『表本身完整』**。当时那条教训落在**产品代码**（有损判据的载体表），
> 这一轮它落在了**验收装置**上。
> → 本轮重建探针（`_non_release/_cli_probe_fieldcomplete_2026-10-09.py`），
> 字段表**从 `make_record` 源码推导 ∪ 调用方 extra 键（硬写）**——两条腿缺一不可
> （extra 键**推导不出来**，它们不在 `make_record` 里）。1,735 次运行 → 4 条崩溃路径，
> 全部落在下面两条缺陷上，**修复面干净可界定**。

### 缺陷 ①〔correctness〕`--limit` 的负数拒绝出口与全库口径分裂

**同一个参数**的两种非法取值给出**两种出口**：

| 输入 | 修复前 | 修复后 |
|---|---|---|
| `--limit abc` | rc=2 + `{"ok":false,"error_type":"usage_error"}` | 不变 |
| `--limit -1` | **rc=0** + `{"ok":false}`（**无 `error_type`**） | rc=2 + `error_type=usage_error` |

按 rc 判成败的调用方会把「参数被拒」读成「**成功**」。
这是 **v1.9.4 收敛「stdout 恒为带 `ok` 的 JSON」时没做完的另一半** ——
当时只统一了 stdout 的**形态**，没统一 **rc**；而 `nonneg_int` 的 docstring
本就以 `--limit` 为「**判据是对的，只是没推广**」的先例。本轮把它推广过来：
`--limit` 改用 `type=nonneg_int`，手写的那段检查随之删除（它成了同一语义的第二处实现）。

### 缺陷 ②〔availability〕`verify` 的 `cwd` 脏值 → rc=1 + 裸栈

```python
cwd = rec.get("cwd") or None
if cwd and not os.path.isdir(cwd):      # os.path.isdir 不捕获 TypeError
```

实测 `cwd: ["a"]` / `cwd: {"k":1}` → `TypeError: _path_isdir: path should be string, …`
→ **rc=1 + 裸栈**，违反 stdout JSON 契约。

**这是 v1.9.2 的漏网**：当时修好了**同一个函数**里的 `command` 字段
（`(rec.get("command") or "").strip()` → `as_str(...).strip()`），
却漏掉了**紧邻的兄弟字段 `cwd`** —— 同一个读路径、同一类脏数据，修了一个忘了另一个。
**又一次「只修一个入口」。**

### 缺陷 ③〔availability〕`resolve` 的 `suggested_kb_ids` 脏值 → rc=1 + 裸栈

```python
suggested = [i for i in (rec.get("suggested_kb_ids") or []) if i]   # `123 or []` → `123`
```

实测 `suggested_kb_ids: 123` → `TypeError: 'int' object is not iterable`。
它落在**写路径**（`resolve`）上：记录改了一半、KB 计数也没记，而调用方只看到一堆栈。
与 v1.9.2 修 `tokenize` 是**同一缺陷类**（脏数据击穿写路径），只是入口不同。

### 缺陷 ④〔correctness〕`archived_total` 的**同一事实两个答案**

`stats` 用 `_archived_count()`（**校验**后计数，坏则 `-1` 哨兵），
而 `archive` 用 `len(existing) + len(moved_lines)`（**原始行数**，坏行也照算、永不为 -1）。
实测同一份磁盘状态：

| 命令 | 修复前 | 修复后 |
|---|---|---|
| `archive` | **3**（1 行坏内容 + 2 条刚移动） | **-1** |
| `stats` | **-1** | **-1** |

同一个键、同一份事实、两个答案 —— 正是本仓库反复复发的「同一语义两处实现」。
`_archived_count` 的存在理由本就是「归档量必须**可信**」（v1.0.0 修的就是「数字可见但不可信」），
故 `archive` 改为复用同一出口。

### 缺陷 ⑤〔correctness〕`kb_outcome` 的脏值让**真值语义**决定回退方向 → 成功率虚高

`_adjust_outcome` 用 `if success:` 判方向，而 `kb_outcome` 是**手工可编辑**字段。
**字符串 `"false"` 是 truthy** —— 于是「上次的结论是失败」被读成「成功」。

实测（KB `success_count=0 fail_count=1`（上次真实结论 = fail），记录 `kb_outcome="false"`，
本次 `resolve --success true`。理想：先回退 fail（f→0）再记 success（s→1）→ `(1, 0)`）：

| 处理方式 | 结果 |
|---|---|
| 旧实现（裸真值） | `(1, 1)` ❌ 旧的 fail 从未被回退 |
| **一律视为 None**（本补丁的**初版**） | `(1, 1)` ❌ **同样漏回退，且「上次为 success」时更糟** |
| **归一**（`common.as_bool`，最终采用） | `(1, 0)` ✅ |

> ⚠️ **本条值得单记**：初版修法「脏值一律当 None」**经对照实验证伪** ——
> 它不比旧实现好（在「上次为 success、脏值是真值」时不回退 → success_count 停在原地 = 同样是成功率虚高）。
> **「看起来更保守」不等于「更正确」；对照实验是唯一裁判。**
> 这与「变异必须只破坏它那一点」同属一条纪律：**比较必须有对照**。

新增单一出口 `common.as_bool(v, default=None)`：只认**无歧义**的形式
（真 bool；`"true"/"1"/"yes"/"y"` → True；`"false"/"0"/"no"/"n"/""` → False；数值 → `bool(v)`），
其余一律回落 default（**宁可少回退，不猜方向**）。

### 缺陷 ⑥〔correctness〕指纹短语表的裸 `denied` —— v1.7.3 缺陷类的残留

v1.7.3 修掉了「**普通英文词**被当成错误标识」（`error` / `echo` / `exit`），
但短语表末位仍留着一个裸 `denied`。实测 4 条**互不相关**的消息塌缩进同一指纹：

```
"user denied the permission request" / "access denied for user alice" /
"the server denied our request to upload" / "print denied"   →  code_error:denied
```

后果与 v1.7.3 完全相同：`hotspots.top_fingerprints` 与 `repeat_rate` / `regression_rate`
**失去区分力**。而当初加裸 `denied` 的动机是兜住 Windows 的 `Access denied` ——
故收紧为 `access (?:is )?denied`：真实短语仍被识别，泛化桶消失。

> 已知且可接受：`Access is denied` 与 `Access denied` 的 token 分别是
> `accessisdenied` / `accessdenied`（正则的 `(?:is )?` 会把 `is` 带进捕获组），
> 两者**都被短语表识别**（不再落泛化桶），只是未合并到同一指纹。
> 断言 `54h` **只钉设计真正承诺的事**，不钉实现没承诺的相等性。

### 缺陷 ⑦〔correctness〕`--timeout` 的负数被静默接受（两处）

`error_logger verify --timeout -1` 与 `aer_wrap --timeout -1` 都被放行，原样交给
`subprocess.run(timeout=-1)` → 立刻超时并报「超时（-1s）」。报错本身诚实，
但**非法输入被静默接受**违反本技能对参数的总口径
（「显式给的值必须被尊重；非法值必须显式拒绝」）。两处同批改 `nonneg_int`。

### 新增断言（8 项）+ 改判（1 项）

| 断言 | 类型 | 内容 |
|---|---|---|
| `54a` | **正向锁 · 类级锁** | **字段全集（29）× 两种脏形态**下写路径都不得崩；`verify` 逐项点亮它读的三个字段 |
| `54b` | **元守卫** | 字段**推导必须成立**（非空 + 含硬写的稳定核心）——防扫描器自己失明、让 `54a` 退化成「遍历空集」而照样绿 |
| `54c` | **正向锁** | `--limit` 的两种非法取值必须**同一出口**（rc=2 + `usage_error`） |
| `54d` | **元守卫** | 全库不得再有裸 `type=int` 的数值参数（AST 扫 `add_argument(..., type=int)`，注释里提到不算） |
| `54e` | **正向锁 · 逐项点亮** | `--timeout` 负数必须在**两个 CLI** 上都被挡住 |
| `54f` | **交叉一致性锁** | `archive` 与 `stats` 的 `archived_total` 对同一状态必须同答案（含坏归档 → 都 `-1`） |
| `54g` | **正向锁** | 脏 `kb_outcome="false"` 必须回退**正确的那个**计数器；真 `False` 亦须同答案 |
| `54h` | **正向锁** | 3 条互不相关的含 `denied` 消息必须各不相同且都不等于 `code_error:denied`；真实短语仍须聚合 |
| `16u`（**改判**） | 反向锁 | `--limit -1` 的 rc 由 `0` 改判为 `2`（见缺陷 ①） |

### 反向证明（9 变异 × 全套件）

| 变异 | 期望转红 | 实测 |
|---|---|---|
| `M62` `--limit` 回两种出口 | `54c` | 见 `_non_release/_mut54_results.txt` |
| `M63` error_logger `--timeout` 回 `type=int` | `54e` | 同上 |
| `M64` aer_wrap `--timeout` 回 `type=int` | `54e` | 同上 |
| `M65` `archive.archived_total` 回原始行数 | `54f` | 同上 |
| `M66` `verify` 的 `cwd` 回裸取 | `54a` | 同上 |
| `M67` `resolve` 的 `suggested_kb_ids` 回裸取 | `54a` | 同上 |
| `M68` `kb_outcome` 回真值语义 | `54g` | 同上 |
| `M69` 指纹短语表回裸 `denied` | `54h` | 同上 |
| `M70` `make_record` 去掉固定键 | `54b` | 同上（**+ `8b` 链带红**） |

### 本轮的两处自我修正（诚实记账）

1. **`54b` 初版设计错**：要求 `cwd` / `suggested_kb_ids` 等 extra 键**可从 `make_record` 推导** ——
   但它们**根本不在 `make_record` 里**（由调用方经 `rec.update(extra)` 传入），推导不出来。
   → 改为「**推导 ∪ 硬写**」两条腿，并把 `54b` 降级为「推导有效性」元守卫。
2. **`54h` 初版断言过严**：要求 `Access is denied` 与 `Access denied` 相等。
   → 放宽到设计真正承诺的范围（见缺陷 ⑥ 的说明）。

## v1.9.8 〔正式版〕"""

assert s.count(ANCHOR) == 1, "section anchor"
s = s.replace(ANCHOR, SECTION, 1)
open(P, "w", encoding="utf-8", newline="").write(s)
print("CHANGELOG v1.9.9 已写入")
