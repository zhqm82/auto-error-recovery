"""v1.9.9 的记忆更新：版本/基线/产物/断言族/待办/进化进度/口径台账/设计纪律。"""
import os

P = os.path.join(".workbuddy-ai", "memory", "MEMORY.md")
s = open(P, encoding="utf-8", newline="").read()
before = len(s.encode("utf-8"))


def rep(old, new, label):
    global s
    n = s.count(old)
    assert n == 1, "%s anchor = %d" % (label, n)
    s = s.replace(old, new, 1)


rep("- **当前版本 `1.9.8`**", "- **当前版本 `1.9.9`**", "version")
rep("2. **断言套件基线 469/469**", "2. **断言套件基线 477/477**", "baseline")
rep("**当前产物**：`auto-error-recovery.zip`（14 条目 / 183647 B / MD5 `b998986d0e5b166876f0dd67f790c29e` / `1.9.8`）。",
    "**当前产物**：`auto-error-recovery.zip`（14 条目 / 187346 B / MD5 `0eb61f394bf514bbe1e70d70c49ea4e5` / `1.9.9`）。",
    "zip")
rep("dist：`dist/auto-error-recovery-1.9.8.zip`（20 文件 + PACKAGE-MANIFEST / sha256 `aa11bd10e3addcff`）。",
    "dist：`dist/auto-error-recovery-1.9.9.zip`（20 文件 + PACKAGE-MANIFEST / sha256 `6641f9512b00f213`）。",
    "dist")
rep("`49a`/`49b` ｜ `50a`–`50c` ｜ `51a`–`51f` ｜ `52a`–`52h` ｜ `53a`–`53g`",
    "`49a`/`49b` ｜ `50a`–`50c` ｜ `51a`–`51f` ｜ `52a`–`52h` ｜ `53a`–`53g` ｜ `54a`–`54h`",
    "families")

rep("**P2-3 逐行精读进行中（2/3 文件：`knowledge_base.py` v1.9.7、`self_review.py` v1.9.8 已完成）** → 剩余",
    "**P2-3 逐行精读已完成 3/3**（`knowledge_base.py` v1.9.7、`self_review.py` v1.9.8、`error_logger.py` v1.9.9）✅ → 剩余",
    "p2-3")

rep("`1.9.8` **P2-3 逐行精读第二份文件**（`self_review.py`：`LockTimeout` 兜底缺失 / `guardrails --days 0` 静默替换并暴露元守卫盲区 / 轮转 `kept` 漏算 unreadable / 成功率三处收敛）",
    "`1.9.8` P2-3 第二份文件（`self_review.py`：`LockTimeout` 兜底缺失 / `guardrails --days 0` 静默替换并暴露元守卫盲区 / 轮转 `kept` 漏算 unreadable / 成功率三处收敛）｜\n"
    "`1.9.9` **P2-3 第三份文件收官**（`error_logger.py`：`--limit` 出口分裂 / `cwd` 与 `suggested_kb_ids` 脏值裸栈 / "
    "`archived_total` 两个答案 / `kb_outcome` 真值语义 / 指纹裸 `denied`）—— 并揭出**探针字段表手抄不全**的元发现",
    "milestone")

rep("断言轨迹：`276 → … → 438 → 447 → 454 → 462 → 469`。",
    "断言轨迹：`276 → … → 447 → 454 → 462 → 469 → 477`。",
    "trajectory")

# 口径集中台账：新增第 17 项
rep("16. **写出消毒**（v1.8.1）：`sanitize_unencodable` → `(安全文本, 替换数)`、`unencodable_note`",
    "16. **写出消毒**（v1.8.1）：`sanitize_unencodable` → `(安全文本, 替换数)`、`unencodable_note`\n"
    "17. **脏布尔归一**（v1.9.9）：`as_bool(v, default=None)` —— 只认无歧义形式（真 bool / "
    "`true|1|yes|y` / `false|0|no|n|\"\"` / 数值），其余回落 default。\n"
    "    起因：`kb_outcome` 的**字符串 `\"false\"` 是 truthy** → 回退方向反了、成功率虚高。",
    "ledger17")

# 设计纪律：新增两条
rep("- **「显式 0 被当缺省」已复发 6 次**",
    "- ⚠️ **验收装置自己的清单也会不完整**（v1.9.9）：v1.9.2 的 CLI 探针用**手抄的 19 项字段表**，\n"
    "  而记录字段有 **29 项**（`make_record` 18 个固定键 + 调用方 `rec.update(extra)` 11 个键）→\n"
    "  漏掉的 9 项里**恰有两项在写路径上**（`cwd`/`suggested_kb_ids`），各造成一条真缺陷。\n"
    "  这是 v1.9.6「**表本身不完整**」在**探针层**的重演。\n"
    "  → **字段表必须两源合并**：`make_record` 固定键（**源码推导**）∪ 调用方 extra 键（**硬写**）。\n"
    "  extra 键**推导不出来**（不在 `make_record` 内）—— 只盯一个来源的清单必然漏。断言 `54a`/`54b`。\n"
    "- ⚠️ **「看起来更保守」不等于「更正确」**（v1.9.9）：`kb_outcome` 脏值的初版修法是「一律当 None」，\n"
    "  **对照实验证伪** —— 它不比旧实现好（「上次为 success、脏值是真值」时不回退 = 同样成功率虚高）。\n"
    "  只有**归一**给出正确结果。**对照实验是唯一裁判**（与「变异必须只破坏它那一点」同源）。\n"
    "- **「显式 0 被当缺省」已复发 6 次**",
    "discipline")

open(P, "w", encoding="utf-8", newline="").write(s)
print("MEMORY.md: %d -> %d (%+d)" % (before, len(s.encode("utf-8")), len(s.encode("utf-8")) - before))
