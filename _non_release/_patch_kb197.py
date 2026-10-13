# -*- coding: utf-8 -*-
"""P2-3 第一份文件（knowledge_base.py）逐行精读的修复：5 项。

写成文件而不是 heredoc —— heredoc 会把替换文本里的 \\n 破坏成字面 /n（v1.9.5 踩过两次）。
"""
import os

P = os.path.join("auto-error-recovery", "scripts", "knowledge_base.py")
raw = open(P, "rb").read().decode("utf-8")
crlf = raw.count("\r\n") > 0
s = raw.replace("\r\n", "\n")

SUBS = []

# ============================================================ 缺陷 1：import merge 漏 include_stale
SUBS.append((
'''            # add 一直有 find_duplicate 内容去重，merge 却只按 id 判——两条写入口径不一致。
            # 这里补上：内容高度相似时**并入**已有条目（走与上面相同的 provided 语义），
            # 而不是新增一条。相似度阈值与 add 一致（0.7），保证两处口径不漂移。
            _dup, _dup_score = find_duplicate(kb, e.get("pattern", ""), e.get("fix", ""))''',
'''            # add 一直有 find_duplicate 内容去重，merge 却只按 id 判——两条写入口径不一致。
            # 这里补上：内容高度相似时**并入**已有条目（走与上面相同的 provided 语义），
            # 而不是新增一条。相似度阈值与 add 一致（0.7），保证两处口径不漂移。
            #
            # ⚠️ include_stale=True（v1.9.7 修复；这是 v1.7.3 那一次修复的**残留**）。
            # 缺陷实证：库中 kb_0001 已标记 stale，导入一份**内容完全相同**但无 id 的条目
            # （merge）→ added=1、merged_duplicates=0，库中变成**两条**
            # （kb_0001 stale + kb_0002 active，pattern 一字不差）。
            # 而 cmd_add --force 早在 v1.7.3 就修好了同一件事（传 include_stale=True，
            # 走 updated 分支、total 仍为 1）——**只修了一个入口**，正是本仓库反复复发的
            # 「只修一个入口 = 同一缺陷类复发」。后果与 next_id 的 docstring 所警告的一致：
            # 两条同内容条目会让 mark-stale / prune / resolve --kb-id 只命中遍历到的第一条。
            # 注意 status 的处置**不因此改变**：仍按 `provided` 语义——
            # 导入方没声明 status，就不动库里的 status（诚实：没给就是没给）。
            _dup, _dup_score = find_duplicate(kb, e.get("pattern", ""), e.get("fix", ""),
                                              include_stale=True)'''))

# ============================================================ 缺陷 2：零样本成功率两处口径
SUBS.append((
'''def _success_rate(entry):
    s = entry.get("success_count", 0)
    f = entry.get("fail_count", 0)
    denom = s + f
    return (s / denom) if denom else 0.0''',
'''def _success_rate(entry):
    """修复成功率；**零样本返回 `None`** —— 「没数据」不等于「0% 成功」。

    v1.9.7 修复：此前零样本返回 0.0，而 `cmd_stats` 对**同一情形**返回 None
    （`overall_rate = (total_success / denom) if denom else None`）——
    **同一语义两处实现、给出两个答案**（本仓库该类缺陷的**第 9 次**）。

    后果是使用者分不清两种截然不同的状态：`top --sort success_rate` 把
    「**从未被验证过**」的条目（0/0）与「**验证过、三次全失败**」的条目（0/3）
    都印成 `0.0`，而后者恰恰是最该被怀疑的。现统一为 None，并另给 `sample_size`
    让调用方能区分「样本不足」与「确实不行」。
    """
    s = entry.get("success_count", 0)
    f = entry.get("fail_count", 0)
    denom = s + f
    return (s / denom) if denom else None


def _success_rate_sort_key(entry):
    """**排序专用**键：零样本排在所有有样本的条目**之后**（未知 ≠ 好）。

    展示口径与排序口径必须分开：展示给 `None`（诚实），而 `None` 不能参与
    `list.sort`（会 TypeError）。取 -1.0 而非 0.0 —— 0.0 是「真实 0%」的合法取值，
    用它当零样本的哨兵会把「未知」与「最差」混在同一个名次上。
    """
    r = _success_rate(entry)
    return -1.0 if r is None else r'''))

