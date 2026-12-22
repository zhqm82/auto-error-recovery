# -*- coding: utf-8 -*-
"""把「工作目录固定」提为 MEMORY.md 的最高优先级硬约定，并更新过时的版本/路径。"""
import io
import os

P = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                 ".workbuddy-ai", "memory", "MEMORY.md")


def read(p):
    with io.open(p, encoding="utf-8", newline="") as f:
        raw = f.read()
    assert "\r\n" not in raw, "MEMORY.md 应为 LF"
    return raw


def write(p, s):
    with io.open(p, "w", encoding="utf-8", newline="") as f:
        f.write(s)


def sub(s, old, new, label, count=1):
    n = s.count(old)
    assert n == count, "[%s] 锚点命中 %d，期望 %d" % (label, n, count)
    return s.replace(old, new, count)


s = read(P)

# 1) 把「工作目录」提为顶部硬约定，并删掉原位置那段（避免两处重复）
OLD_TOP = """> 只留**跨会话有价值**的内容；逐轮细节见 `.workbuddy-ai/memory/YYYY-MM-DD.md` 与 `CHANGELOG.md`（唯一权威）。

## 项目定位"""
NEW_TOP = """> 只留**跨会话有价值**的内容；逐轮细节见 `.workbuddy-ai/memory/YYYY-MM-DD.md` 与 `CHANGELOG.md`（唯一权威）。

## ⛔ 工作目录（最高优先级 · 2026-12-22 用户再次明确「固定在记忆里」）
**所有工作必须在 `C:\\Users\\steven\\Desktop\\auto-error-recovery` 内完成**（2026-09-26 首次明确）。
- **例外 1（规定动作）**：完成后把工作目录**单向**同步到本地已安装技能；同步后 `diff -r --brief` 验证。
- **例外 2（用户批准）**：经用户指名的外部路径「**只读**分析」——仅读、禁写；结论只落盘在工作目录；收尾须验证被分析目录零改动（md5 + mtime + 文件数）并声明。

## 项目定位"""
s = sub(s, OLD_TOP, NEW_TOP, "top hard rule")

OLD_WD = """## 工作目录约定（2026-09-26 用户明确）
**工作目录 = `C:\\Users\\steven\\Desktop\\auto-error-recovery`**，所有工作必须在该目录内完成。
- **例外 1（规定动作）**：完成后把工作目录**单向**同步到本地已安装技能；同步后 `diff -r --brief` 验证。
- **例外 2（用户批准）**：经用户指名的外部路径「**只读**分析」——仅读、禁写；结论只落盘在工作目录；收尾须验证被分析目录零改动（md5 + mtime + 文件数）并声明。

"""
s = sub(s, OLD_WD, "", "remove duplicated wd section")

# 2) 版本 / 基线 / 安装路径
s = sub(s, "- **当前版本 `1.10.9`**（SSOT = `SKILL.md` frontmatter `version`，SemVer 三段式）；断言基线 **577/577**。",
        "- **当前版本 `1.11.3`**（SSOT = `SKILL.md` frontmatter `version`，SemVer 三段式）；断言基线 **597/597**。",
        "version")
s = sub(s, "- 镜像 `~/.workbuddy-ai/skills/auto-error-recovery/`，改动后必须 `diff -r --brief` = IDENTICAL。",
        "- 镜像：**现行 `~/.workbuddy/skills/auto-error-recovery/`**（2026-10-22 起；旧 `~/.workbuddy-ai/skills/` 已停更在 1.10.9）。\n"
        "  改动后必须 `diff -r --brief` = IDENTICAL。\n"
        "- 记忆目录：本文件在 `.workbuddy-ai/memory/`；另有 `.workbuddy/memory/`（**每周健康巡检**的日志，只读巡检、不改源）。",
        "mirror path")

write(P, s)
print("✓ MEMORY.md：工作目录提为顶部硬约定；版本/路径已更新")
