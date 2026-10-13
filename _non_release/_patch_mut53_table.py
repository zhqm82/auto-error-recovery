import os

P = os.path.join("auto-error-recovery", "CHANGELOG.md")
raw = open(P, "rb").read().decode("utf-8")
crlf = raw.count("\r\n") > 0
s = raw.replace("\r\n", "\n")

OLD = """| 变异 | 预期转红 | 实测 |
|---|---|---|
| `M55` 去掉 `LockTimeout` 兜底 | `53b` | 见 `_non_release/_mut53_results.txt` |
| `M56` 无条件报 `lock_timeout` | `53c` | 同上 |
| `M57` 恢复 `getattr(...) or 30` | `53a` / `45e` | 同上 |
| `M58` `kept` 漏算 unreadable | `53d` | 同上 |
| `M59` `kept` 不减已删 | `53e` | 同上 |
| `M60` `--keep` 回 `type=int` | `53f` | 同上 |
| `M61` `_kb_summary` 零样本回 0.0 | `53g` | 同上 |
"""

NEW = """| 变异 | 预期转红 | 实测 |
|---|---|---|
| `M55` 去掉 `LockTimeout` 兜底 | `53b` | ✅ `rc=1 type=None stdout=0B`（精确复现裸栈） |
| `M56` 无条件报 `lock_timeout` | `53c` | ✅ `rc=2 ok=False type=lock_timeout`（**+`53a` 链带红**） |
| `M57` 恢复 `getattr(...) or 30` | `53a` / `45e` | ✅ 两者全红：`period_days=30 (want 0)` + 元守卫点名 `self_review.py:740` |
| `M58` `kept` 漏算 unreadable | `53d` | ✅ `kept=2 on_disk=3`（差值恰为那 1 个不可读项） |
| `M59` `kept` 不减已删 | `53e` | ✅ `kept=5 removed=3 (want 3)`（**+`53d` 链带红**） |
| `M60` `--keep` 回 `type=int` | `53f` | ✅ `rc=0 type=None`（负数被静默放行） |
| `M61` `_kb_summary` 零样本回 0.0 | `53g` | ✅ **精确只点亮 `53g`**，读数直接指出越界的那一处：`top=None stats=None kb_summary=0.0` |

**还原后两文件 md5 逐字节回基线** ✅（`self_review.py` = `358512ed465c2d9c91f95597e801eec2`）。

> `M61` 的读数是本轮**最干净**的一条：三处口径中前两处都是 `None`，
> 只有被变异改过的 `kb_summary=0.0` —— **判据能直接说出「是哪一个出口不一致」**，
> 而不是只报「三处不一致」。这正是「交叉一致性锁」应有的粒度。
"""

assert s.count(OLD) == 1, "mut table anchor = %d" % s.count(OLD)
s = s.replace(OLD, NEW, 1)
open(P, "wb").write((s.replace("\n", "\r\n") if crlf else s).encode("utf-8"))
print("CHANGELOG 变异表已填（crlf=%s）" % crlf)
