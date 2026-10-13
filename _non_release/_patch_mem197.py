# -*- coding: utf-8 -*-
"""v1.9.7 收尾：更新 MEMORY.md（含压缩）/ TODO 路线图 / 今日日志。"""
import os

MEM = os.path.join(".workbuddy-ai", "memory", "MEMORY.md")
LOG = os.path.join(".workbuddy-ai", "memory", "2026-10-08.md")
TODO = os.path.join("_non_release", "TODO_ROADMAP_2026-10-08.md")

# ============================================================ MEMORY.md
s = open(MEM, encoding="utf-8", newline="").read()
before = len(s.encode("utf-8"))

subs = [
    ("- **当前版本 `1.9.6`**", "- **当前版本 `1.9.7`**"),
    ("2. **断言套件基线 454/454**", "2. **断言套件基线 462/462**"),
    ("**当前产物**：`auto-error-recovery.zip`（14 条目 / 180091 B / MD5 `ddab116d105e43ab4d8ad9c2a084f9f2` / `1.9.6`）。",
     "**当前产物**：`auto-error-recovery.zip`（14 条目 / 181765 B / MD5 `7e2b746b777560d3135304bfb72ea60c` / `1.9.7`）。"),
    ("dist：`dist/auto-error-recovery-1.9.6.zip`（20 文件 + PACKAGE-MANIFEST / sha256 `0e89b51582f27dde`）。",
     "dist：`dist/auto-error-recovery-1.9.7.zip`（20 文件 + PACKAGE-MANIFEST / sha256 `d5fa465d2816e708`）。"),
    ("**P1-1/P1-2/P1-3（v1.9.5）与 P2-1（v1.9.6）已完成** ✅ → 剩余",
     "**P1-1/P1-2/P1-3（v1.9.5）与 P2-1（v1.9.6）已完成** ✅；**P2-3 逐行精读进行中（1/3 文件："
     "`knowledge_base.py` 已完成，v1.9.7）** → 剩余"),
    ("`1.9.6` **P2-1 裁决落地**（有损检测删两张载体表 → 整条递归扫；脱敏侧保留）\n"
     "断言轨迹：`276 → … → 414 → 422 → 430 → 438 → 447 → 454`。",
     "`1.9.6` P2-1 裁决落地（有损检测删两张载体表 → 整条递归扫；脱敏侧保留）｜\n"
     "`1.9.7` **P2-3 逐行精读第一份文件**（`knowledge_base.py`：import merge 与 stale 重复 / "
     "零样本成功率口径统一 / `--min-hits` 挡负数 / `consult` 重试耗尽点名）\n"
     "断言轨迹：`276 → … → 422 → 430 → 438 → 447 → 454 → 462`。"),
    ("- `39b`/`39c` **结构锁**：源码里不得再出现载体表（AST `Name` 扫）",
     "- `39b`/`39c` **结构锁**：源码里不得再出现载体表（AST `Name` 扫）\n"
     "- `52a`/`52b` import merge 须并入 **stale** 条目（v1.7.3 残留）且 active 行为不变\n"
     "- `52c`\u2013`52e` 零样本 `success_rate` 须为 `None` / `stats` 与 `top` **须给同一答案** / 有样本须给真值\n"
     "- `52f`\u2013`52h` `--min-hits` 挡负数 / `consult` 重试耗尽须点名 / 正常落盘须静默"),
    # 「尚未借鉴」清单已过时（3 项已在 v1.9.5 落地）—— 同步并压缩
    ("""### \u5c1a\u672a\u501f\u9274\uff08\u4e0b\u4e00\u8f6e\u5019\u9009\uff09
- **`read_failure_note()` \u63a5\u7ebf**\uff08\u6211\u4eec v1.9.3 \u767b\u8bb0\u672a\u5b8c\u6210\uff09\uff1a\u5bf9\u65b9\u7528 `note_read_failure`/`read_failure_flags`
  \u4e00\u5bf9\u5355\u4e00\u51fa\u53e3 + **26 \u5904 payload / 19 \u7ec4\u5408\u7684\u7ed3\u6784\u767b\u8bb0\u8868**\u3002
  \u26a0\ufe0f \u5176 F10\uff1a**`report --output` \u7684 md/html/json \u6b63\u6587\u4e5f\u5fc5\u987b\u81ea\u8bc1**\u3002
- **\u5199\u4fa7\u810f\u8bb0\u5f55\u666e\u67e5**\uff1a\u6211\u4eec `44h` \u53ea\u7528 1 \u79cd\u5f62\u6001\uff1b\u5bf9\u65b9\u7528 5 \u79cd + \u300c**\u88ab\u70b9\u540d\u90a3\u6761\u81ea\u5df1\u5c31\u662f\u810f\u7684**\u300d\u3002
- **`tokenize_for_match` \u5e94\u300c\u59d4\u6258\u300d\u800c\u975e\u300c\u518d\u6284\u4e00\u904d\u5b88\u536b\u300d**\u2014\u2014\u76f4\u63a5\u6279\u8bc4\u6211\u4eec v1.9.2 \u7684\u4fee\u6cd5\u3002
- **\u7559\u8bc1\u5668\u8ffd\u52a0\u5931\u8d25\u987b\u9010\u9879\u70b9\u540d**\uff08\u6211\u4eec\u53ea\u4fee\u4e86\u300c\u8bfb\u5931\u8d25\u300d\u90a3\u4e00\u534a\uff09\u3002
- **\u6570\u636e\u76ee\u5f55\u76d8\u70b9\u4e09\u6863** + `reclaim` \u547d\u4ee4\u3002""",
     """### \u5c1a\u672a\u501f\u9274\uff08\u4e0b\u4e00\u8f6e\u5019\u9009\uff09
- **\u5199\u4fa7\u810f\u8bb0\u5f55\u666e\u67e5**\uff08P2-2\uff09\uff1a\u6211\u4eec `44h` \u53ea\u7528 1 \u79cd\u5f62\u6001\uff1b\u5bf9\u65b9\u7528 5 \u79cd +
  \u300c**\u88ab\u70b9\u540d\u90a3\u6761\u81ea\u5df1\u5c31\u662f\u810f\u7684**\u300d\u3002
- **\u6570\u636e\u76ee\u5f55\u76d8\u70b9\u4e09\u6863** + `reclaim` \u547d\u4ee4\uff08P3-1\uff0cminor \u5347\u7248\uff09\u3002
- **\uff08\u5df2\u843d\u5730\uff09** `read_failure_note` \u63a5\u7ebf\u4e0e `report --output` \u4e09\u683c\u5f0f\u6b63\u6587\u81ea\u8bc1\u3001
  `tokenize_for_match` \u6539\u59d4\u6258\u3001\u7559\u8bc1\u5668\u8ffd\u52a0\u5931\u8d25\u70b9\u540d \u2014\u2014 **\u5747\u5df2\u5728 v1.9.5 \u5b8c\u6210**\u3002"""),
]
miss = []
for old, new in subs:
    if s.count(old) != 1:
        miss.append((s.count(old), old[:40])); continue
    s = s.replace(old, new, 1)

