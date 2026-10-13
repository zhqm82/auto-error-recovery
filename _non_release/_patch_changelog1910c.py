import os

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
P = os.path.join(ROOT, "auto-error-recovery", "CHANGELOG.md")
s = open(P, encoding="utf-8", newline="").read()

def rep(old, new, label):
    global s
    n = s.count(old)
    assert n == 1, "%s anchor = %d" % (label, n)
    s = s.replace(old, new, 1)


# ---- 变异表：把 M77 换成 M79，并填实测 ----
rep("""| 变异 | 期望转红 | 实测 |
|---|---|---|
| `M71` `_ts_ok` 回裸取 | `55d` | 见 `_non_release/_mut55_results.txt` |
| `M72` `guardrails --accept` 的 fingerprint 回裸取 | `55e` | 同上 |
| `M73` `reflection_quality` 回裸取 | `55f`（规则 A） | 同上 |
| `M74` `_tokenize_cached` 回裸取 | `55f`（规则 A） | 同上 |
| `M75` `safe_package_name` 回 `(name or "")` | `55f`（规则 A） | 同上 |
| `M76` `reverse_lock` 回裸取 | `55f`（规则 A） | 同上 |
| `M77` `read_records` 去掉非对象行过滤 | `55a`（`json-array` 现场） | 同上 |
| `M78` **测试侧**：全字段脏现场的 `id` 改成非目标值 | `55c` | 同上 |""",
    """| 变异 | 期望转红 | 实测 |
|---|---|---|
| `M71` `_ts_ok` 回裸取 | `55d` | ✅ `['archive','purge','query','stats','metrics']` **5 个全点名**（+`55a`/`55f` 链带红） |
| `M72` `guardrails --accept` 的 fingerprint 回裸取 | `55e` | ✅ `rc=1`（+`55f` 链带红） |
| `M73` `reflection_quality` 回裸取 | `55f`（规则 A） | ✅ 精确点名 `common.py:57 (text or '').strip()` |
| `M74` `_tokenize_cached` 回裸取 | `55f`（规则 A） | ✅ `common.py:203 (text or '').lower()` |
| `M75` `safe_package_name` 回 `(name or "")` | `55f`（规则 A） | ✅ `common.py:1353 (name or '').strip()` |
| `M76` `reverse_lock` 回裸取 | `55f`（规则 A） | ✅ `self_review.py:671 (reverse_lock or '').strip()` |
| `M79` `_find_duplicate` 对 `message` 用裸下标 | `55a`（`missing-fields` 现场） | ✅ 精确点名 `log`（见下方「诚实记账 ②」） |
| `M78` **测试侧**：全字段脏现场的 `id` 改成非目标值 | `55c` | ✅ `id='not_e55' named=[resolve/delete 用 e55]` |

**还原后四个文件 md5 逐字节回基线** ✅""",
    "mut table")


# ---- 诚实记账：新增两条 ----
rep("""> 教训：**新写的扫描器/元守卫，必须先用一次注入证明它会红**，再相信它的绿。""",
    """> 教训：**新写的扫描器/元守卫，必须先用一次注入证明它会红**，再相信它的绿。

**② 变异的爆炸半径必须**有界**——初版 `M77` 是错的变异（诚实记账）**

`55a` 的第一版变异是「**去掉 `read_records` 的非对象行过滤**」，它本应点亮 `55a`（`json-array` 现场）。
它**确实**让 5 个命令崩了 —— 但**套件两次在断言中途抛异常、整个中断**（连汇总行都不打印），
那次变异的读数**完全不可用**：

| 中断点 | 原因 |
|---|---|
| 第一次：`run_all.py:3555` | `any(r.get("id") ... for r in _after30)` —— 列表里出现了**非 dict** |
| 第二次：`run_all.py:5277` | `[l for l in _f ...]` —— 套件**自身的夹具机制**读到非 UTF-8 字节 |

根因不是产品，而是**我选错了变异**：`read_records` 是**单一读出口**，
动它等于同时动了所有命令 + 套件自己的夹具 —— **爆炸半径无界**。
> 与 v1.9.5 的 `M36`、v1.9.8 的 `M56` 同源：**变异必须只破坏它那一点**；
> 一个让套件「中断」的变异，得到的是**一场中断，不是证据**。

**处置**：
1. 换成外科式的 `M79`（`_find_duplicate` 里对 `message` 用裸下标）——
   它只在 `log` 且记录缺 `message` 时崩，**恰好命中 `55a` 的 `missing-fields` 现场**，
   其余路径完全不受影响（定向测试：正常现场下 `log` 仍 `ok:true`）。
2. **顺带修掉套件自身那 2 处弱点**（`3555` / `3701` 对读出口元素裸调 `.get()`）——
   这是**真弱点**，不是为迁就变异：**套件必须能「报告」失败，而不是「中断」**。
   一个会中断的套件，会让**所有**「破坏读出口」类变异的读数失效。""",
    "accounting 2")

open(P, "w", encoding="utf-8", newline="").write(s)
print("CHANGELOG 变异表与记账已更新")
