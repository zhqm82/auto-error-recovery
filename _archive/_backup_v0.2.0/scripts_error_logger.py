#!/usr/bin/env python3
"""
错误记录器 v0.2.0 - 记录错误、根因、反思，支持主动自检和用户反馈捕获。
用法:
  python error_logger.py log --type <type> --message "<msg>" --context "<ctx>" [--root-cause <cause>] [--reflection "<text>"] [--tool <tool>] [--cmd "<cmd>"]
  python error_logger.py feedback --message "<用户反馈内容>" --context "<当时在做什么>"
  python error_logger.py self-review --finding "<自检发现的问题>" --severity <low|medium|high>
  python error_logger.py query [--limit <n>] [--type <type>] [--root-cause <cause>] [--since <ISOdate>]
  python error_logger.py stats [--since <ISOdate>]
  python error_logger.py resolve --id <id> --resolution "<desc>" --success <true|false> [--root-cause <cause>] [--reflection "<text>"]
"""
import argparse
import json
import os
import uuid
from datetime import datetime, timezone, timedelta

LOG_DIR = os.path.join(os.path.expanduser("~"), ".doubao", "auto_error_recovery")
ERROR_LOG = os.path.join(LOG_DIR, "errors.jsonl")

CST = timezone(timedelta(hours=8))

# 根因分类
ROOT_CAUSES = [
    "knowledge_gap",      # 知识缺口：不知道正确做法
    "process_flaw",       # 流程缺陷：步骤遗漏、顺序错误
    "carelessness",       # 粗心大意：拼写、路径、参数错误
    "environment",        # 环境问题：权限、依赖、网络、系统
    "user_feedback",      # 用户反馈：用户纠正或拒绝
    "outdated_knowledge", # 知识过时：用了已废弃的方法
    "unclassified",       # 未分类：需要进一步分析
]


def ensure_dir():
    os.makedirs(LOG_DIR, exist_ok=True)


def now_iso():
    return datetime.now(CST).isoformat(timespec="seconds")


