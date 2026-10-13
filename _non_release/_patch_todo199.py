"""v1.9.9：更新待办路线图（P2-3 3/3 完成）。"""
import os

P = os.path.join("_non_release", "TODO_ROADMAP_2026-10-08.md")
s = open(P, encoding="utf-8", newline="").read()

subs = [
    ("> **当前状态**：版本 `1.9.8` ｜ 断言基线 **469/469** ｜ 交付包 **20 文件** ｜ 合规 **25/25**",
     "> **当前状态**：版本 `1.9.9` ｜ 断言基线 **477/477** ｜ 交付包 **20 文件** ｜ 合规 **25/25**"),
    ("| **`1.9.8`** | **P2-3 逐行精读第二份文件**（`self_review.py` 1,555 行）：`LockTimeout` 兜底缺失（rc=1 裸栈）+ `guardrails --days 0` 静默替换（**并暴露元守卫盲区**）+ 轮转 `kept` 漏算 unreadable + 成功率三处收敛（第 9 次） |",
     "| **`1.9.8`** | **P2-3 逐行精读第二份文件**（`self_review.py` 1,555 行）：`LockTimeout` 兜底缺失（rc=1 裸栈）+ `guardrails --days 0` 静默替换（**并暴露元守卫盲区**）+ 轮转 `kept` 漏算 unreadable + 成功率三处收敛（第 9 次） |\n"
     "| **`1.9.9`** | **P2-3 逐行精读第三份文件（收官）**（`error_logger.py` 1,449 行）：`--limit` 负数拒绝出口与全库分裂 + `verify` 的 `cwd` / `resolve` 的 `suggested_kb_ids` 脏值裸栈（v1.9.2 漏掉的兄弟字段）+ `archive` 的 `archived_total` 同一事实两个答案 + `kb_outcome` 脏值让真值语义决定回退方向 + 指纹短语表裸 `denied`；并重建字段完整的 CLI 探针（揭出**探针字段表手抄不全**的元发现） |"),
]
miss = []
for old, new in subs:
    if s.count(old) != 1:
        miss.append((s.count(old), old[:40])); continue
    s = s.replace(old, new, 1)

# P2-3 段：进度 2/3 → 3/3（整段替换）
a = s.index("### P2-3 ｜逐行精读三份大文件的**逻辑分支**")
b = s.index("\n### ", a + 5)
NEW = """### P2-3 ｜逐行精读三份大文件的**逻辑分支**
**进度（3/3）✅ 已完成**：
- `knowledge_base.py`（1,151 行）**v1.9.7** —— 2 条真缺陷 + 2 项口径/静默修复；
- `self_review.py`（实为 1,555 行）**v1.9.8** —— 4 条真缺陷（含 **元守卫盲区** 这一元级发现）；
- `error_logger.py`（1,449 行）**v1.9.9** —— 5 条真缺陷 + 2 项口径统一
  （含 **探针字段表手抄不全** 这一元级发现）。

> ⭐ **本项最大的产出是两个元级教训**（比具体缺陷更有价值）：
> ① **元守卫自身有盲区**（v1.9.8）：`45e` 只认 `Attribute`、看不见 `Call`，
>    于是 `getattr(args, "days", 30) or 30` 在建守卫那轮就落在盲区里，**反向证明也照不到**。
> ② **验收装置自己的清单也会不完整**（v1.9.9）：v1.9.2 的 CLI 探针手抄 19 项字段表，
>    实际 29 项；漏的 9 项里**两项在写路径上**，各造成一条真缺陷。
>    这是 v1.9.6「表本身不完整」在**探针层**的重演。
> → **不能假设「有了元守卫 / 探针就不会再犯」**：两者的边界都只能靠**逐行精读**核对。
"""
s = s[:a] + NEW + s[b + 1:]

open(P, "w", encoding="utf-8", newline="").write(s)
print("TODO 路线图已更新；未命中：", miss if miss else "无")
