#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一次性：压缩 MEMORY.md（去掉与新增审计史表重复的旧段）。"""
import os

p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "MEMORY.md")
s = open(p, encoding="utf-8", newline="").read()
before = len(s.encode("utf-8"))

# 1) 删掉旧的「审计历史」段（内容已被新的审计史表覆盖，且旧段更长）
a = s.index("## 审计历史（两轮，报告在 `_non_release/`，不入交付包）")
b = s.index("## 全项目逐行审计史（三轮）")
s = s[:a] + s[b:]

# 2) 压缩 qoder 段的「已收敛 / 维持不变」
a = s.index("### 已收敛 / 维持不变")
b = s.index("### 其它可借鉴（未落地）")
s = s[:a] + (
    "### 已收敛 / 维持不变\n"
    "非 UTF-8 导入源：**已收敛**（对方 v1.7.1 采纳我方口径，我们 v1.8.0 落地）✅\n"
    "打包脚本**常驻**、`.workbuddy-ai/` 是**项目资产**（不 gitignore）。**均维持我们。**\n\n"
) + s[b:]

# 3) 压缩 qoder 段的「已借鉴落地」（已全部完成，只留结论）
a = s.index("### 已借鉴落地")
b = s.index("### 与约定的冲突（裁决）")
s = s[:a] + (
    "### 已借鉴落地（全部完成）\n"
    "变异电池 + 五种变异维度 + `sibling_scan --mode ast` + 「文档口径必须有可执行兑现」\n"
    "→ 分别落在 `verification-discipline` v1.1.x 与 v1.9.0 的并发压测装置上。\n\n"
) + s[b:]

open(p, "w", encoding="utf-8", newline="").write(s)
after = len(s.encode("utf-8"))
print("MEMORY.md: %d -> %d bytes (-%d)" % (before, after, before - after))
