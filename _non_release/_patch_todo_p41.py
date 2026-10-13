# -*- coding: utf-8 -*-
"""把 P4-1 登记进 TODO_ROADMAP（LF；精确锚点 + 净变化校验）。"""
import io

P = "_non_release/TODO_ROADMAP_2026-10-08.md"
with io.open(P, "r", encoding="utf-8", newline="") as f:
    s = f.read()
assert "\r\n" not in s, "应为 LF"
before = len(s.encode("utf-8"))

OLD = ("  （要收哪些类别，取决于「载体表是否还在」）。\n"
       "\n"
       "---\n")

NEW = ("  （要收哪些类别，取决于「载体表是否还在」）。\n"
       "\n"
       "### P4-1 ｜升版脚本 `_bump.py` 支持「续跑」+ 两阶段预检 —— ✅ **已完成**（2026-10-10）\n"
       "\n"
       "- **性质**：**常驻工具改进，不随技能版本发布**（`_non_release/_bump.py` 不入交付包）。\n"
       "- **起因（v1.10.0 升级时踩中）**：`_bump.py` 在 `RELEASE.md` 锚点失配处 **fail-fast 中断**，\n"
       "  而此时 `SKILL.md` **已被改成新版本**、其余文件未改 —— 留下**半改状态**。\n"
       "  更糟：**无法直接重跑**（工具从 `SKILL.md` 读「当前版本」，已是新版本 → `fv == tv` → 拒绝）。\n"
       "- **修法两条**：\n"
       "  1. **两阶段**：先**只读预检全部规则**（收集**全部**错误），**有任何一处不过就零写入退出**；\n"
       "     全部通过才写入。→ 「锚点失配」不再留下半改状态。\n"
       "  2. **续跑**：新增 `--from-version` / `--from-baseline`，**显式给出旧值**重建规则；\n"
       "     已改过的处（幂等）跳过、未改过的处补齐。\n"
       "- **验证**（全在副本上；真包 md5 零改动）：\n"
       "  A 正常升版 ✅ ｜ B 锚点失配 → **零写入**（旧版会留下半改状态）✅ ｜\n"
       "  C 半改状态 `--from` 续跑补齐 ✅ ｜ 反向证明 `M87`（拆掉中止）→ B 转红 ✅\n"
       "- **规模**：小（单文件 + 一个测试脚本）。\n"
       "\n"
       "---\n")

n = s.count(OLD)
assert n == 1, "锚点命中 %d（应 1）" % n
s = s.replace(OLD, NEW, 1)

with io.open(P, "w", encoding="utf-8", newline="") as f:
    f.write(s)
after = len(s.encode("utf-8"))
delta = after - before
print("TODO_ROADMAP: %d -> %d (%+d bytes)" % (before, after, delta))
assert 0 < delta < 2500, "净变化越界：%d" % delta
print("✅ P4-1 已登记")