def _write_record(record):
    with open(ERROR_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def _atomic_write_lines(lines):
    """原子写入：先写临时文件，再 os.replace 覆盖，避免崩溃时丢数据。"""
    ensure_dir()
    tmp = ERROR_LOG + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for line in lines:
            f.write(line + "\n")
    os.replace(tmp, ERROR_LOG)


def _read_records():
    """安全读取所有记录，损坏的行跳过。"""
    if not os.path.exists(ERROR_LOG):
        return []
    records = []
    try:
        with open(ERROR_LOG, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except OSError:
        pass
    return records


def cmd_log(args):
    ensure_dir()
    record = {
        "id": uuid.uuid4().hex[:12],
        "timestamp": now_iso(),
        "kind": "error",  # error | feedback | self_review
        "type": args.type,
        "message": args.message,
        "context": args.context or "",
        "root_cause": args.root_cause or "unclassified",
        "reflection": args.reflection or "",
        "tool": args.tool or "",
        "command": args.cmd or "",
        "status": "open",
        "resolution": "",
        "resolved_at": "",
    }
    _write_record(record)
    print(json.dumps({"ok": True, "id": record["id"], "path": ERROR_LOG}, ensure_ascii=False))


def cmd_feedback(args):
    """记录用户反馈/纠正/拒绝。"""
    ensure_dir()
    record = {
        "id": uuid.uuid4().hex[:12],
        "timestamp": now_iso(),
        "kind": "feedback",
        "type": "user_feedback",
        "message": args.message,
        "context": args.context or "",
        "root_cause": "user_feedback",
        "reflection": "",
        "tool": "",
        "command": "",
        "status": "open",
        "resolution": "",
        "resolved_at": "",
    }
    _write_record(record)
    print(json.dumps({"ok": True, "id": record["id"], "kind": "feedback"}, ensure_ascii=False))


def cmd_self_review(args):
    """记录主动自检发现的问题。"""
    ensure_dir()
    record = {
        "id": uuid.uuid4().hex[:12],
        "timestamp": now_iso(),
        "kind": "self_review",
        "type": "self_review",
        "message": args.finding,
        "context": "",
        "root_cause": args.root_cause or "unclassified",
        "reflection": args.reflection or "",
        "tool": "",
        "command": "",
        "severity": args.severity or "medium",
        "status": "open",
        "resolution": "",
        "resolved_at": "",
    }
    _write_record(record)
    print(json.dumps({"ok": True, "id": record["id"], "kind": "self_review", "severity": args.severity}, ensure_ascii=False))


def cmd_query(args):
    records = _read_records()
    if args.type:
        records = [r for r in records if r.get("type") == args.type]
    if args.root_cause:
        records = [r for r in records if r.get("root_cause") == args.root_cause]
    if args.since:
        records = [r for r in records if r.get("timestamp", "") >= args.since]
    records.sort(key=lambda r: r.get("timestamp", ""), reverse=True)
    if args.limit:
        records = records[: args.limit]
    print(json.dumps({"ok": True, "count": len(records), "records": records}, ensure_ascii=False, indent=2))


def cmd_stats(args):
    records = _read_records()
    if args.since:
        records = [r for r in records if r.get("timestamp", "") >= args.since]
    by_type = {}
    by_root_cause = {}
    by_kind = {"error": 0, "feedback": 0, "self_review": 0}
    by_status = {"open": 0, "resolved": 0, "unresolved": 0}
    for rec in records:
        t = rec.get("type", "unknown")
        by_type[t] = by_type.get(t, 0) + 1
        rc = rec.get("root_cause", "unclassified")
        by_root_cause[rc] = by_root_cause.get(rc, 0) + 1
        k = rec.get("kind", "error")
        by_kind[k] = by_kind.get(k, 0) + 1
        s = rec.get("status", "open")
        by_status[s] = by_status.get(s, 0) + 1
    print(json.dumps({
        "ok": True,
        "total": len(records),
        "by_kind": by_kind,
        "by_type": by_type,
        "by_root_cause": by_root_cause,
        "by_status": by_status,
        "log_path": ERROR_LOG,
    }, ensure_ascii=False, indent=2))


def cmd_resolve(args):
    records = _read_records()
    if not records:
        print(json.dumps({"ok": False, "error": "log file not found or empty"}, ensure_ascii=False))
        return
    found = False
    out_lines = []
    for rec in records:
        if rec.get("id") == args.id:
            rec["status"] = "resolved" if args.success.lower() == "true" else "unresolved"
            rec["resolution"] = args.resolution
            rec["resolved_at"] = now_iso()
            if args.root_cause:
                rec["root_cause"] = args.root_cause
            if args.reflection:
                rec["reflection"] = args.reflection
            found = True
        out_lines.append(json.dumps(rec, ensure_ascii=False))
    if not found:
        print(json.dumps({"ok": False, "error": f"id {args.id} not found"}, ensure_ascii=False))
        return
    _atomic_write_lines(out_lines)
    print(json.dumps({"ok": True, "id": args.id, "status": "resolved" if args.success.lower() == "true" else "unresolved"}, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description="错误记录器（含根因分类与反思）")
    sub = parser.add_subparsers(dest="action")

    p_log = sub.add_parser("log", help="记录一条错误")
    p_log.add_argument("--type", required=True, help="tool_error|code_error|logic_error|validation_error|other")
    p_log.add_argument("--message", required=True, help="错误信息摘要")
    p_log.add_argument("--context", default="", help="上下文描述")
    p_log.add_argument("--root-cause", default="", choices=ROOT_CAUSES, help="根因分类")
    p_log.add_argument("--reflection", default="", help="深层反思：为什么会犯这个错")
    p_log.add_argument("--tool", default="", help="涉及的工具名")
    p_log.add_argument("--cmd", default="", help="涉及的命令/代码")

    p_fb = sub.add_parser("feedback", help="记录用户反馈/纠正/拒绝")
    p_fb.add_argument("--message", required=True, help="用户反馈内容")
    p_fb.add_argument("--context", default="", help="当时在做什么")

    p_sr = sub.add_parser("self-review", help="记录主动自检发现的问题")
    p_sr.add_argument("--finding", required=True, help="自检发现的问题描述")
    p_sr.add_argument("--severity", default="medium", choices=["low", "medium", "high"], help="严重程度")
    p_sr.add_argument("--root-cause", default="", choices=ROOT_CAUSES, help="根因分类")
    p_sr.add_argument("--reflection", default="", help="反思")

    p_query = sub.add_parser("query", help="查询记录")
    p_query.add_argument("--limit", type=int, default=20)
    p_query.add_argument("--type", default="")
    p_query.add_argument("--root-cause", default="")
    p_query.add_argument("--since", default="")

    sub.add_parser("stats", help="统计").add_argument("--since", default="")

    p_resolve = sub.add_parser("resolve", help="标记已处理")
    p_resolve.add_argument("--id", required=True)
    p_resolve.add_argument("--resolution", required=True)
    p_resolve.add_argument("--success", required=True, help="true|false")
    p_resolve.add_argument("--root-cause", default="", choices=ROOT_CAUSES)
    p_resolve.add_argument("--reflection", default="")

    args = parser.parse_args()
    if args.action == "log":
        cmd_log(args)
    elif args.action == "feedback":
        cmd_feedback(args)
    elif args.action == "self-review":
        cmd_self_review(args)
    elif args.action == "query":
        cmd_query(args)
    elif args.action == "stats":
        cmd_stats(args)
    elif args.action == "resolve":
        cmd_resolve(args)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
