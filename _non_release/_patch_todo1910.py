"""v1.9.10：更新待办路线图（P2-2 完成）。"""
import os

P = os.path.join("_non_release", "TODO_ROADMAP_2026-10-08.md")
s = open(P, encoding="utf-8", newline="").read()

subs = [
    ("> **当前状态**：版本 `1.9.9` ｜ 断言基线 **477/477** ｜ 交付包 **20 文件** ｜ 合规 **25/25**",
     "> **当前状态**：版本 `1.9.10` ｜ 断言基线 **483/483** ｜ 交付包 **20 文件** ｜ 合规 **25/25**"),
    ("| **`1.9.9`** | **P2-3 逐行精读第三份文件（收官）**",
     "| **`1.9.10`** | **P2-2 写侧脏记录类级普查**：把普查的轴从「命令 × 字段」换成「**脏现场 × 写命令**」"
     "（v1.9.2 的探针从不传时间过滤参数）→ 扫出 **`_ts_ok` 对非字符串 `timestamp` 崩（5 个命令）** 与 "
     "**`guardrails --accept` 对非字符串 `fingerprint` 崩**；同族加固 3 处单出口。"
     "新增类级锁 `55a`/第一铁律锁 `55b`/元守卫 `55c`/`55f`/逐项点亮 `55d`/`55e` |\n"
     "| **`1.9.9`** | **P2-3 逐行精读第三份文件（收官）**"),
]

miss = []
for old, new in subs:
    if s.count(old) != 1:
        miss.append((s.count(old), old[:40])); continue
    s = s.replace(old, new, 1)

# P2-2 段：替换为「已完成」
a = s.index("### P2-2 ")
b = s.index("\n### ", a + 5)
NEW = """### P2-2 ｜写侧脏记录普查扩到 5 种形态
**✅ 已完成（v1.9.10）**。5 种**脏现场**（`junk-line` / `json-array` / `missing-fields` /
`gbk-line` / **`all-dirty-fields`** —— 被点名那条自己就是脏的）× **8 条写命令** + 控制组。

扫出两条真缺陷（**都长在 v1.9.2 探针的盲区里**）：
- `error_logger._ts_ok` 对非字符串 `timestamp` 崩 → **5 个命令**（`archive`/`purge --before`、
  `query`/`stats`/`metrics --since`）；
- `self_review._accept_guardrail` 对非字符串 `fingerprint` 崩（`guardrails --accept`）。

> ⭐ **方法层的收获**：**不是字段没扫，是「到达那一行的参数组合」没扫。**
> v1.9.2 探针按「命令 × 字段 × 形态」扫，却从不传时间过滤参数 → `_ts_ok` 从未被调用。
> 另两条纪律：**写命令会改夹具，每条前必须重新铺现场**（`purge --status open --yes`
> 会删掉脏记录 → 后续在空库上「通过」= 假绿）；**变异的爆炸半径必须有界**
> （去掉单一读出口的过滤会让套件自身中断，读数不可用）。
"""
s = s[:a] + NEW + s[b + 1:]

open(P, "w", encoding="utf-8", newline="").write(s)
print("TODO 路线图已更新；未命中：", miss if miss else "无")
