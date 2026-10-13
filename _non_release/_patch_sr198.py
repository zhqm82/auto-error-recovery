# -*- coding: utf-8 -*-
"""v1.9.8 修复（self_review.py 逐行精读）：8 项，跨 3 个文件。

写成文件而不是 heredoc —— heredoc 会把替换文本里的 \\n 破坏成字面 /n（v1.9.5 踩过两次）。
"""
import os

ROOT = os.path.join("auto-error-recovery", "scripts")
COMMON = os.path.join(ROOT, "common.py")
SR = os.path.join(ROOT, "self_review.py")
KB = os.path.join(ROOT, "knowledge_base.py")


def patch(path, subs):
    raw = open(path, "rb").read().decode("utf-8")
    crlf = raw.count("\r\n") > 0
    s = raw.replace("\r\n", "\n")
    for old, new in subs:
        n = s.count(old)
        assert n == 1, "%s: want 1 got %d :: %r" % (path, n, old[:70])
        s = s.replace(old, new, 1)
    open(path, "wb").write((s.replace("\n", "\r\n") if crlf else s).encode("utf-8"))
    print("  ok", path, "(crlf=%s)" % crlf)


# ============================================================ common.py
# 缺陷 5：「成功率」三处实现 → 收敛到单一出口
patch(COMMON, [(
    'def count_lossy_records(records):',
    '''def success_rate(success, fail):
    """成功率单一出口；**零样本返回 `None`** —— 「没数据」不等于「0% 成功」（v1.9.8）。

    为什么必须收成一份：本语义此前在**三处**各写一遍 ——
      · `knowledge_base._success_rate`（`top --sort success_rate` 用）
      · `knowledge_base.cmd_stats` 的 `overall_success_rate`
      · `self_review._kb_summary` 的 `overall_success_rate`
    而前两处在 v1.9.7 之前**已经漂移过**：一处零样本给 `0.0`、另一处给 `None`
    （「同一语义两处实现、然后各自漂移」的第 9 次）。当时只统一了那两处，
    第三处**靠巧合**与它们一致 —— 靠巧合的一致不是一致。

    故本轮把三处全部改走本出口：新增第四处时也只能走这里。
    返回**未取整**的原始比率（各调用点按自己的精度 `round`），
    因为「取整到几位」是展示决定，不是语义的一部分。
    """
    denom = success + fail
    return (success / denom) if denom else None


def count_lossy_records(records):''')])

# ============================================================ knowledge_base.py
patch(KB, [(
    '''def _success_rate(entry):
    """\u4fee\u590d\u6210\u529f\u7387\uff1b**\u96f6\u6837\u672c\u8fd4\u56de `None`** \u2014\u2014 \u300c\u6ca1\u6570\u636e\u300d\u4e0d\u7b49\u4e8e\u300c0% \u6210\u529f\u300d\u3002''',
    '''def _success_rate(entry):
    """\u4fee\u590d\u6210\u529f\u7387\uff1b**\u96f6\u6837\u672c\u8fd4\u56de `None`** \u2014\u2014 \u300c\u6ca1\u6570\u636e\u300d\u4e0d\u7b49\u4e8e\u300c0% \u6210\u529f\u300d\u3002'''),
    ('''    s = entry.get("success_count", 0)
    f = entry.get("fail_count", 0)
    denom = s + f
    return (s / denom) if denom else None


def _success_rate_sort_key(entry):''',
     '''    # v1.9.8：改走 common.success_rate 单一出口（本语义全库三处实现之一）。
    return success_rate(entry.get("success_count", 0), entry.get("fail_count", 0))


def _success_rate_sort_key(entry):'''),
    ('''    denom = total_success + total_fail
    overall_rate = (total_success / denom) if denom else None''',
     '''    # v1.9.8：改走 common.success_rate 单一出口（与 _success_rate / _kb_summary 同源）。
    overall_rate = success_rate(total_success, total_fail)'''),
    ('                    nonneg_int,   # argparse type= 校验器（v1.9.3）',
     '                    nonneg_int,   # argparse type= 校验器（v1.9.3）\n'
     '                    success_rate,  # 成功率单一出口（v1.9.8：全库三处实现收敛）'),
])