SUBS.append((
'''    if args.sort == "success_rate":
        entries.sort(key=_success_rate, reverse=True)
        key_fn = lambda e: {"id": e["id"], "success_rate": round(_success_rate(e), 3),
                            "success_count": e.get("success_count", 0), "fail_count": e.get("fail_count", 0),
                            "hits": e.get("hit_count", 0), "pattern": e["pattern"], "fix": e["fix"]}
    else:
        entries.sort(key=lambda e: e.get("hit_count", 0), reverse=True)
        key_fn = lambda e: {"id": e["id"], "hits": e.get("hit_count", 0), "pattern": e["pattern"], "fix": e["fix"]}''',
'''    if args.sort == "success_rate":
        # 排序与展示分开（v1.9.7）：零样本排最后，展示为 None —— 见 _success_rate_sort_key。
        entries.sort(key=_success_rate_sort_key, reverse=True)

        def key_fn(e):
            _r = _success_rate(e)
            return {"id": e["id"],
                    "success_rate": round(_r, 3) if _r is not None else None,
                    "sample_size": e.get("success_count", 0) + e.get("fail_count", 0),
                    "success_count": e.get("success_count", 0),
                    "fail_count": e.get("fail_count", 0),
                    "hits": e.get("hit_count", 0),
                    "pattern": e["pattern"], "fix": e["fix"]}
    else:
        entries.sort(key=lambda e: e.get("hit_count", 0), reverse=True)

        def key_fn(e):
            return {"id": e["id"], "hits": e.get("hit_count", 0),
                    "pattern": e["pattern"], "fix": e["fix"]}'''))

# ============================================================ 缺陷 3：--min-hits 未挡负数
SUBS.append((
'''    p_prune.add_argument("--min-hits", type=int, default=0, help="命中数低于此值且超期则标记过时")''',
'''    # v1.9.7：改 nonneg_int。旧写法 type=int 放行负数，而负数在任何一处都没有合理语义
    # （`hits <= -5` 恒为假 = 静默变成「不因低命中判过时」，与 0 的行为**不同**却看不出来）。
    # 与 --top / --n / --days / --limit 等数值参数统一口径。
    p_prune.add_argument("--min-hits", type=nonneg_int, default=0,
                         help="命中数低于此值且超期则标记过时（默认 0；负数非法）")'''))

# ============================================================ 缺陷 4：consult 重试耗尽静默
SUBS.append((
'''        ents = _live(kb)  # 确被并发覆盖：换最新快照再抬一次（仍是同一个目标值）
        if not ents:
            return []
    return _tips_by_ids(kb, picked)''',
'''        ents = _live(kb)  # 确被并发覆盖：换最新快照再抬一次（仍是同一个目标值）
        if not ents:
            return []
    else:
        # 重试耗尽仍未达目标（v1.9.7 修复）：**必须点名**，不得静默丢一次命中。
        # 与 v1.9.5 的「留证追加失败逐项点名」同一口径——`_HIT_WRITE_ATTEMPTS` 的注释
        # 写着「靠重试兜住，而不是静默丢一次命中」，但重试**本身也可能全部失败**，
        # 那时旧实现直接 `return`（调用方拿到的 tips 与命中未落盘完全同形）。
        # 命中计数是 prune 判「长期零命中」的唯一信号，静默丢失会让该信号永不到达。
        # 走 stderr（stdout 的 JSON 契约不受影响），并给出可执行的下一步。
        sys.stderr.write(
            "[aer] 命中计数落盘未确认：重试 %d 次后仍未达目标值，本次检索的命中可能未计入。\\n"
            "      目标条目：%s\\n"
            "      并发写入过密时属预期；若反复出现，请检查数据目录是否可写。\\n"
            % (_HIT_WRITE_ATTEMPTS, ", ".join(sorted(target))))
    return _tips_by_ids(kb, picked)'''))

# ============================================================ 缺陷 5：死导入
# ⚠️ 只删**确定无再导出用途**的标准库符号。
# 反例（不可删）：`tokenize` / `_tokenize_cached` 虽在本文件内不出现为 Name，
# 但**被套件通过模块属性访问**（`20h` 用 `_kb20.tokenize("alpha beta gamma")`），
# 属「再导出」——删掉会让 `20h` 直接 AttributeError。
# 这条也说明：**「导入但未在 AST 里作为 Name 出现」不等于死导入**，
# 必须另查「是否被外部以模块属性方式引用」。
SUBS.append((
'''import argparse
import csv
import functools
import json
import os
import re
from datetime import datetime, timezone, timedelta''',
'''import argparse
import csv
import json
import os
import re
import sys
from datetime import datetime'''))

# ============================================================ 应用
miss = []
for old, new in SUBS:
    n = s.count(old)
    if n != 1:
        miss.append((n, old[:60]))
        continue
    s = s.replace(old, new, 1)

if miss:
    print("未命中：")
    for n, t in miss:
        print("   x%d  %r" % (n, t))
    raise SystemExit(1)

# sys 现在被用到（缺陷 4 的 stderr 点名）——确认它已导入
assert "\nimport sys\n" in s, "sys 未导入但缺陷 4 需要它"

open(P, "wb").write((s.replace("\n", "\r\n") if crlf else s).encode("utf-8"))
print("5 项修复已落盘 (crlf=%s)" % crlf)
