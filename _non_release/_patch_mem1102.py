# -*- coding: utf-8 -*-
"""MEMORY.md：升到 v1.10.2 / 495 + 版本载体纪律（LF）。"""
import io

P = ".workbuddy-ai/memory/MEMORY.md"
with io.open(P, "r", encoding="utf-8", newline="") as f:
    s = f.read()
assert "\r\n" not in s
before = len(s.encode("utf-8"))


def rep(old, new, label, expect=1):
    global s
    n = s.count(old)
    assert n == expect, "[%s] 命中 %d（应 %d）" % (label, n, expect)
    s = s.replace(old, new, 1)


rep("- **当前版本 `1.10.1`**", "- **当前版本 `1.10.2`**", "version")
rep("2. **断言套件基线 494/494**", "2. **断言套件基线 495/495**", "baseline")
rep("｜ `56a`–`56g` ｜ `57a`–`57d`", "｜ `56a`–`56g` ｜ `57a`–`57d` ｜ `58a`", "families")
rep("`〔正式版〕`（`1.0.0` → 现 `1.10.1`，SemVer）", "`〔正式版〕`（`1.0.0` → 现 `1.10.2`，SemVer）", "lines")

rep("**当前产物**：`auto-error-recovery.zip`（14 条目 / 195352 B / MD5 `8ed33d9100c0de9c635a4a63dda5abb9` / `1.10.1`）。"
    "确定性构建（固定时间戳）。dist：`dist/auto-error-recovery-1.10.1.zip`（20 文件 / sha256 `3e202a6d1e83e7a3`）。",
    "**当前产物**：`auto-error-recovery.zip`（14 条目 / 195429 B / MD5 `a1d1d34a369e38cebc6ed5b129a3df39` / `1.10.2`）。"
    "确定性构建（固定时间戳）。dist：`dist/auto-error-recovery-1.10.2.zip`（20 文件 / sha256 `b8c61dccc01dc45a`）。",
    "artifact")

rep("剩余 **仅 L-1 跨平台实测**（环境受限：本机 Windows only）。",
    "剩余 **仅 L-1 跨平台实测**（环境受限：本机 Windows only）。\n"
    "**v1.10.2 版本号梳理**：6 处「现状表述」去硬编码 + `_bump.py` 补版本号单元规则 + 版本一致性元断言 `58a`。",
    "progress")

rep("→ `1.10.1` A-2 **BOM 读路径单一出口 + 报告点名去重**。断言轨迹：`276 → … → 469 → 477 → 483 → 490 → 494`。",
    "→ `1.10.1` A-2 **BOM 读路径单一出口 + 报告点名去重** → `1.10.2` **版本号梳理 + 版本一致性元断言**。"
    "断言轨迹：`276 → … → 477 → 483 → 490 → 494 → 495`。",
    "trajectory")

# 设计纪律：新增「版本载体必须全覆盖」
rep("- ⚠️ **批量文本替换必须带「净变化上下界」自检**（v1.10.0）：",
    "- ⚠️ **「版本载体」必须全覆盖于 `_bump.py`，否则静默漂移**（v1.10.2 版本号梳理）：\n"
    "  6 处描述**当前版本**的表述硬编码着 `1.0.0` 而当前早已 `1.10.x`（`RELEASE.md` 顶部声明 1.10.1、\n"
    "  技能信息表却写 1.0.0 —— **同文件自相矛盾**），漂移了 10 个版本无人发现。\n"
    "  根因：`_bump.py` 的锚点集**不含**这些位置，且套件**没有任何版本一致性判据**。\n"
    "  → 修法：能**版本无关**的就改版本无关表述（「自 `1.0.0` 起」/「一律与其一致」）；\n"
    "  必须显示当前版本的补进 `_bump.py`；并加**元断言 `58a`**（11 个载体 ≠ SSOT 即转红）。\n"
    "  ⚠️ **改 `SKILL.md` 必须升版**（市场侧靠版本号识别更新）。\n"
    "- ⚠️ **批量文本替换必须带「净变化上下界」自检**（v1.10.0）：",
    "version-carriers")

with io.open(P, "w", encoding="utf-8", newline="") as f:
    f.write(s)
after = len(s.encode("utf-8"))
print("MEMORY.md: %d -> %d (%+d)" % (before, after, after - before))
