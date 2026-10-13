# -*- coding: utf-8 -*-
"""v1.10.4：CHANGELOG 索引行 + 新小节。"""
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

OLD_IDX = "| [v1.10.3](#v1103) | **495**（未新增断言） |"
NEW_IDX = (
    "| [v1.10.4](#v1104) | 495 → **496**（v1.10.4 新增 1 项） | **给新出口配锁**：`59a` 元守卫 —— 全库**函数内**裸 `sys.path.insert` 须走 `common.sibling_module`（v1.10.3 收敛的 7 处样板，此前纪律**只写在注释里**）；含防「半装饰性断言」的正向命中要求；附带修 3 处 E303 3 连空行 |\n"
    "| [v1.10.3](#v1103) | **495**（未新增断言） |")
s = sub(s, OLD_IDX, NEW_IDX, "changelog index row")

OLD_SEC = "## v1.10.3 〔正式版〕"
NEW_SEC = '''## v1.10.4 〔正式版〕

**给新出口配锁 + 工程化加固。基线 495 → 496（新增 1 项断言）。**

### 为什么加这一项
v1.10.3 把 **7 处**「`sys.path` 去重插入 + 懒导入兄弟模块」收敛为 `common.sibling_module`，
但**这条纪律此前只写在注释里**（7 份实现各自维护）—— 新增第 8 处时极易退回裸 `insert`
（长驻进程里 `sys.path` 无界膨胀）。本仓库「同一语义两处实现」已复发 **9 次**，
故给新出口**配锁**，而不是再写一段注释。

### `59a`：函数内裸 `sys.path.insert` 元守卫
AST 判定（**不扫文本** —— 注释里的历史说明不该被判违规）：
- **模块级** → 放行。脚本顶部那段守卫**必须**在 `import common` **之前**执行
  （`common` 还不一定在 `sys.path` 上），鸡生蛋，无法用 `sibling_module` 替代；
- **函数内** → 只允许 `common.py` 的 `sibling_module`。

⚠️ **防「半装饰性断言」**：若 AST 匹配式写错（例如恒不命中），`_bad59a` 恒为空、本条恒绿
（本仓库 `inner.op is ast.Or` 就犯过这个错 —— 实例 `is` 类，恒为假）。故本条同时要求
**正向命中恰好 1 处**（就是 `sibling_module` 那一处）：匹配式一旦失效即转红。

### 附带：3 处 E303 修正
`common.py`（`as_bool` / `age_in_days` 之前）与 `error_logger.py`（fingerprint 正则注释之前）
各有 1 处 **3 连空行**（PEP8 E303）—— **原已存在**，非 v1.10.3 引入，本轮顺手修正。

### 验证
- 套件 **496/496** 全绿；
- `59a` **反向证明**：在 `self_review._custom_rules_module` 内塞回第 8 处裸 `insert`
  → `FAIL 59a … self_review.py:603 in _custom_rules_module()` 转红；还原后 md5 逐字节一致；
- 差分装置（基线 `1.10.2`）：**41/41 一致** —— 行为零变更。

## v1.10.3 〔正式版〕'''
s = sub(s, OLD_SEC, NEW_SEC, "changelog section")
write(P, s)
print("✓ CHANGELOG.md：v1.10.4 索引行 + 新小节")