# ---- 设计纪律补一条（死导入扫描的教训）
anchor = "- **\u300c\u663e\u5f0f 0 \u88ab\u5f53\u7f3a\u7701\u300d\u5df2\u590d\u53d1 6 \u6b21**"
add = ("- **\u300c\u5bfc\u5165\u4f46\u672a\u5728 AST \u91cc\u4f5c\u4e3a `Name` \u51fa\u73b0\u300d\u4e0d\u7b49\u4e8e\u6b7b\u5bfc\u5165**\uff08v1.9.7 \u5b9e\u6d4b\uff09\uff1a\n"
       "  `knowledge_base.py` \u7684 `tokenize` / `_tokenize_cached` / `datetime_fromiso` \u5728\u672c\u6587\u4ef6\u5185\u96f6\u5f15\u7528\uff0c\n"
       "  \u4f46**\u88ab\u5957\u4ef6\u4ee5\u6a21\u5757\u5c5e\u6027\u65b9\u5f0f\u8bbf\u95ee**\uff08`20h` \u7528 `_kb20.tokenize(...)`\uff09\u2014\u2014 \u5c5e**\u518d\u5bfc\u51fa**\u3002\n"
       "  \u626b\u63cf\u5668\u5fc5\u987b\u53e6\u67e5\u300c\u662f\u5426\u88ab\u5916\u90e8\u4ee5\u6a21\u5757\u5c5e\u6027\u5f15\u7528\u300d\uff0c\u5426\u5219\u4f1a\u628a\u300c\u4f9b\u5916\u90e8\u4f7f\u7528\u300d\u8bef\u5224\u6210\u300c\u65e0\u7528\u300d\u3002\n")
