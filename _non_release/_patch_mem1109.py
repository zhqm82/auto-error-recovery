# -*- coding: utf-8 -*-
"""把「外部工具 v1.10.5–v1.10.9 修复 + 本轮泄漏修复」写进 MEMORY.md。"""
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

s = sub(s, "- **当前版本 `1.10.4`**（SSOT = `SKILL.md` frontmatter `version`，SemVer 三段式）；断言基线 **496/496**。",
        "- **当前版本 `1.10.9`**（SSOT = `SKILL.md` frontmatter `version`，SemVer 三段式）；断言基线 **577/577**。",
        "version")
s = sub(s, "2. **断言套件 496/496**（`python test/run_all.py`）必须全绿。",
        "2. **断言套件 577/577**（`python test/run_all.py`）必须全绿。", "baseline")

s = sub(s, "**当前产物**：`auto-error-recovery.zip`（14 条目 / 196360 B / MD5 `f2eb568c5efe616bf87d6ecd3f68abc3` / `1.10.4`）。dist：`dist/auto-error-recovery-1.10.4.zip`（20 文件 / sha256 `87e1573f7b386596`）。",
        "**当前产物**：`auto-error-recovery.zip`（14 条目 / 218751 B / MD5 `ab541902513fa9c6fc3cddb0da3ef1f0` / `1.10.9`）。dist：`dist/auto-error-recovery-1.10.9.zip`（20 文件 / sha256 `6169d893393b7ae6`）。",
        "artifacts")

OLD_P = "**同时完成 git 化**（首次提交 `a648369` + v1.10.4 提交 `87fb45e`）与**差分装置基线改造**（固定快照 → dist 发布包）。"
NEW_P = (OLD_P + "\n"
         "**v1.10.5–v1.10.9（2026-10-13 · 外部工具产出，已独立验证）**：外部工具对 v1.10.4 做了**逐行代码审查**\n"
         "（`_code_review_1.10.4.md`，81 条：P0×9 / P1×12 / P2×25 / P3×35），并实施 5 个版本的修复（基线 496 → **577**）。\n"
         "⭐ **核心修法**：安全护栏从「**枚举危险写法**」改为「**识别危险能力**」——\n"
         "`rm` 用前瞻断言任意顺序的递归选项、shell 名改**否定式**（`*sh` 结尾即拦）、内联开关前缀化、\n"
         "补 `-f`/`dd of=`/PowerShell `-EncodedCommand` 与 `Remove-Item -Recurse`。\n"
         "⭐ **本轮独立验证**（不采信自述）：套件 577/577；11 载体全 = 1.10.9；合规 25/25；\n"
         "护栏独立复现 `_non_release/_probe_guards.py` —— 12 种绕过全 BLOCKED、2 条对照仍 ALLOWED（无过度收紧）。\n"
         "⚠️ **本轮发现并修复的真缺陷**：新测试 `61r` 调 `auto_fix --analyze-json '{\"…file\":\"sub/x/y.txt\"}'`\n"
         "**未给 `--root`**，而套件 `run()` 未设 `cwd` → 子进程 cwd = 技能目录 → **每次跑套件都在交付包内建出 `sub/x/`**。\n"
         "判据盲区：`#23` 只查 `.pyc`、`_verify_zip.py` 查的是 zip —— 对**目录残留**均无感。\n"
         "→ 修法：`61r` 补 `--root <TMP>/af61r`；`#23` 扩展为**顶层条目白名单**（源目录顶层只许 8 项）。\n"
         "⚠️ **纪律**：凡**会落盘**的测试用例，必须把落点限定在 TMP 内 —— 与「同缺陷类只修一处 = 复发」同源。")
s = sub(s, OLD_P, NEW_P, "progress")

write(P, s)
print("✓ MEMORY.md 已更新到 v1.10.9")
