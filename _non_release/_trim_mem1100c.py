"""v1.10.0：再压 MEMORY.md 三处（相关技能 / 双版本号线 / 审计史）。"""
import os

P = os.path.join(".workbuddy-ai", "memory", "MEMORY.md")
s = open(P, encoding="utf-8", newline="").read()
before = len(s.encode("utf-8"))


def swap(sec, new, label):
    global s
    a = s.index(sec)
    b = s.index("\n## ", a + 5)
    s = s[:a] + new + s[b + 1:]
    print("  %s 已替换" % label)


swap("## 相关技能：`verification-discipline`", """## 相关技能：`verification-discipline`（v1.1.9，用户级）
「验证」本身可信的五条纪律（反向证明 / 同类缺陷全库扫 / 矩阵探针含 CLI 层 / 确定性产物 / 装置时效）。
**每轮把新方法论沉淀进去**；⚠️ **未修改 `pre-listing-audit`**（用户策展技能）。
""", "相关技能")

swap("## CHANGELOG 有**两条并行的版本号线**", """## CHANGELOG 有**两条并行的版本号线**（勿当作 bug）
`〔正式版〕`（`1.0.0` → 现 `1.10.0`，SemVer）与 `〔测试版〕`（`0.x` / `1.4.x`~`1.9.19`）。
**号段本就重叠**（`v1.9.7`~`v1.9.10` 两处都有），靠**章节标题**区分，**不跳号**；新增版本时两处都要看。
""", "双版本号线")

swap("## 全项目逐行审计史（四轮）", """## 全项目逐行审计史（四轮）
报告均在 `_non_release/`：`AUDIT_REPORT_V171.md`（7 项）｜`_V172.md`（2 项）｜
`_FULL_2026-09-27.md`（35 条 / 6 high）｜**`_V192.md`（4 条真缺陷，2 条击穿第一铁律）**。
方法 = **两层矩阵探针**（库层报 101 条，**CLI 层判定可达性后只剩 2 条**）；
**不做 CLI 层会把「防御纵深不足」误报成「缺陷」**。已沉淀进 `verification-discipline`。
""", "审计史")

open(P, "w", encoding="utf-8", newline="").write(s)
print("MEMORY.md: %d -> %d (%+d)" % (before, len(s.encode("utf-8")), len(s.encode("utf-8")) - before))