assert s.count(anchor) == 1, "discipline anchor = %d" % s.count(anchor)
s = s.replace(anchor, add + anchor, 1)

open(MEM, "w", encoding="utf-8", newline="").write(s)
print("MEMORY.md: %d -> %d (%+d) | \u672a\u547d\u4e2d\uff1a%s"
      % (before, len(s.encode("utf-8")), len(s.encode("utf-8")) - before, miss if miss else "\u65e0"))

# ============================================================ TODO \u8def\u7ebf\u56fe
t = open(TODO, encoding="utf-8", newline="").read()
tsubs = [
    ("> **\u5f53\u524d\u72b6\u6001**\uff1a\u7248\u672c `1.9.6` \uff5c \u65ad\u8a00\u57fa\u7ebf **454/454** \uff5c \u4ea4\u4ed8\u5305 **20 \u6587\u4ef6** \uff5c \u5408\u89c4 **25/25**\n> \uff5c \u96f6\u7b2c\u4e09\u65b9\u4f9d\u8d56 \uff5c \u5e02\u573a\u5305 `180091 B` / MD5 `ddab116d105e43ab4d8ad9c2a084f9f2`",
     "> **\u5f53\u524d\u72b6\u6001**\uff1a\u7248\u672c `1.9.7` \uff5c \u65ad\u8a00\u57fa\u7ebf **462/462** \uff5c \u4ea4\u4ed8\u5305 **20 \u6587\u4ef6** \uff5c \u5408\u89c4 **25/25**\n"
     "> \uff5c \u96f6\u7b2c\u4e09\u65b9\u4f9d\u8d56 \uff5c \u5e02\u573a\u5305 `181765 B` / MD5 `7e2b746b777560d3135304bfb72ea60c`"),
    ("| **`1.9.6`** | **P2-1 \u88c1\u51b3\u843d\u5730\uff08\u6709\u635f\u68c0\u6d4b\u4fa7\uff09**\uff1a\u8f7d\u4f53\u8868\u5220\u8868 \u2192 **\u6574\u6761\u9012\u5f52\u626b**\uff1b\u8131\u654f\u4fa7\u4fdd\u7559\u5e76\u914d\u53cd\u5411\u9501 |",
     "| `1.9.6` | P2-1 \u88c1\u51b3\u843d\u5730\uff08\u6709\u635f\u68c0\u6d4b\u4fa7\uff09\uff1a\u8f7d\u4f53\u8868\u5220\u8868 \u2192 **\u6574\u6761\u9012\u5f52\u626b**\uff1b\u8131\u654f\u4fa7\u4fdd\u7559\u5e76\u914d\u53cd\u5411\u9501 |\n"
     "| **`1.9.7`** | **P2-3 \u9010\u884c\u7cbe\u8bfb\u7b2c\u4e00\u4efd\u6587\u4ef6**\uff08`knowledge_base.py` 1,151 \u884c\uff09\uff1a"
     "import merge \u4e0e stale \u6761\u76ee\u91cd\u590d\uff08v1.7.3 \u6b8b\u7559\uff09+ \u96f6\u6837\u672c\u6210\u529f\u7387\u53e3\u5f84\u7edf\u4e00\uff08\u7b2c 9 \u6b21\uff09+ `--min-hits` \u6321\u8d1f\u6570 + `consult` \u91cd\u8bd5\u8017\u5c3d\u70b9\u540d |"),
]
tmiss = []
for old, new in tsubs:
    if t.count(old) != 1:
        tmiss.append((t.count(old), old[:40])); continue
    t = t.replace(old, new, 1)

