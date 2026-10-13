import os

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
P = os.path.join(ROOT, "auto-error-recovery", "CHANGELOG.md")
s = open(P, encoding="utf-8", newline="").read()

OLD = """| 变异 | 期望转红 | 实测 |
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
"""

NEW = """| 变异 | 期望转红 | 实测 |
|---|---|---|
| `M62` `--limit` 回两种出口 | `54c` | ✅ `neg: rc=0 None \\| abc: rc=2 usage_error`（**+`16u`/`54d` 链带红**） |
| `M63` error_logger `--timeout` 回 `type=int` | `54e` | ✅ `error_logger rc=0 type=None`（**+`54d`**） |
| `M64` aer_wrap `--timeout` 回 `type=int` | `54e` | ✅ `aer_wrap rc=127 type=None`（**+`54d`**） |
| `M65` `archive.archived_total` 回原始行数 | `54f` | ✅ `clean arc/stats=2/2 dirty arc/stats=2/-1` —— **只点亮 `54f` 一把** |
| `M66` `verify` 的 `cwd` 回裸取 | `54a` | ✅ 读数**精确指出字段**：`bad=["verify cwd=['dirty']"]` |
| `M67` `resolve` 的 `suggested_kb_ids` 回裸取 | `54a` | ✅ 读数精确：`bad=['resolve suggested_kb_ids=123']` |
| `M68` `kb_outcome` 回真值语义 | `54g` | ✅ `dirty=(1, 1) bool=(1, 0)`（**两侧对照**，正是缺陷 ⑤ 的表） |
| `M69` 指纹短语表回裸 `denied` | `54h` | ✅ 3 条互不相关的消息**全部**塌缩成 `code_error:denied` |
| `M70` `make_record` 去掉固定键 | `54b` | ✅ `derived(17)` —— 少了 `fingerprint` |

**还原后四个文件 md5 逐字节回基线** ✅
（`common.py` `961fd1000f70ddae15201b8baf42ef54` / `error_logger.py` `4ab25c305ee55acbebc3ad8ecefd9594` /
`aer_wrap.py` `e9ad31435470a3df139021e28f1cce57` / `run_all.py` `5d203b718be579289833cf2e4f50b783`）。

> **`M70` 没有链带红 `8b`** —— 原以为会（去掉 `make_record` 的 fingerprint 固定键，
> 指纹断言似乎该红）。实测 `8b` 仍绿：因为 `cmd_log` 是**显式**把
> `fingerprint=_fingerprint(...)` 作为 extra 传入的，`rec.update(extra)` 照样把它写进记录。
> **这恰好从反面印证了本轮的元发现**：`make_record` 的固定键与**调用方 extra 键**
> 是两个来源，任何只盯其中一个的清单都会漏 —— 断言如此，探针亦如此。
> `54b` 因此把两者**分开检查**（推导 ∪ 硬写），而不是混成一个集合。
"""

assert s.count(OLD) == 1, "mut table anchor = %d" % s.count(OLD)
s = s.replace(OLD, NEW, 1)
open(P, "w", encoding="utf-8", newline="").write(s)
print("CHANGELOG 变异表已填")
