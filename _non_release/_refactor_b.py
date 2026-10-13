# -*- coding: utf-8 -*-
"""Batch B：三个 CLI 的 `main()` 分派链（if/elif ×32）→ 单张登记表。

纯结构精简：分派目标、`bare_invocation` 兜底语义、`--help` 渲染（由 argparse 的
subparsers 生成，未改）全部不变。新增命令从此只登记一处。
"""
import io
import os

S = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                 "auto-error-recovery", "scripts")


def read(p):
    with io.open(p, encoding="utf-8", newline="") as f:
        raw = f.read()
    assert "\r\n" not in raw, "%s 应为 LF" % p
    return raw


def write(p, s):
    with io.open(p, "w", encoding="utf-8", newline="") as f:
        f.write(s)


def sub(s, old, new, label, count=1):
    n = s.count(old)
    assert n == count, "[%s] 锚点命中 %d，期望 %d" % (label, n, count)
    return s.replace(old, new, count)


DISPATCH = '''    args = parser.parse_args()
    # 子命令分派表（2026-10-13 重构）：新增命令只在此登记一处。
    # 此前是 13/10/9 条 if/elif 链 —— 同一形态重复数十行，漏写一条只会静默落到
    # `bare_invocation`，而登记表让「有哪些命令」在一处可见。
    _handlers = {%s
    }
    _handler = _handlers.get(args.action)
    if _handler is None:
        bare_invocation(parser)   # 裸调用 / 未知子命令：统一出口
    else:
        _handler(args)'''

# ---------------- error_logger.py ----------------
P = os.path.join(S, "error_logger.py")
s = read(P)
OLD = '''    args = parser.parse_args()
    if args.action == "log":
        cmd_log(args)
    elif args.action == "feedback":
        cmd_feedback(args)
    elif args.action == "self-review":
        cmd_self_review(args)
    elif args.action == "query":
        cmd_query(args)
    elif args.action == "hotspots":
        cmd_hotspots(args)
    elif args.action == "stats":
        cmd_stats(args)
    elif args.action == "metrics":
        cmd_metrics(args)
    elif args.action == "resolve":
        cmd_resolve(args)
    elif args.action == "verify":
        cmd_verify(args)
    elif args.action == "delete":
        cmd_delete(args)
    elif args.action == "purge":
        cmd_purge(args)
    elif args.action == "archive":
        cmd_archive(args)
    elif args.action == "reclaim":
        cmd_reclaim(args)
    else:
        bare_invocation(parser)'''
NEW = DISPATCH % '''
        "log": cmd_log, "feedback": cmd_feedback, "self-review": cmd_self_review,
        "query": cmd_query, "hotspots": cmd_hotspots, "stats": cmd_stats,
        "metrics": cmd_metrics, "resolve": cmd_resolve, "verify": cmd_verify,
        "delete": cmd_delete, "purge": cmd_purge, "archive": cmd_archive,
        "reclaim": cmd_reclaim,'''
s = sub(s, OLD, NEW, "el dispatch")
write(P, s)
print("✓ error_logger.py：13 条 if/elif → 登记表")

# ---------------- knowledge_base.py ----------------
P = os.path.join(S, "knowledge_base.py")
s = read(P)
OLD = '''    args = parser.parse_args()
    if args.action == "add":
        cmd_add(args)
    elif args.action == "query":
        cmd_query(args)
    elif args.action == "list":
        cmd_list(args)
    elif args.action == "top":
        cmd_top(args)
    elif args.action == "preflight":
        cmd_preflight(args)
    elif args.action == "mark-stale":
        cmd_mark_stale(args)
    elif args.action == "prune":
        cmd_prune(args)
    elif args.action == "stats":
        cmd_stats(args)
    elif args.action == "export":
        cmd_export(args)
    elif args.action == "import":
        cmd_import(args)
    else:
        bare_invocation(parser)'''
NEW = DISPATCH % '''
        "add": cmd_add, "query": cmd_query, "list": cmd_list, "top": cmd_top,
        "preflight": cmd_preflight, "mark-stale": cmd_mark_stale,
        "prune": cmd_prune, "stats": cmd_stats, "export": cmd_export,
        "import": cmd_import,'''
s = sub(s, OLD, NEW, "kb dispatch")
write(P, s)
print("✓ knowledge_base.py：10 条 if/elif → 登记表")

# ---------------- self_review.py ----------------
P = os.path.join(S, "self_review.py")
s = read(P)
OLD = '''    args = parser.parse_args()
    if args.action == "checklist":
        cmd_checklist(args)
    elif args.action == "review":
        cmd_review(args)
    elif args.action == "stale-check":
        cmd_stale_check(args)
    elif args.action == "improvement-plan":
        cmd_improvement_plan(args)
    elif args.action == "report":
        cmd_report(args)
    elif args.action == "trend":
        cmd_trend(args)
    elif args.action == "blind-spots":
        cmd_blind_spots(args)
    elif args.action == "session-start":
        cmd_session_start(args)
    elif args.action == "guardrails":
        cmd_guardrails(args)
    else:
        bare_invocation(parser)'''
NEW = DISPATCH % '''
        "checklist": cmd_checklist, "review": cmd_review,
        "stale-check": cmd_stale_check, "improvement-plan": cmd_improvement_plan,
        "report": cmd_report, "trend": cmd_trend, "blind-spots": cmd_blind_spots,
        "session-start": cmd_session_start, "guardrails": cmd_guardrails,'''
s = sub(s, OLD, NEW, "sr dispatch")
write(P, s)
print("✓ self_review.py：9 条 if/elif → 登记表")

print("\nBatch B 完成。")
