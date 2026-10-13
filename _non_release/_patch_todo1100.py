# -*- coding: utf-8 -*-
"""更新 TODO_ROADMAP 至 v1.10.0（P3-1 reclaim 完成）。

纪律：精确锚点替换 + 命中数校验 + 净变化上下界自检（v1.10.0 教训）。
"""
import io

P = "auto-error-recovery/../_non_release/TODO_ROADMAP_2026-10-08.md"
P = "_non_release/TODO_ROADMAP_2026-10-08.md"

with io.open(P, "r", encoding="utf-8", newline="") as f:
    s = f.read()
before = len(s.encode("utf-8"))
assert "\r\n" not in s, "该文件应为 LF"


def rep(old, new, label, expect=1):
    n = s.count(old)
    assert n == expect, "[%s] 锚点命中数 = %d（期望 %d）" % (label, n, expect)
    return s.replace(old, new, 1)


# ── ① 头部状态行 ───────────────────────────────────────────────
s = rep(
    "> **当前状态**：版本 `1.9.10` ｜ 断言基线 **483/483** ｜ 交付包 **20 文件** ｜ 合规 **25/25**\n"
    "> ｜ 零第三方依赖 ｜ 市场包 `181765 B` / MD5 `7e2b746b777560d3135304bfb72ea60c`",
    "> **当前状态**：版本 `1.10.0` ｜ 断言基线 **490/490** ｜ 交付包 **20 文件** ｜ 合规 **25/25**\n"
    "> ｜ 零第三方依赖 ｜ 市场包 `194366 B` / MD5 `e8e11b2a1fb27ecd8bfd5af659e20fc1`",
    "header",
)

# ── ② 已完成表：追加 1.10.0 行（接在 1.9.9 行之后）────────────
ANCHOR_199 = ("| **`1.9.9`** | **P2-3 逐行精读第三份文件（收官）**（`error_logger.py` 1,449 行）："
              "`--limit` 负数拒绝出口与全库分裂 + `verify` 的 `cwd` / `resolve` 的 `suggested_kb_ids` "
              "脏值裸栈（v1.9.2 漏掉的兄弟字段）+ `archive` 的 `archived_total` 同一事实两个答案 + "
              "`kb_outcome` 脏值让真值语义决定回退方向 + 指纹短语表裸 `denied`；并重建字段完整的 CLI 探针"
              "（揭出**探针字段表手抄不全**的元发现） |")
ROW_1100 = ("\n| **`1.10.0`** | **P3-1 新增 `reclaim` 命令**（留证家族的**回收出口**）：旁路载体的盘点与回收，"
            "**三闸门**（默认只盘点 / 删除须 `--yes`+点名类别 / 载荷永不读内容）+ **五类别** + "
            "**三档**（消失=诚实的零 / 非普通文件点名 / 读不了点名）+ `tmp` 宽限期；"
            "**活锁 `.aer.lock` 与主数据文件永不列入**。新增 `56a`–`56g` |")
s = rep(ANCHOR_199, ANCHOR_199 + ROW_1100, "table-row")

# ── ③ P3-1 小节标题标记完成 ───────────────────────────────────
s = rep(
    "### P3-1 ｜`reclaim` 命令：留证家族的**回收出口**\n",
    "### P3-1 ｜`reclaim` 命令：留证家族的**回收出口** —— ✅ **已于 v1.10.0 完成**\n",
    "p31-title",
)

# ── ④ 顺序图：标注 P3-1 完成 ──────────────────────────────────
s = rep(
    "P1-1 read_failure_note 接线 ──┬──> P2-1 载体表裁决 ──> P3-1 reclaim 命令\n",
    "P1-1 read_failure_note 接线 ──┬──> P2-1 载体表裁决 ──> P3-1 reclaim 命令  ✅ v1.10.0\n",
    "order-diagram",
)

# ── ⑤ 顺序依据前加「功能项已全部闭环」提示 ────────────────────
s = rep(
    "**顺序依据（三条）**：\n",
    "> ⚠️ **截至 v1.10.0，本文档的功能项（P1-1~P1-3 / P2-1~P2-3 / P3-1）已全部闭环**；\n"
    "> 下表仅存**顺序依据**作为历史参考。剩余可做项 = **A-1**（分析类）与 **P4-1**（工具改进）。\n\n"
    "**顺序依据（三条）**：\n",
    "order-note",
)

with io.open(P, "w", encoding="utf-8", newline="") as f:
    f.write(s)
after = len(s.encode("utf-8"))
delta = after - before
print("TODO_ROADMAP: %d -> %d (%+d bytes)" % (before, after, delta))
assert 0 < delta < 3000, "净变化越界：%d" % delta
print("✅ 五处锚点均已精确替换")
