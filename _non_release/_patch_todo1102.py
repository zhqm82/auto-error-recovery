# -*- coding: utf-8 -*-
"""路线图：头部状态升到 1.10.2/495 + 已完成表补 1.10.1/1.10.2 两行（LF）。"""
import io

P = "_non_release/TODO_ROADMAP_2026-10-08.md"
with io.open(P, "r", encoding="utf-8", newline="") as f:
    s = f.read()
assert "\r\n" not in s
before = len(s.encode("utf-8"))


def rep(old, new, label, expect=1):
    global s
    n = s.count(old)
    assert n == expect, "[%s] 命中 %d（应 %d）" % (label, n, expect)
    s = s.replace(old, new, 1)


rep("> **当前状态**：版本 `1.10.0` ｜ 断言基线 **490/490** ｜ 交付包 **20 文件** ｜ 合规 **25/25**\n"
    "> ｜ 零第三方依赖 ｜ 市场包 `194366 B` / MD5 `e8e11b2a1fb27ecd8bfd5af659e20fc1`",
    "> **当前状态**：版本 `1.10.2` ｜ 断言基线 **495/495** ｜ 交付包 **20 文件** ｜ 合规 **25/25**\n"
    "> ｜ 零第三方依赖 ｜ 市场包 `195429 B` / MD5 `a1d1d34a369e38cebc6ed5b129a3df39`",
    "header")

ROW_1100 = ("| **`1.10.0`** | **P3-1 新增 `reclaim` 命令**（留证家族的**回收出口**）")
i = s.find(ROW_1100)
assert i > 0, "1.10.0 行锚点未命中"
NEW_ROWS = ("| **`1.10.2`** | **版本号梳理**：6 处「现状表述」硬编码 `1.0.0`（`RELEASE.md` 同文件自相矛盾）→ "
            "5 处改版本无关表述 + 1 处补进 `_bump.py` + 版本一致性元断言 `58a` |\n"
            "| **`1.10.1`** | **A-2：A-1 派生的两条真缺陷** —— BOM 使读路径失明（`utf-8` 不剥 BOM → "
            "知识库整库不可见 / 日志首行被隔离）→ 单一出口 `FILE_TEXT_ENCODING`；md 报告点名重复 → 二者取一 |\n")
s = s[:i] + NEW_ROWS + s[i:]

with io.open(P, "w", encoding="utf-8", newline="") as f:
    f.write(s)
after = len(s.encode("utf-8"))
print("TODO_ROADMAP: %d -> %d (%+d)" % (before, after, after - before))
assert 0 < after - before < 2000
print("✅ 路线图头部与已完成表已更新")