# P2-3 \u5c0f\u8282\u52a0\u8fdb\u5ea6
OLD_P23 = "### P2-3 \uff5c\u9010\u884c\u7cbe\u8bfb\u4e09\u4efd\u5927\u6587\u4ef6\u7684**\u903b\u8f91\u5206\u652f**"
assert t.count(OLD_P23) == 1, "P2-3 anchor = %d" % t.count(OLD_P23)
t = t.replace(OLD_P23, OLD_P23 + "\n\n**\u8fdb\u5ea6\uff081/3\uff09**\uff1a`knowledge_base.py`\uff081,151 \u884c\uff09**\u2705 \u5df2\u5b8c\u6210\uff08v1.9.7\uff09** \u2014\u2014 "
              "\u8bfb\u51fa **2 \u6761\u771f\u7f3a\u9677**\uff08import merge \u4e0e stale \u91cd\u590d / \u96f6\u6837\u672c\u6210\u529f\u7387\u53e3\u5f84\u4e0d\u4e00\u81f4\uff09"
              "+ 2 \u9879\u53e3\u5f84\u4e0e\u9759\u9ed8\u4fee\u590d\uff1b\u5269 `self_review.py`\uff081,476\uff09\u4e0e `error_logger.py`\uff081,458\uff09\u3002",
              1)
open(TODO, "w", encoding="utf-8", newline="").write(t)
print("TODO \u8def\u7ebf\u56fe\u5df2\u66f4\u65b0 | \u672a\u547d\u4e2d\uff1a%s" % (tmiss if tmiss else "\u65e0"))

