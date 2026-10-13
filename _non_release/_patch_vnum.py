# -*- coding: utf-8 -*-
"""版本号梳理：把 6 处「现状表述」的硬编码 `1.0.0` 改为**抗漂移**写法。

分类：
  · 5 处改成**版本无关**表述（历史锚点「自 1.0.0 起」或「一律与其一致」）——不会再漂；
  · 1 处（RELEASE.md 的「版本号」表格单元）**必须显示当前版本** → 更新为 1.10.1，
    并在 `_bump.py` 里补一条规则让它今后自动同步。
"""
import io

FILES = {
    "auto-error-recovery/SKILL.md": True,      # CRLF
    "auto-error-recovery/RELEASE.md": True,    # CRLF
    "auto-error-recovery/CHANGELOG.md": False,  # LF
}

EDITS = {
    "auto-error-recovery/SKILL.md": [
        ("# 上架说明",
         "> **上架说明**：本技能 `1.0.0` 为正式发布版，可直接上架技能市场。",
         "> **上架说明**：本技能**自 `1.0.0` 起为正式发布版**，可直接上架技能市场。"),
    ],
    "auto-error-recovery/RELEASE.md": [
        ("# 版本号单元",
         "| **版本号** | `1.0.0`（正式发布版） |",
         "| **版本号** | `1.10.1`（正式发布版） |"),
        ("# 版本号规范",
         "> **版本号规范（唯一定义源）**：本技能版本号统一使用三段式语义化格式 **`1.0.0`**\n"
         "> （major.minor.patch）。版本号以 `SKILL.md` frontmatter 的 `version` 字段为**唯一定义源（SSOT）**，\n"
         "> 本文件其余处、`CHANGELOG.md`、`references/version_notes.md` 与各脚本 docstring 的版本号\n"
         "> **一律为 `1.0.0` 且必须与其一致**。",
         "> **版本号规范（唯一定义源）**：本技能版本号统一使用三段式语义化格式（major.minor.patch）。\n"
         "> 版本号以 `SKILL.md` frontmatter 的 `version` 字段为**唯一定义源（SSOT）**，\n"
         "> 本文件其余处、`CHANGELOG.md`、`references/version_notes.md` 与各脚本 docstring 的版本号\n"
         "> **一律与其一致**（当前版本见本文件顶部版本声明）。"),
        ("# 版本状态总览",
         "| **正式发布版** | **`1.0.0`** | ✅ 可上架 | 生产可用 |",
         "| **正式发布版** | **`1.0.0` 起**（`1.x` 序列） | ✅ 可上架 | 生产可用 |"),
    ],
    "auto-error-recovery/CHANGELOG.md": [
        ("# 版本状态说明",
         "> | **正式发布版** | **`1.0.0`** | ✅ 可上架 | 生产可用，直接上架技能市场 |",
         "> | **正式发布版** | **`1.0.0` 起**（`1.x` 序列） | ✅ 可上架 | 生产可用，直接上架技能市场 |"),
        ("# 版本号规范",
         "> **版本号规范（唯一定义源）**：本技能版本号统一使用三段式语义化格式 **`1.0.0`**\n"
         "> （major.minor.patch）。版本号以 `SKILL.md` frontmatter 的 `version` 字段为**唯一定义源（SSOT）**，\n"
         "> 本文档其余处、`RELEASE.md`、`references/version_notes.md` 与各脚本 docstring 的版本号\n"
         "> **一律为 `1.0.0` 且必须与其一致**。历史测试版版本号（`1.9.x` 等）保持原样，仅用于追溯演进。",
         "> **版本号规范（唯一定义源）**：本技能版本号统一使用三段式语义化格式（major.minor.patch）。\n"
         "> 版本号以 `SKILL.md` frontmatter 的 `version` 字段为**唯一定义源（SSOT）**，\n"
         "> 本文档其余处、`RELEASE.md`、`references/version_notes.md` 与各脚本 docstring 的版本号\n"
         "> **一律与其一致**（当前版本见 `SKILL.md` frontmatter）。历史测试版版本号（`1.9.x` 等）保持原样，仅用于追溯演进。"),
    ],
}

for rel, edits in EDITS.items():
    with io.open(rel, "rb") as f:
        raw = f.read()
    crlf = raw.count(b"\r\n") > 0 and (raw.count(b"\n") - raw.count(b"\r\n")) == 0
    assert crlf == FILES[rel], "%s 行尾与预期不符" % rel
    s = raw.decode("utf-8").replace("\r\n", "\n")
    b0 = len(s)
    for label, old, new in edits:
        n = s.count(old)
        assert n == 1, "[%s %s] 命中 %d（应 1）" % (rel, label, n)
        s = s.replace(old, new, 1)
    out = s.replace("\n", "\r\n") if crlf else s
    with open(rel, "wb") as f:
        f.write(out.encode("utf-8"))
    print("  %-42s %d -> %d (%+d)" % (rel, b0, len(s), len(s) - b0))

print("✅ 6 处版本位已梳理")
