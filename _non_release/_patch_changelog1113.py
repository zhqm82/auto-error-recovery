# -*- coding: utf-8 -*-
"""v1.11.3：CHANGELOG 索引行 + 新小节。"""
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

OLD_IDX = "| [v1.11.2](#v1112) | 597 → **597**"
NEW_IDX = (
    "| [v1.11.3](#v1113) | **597**（未新增断言） | **修掉一处连续 8 轮被巡检报出却无人修的版本漂移**：5 个脚本「注」段写死 `包版本为 1.9.10`（实为 1.11.x）。根因是双层失明：`58a` 只取**首个**匹配（首行），`_bump.py` 的规则只在「已等于当前版本」时才命中 → 自我锁定。修法：注段改**版本无关** + `58a` 扩展覆盖「包版本为 X」（借鉴 qoder 218） |\n"
    "| [v1.11.2](#v1112) | 597 → **597**")
s = sub(s, OLD_IDX, NEW_IDX, "changelog index row")

OLD_SEC = "## v1.11.2 〔正式版〕"
NEW_SEC = '''## v1.11.3 〔正式版〕

**修掉一处连续 8 轮被巡检报出、却无人修的版本漂移。基线 597 不变（改的是表述与判据覆盖）。**

### 问题：5 个脚本的「注」段写死 `包版本为 1.9.10`
`auto_fix` / `error_analyzer` / `error_logger` / `knowledge_base` / `self_review` 的 docstring
里各有一段「注」，写着 `包版本为 1.9.10`（`error_logger` 措辞为「与包版本 1.9.10 不对应」）——
而包版本早已 `1.11.x`。**每周健康巡检连续 8 轮报出该异常，但巡检是只读的，无人修。**

**为什么长期没被抓住（两层失明）**：
1. `58a`（版本一致性元断言）只取每文件的**首个**匹配（首行 `auto-error-recovery X · `），
   第二处「包版本为 X」完全不在覆盖内；
2. `_bump.py` 其实**有**这条规则，但它写的是 `"包版本为 %s，" % fv` 且 `expect=None` ——
   只在「文本已等于当前版本」时才命中。一旦某次升版漏改，它就**自我锁定**、永远追不上。

### 修法（借鉴下游 qoder 的断言 218）
- **把 5 处「注」段改成版本无关表述**（「包版本以本文件首行的标注为准」）——去掉硬编码版本，
  与 v1.10.2 处理其他版本载体的做法一致；
- **扩展 `58a`**：脚本侧除首行外，再扫 `包版本为 X` / `与包版本 X 不对应` 两种形态，
  任一与 SSOT 不符即转红（正则形态取自 qoder 218：`auto-error-recovery\\s+(X)|包版本为\\s+(X)`）；
- **删除 `_bump.py` 里那两条已失效的「包版本」规则**（自我锁定的那对），并注明原因。

### 验证
- 套件 597/597；
- **反向证明**：在 `auto_fix.py` 注段塞回 `包版本为 1.9.10` → `58a` 转红；还原后 md5 逐字节一致。

## v1.11.2 〔正式版〕'''
s = sub(s, OLD_SEC, NEW_SEC, "changelog section")
write(P, s)
print("✓ CHANGELOG.md：v1.11.3 索引行 + 新小节")
