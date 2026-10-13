"""v1.9.9：压缩 MEMORY.md 的「进化进度与待办」段（逐版本细节与 CHANGELOG 重复）。"""
import os

P = os.path.join(".workbuddy-ai", "memory", "MEMORY.md")
s = open(P, encoding="utf-8", newline="").read()
before = len(s.encode("utf-8"))

a = s.index("## 进化进度与待办")
b = s.index("\n## ", a + 5)

NEW = """## 进化进度与待办
**功能路线图 `EVOLUTION_ROADMAP.md` 的 D1–D6 已全部闭环**（仅作历史参考）。
**当前待办 = `_non_release/TODO_ROADMAP_2026-10-08.md`（唯一权威）**：
**P1-1/P1-2/P1-3（v1.9.5）｜P2-1（v1.9.6）｜P2-3 逐行精读 3/3（v1.9.7–v1.9.9）已完成** ✅
→ 剩余 **P2-2 写侧脏记录 5 形态**｜**P3-1 `reclaim` 命令**｜L-1 跨平台实测（环境受限）。
**顺序依据**：P3-1 与 P2-1 共享「payload 构造收敛成单一出口」这一前提（P1-1 已铺好一半）。

逐版本细节见 `CHANGELOG.md`（**唯一权威**），此处只留拐点：
`1.0.0` 定版 → `1.1.0`~`1.7.3` 度量/脱敏/护栏/报告/审计 → `1.8.x` 有损解码与写出消毒 →
`1.9.0` 并发压测装置 → `1.9.1` 静默失败一族 → `1.9.2` 全项目逐行审计（两层矩阵探针）→
`1.9.3` 「显式 0 被当缺省」族 + 读侧静默点名 + 数据目录账面 →
`1.9.4` 下游分支第十七轮移植（stdout JSON 契约收口 / archive 回滚账面 / 轮转 mtime 三档 / 路径提取单一出口）→
`1.9.5` 路线图 P1 三件套 ｜ `1.9.6` P2-1 裁决（有损检测删载体表 → 整条递归扫）｜
`1.9.7`~`1.9.9` **P2-3 逐行精读三份大文件**（`knowledge_base` / `self_review` / `error_logger`）。
断言轨迹：`276 → … → 447 → 454 → 462 → 469 → 477`。
"""

s = s[:a] + NEW + s[b + 1:]
open(P, "w", encoding="utf-8", newline="").write(s)
print("MEMORY.md: %d -> %d (%+d)" % (before, len(s.encode("utf-8")), len(s.encode("utf-8")) - before))
