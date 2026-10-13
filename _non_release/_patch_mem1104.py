# -*- coding: utf-8 -*-
"""把 v1.10.4（59a 结构锁）+ git 化写进 MEMORY.md。"""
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

# 1) 版本 + 基线
s = sub(s, "- **当前版本 `1.10.3`**（SSOT = `SKILL.md` frontmatter `version`，SemVer 三段式）；断言基线 **495/495**。",
        "- **当前版本 `1.10.4`**（SSOT = `SKILL.md` frontmatter `version`，SemVer 三段式）；断言基线 **496/496**。",
        "version")
s = sub(s, "2. **断言套件 495/495**（`python test/run_all.py`）必须全绿。",
        "2. **断言套件 496/496**（`python test/run_all.py`）必须全绿。", "baseline")

# 2) 断言族速查表：补 59a
s = sub(s, "｜`57a–d`｜`58a`", "｜`57a–d`｜`58a`｜`59a`", "family")

# 3) 新增：git 化 + 差分装置基线（放进「工作流约定」之前）
OLD_WF = "## 工作流约定"
NEW_WF = """## 版本控制（2026-10-13 起 · git 化）
仓库根 `C:\\Users\\steven\\Desktop\\auto-error-recovery` 已是 git 仓库（首次提交 `a648369`）。
- ⚠️ **`.gitattributes` 设 `* -text` 是必须的**：本机全局 `core.autocrlf=true`，
  不加它 checkout 会把 LF 改成 CRLF，**破坏行尾硬约定**（`_verify_zip.py` 会校验）。
  另设仓库级 `core.autocrlf=false`。
- `.gitignore` 排除 `dist/`、`*.zip`、`__pycache__/`、`*.pyc`、`_refactor_bak/`；
  **刻意不排除 `.workbuddy-ai/`**（项目资产，用户裁决）。
- **回滚基准从此是 git**（此前靠手工 `cp -r` 快照 —— 一次 SIGTERM 就残留过注入）。

## 工作流约定"""
s = sub(s, OLD_WF, NEW_WF, "git section")

# 4) 产物
s = sub(s, "**当前产物**：`auto-error-recovery.zip`（14 条目 / 196276 B / MD5 `2b340c2aafa4bab65ebda1653f42e017` / `1.10.3`）。dist：`dist/auto-error-recovery-1.10.3.zip`（20 文件 / sha256 `965a4b218dfc71b8`）。",
        "**当前产物**：`auto-error-recovery.zip`（14 条目 / 196360 B / MD5 `f2eb568c5efe616bf87d6ecd3f68abc3` / `1.10.4`）。dist：`dist/auto-error-recovery-1.10.4.zip`（20 文件 / sha256 `87e1573f7b386596`）。",
        "artifacts")

# 5) 常驻工具：补 git + 差分装置
s = sub(s, "**常驻工具（项目根，不入包）**：`_pack_skill.py`、`_verify_zip.py`（**25 项**合规）、`_non_release/{_pack_dist,_bump}.py`。",
        "**常驻工具（项目根，不入包）**：`_pack_skill.py`、`_verify_zip.py`（**25 项**合规）、`_non_release/{_pack_dist,_bump}.py`。\n"
        "**验证装置**（`_non_release/`）：`_diff_check.py`（差分 —— 基线**自动取 dist 里低于当前版本的最高版本**，`--baseline <ver>` 可覆盖）、`_scan59a.py`（59a 原型）、`_refactor_revproof.py`、`_run_59a_proof.py`。",
        "tools")

# 6) 进度
s = sub(s, "⚠️ **待办（本轮列出、未做）**：给 `sibling_module` 加**结构锁**（`59a` 元守卫：全库不得再有**函数内**裸 `sys.path.insert`，\n模块级守卫因 `common` 尚未可导入而豁免）—— 需基线 495→496 + 4 处文档同步。",
        "**v1.10.4 给新出口配锁（基线 495 → 496）**：`59a` 元守卫 —— 全库**函数内**裸 `sys.path.insert` 须走 `common.sibling_module`\n"
        "（模块级放行：脚本顶部守卫必须在 `import common` 之前执行）；含**防「半装饰性断言」**的正向命中要求（AST 匹配式失效即转红）。\n"
        "反向证明：注入第 8 处裸 insert → `495/496` + `[FAIL] 59a`；还原 → `496/496`。附带修 3 处 E303 3 连空行（原已存在）。\n"
        "**同时完成 git 化**（首次提交 `a648369` + v1.10.4 提交 `87fb45e`）与**差分装置基线改造**（固定快照 → dist 发布包）。",
        "progress")

write(P, s)
print("✓ MEMORY.md 已更新到 v1.10.4（含 git 化）")
