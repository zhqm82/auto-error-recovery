# -*- coding: utf-8 -*-
"""v1.10.3：CHANGELOG 索引行 + 新小节（纯重构，基线不变）。"""
import io
import os

P = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                 "auto-error-recovery", "CHANGELOG.md")


def read(p):
    with io.open(p, encoding="utf-8", newline="") as f:
        raw = f.read()
    assert "\r\n" not in raw, "CHANGELOG.md 应为 LF"
    return raw


def write(p, s):
    with io.open(p, "w", encoding="utf-8", newline="") as f:
        f.write(s)


def sub(s, old, new, label, count=1):
    n = s.count(old)
    assert n == count, "[%s] 锚点命中 %d，期望 %d" % (label, n, count)
    return s.replace(old, new, count)


s = read(P)

# ---- 索引行 ----
OLD_IDX = "| [v1.10.2](#v1102) | 494 → **495**（v1.10.2 新增 1 项） |"
NEW_IDX = (
    "| [v1.10.3](#v1103) | **495**（未新增断言） | **纯重构（行为零变更）**：7 处重复的「`sys.path` 去重守卫 + 懒导入」收敛为 `common.sibling_module` 单一出口；3 处相同的「读全部 + `--since` 过滤」收敛为 `error_logger._records_since`；三个 CLI 的 `main()` 分派链（13/10/9 条 `if/elif`）改为单张登记表；清除 5 处死导入 |\n"
    "| [v1.10.2](#v1102) | 494 → **495**（v1.10.2 新增 1 项） |")
s = sub(s, OLD_IDX, NEW_IDX, "changelog index row")

# ---- 新小节 ----
OLD_SEC = "## v1.10.2 〔正式版〕"
NEW_SEC = '''## v1.10.3 〔正式版〕

**纯重构：行为零变更。基线 495 → 495（未新增断言）。**

### 动机
代码经 4 轮逐行审计 + 多轮「口径集中」后已高度收敛，但仍有**三处形态级重复**存活下来 ——
它们不产生缺陷，故不被缺陷驱动的判据捕获，却持续放大维护成本：

| 重复形态 | 处数 | 收敛去向 |
|---|---|---|
| `sys.path` 去重插入 + 懒导入兄弟模块 | **7**（`error_logger` 3 / `self_review` 4） | `common.sibling_module(name)` |
| 「读全部记录 + `--since` 过滤」 | **3**（`query` / `stats` / `metrics`） | `error_logger._records_since(since)` |
| CLI `main()` 的 `if/elif` 分派链 | **32 条分支**（13 / 10 / 9） | 三张 `_handlers` 登记表 |

另清除 **5 处死导入**（AST 实测：`error_logger` / `knowledge_base` / `self_review` 的 `argparse`、
`knowledge_base.datetime_fromiso`、`self_review.error_log_path`）。

⚠️ **刻意保留** `knowledge_base.tokenize` / `_tokenize_cached` —— 套件断言 `20a` 以
`_kb20.tokenize.__module__ == "common"` 直接依赖它，属**重导出**而非冗余；删掉会让「分词族单一出口」
这条结构锁失去锚点。

### 为什么「重复 7 处」值得单独修
`sys.path` 去重插入这条纪律此前**只写在注释里**，7 份实现各自维护；新增第 8 处时极易退回裸
`insert`（长驻进程里 `sys.path` 无界膨胀）。这正是本仓库头号缺陷类「同一语义两处实现」
（已复发 9 次）的**形态来源**。

### 验证（三重，全部实跑）
1. **差分装置**：同一夹具下，原版与重构版跑 **41 条 CLI**（含写命令 `log` / `resolve` / `add` /
   `mark-stale`），归一化随机 id / 时间戳 / 临时路径后**逐字节一致 41/41**。
2. **契约锁套件**：**495/495 全绿**（346 次子进程调用）。
3. **反向证明（3 处注入，均转红且 md5 无损还原）**：
   - `M-A1` 拆掉 `_records_since` 的过滤 → 差分 `--since` 子集 **0/2 一致**（转红）；
   - `M-A2` `sibling_module` 退回裸 `insert` → **进程内判据**报 `BEFORE=1 AFTER=3`（转红）；
   - `M-B1` 登记表漏掉 `stats` → 差分 `el stats` **0/1 一致**（转红）。

⭐ **本轮实证的方法论**：`M-A2` 说明 **「去重插入」在 CLI 下不可观测**（每次调用都是新进程，
插一次与插两次无差别）—— 差分装置对它**必然不敏感**。若只做差分，这条纪律就是**零覆盖**。
故为它单独写了**进程内判据**。**「装置没报错」不等于「覆盖了」。**

### 影响
- **行为**：零变更（三重验证）。
- **性能**：中性偏好 —— 分派表把 O(n) 的 `if/elif` 串行比较换成 O(1) 字典查找（n≤13，
  实测差异在噪声内）；`sibling_module` 与内联版同为一次 `import`，无额外开销。
- **可维护性**：重复形态 **7→1**、**3→1**、**32 条分支→3 张表**；新增子命令只登记一处，
  不会再出现「加了 subparser 却漏写 `elif`」的静默落空。

## v1.10.2 〔正式版〕'''
s = sub(s, OLD_SEC, NEW_SEC, "changelog section")
write(P, s)
print("✓ CHANGELOG.md：v1.10.3 索引行 + 新小节")