# ============================================================ \u4eca\u65e5\u65e5\u5fd7
add = """
---

## v1.9.7\uff1aP2-3 \u9010\u884c\u7cbe\u8bfb\u7b2c\u4e00\u4efd\u6587\u4ef6\uff08`knowledge_base.py` 1,151 \u884c\uff09

**\u4ea7\u7269**\uff1a`auto-error-recovery.zip` \u2014 14 \u6761\u76ee / 181765 \u5b57\u8282 / MD5 `7e2b746b777560d3135304bfb72ea60c` / \u7248\u672c **1.9.7**
\u65ad\u8a00 **454 \u2192 462** \uff5c \u5408\u89c4 **25/25** \uff5c dist `1.9.7`\uff0820 \u6587\u4ef6 + PACKAGE-MANIFEST / sha256 `d5fa465d2816e708`\uff09\uff5c \u672c\u5730\u5b89\u88c5 IDENTICAL\u3002

### \u65b9\u6cd5
\u9010\u884c\u8bfb\u5b8c 1,151 \u884c\uff0c**\u8fb9\u8bfb\u8fb9\u8bb0\u7591\u70b9**\uff08\u5171 8 \u6761\uff0c\u542b\u540e\u6765\u8bc1\u4f2a\u7684\uff09\uff0c
\u518d\u9010\u6761\u6784\u9020\u6700\u5c0f\u590d\u73b0\u3002**\u76ee\u6807\u662f\u63a2\u9488\u6d4b\u4e0d\u51fa\u7684\u90a3\u4e00\u7c7b**\uff1a
\u5224\u636e\u6307\u5411\u7684\u5bf9\u8c61\u4e0e\u88ab\u5b88\u62a4\u4e8b\u5b9e\u662f\u5426\u540c\u4e00\u3001\u5206\u652f\u6f0f\u5199\u3001\u9ed8\u8ba4\u503c\u62b9\u6389\u300c\u662f\u5426\u63d0\u4f9b\u300d\u3001\u53e3\u5f84\u5728\u4e24\u5904\u6f02\u79fb\u3002

### \u7f3a\u9677 \u2460\u3014data-integrity\u3015`cmd_import` merge \u6f0f `include_stale=True`\uff08**v1.7.3 \u4fee\u590d\u7684\u6b8b\u7559**\uff09
\u5b9e\u6d4b\uff1a\u5e93\u4e2d `kb_0001` \u5df2 stale\uff0c\u5bfc\u5165**\u5185\u5bb9\u5b8c\u5168\u76f8\u540c**\u4f46\u65e0 id \u7684\u6761\u76ee\uff08merge\uff09\u540e\uff0c
\u5e93\u91cc\u53d8\u6210**\u4e24\u6761**\uff08`kb_0001` stale + `kb_0002` active\uff0cpattern \u4e00\u5b57\u4e0d\u5dee\uff09\u3002
\u800c `cmd_add --force` \u65e9\u5df2\u4fee\u597d\uff08`action=updated, total=1`\uff09\u2014\u2014 **\u53ea\u4fee\u4e86\u4e00\u4e2a\u5165\u53e3**\u3002
\u540e\u679c\u4e0e `next_id` \u7684 docstring \u6240\u8b66\u544a\u7684\u4e00\u81f4\uff1a\u4e24\u6761\u540c\u5185\u5bb9\u6761\u76ee\u4f1a\u8ba9 `mark-stale`/`prune`/`resolve --kb-id` \u53ea\u547d\u4e2d\u7b2c\u4e00\u6761\u3002
\u2192 \u53ea\u52a0 `include_stale=True`\uff0c**\u4e0d\u6539 status \u7684\u5904\u7f6e**\uff08status \u4ecd\u8d70 `provided` \u8bed\u4e49\uff09\u3002

### \u7f3a\u9677 \u2461\u3014correctness\u3015\u96f6\u6837\u672c\u300c\u6210\u529f\u7387\u300d\u4e24\u5904\u5b9e\u73b0\u3001\u4e24\u4e2a\u7b54\u6848\uff08**\u7b2c 9 \u6b21**\uff09
`top --sort success_rate` \u7ed9 `0.0`\uff0c`stats` \u7ed9 `None`\u3002\u540e\u679c\uff1a\u628a\u300c\u4ece\u672a\u9a8c\u8bc1\u300d\uff080/0\uff09\u4e0e
\u300c\u9a8c\u8bc1\u5168\u5931\u8d25\u300d\uff080/3\uff09\u90fd\u5370\u6210 `0.0`\uff0c**\u65e0\u6cd5\u533a\u5206\u300c\u6837\u672c\u4e0d\u8db3\u300d\u4e0e\u300c\u786e\u5b9e\u4e0d\u884c\u300d**\u3002
\u2192 `_success_rate` \u96f6\u6837\u672c\u8fd4 `None`\uff1b**\u6392\u5e8f\u952e\u5206\u79bb**\u4e3a `_success_rate_sort_key`\uff08\u96f6\u6837\u672c\u53d6 `-1.0`\uff0c
\u6392\u5728\u6240\u6709\u6709\u6837\u672c\u4e4b\u540e\uff1b\u2014\u2014 `0.0` \u662f\u300c\u771f\u5b9e 0%\u300d\u7684\u5408\u6cd5\u53d6\u503c\uff0c\u4e0d\u80fd\u62ff\u6765\u5f53\u54e8\u5175\uff09\uff1b
\u8f93\u51fa\u65b0\u589e `sample_size`\u3002**\u8fd9\u662f\u672c\u7248\u672c\u552f\u4e00\u7684\u8f93\u51fa\u53e3\u5f84\u53d8\u66f4**\uff08\u5df2\u8bb0\u5165 `RELEASE.md`\uff09\u3002

### \u7f3a\u9677 \u2462/\u2463
`--min-hits` \u672a\u6321\u8d1f\u6570\uff08\u2192 `nonneg_int`\uff09\uff1b`consult` \u91cd\u8bd5\u8017\u5c3d\u540e**\u9759\u9ed8\u4e22\u4e00\u6b21\u547d\u4e2d**
\uff08\u2192 `for...else` \u91cc stderr \u70b9\u540d\uff0c\u4e0e v1.9.5 \u7684\u300c\u7559\u8bc1\u8ffd\u52a0\u5931\u8d25\u70b9\u540d\u300d\u540c\u4e00\u53e3\u5f84\uff09\u3002

### \u65ad\u8a00 8 \u6761 + \u53cd\u5411\u8bc1\u660e 7/7
`52a`\uff08merge\u2192stale \u5fc5\u987b\u5e76\u5165\uff09/ `52b`\uff08active \u884c\u4e3a\u4e0d\u53d8\uff09/ `52c`\uff08\u96f6\u6837\u672c None\uff09/
**`52d`\uff08`stats` \u4e0e `top` \u5fc5\u987b\u7ed9\u540c\u4e00\u7b54\u6848 \u2014\u2014 \u4ea4\u53c9\u4e00\u81f4\u6027\u9501\uff09**/ `52e`\uff08\u6709\u6837\u672c\u7ed9\u771f\u503c\uff09/
`52f`\uff08\u8d1f\u6570 rc=2\uff09/ `52g`\uff08consult \u70b9\u540d\uff09/ `52h`\uff08\u6b63\u5e38\u9759\u9ed8\uff09\u3002

**M48\u2013M54 \u5168\u90e8\u6309\u9884\u671f\u8f6c\u7ea2**\uff0c\u8fd8\u539f\u540e md5 \u9010\u5b57\u8282\u56de\u57fa\u7ebf \u2705
\u5176\u4e2d **`M50`/`M51` \u53ea\u70b9\u4eae\u4e00\u628a\u9501** \u2014\u2014 \u8bf4\u660e `52d`\uff08\u4ea4\u53c9\u4e00\u81f4\u6027\uff09\u4e0e `52e`\uff08\u53cd\u5411\uff09\u5206\u5de5\u6e05\u6670\u3002

### \u8bda\u5b9e\u8bb0\u8d26\uff08\u4e24\u6761\uff09
1. **\u6b7b\u5bfc\u5165\u626b\u63cf\u8bef\u62a5**\uff1aAST \u626b\u63cf\u628a `tokenize` / `_tokenize_cached` / `datetime_fromiso`
   \u62a5\u4e3a\u300c\u672a\u4f7f\u7528\u300d\uff0c\u5dee\u70b9\u5220\u6389 \u2014\u2014 \u5b83\u4eec\u662f**\u88ab\u5957\u4ef6\u4ee5\u6a21\u5757\u5c5e\u6027\u8bbf\u95ee\u7684\u518d\u5bfc\u51fa\u7b26\u53f7**
   \uff08`20h` \u7528 `_kb20.tokenize("alpha beta gamma")`\uff09\u3002
   \u6559\u8bad\uff1a**\u300c\u5bfc\u5165\u4f46\u672a\u5728 AST \u91cc\u4f5c\u4e3a `Name` \u51fa\u73b0\u300d\u2260 \u6b7b\u5bfc\u5165**\u3002
2. **\u5957\u4ef6\u8017\u65f6\u4ece 93s \u6da8\u5230 154\u2013176s**\uff1a\u672c\u8f6e\u65b0\u589e\u7684 `52g`/`52h` \u53ea\u591a\u8dd1 2 \u6b21\u8fdb\u7a0b\u5185
   `consult`\uff08\u5e93\u4ec5 3 \u6761\uff09\uff0c**\u4e0d\u8db3\u4ee5\u89e3\u91ca**\u3002\u539f\u56e0**\u672a\u67e5\u6e05**\uff0c\u7591\u4e3a\u673a\u5668\u8d1f\u8f7d\u3002**\u767b\u8bb0\u4e3a\u5f85\u67e5\u9879\u3002**

### \u8fdb\u5ea6
**P2-3 \u9010\u884c\u7cbe\u8bfb\uff1a1/3 \u6587\u4ef6\u5b8c\u6210** \u2192 \u5269 `self_review.py`\uff081,476\uff09\u4e0e `error_logger.py`\uff081,458\uff09\uff1b
\u53e6\u6709 P2-2\uff08\u5199\u4fa7\u810f\u8bb0\u5f55 5 \u5f62\u6001\uff09\u3001P3-1\uff08`reclaim`\uff0cminor\uff09\u3001L-1\uff08\u8de8\u5e73\u53f0\uff0c\u73af\u5883\u53d7\u9650\uff09\u3001A-1\uff08\u5bf9\u65b9 8 \u6761\u5b9e\u9524\u590d\u6838\uff09\u3002
"""
with open(LOG, "a", encoding="utf-8", newline="") as f:
    f.write(add)
print("\u65e5\u5fd7\u5df2\u8ffd\u52a0")
