import os

P = os.path.join(".workbuddy-ai", "memory", "MEMORY.md")
s = open(P, encoding="utf-8", newline="").read()
before = len(s.encode("utf-8"))

subs = [
    ("- **当前版本 `1.9.7`**", "- **当前版本 `1.9.8`**"),
    ("2. **断言套件基线 462/462**", "2. **断言套件基线 469/469**"),
    ("**当前产物**：`auto-error-recovery.zip`（14 条目 / 181765 B / MD5 `7e2b746b777560d3135304bfb72ea60c` / `1.9.7`）。",
     "**当前产物**：`auto-error-recovery.zip`（14 条目 / 183647 B / MD5 `b998986d0e5b166876f0dd67f790c29e` / `1.9.8`）。"),
    ("dist：`dist/auto-error-recovery-1.9.7.zip`（20 文件 + PACKAGE-MANIFEST / sha256 `8790c8292003cbed`）。",
     "dist：`dist/auto-error-recovery-1.9.8.zip`（20 文件 + PACKAGE-MANIFEST / sha256 `aa11bd10e3addcff`）。"),
    ("`49a`/`49b` ｜ `50a`–`50c` ｜ `51a`–`51f` ｜ `52a`–`52h`",
     "`49a`/`49b` ｜ `50a`–`50c` ｜ `51a`–`51f` ｜ `52a`–`52h` ｜ `53a`–`53g`"),
    ("**P2-3 逐行精读进行中（1/3 文件：`knowledge_base.py` 已完成，v1.9.7）** → 剩余",
     "**P2-3 逐行精读进行中（2/3 文件：`knowledge_base.py` v1.9.7、`self_review.py` v1.9.8 已完成）** → 剩余"),
    ("`1.9.7` **P2-3 逐行精读第一份文件**（`knowledge_base.py`：import merge 与 stale 重复 / 零样本成功率口径统一 / `--min-hits` 挡负数 / `consult` 重试耗尽点名）",
     "`1.9.7` P2-3 逐行精读第一份文件（`knowledge_base.py`：import merge 与 stale 重复 / 零样本成功率口径统一 / `--min-hits` 挡负数 / `consult` 重试耗尽点名）｜\n"
     "`1.9.8` **P2-3 逐行精读第二份文件**（`self_review.py`：`LockTimeout` 兜底缺失 / `guardrails --days 0` 静默替换并暴露元守卫盲区 / 轮转 `kept` 漏算 unreadable / 成功率三处收敛）"),
    ("断言轨迹：`276 → … → 414 → 422 → 430 → 438 → 447`。",
     "断言轨迹：`276 → … → 438 → 447 → 454 → 462 → 469`。"),
]
miss = []
for old, new in subs:
    if s.count(old) != 1:
        miss.append((s.count(old), old[:40])); continue
    s = s.replace(old, new, 1)
print("未命中：", miss if miss else "无")
open(P, "w", encoding="utf-8", newline="").write(s)
print("MEMORY.md: %d -> %d" % (before, len(s.encode("utf-8"))))