# ============================================================ self_review.py
patch(SR, [
    # 缺陷 1：LockTimeout 兜底缺失
    ("    read_failure_note, # 「记录读不了」的机器可读告警（v1.9.5）\n)",
     "    read_failure_note, # 「记录读不了」的机器可读告警（v1.9.5）\n"
     "    success_rate,      # 成功率单一出口（v1.9.8）\n"
     "    LockTimeout,       # 锁超时的结构化出口（v1.9.8：与 error_logger/knowledge_base 一致）\n)"),
    ('''if __name__ == "__main__":
    main()''',
     '''if __name__ == "__main__":
    try:
        main()
    except LockTimeout as _e:
        # 写锁拿不到时不能抛栈了事（v1.9.8 修复）：调用方（人或 Agent）需要的是
        # **可执行的下一步**，而 traceback 会把信息埋在几百字节噪音里 ——
        # 且它**违反「stdout 恒为带 ok 的 JSON」这一契约**（rc=1、stdout 为空）。
        # 缺陷背景：`error_logger` / `knowledge_base` 早在 v1.0.0 就有这个兜底，
        # **本文件漏了** —— 而本文件的 `cmd_guardrails` 正是 `@locked`。
        # 实测：手工放置锁文件后 `guardrails --dry-run` → rc=1 + 裸栈；
        # 同场景 `knowledge_base add` → rc=2 + `{"ok": false, "error_type": "lock_timeout"}`。
        # 又一次「只修一个入口 = 同一缺陷类复发」。
        print(json.dumps({
            "ok": False, "error": str(_e), "error_type": "lock_timeout",
            "action": "等待锁自动失效后重试；勿删除数据文件、勿绕过锁直接写入。",
        }, ensure_ascii=False, indent=2))
        raise SystemExit(2)'''),
    # 缺陷 2：guardrails --days 0
    ('    days = getattr(args, "days", 30) or 30',
     '    # 显式 0 = 零天窗口（v1.9.8 修复）。旧写法 `getattr(args, "days", 30) or 30`\n'
     '    # 把 `--days 0` 静默换成 30 —— 这是 v1.9.3 那一轮修复的**漏网**：\n'
     '    # 当时改掉了 5 处 `args.days or N`，而这一处是 `getattr(...) or N` 形态，\n'
     '    # 元守卫 `45e` 只找 `Attribute or Constant`，**看不见 `Call or Constant`**。\n'
     '    # 实测：`guardrails --days 0` 的载荷印 `period_days: 30`（谎报窗口）。\n'
     '    # 本轮同时扩展 `45e` 覆盖 `getattr(args, ...) or N`，并新增 `53b` 行为锁。\n'
     '    days = getattr(args, "days", 30)'),
    # 缺陷 4：rotate_reports 的 kept 少算 unreadable
    ('''    if len(files) <= keep:
        return [], len(files), [], unreadable
    doomed = files[keep:]
    if dry_run:
        return doomed, len(files) - len(doomed), [], unreadable''',
     '''    # ⚠️ `kept` 必须把 `unreadable` 也算进去（v1.9.8 修复）。
    # docstring 声明「`kept` 的语义保持不变（**仍在盘上的份数**）」，但旧算式
    # `len(files) - len(removed)` 里 `files` 已被替换成「**可排序的**那些」
    # （见上方 `files = [_n for _m, _n in entries]`），于是 unreadable 被漏掉。
    # 实测：4 个可排序报告 + 1 个目录（unreadable），`--keep 2` → 载荷印 `kept: 2`，
    # 而 `ls reports/` 有 **3** 项 —— 账面比实际少 1。
    # 这与 `failed ⊆ kept` 那条注释是同一件事的两面：盘上有什么，账面就该有什么。
    _on_disk = len(files) + len(unreadable)
    if _on_disk <= keep:
        return [], _on_disk, [], unreadable
    doomed = files[keep:]
    if dry_run:
        return doomed, _on_disk - len(doomed), [], unreadable'''),
    ('    return removed, len(files) - len(removed), failed, unreadable',
     '    return removed, _on_disk - len(removed), failed, unreadable'),
    # 缺陷 5：_kb_summary 的成功率走单一出口
    ('    rate = round(ts / (ts + tf), 3) if (ts + tf) else None',
     '    # v1.9.8：改走 common.success_rate 单一出口（本语义全库三处实现之一）。\n'
     '    # 此前它与 cmd_stats / _success_rate 各写一份 —— 靠**巧合**一致。\n'
     '    _rate = success_rate(ts, tf)\n'
     '    rate = round(_rate, 3) if _rate is not None else None'),
    # 缺陷 6：--keep 未挡负数
    ('''    p_rep.add_argument("--keep", type=int, default=0,''',
     '''    # v1.9.8：改 nonneg_int（旧写法 type=int 放行负数，而负数在任何一处都没有合理语义
    # —— `keep <= 0` 会静默变成「不轮转」，与 `0` 的行为**相同**却看不出来）。
    # 与 --days / --top / --n / --min-hits 统一口径。
    p_rep.add_argument("--keep", type=nonneg_int, default=0,'''),
    # 缺陷 7：死导入 timezone
    ('from datetime import datetime, timezone, timedelta',
     'from datetime import datetime, timedelta'),
    # 缺陷 8：函数内重复 import re（顶部已有）
    ('''    import re as _re
    try:
        import sys as _sys
        _guard_dir = os.path.dirname(os.path.abspath(__file__))
        if _guard_dir not in _sys.path:
            _sys.path.insert(0, _guard_dir)  # 去重：避免重复插入让 sys.path 无界增长
        # 上方原本是一行裸 insert：每次调用都插一次，长驻进程里 sys.path 会不断膨胀。
        import error_analyzer''',
     '''    # v1.9.8：删掉此处的 `import re as _re` —— 文件顶部已有同名的模块级导入，
    # 函数内再导一次是同一件事的两处写法（本仓库的高频缺陷类）。
    try:
        import sys as _sys
        _guard_dir = os.path.dirname(os.path.abspath(__file__))
        if _guard_dir not in _sys.path:
            _sys.path.insert(0, _guard_dir)  # 去重：避免重复插入让 sys.path 无界增长
        # 上方原本是一行裸 insert：每次调用都插一次，长驻进程里 sys.path 会不断膨胀。
        import error_analyzer'''),
])

print("\n8 项修复已落盘")
