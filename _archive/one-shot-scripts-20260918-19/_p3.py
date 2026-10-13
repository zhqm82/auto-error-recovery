# -*- coding: utf-8 -*-
"""error_logger.py：三处记录构造收敛到 common.make_record 单一出口。"""
import io
import os
import py_compile
import re

P = r"C:\Users\steven\.workbuddy\skills\auto-error-recovery\scripts\error_logger.py"
src = io.open(P, encoding="utf-8").read()
orig = src


def sub1(text, old, new, tag):
    n = text.count(old)
    if n != 1:
        raise SystemExit("ANCHOR FAIL [%s]: count=%d" % (tag, n))
    return text.replace(old, new, 1)


# import 增补
src = sub1(src,
           "    error_log_path,\n    archive_log_path,\n)",
           "    error_log_path,\n    archive_log_path,\n    make_record,\n)",
           "import")

# --- cmd_log ---
src = sub1(src,
           '    record = {\n'
           '        "id": uuid.uuid4().hex[:12],\n'
           '        "timestamp": now_iso(),\n'
           '        "kind": "error",  # error | feedback | self_review\n'
           '        "type": args.type,\n'
           '        "severity": args.severity,\n'
           '        "message": args.message,\n'
           '        "context": args.context or "",\n'
           '        "root_cause": args.root_cause or "unclassified",\n'
           '        "reflection": args.reflection or "",\n'
           '        "tool": args.tool or "",\n'
           '        "command": args.cmd or "",\n'
           '        "task": args.task or "",\n'
           '        "project": args.project or "",\n'
           '        "fingerprint": _fingerprint(args.message, args.type),\n'
           '        "status": "open",\n'
           '        "resolution": "",\n'
           '        "resolved_at": "",\n'
           '        "evidence": "",\n'
           '    }\n',
           '    record = make_record(\n'
           '        "error", args.type, args.message,\n'
           '        severity=args.severity,\n'
           '        context=args.context,\n'
           '        root_cause=args.root_cause,\n'
           '        reflection=args.reflection,\n'
           '        tool=args.tool,\n'
           '        command=args.cmd,\n'
           '        task=args.task,\n'
           '        project=args.project,\n'
           '        fingerprint=_fingerprint(args.message, args.type),\n'
           '    )\n',
           "cmd_log")

# --- cmd_feedback ---
src = sub1(src,
           '    record = {\n'
           '        "id": uuid.uuid4().hex[:12],\n'
           '        "timestamp": now_iso(),\n'
           '        "kind": "feedback",\n'
           '        "type": "user_feedback",\n'
           '        "message": args.message,\n'
           '        "context": args.context or "",\n'
           '        "root_cause": "user_feedback",\n'
           '        "reflection": "",\n'
           '        "tool": "",\n'
           '        "command": "",\n'
           '        "task": args.task or "",\n'
           '        "project": args.project or "",\n'
           '        # v1.7.0：补齐字段。此前 feedback 记录没有 severity/project/fingerprint，\n'
           '        # 导致最有价值的用户反馈信号在 stats.by_severity / by_project 分析中完全不可见。\n'
           '        "severity": args.severity,\n'
           '        "fingerprint": _fingerprint(args.message, "user_feedback"),\n'
           '        "status": "open",\n'
           '        "resolution": "",\n'
           '        "resolved_at": "",\n'
           '        "evidence": "",\n'
           '    }\n',
           '    # 公共字段由 make_record 统一填充（v1.7.0 之前 feedback 缺\n'
           '    # severity/project/fingerprint，导致反馈信号在统计里完全不可见；\n'
           '    # 集中到单一出口后，新增字段不会再漏掉某一类记录）。\n'
           '    record = make_record(\n'
           '        "feedback", "user_feedback", args.message,\n'
           '        context=args.context,\n'
           '        root_cause="user_feedback",\n'
           '        task=args.task,\n'
           '        project=args.project,\n'
           '        severity=args.severity,\n'
           '        fingerprint=_fingerprint(args.message, "user_feedback"),\n'
           '    )\n',
           "cmd_feedback")

# --- cmd_self_review ---
src = sub1(src,
           '    record = {\n'
           '        "id": uuid.uuid4().hex[:12],\n'
           '        "timestamp": now_iso(),\n'
           '        "kind": "self_review",\n'
           '        "type": "self_review",\n'
           '        "message": args.finding,\n'
           '        "context": "",\n'
           '        "root_cause": args.root_cause or "unclassified",\n'
           '        "reflection": args.reflection or "",\n'
           '        "tool": "",\n'
           '        "command": "",\n'
           '        "task": args.task or "",\n'
           '        # v1.7.0：补齐 project / evidence，与 log 记录保持字段一致\n'
           '        "project": args.project or "",\n'
           '        "evidence": "",\n'
           '        "severity": args.severity or "medium",\n'
           '        "fingerprint": _fingerprint(args.finding, "self_review"),\n'
           '        "status": "open",\n'
           '        "resolution": "",\n'
           '        "resolved_at": "",\n'
           '    }\n',
           '    record = make_record(\n'
           '        "self_review", "self_review", args.finding,\n'
           '        root_cause=args.root_cause,\n'
           '        reflection=args.reflection,\n'
           '        task=args.task,\n'
           '        project=args.project,\n'
           '        severity=args.severity,\n'
           '        fingerprint=_fingerprint(args.finding, "self_review"),\n'
           '    )\n',
           "cmd_self_review")

if src == orig:
    raise SystemExit("NO CHANGE")
io.open(P, "w", encoding="utf-8", newline="\n").write(src)
print("OK: 三处记录构造已收敛到 make_record")

# 检查 uuid / now_iso 是否仍被使用（未使用则应清理 import）
t = src
for name in ["uuid", "now_iso"]:
    body = t.split("from common import", 1)[1].split(")", 1)[1] if "from common import" in t else t
    print("  正文仍使用 %-8s: %s" % (name, bool(re.search(r"\b%s\b" % name, body))))

try:
    py_compile.compile(P, doraise=True)
    print("  compile OK")
except py_compile.PyCompileError as e:
    print("  compile FAIL", e)
