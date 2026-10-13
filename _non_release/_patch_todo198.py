import os

P = os.path.join("_non_release", "TODO_ROADMAP_2026-10-08.md")
s = open(P, encoding="utf-8", newline="").read()

subs = [
    ("> **当前状态**：版本 `1.9.7` ｜ 断言基线 **462/462** ｜ 交付包 **20 文件** ｜ 合规 **25/25**",
     "> **当前状态**：版本 `1.9.8` ｜ 断言基线 **469/469** ｜ 交付包 **20 文件** ｜ 合规 **25/25**"),
    ("| **`1.9.7`** | **P2-3 逐行精读第一份文件**（`knowledge_base.py` 1,151 行）：import merge 与 stale 条目重复（v1.7.3 残留）+ 零样本成功率口径统一（第 9 次）+ `--min-hits` 挡负数 + `consult` 重试耗尽点名 |",
     "| **`1.9.7`** | **P2-3 逐行精读第一份文件**（`knowledge_base.py` 1,151 行）：import merge 与 stale 条目重复（v1.7.3 残留）+ 零样本成功率口径统一（第 9 次）+ `--min-hits` 挡负数 + `consult` 重试耗尽点名 |\n"
     "| **`1.9.8`** | **P2-3 逐行精读第二份文件**（`self_review.py` 1,555 行）：`LockTimeout` 兜底缺失（rc=1 裸栈）+ `guardrails --days 0` 静默替换（**并暴露元守卫盲区**）+ 轮转 `kept` 漏算 unreadable + 成功率三处收敛（第 9 次） |"),
    ("**进度（1/3）**：`knowledge_base.py`（1,151 行）**✅ 已完成（v1.9.7）** —— 读出 **2 条真缺陷**（import merge 与 stale 重复 / 零样本成功率口径不一致）+ 2 项口径与静默修复；剩 `self_review.py`（1,476）与 `error_logger.py`（1,458）。",
     "**进度（2/3）**：\n"
     "- `knowledge_base.py`（1,151 行）**✅ 已完成（v1.9.7）** —— 2 条真缺陷 + 2 项口径/静默修复；\n"
     "- `self_review.py`（实为 1,555 行）**✅ 已完成（v1.9.8）** —— 4 条真缺陷（含 **元守卫盲区** 这一元级发现）；\n"
     "- 剩 **`error_logger.py`（1,458 行）**。\n"
     "\n"
     "> ⚠️ **本项最重要的产出是元级教训**：`45e` 元守卫**只认 `Attribute`、看不见 `Call`**，\n"
     "> 于是 `getattr(args, \"days\", 30) or 30` 在 v1.9.3 建守卫那轮就落在盲区里，\n"
     "> **反向证明也照不到**。→ 已扩展 `45e` + 加 `53a`。\n"
     "> **不能假设「有了元守卫就不会再犯」** —— 元守卫的边界只能靠**逐行精读**核对。"),
]
miss = []
for old, new in subs:
    if s.count(old) != 1:
        miss.append((s.count(old), old[:44])); continue
    s = s.replace(old, new, 1)
print("未命中：", miss if miss else "无")
open(P, "w", encoding="utf-8", newline="").write(s)
print("TODO 路线图已更新")
