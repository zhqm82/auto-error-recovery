# -*- coding: utf-8 -*-
"""MEMORY.md：升到 v1.10.1 / 494（LF）。"""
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


rep("- **当前版本 `1.10.0`**（SSOT = `SKILL.md` frontmatter `version`，SemVer 三段式）。",
    "- **当前版本 `1.10.1`**（SSOT = `SKILL.md` frontmatter `version`，SemVer 三段式）。",
    "version")

rep("2. **断言套件基线 490/490**（`python test/run_all.py`），必须全绿。",
    "2. **断言套件基线 494/494**（`python test/run_all.py`），必须全绿。",
    "baseline")

rep("`54a`–`54h` ｜ `55a`–`55f` ｜ `56a`–`56g`",
    "`54a`–`54h` ｜ `55a`–`55f` ｜ `56a`–`56g` ｜ `57a`–`57d`",
    "families")

rep("- ⚠️ **编码口径也要单一出口**（A-1，2026-10-10）：`knowledge_base.py` 的 CSV 导入用 `utf-8-sig`（剥 BOM），"
    "而 `load_kb` 用 `utf-8` → **BOM 库整库不可见**（`.corrupt` 留证）；`common.read_records` 同病"
    "（BOM 的 `errors.jsonl` 首行被隔离）。**「同一语义两处实现」的新实例** → 待修（A-2）。",
    "- ⚠️ **编码口径也要单一出口**（A-1/A-2，v1.10.1 已收敛）：`knowledge_base.py` 的 CSV 导入用 `utf-8-sig`（剥 BOM），"
    "而 `load_kb` 用 `utf-8` → **BOM 库整库不可见**；`common.read_records` 同病（BOM 的 `errors.jsonl` 首行被隔离）。"
    "→ 新增 `common.FILE_TEXT_ENCODING`（`utf-8-sig`），**5 处**读文件字节全部改走它；元守卫 `57d` 禁裸 `utf-8`。",
    "bom-note")

rep("`〔正式版〕`（`1.0.0` → 现 `1.10.0`，SemVer）",
    "`〔正式版〕`（`1.0.0` → 现 `1.10.1`，SemVer）",
    "changelog-lines")

rep("**当前产物**：`auto-error-recovery.zip`（14 条目 / 194366 B / MD5 `e8e11b2a1fb27ecd8bfd5af659e20fc1` / `1.10.0`）。"
    "确定性构建（固定时间戳）。dist：`dist/auto-error-recovery-1.10.0.zip`（20 文件 / sha256 `f6c66a42a5f4f64c`）。",
    "**当前产物**：`auto-error-recovery.zip`（14 条目 / 195352 B / MD5 `8ed33d9100c0de9c635a4a63dda5abb9` / `1.10.1`）。"
    "确定性构建（固定时间戳）。dist：`dist/auto-error-recovery-1.10.1.zip`（20 文件 / sha256 `3e202a6d1e83e7a3`）。",
    "artifact")

rep("**旁路载体盘点/回收**（v1.10.0）：",
    "**读文件文本编码**（v1.10.1 · A-2）：`FILE_TEXT_ENCODING`（`utf-8-sig`；对无 BOM 文件与 `utf-8` 等价）。\n"
    "\n"
    "**旁路载体盘点/回收**（v1.10.0）：",
    "encoding-outlet")

rep("**P1-1~P1-3（v1.9.5）｜P2-1（v1.9.6）｜P2-3 逐行精读 3/3（v1.9.7–1.9.9）｜P2-2（v1.9.10）｜P3-1 `reclaim`（v1.10.0）均已完成** ✅ —— **路线图功能项全部闭环**。\n"
    "剩余 **A-2**（A-1 派生的两条真缺陷：**BOM 读路径失明** / **md 点名重复**；待修）｜ L-1 跨平台（环境受限）。**P4-1（`_bump.py` 两阶段 + 续跑）与 A-1（对方 v1.7.8 八条实锤复核）均已于 2026-10-10 完成** ✅",
    "**P1-1~P1-3（v1.9.5）｜P2-1（v1.9.6）｜P2-3 逐行精读 3/3（v1.9.7–1.9.9）｜P2-2（v1.9.10）｜P3-1 `reclaim`（v1.10.0）｜P4-1 `_bump.py` 两阶段+续跑 ｜A-1 对方八条实锤复核｜A-2 修复两条真缺陷（v1.10.1）均已完成** ✅ —— **路线图全部可做项已闭环**。\n"
    "剩余 **仅 L-1 跨平台实测**（环境受限：本机 Windows only）。",
    "progress")

rep("→ `1.10.0` P3-1 **新增 `reclaim` 命令**。断言轨迹：`276 → … → 469 → 477 → 483 → 490`。",
    "→ `1.10.0` P3-1 **新增 `reclaim` 命令** → `1.10.1` A-2 **BOM 读路径单一出口 + 报告点名去重**。"
    "断言轨迹：`276 → … → 469 → 477 → 483 → 490 → 494`。",
    "trajectory")

with io.open(P, "w", encoding="utf-8", newline="") as f:
    f.write(s)
after = len(s.encode("utf-8"))
print("MEMORY.md: %d -> %d (%+d)" % (before, after, after - before))
