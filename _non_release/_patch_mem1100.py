"""v1.10.0 的记忆更新：版本/基线/产物/断言族/待办/进化进度/口径台账/设计纪律。"""
import os

P = os.path.join(".workbuddy-ai", "memory", "MEMORY.md")
s = open(P, encoding="utf-8", newline="").read()
before = len(s.encode("utf-8"))


def rep(old, new, label):
    global s
    n = s.count(old)
    assert n == 1, "%s anchor = %d" % (label, n)
    s = s.replace(old, new, 1)


rep("- **当前版本 `1.9.10`**", "- **当前版本 `1.10.0`**", "version")
rep("2. **断言套件基线 483/483**", "2. **断言套件基线 490/490**", "baseline")
rep("**当前产物**：`auto-error-recovery.zip`（14 条目 / 188654 B / MD5 `b8a2f35f7636a5e62073ab8184102722` / `1.9.10`）。",
    "**当前产物**：`auto-error-recovery.zip`（14 条目 / 194366 B / MD5 `e8e11b2a1fb27ecd8bfd5af659e20fc1` / `1.10.0`）。",
    "zip")
rep("dist：`dist/auto-error-recovery-1.9.10.zip`（20 文件 / sha256 `9f952e02f3a023f2`）。",
    "dist：`dist/auto-error-recovery-1.10.0.zip`（20 文件 / sha256 `f6c66a42a5f4f64c`）。",
    "dist")
rep("`49a`/`49b` ｜ `50a`–`50c` ｜ `51a`–`51f` ｜ `52a`–`52h` ｜ `53a`–`53g` ｜ `54a`–`54h` ｜ `55a`–`55f`",
    "`49a`/`49b` ｜ `50a`–`50c` ｜ `51a`–`51f` ｜ `52a`–`52h` ｜ `53a`–`53g` ｜ `54a`–`54h` ｜ `55a`–`55f` ｜ `56a`–`56g`",
    "families")
rep("→ 剩余 **P3-1 `reclaim` 命令**（minor 升版）｜L-1 跨平台（环境受限）｜A-1 对方 8 条实锤复核。",
    "→ **P3-1 `reclaim` 命令（v1.10.0）已完成** ✅ —— **路线图功能项全部闭环**。\n"
    "剩余 **A-1 对方 8 条实锤复核**｜**P4-1 升版脚本支持「续跑」**（本轮踩到 fail-fast 留下部分升级状态）｜"
    "L-1 跨平台（环境受限）。",
    "todo")
rep("`1.9.7`~`1.9.9` **P2-3 逐行精读三份大文件** → `1.9.10` P2-2 写侧脏记录类级普查。\n"
    "断言轨迹：`276 → … → 462 → 469 → 477 → 483`。",
    "`1.9.7`~`1.9.9` P2-3 逐行精读三份大文件 → `1.9.10` P2-2 写侧脏记录类级普查 →\n"
    "`1.10.0` P3-1 **新增 `reclaim` 命令**（旁路载体的盘点与回收）。\n"
    "断言轨迹：`276 → … → 469 → 477 → 483 → 490`。",
    "trajectory")

# 口径集中台账：第 18 项
rep("17. **脏布尔归一**（v1.9.9）：`as_bool(v, default=None)`",
    "18. **旁路载体盘点/回收**（v1.10.0）：`RECLAIM_CATEGORIES` / `RECLAIM_LOSS` /\n"
    "    `data_dir_evidence()` / `remove_data_dir_evidence()` / `_reclaim_classify`（命名范围闸）。\n"
    "    三条闸门：默认只盘点 / 删除须 `--yes`+点名类别 / 载荷永不读内容。\n"
    "    ⚠️ **活锁 `.aer.lock` 与主数据文件永不列入**（删活锁 → 并发写静默丢记录）。\n"
    "17. **脏布尔归一**（v1.9.9）：`as_bool(v, default=None)`",
    "ledger18")

# 设计纪律：新增一条
rep("- **「显式 0 被当缺省」已复发 6 次**",
    "- ⚠️ **批量文本替换必须带「净变化上下界」自检**（v1.10.0 实测）：用\n"
    "  `i = s.index(锚点)` → `j = s.index(\"\\n- \", i+5)` → `s[:i] + NEW + s[j:]` 这种\n"
    "  **索引式区间替换**，`j` 可能落到**几十行之外** —— 本次静默吞掉 `RELEASE.md` 的 90+ 行\n"
    "  （含整个「测试版→1.0.0 对照」章节，466 → 415 行）。\n"
    "  **锚点命中数校验挡不住它**（两个 `index()` 都成功了，只是区间过大）。\n"
    "  → 一律改成**精确锚点替换**，并 `assert 0 < delta < 上界`（本次 40 行）。\n"
    "  **镜像目录同时是回滚基准** —— 恢复就是从镜像 `cp` 回来（见硬约束 7）。\n"
    "- **「显式 0 被当缺省」已复发 6 次**",
    "discipline")

open(P, "w", encoding="utf-8", newline="").write(s)
print("MEMORY.md: %d -> %d (%+d)" % (before, len(s.encode("utf-8")), len(s.encode("utf-8")) - before))
