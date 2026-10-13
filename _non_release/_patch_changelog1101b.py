# -*- coding: utf-8 -*-
"""CHANGELOG v1.10.1 段：补「M89 初版读数无效」的自我修正记账（LF）。"""
import io

P = "auto-error-recovery/CHANGELOG.md"
with io.open(P, "r", encoding="utf-8", newline="") as f:
    s = f.read()
assert "\r\n" not in s
before = len(s.encode("utf-8"))

ANCHOR = ("| `M91` 在**未被行为覆盖**的文件里塞一处裸 `utf-8` decode | "
          "**只有** `57d`（证明元守卫独立有效） |\n"
          "\n"
          "**还原后五文件 md5 逐字节回基线** ✅\n")
NEW = ("| `M91` 在**未被行为覆盖**的文件里塞一处裸 `utf-8` decode | "
       "**只有** `57d`（证明元守卫独立有效） |\n"
       "\n"
       "**还原后五文件 md5 逐字节回基线** ✅\n"
       "\n"
       "> ⚠️ **一处自我修正（诚实记账）**：本断言块**初版**在 57a 之后直接 "
       "`os.remove(knowledge_base.json)` ——\n"
       "> 而 `M89` 会让 `load_kb` 把该文件**改名成 `.corrupt`**，于是 `os.remove` 抛 "
       "`FileNotFoundError`、\n"
       "> **套件整个中断**（连汇总行都不打印），M89 的读数完全不可用。\n"
       "> → 改为**每条断言用独立数据目录** + 容错清理后，M89 才给出有效读数（`57a`+`57d`）。\n"
       "> **又一次印证 v1.9.10 的教训：套件必须能「报告」失败，而不是「中断」。**\n")

n = s.count(ANCHOR)
assert n == 1, "锚点命中 %d（应 1）" % n
s = s.replace(ANCHOR, NEW, 1)

with io.open(P, "w", encoding="utf-8", newline="") as f:
    f.write(s)
after = len(s.encode("utf-8"))
print("CHANGELOG: %d -> %d (%+d)" % (before, after, after - before))
assert 0 < after - before < 1200
print("✅ 自我修正记账已写入")
