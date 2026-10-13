#!/usr/bin/env python3
"""
修复经验知识库 v0.2.0 - 支持去重、命中率排序、过时标记和定期维护。
用法:
  python knowledge_base.py add --pattern "<p>" --fix "<f>" --error-type <t> [--tags <tags>] [--force]
  python knowledge_base.py query --message "<msg>" [--top <n>] [--min-score <float>]
  python knowledge_base.py list [--error-type <t>] [--sort hits|date]
  python knowledge_base.py top [--n <N>] [--error-type <t>]
  python knowledge_base.py mark-stale --id <kb_id> --reason "<原因>"
  python knowledge_base.py prune [--min-hits <n>] [--dry-run]
  python knowledge_base.py stats
"""
import argparse
import json
import os
import re
from datetime import datetime, timezone, timedelta

KB_DIR = os.path.join(os.path.expanduser("~"), ".doubao", "auto_error_recovery")
KB_FILE = os.path.join(KB_DIR, "knowledge_base.json")

CST = timezone(timedelta(hours=8))
# 经验超过 90 天且命中为 0 视为可能过时
STALE_DAYS = 90


def ensure_dir():
    os.makedirs(KB_DIR, exist_ok=True)


def load_kb():
    if not os.path.exists(KB_FILE):
        return {"entries": [], "version": 2, "last_maintained": ""}
    try:
        with open(KB_FILE, "r", encoding="utf-8") as f:
            kb = json.load(f)
    except (json.JSONDecodeError, OSError):
        # 文件损坏时备份并返回空库，避免崩溃
        backup = KB_FILE + ".corrupt"
        try:
            os.rename(KB_FILE, backup)
        except OSError:
            pass
        return {"entries": [], "version": 2, "last_maintained": ""}
    if "version" not in kb:
        kb["version"] = 2
    if "last_maintained" not in kb:
        kb["last_maintained"] = ""
    if "entries" not in kb:
        kb["entries"] = []
    return kb


def save_kb(kb):
    ensure_dir()
    kb["last_maintained"] = datetime.now(CST).isoformat(timespec="seconds")
    tmp = KB_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(kb, f, ensure_ascii=False, indent=2)
    os.replace(tmp, KB_FILE)


def tokenize(text):
    text = text.lower()
    words = re.findall(r"[a-z_][a-z0-9_\-]{2,}", text)
    chinese = re.findall(r"[\u4e00-\u9fff]{2,}", text)
    return set(words) | set(chinese)


def score_match(error_msg, pattern, tags=None):
    msg_tokens = tokenize(error_msg)
    pat_tokens = tokenize(pattern)
    if not pat_tokens:
        return 0.0
    overlap = msg_tokens & pat_tokens
    base = len(overlap) / len(pat_tokens)
    tag_bonus = 0.0
    if tags:
        for tag in tags:
            if tag.lower() in error_msg.lower():
                tag_bonus += 0.1
    return min(base + tag_bonus, 1.0)


def find_duplicate(kb, pattern, fix, threshold=0.7):
    """查找与新模式高度相似的已有条目，返回最相似的条目。"""
    best = None
    best_score = 0.0
    for entry in kb["entries"]:
        if entry.get("status") == "stale":
            continue
        s = score_match(pattern, entry["pattern"], entry.get("tags", []))
        # 同时比较 fix 的相似度
        fix_s = score_match(fix, entry["fix"])
        combined = (s + fix_s) / 2
        if combined > best_score:
            best_score = combined
            best = entry
    if best_score >= threshold:
        return best, best_score
    return None, 0.0


def cmd_add(args):
    kb = load_kb()
    # 去重检查
    dup, score = find_duplicate(kb, args.pattern, args.fix)
    if dup and not args.force:
        print(json.dumps({
            "ok": False,
            "duplicate": True,
            "similarity": round(score, 3),
            "existing_id": dup["id"],
            "existing_pattern": dup["pattern"],
            "message": f"与已有经验 {dup['id']} 相似度 {score:.0%}，使用 --force 强制添加或更新现有条目。",
        }, ensure_ascii=False, indent=2))
        return
    if dup and args.force:
        # 更新现有条目而非新增
        dup["pattern"] = args.pattern
        dup["fix"] = args.fix
        dup["error_type"] = args.error_type
        dup["tags"] = [t.strip() for t in args.tags.split(",")] if args.tags else []
        dup["updated_at"] = datetime.now(CST).isoformat(timespec="seconds")
        dup["status"] = "active"
        save_kb(kb)
        print(json.dumps({"ok": True, "action": "updated", "id": dup["id"], "total": len(kb["entries"])}, ensure_ascii=False))
        return
    entry = {
        "id": f"kb_{len(kb['entries']) + 1:04d}",
        "pattern": args.pattern,
        "fix": args.fix,
        "error_type": args.error_type,
        "tags": [t.strip() for t in args.tags.split(",")] if args.tags else [],
        "created_at": datetime.now(CST).isoformat(timespec="seconds"),
        "updated_at": "",
        "hit_count": 0,
        "status": "active",  # active | stale
        "stale_reason": "",
    }
    kb["entries"].append(entry)
    save_kb(kb)
    print(json.dumps({"ok": True, "action": "added", "id": entry["id"], "total": len(kb["entries"])}, ensure_ascii=False))


def cmd_query(args):
    kb = load_kb()
    min_score = args.min_score
    scored = []
    for entry in kb["entries"]:
        if entry.get("status") == "stale":
            continue
        s = score_match(args.message, entry["pattern"], entry.get("tags", []))
        if s > min_score:
            scored.append((s, entry))
    scored.sort(key=lambda x: x[0], reverse=True)
    top = args.top or 3
    results = [
        {"score": round(s, 3), "id": e["id"], "pattern": e["pattern"], "fix": e["fix"],
         "error_type": e["error_type"], "tags": e.get("tags", []), "hit_count": e.get("hit_count", 0)}
        for s, e in scored[:top]
    ]
    for s, e in scored[:top]:
        for entry in kb["entries"]:
            if entry["id"] == e["id"]:
                entry["hit_count"] = entry.get("hit_count", 0) + 1
    if scored:
        save_kb(kb)
    print(json.dumps({"ok": True, "matches": results, "min_score": min_score, "total_kb": len(kb["entries"]), "stale_count": sum(1 for e in kb["entries"] if e.get("status") == "stale")}, ensure_ascii=False, indent=2))


def cmd_list(args):
    kb = load_kb()
    entries = kb["entries"]
    if args.error_type:
        entries = [e for e in entries if e.get("error_type") == args.error_type]
    if args.sort == "hits":
        entries.sort(key=lambda e: e.get("hit_count", 0), reverse=True)
    else:
        entries.sort(key=lambda e: e.get("created_at", ""), reverse=True)
    print(json.dumps({"ok": True, "count": len(entries), "entries": entries}, ensure_ascii=False, indent=2))


def cmd_top(args):
    """按命中率排序展示高频经验。"""
    kb = load_kb()
    entries = [e for e in kb["entries"] if e.get("status") != "stale"]
    if args.error_type:
        entries = [e for e in entries if e.get("error_type") == args.error_type]
    entries.sort(key=lambda e: e.get("hit_count", 0), reverse=True)
    n = args.n or 10
    top_entries = entries[:n]
    print(json.dumps({
        "ok": True,
        "top": [{"id": e["id"], "hits": e.get("hit_count", 0), "pattern": e["pattern"], "fix": e["fix"]} for e in top_entries],
        "total_active": len(entries),
    }, ensure_ascii=False, indent=2))


def cmd_mark_stale(args):
    kb = load_kb()
    for entry in kb["entries"]:
        if entry["id"] == args.id:
            entry["status"] = "stale"
            entry["stale_reason"] = args.reason
            entry["stale_at"] = datetime.now(CST).isoformat(timespec="seconds")
            save_kb(kb)
            print(json.dumps({"ok": True, "id": args.id, "status": "stale"}, ensure_ascii=False))
            return
    print(json.dumps({"ok": False, "error": f"id {args.id} not found"}, ensure_ascii=False))


def cmd_prune(args):
    """清理低命中或过时的经验。"""
    kb = load_kb()
    now = datetime.now(CST)
    min_hits = args.min_hits if args.min_hits is not None else 0
    to_stale = []
    for entry in kb["entries"]:
        hits = entry.get("hit_count", 0)
        created = entry.get("created_at", "")
        # 低命中且超过 STALE_DAYS 的标记为 stale
        if hits <= min_hits and created:
            try:
                created_dt = datetime.fromisoformat(created)
                if (now - created_dt).days > STALE_DAYS:
                    to_stale.append(entry["id"])
                    entry["status"] = "stale"
                    entry["stale_reason"] = f"自动维护：{STALE_DAYS}天内命中为{hits}，标记为可能过时"
                    entry["stale_at"] = now.isoformat(timespec="seconds")
            except (ValueError, TypeError):
                pass
    if args.dry_run:
        print(json.dumps({
            "ok": True,
            "dry_run": True,
            "would_mark_stale": to_stale,
            "message": f"将标记 {len(to_stale)} 条为过时，实际未修改。",
        }, ensure_ascii=False, indent=2))
        return
    save_kb(kb)
    print(json.dumps({
        "ok": True,
        "marked_stale": to_stale,
        "active_count": sum(1 for e in kb["entries"] if e.get("status") != "stale"),
        "stale_count": sum(1 for e in kb["entries"] if e.get("status") == "stale"),
    }, ensure_ascii=False, indent=2))


def cmd_stats(args):
    kb = load_kb()
    by_type = {}
    total_hits = 0
    active = 0
    stale = 0
    for e in kb["entries"]:
        t = e.get("error_type", "unknown")
        by_type[t] = by_type.get(t, 0) + 1
        total_hits += e.get("hit_count", 0)
        if e.get("status") == "stale":
            stale += 1
        else:
            active += 1
    print(json.dumps({
        "ok": True,
        "total_entries": len(kb["entries"]),
        "active": active,
        "stale": stale,
        "total_hits": total_hits,
        "by_type": by_type,
        "last_maintained": kb.get("last_maintained", ""),
        "kb_path": KB_FILE,
    }, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(description="修复经验知识库（含去重与维护）")
    sub = parser.add_subparsers(dest="action")

    p_add = sub.add_parser("add", help="添加修复经验")
    p_add.add_argument("--pattern", required=True)
    p_add.add_argument("--fix", required=True)
    p_add.add_argument("--error-type", required=True)
    p_add.add_argument("--tags", default="")
    p_add.add_argument("--force", action="store_true", help="强制添加或更新重复条目")

    p_query = sub.add_parser("query", help="查询匹配经验")
    p_query.add_argument("--message", required=True)
    p_query.add_argument("--top", type=int, default=3)
    p_query.add_argument("--min-score", type=float, default=0.0, help="最小匹配分数，低于此值的结果不返回（默认0，建议0.3）")

    p_list = sub.add_parser("list", help="列出所有经验")
    p_list.add_argument("--error-type", default="")
    p_list.add_argument("--sort", default="date", choices=["date", "hits"])

    p_top = sub.add_parser("top", help="按命中率排序的高频经验")
    p_top.add_argument("--n", type=int, default=10)
    p_top.add_argument("--error-type", default="")

    p_stale = sub.add_parser("mark-stale", help="标记经验为过时")
    p_stale.add_argument("--id", required=True)
    p_stale.add_argument("--reason", required=True)

    p_prune = sub.add_parser("prune", help="自动维护：清理低命中过时经验")
    p_prune.add_argument("--min-hits", type=int, default=0, help="命中数低于此值且超期则标记过时")
    p_prune.add_argument("--dry-run", action="store_true")

    sub.add_parser("stats", help="知识库统计")

    args = parser.parse_args()
    if args.action == "add":
        cmd_add(args)
    elif args.action == "query":
        cmd_query(args)
    elif args.action == "list":
        cmd_list(args)
    elif args.action == "top":
        cmd_top(args)
    elif args.action == "mark-stale":
        cmd_mark_stale(args)
    elif args.action == "prune":
        cmd_prune(args)
    elif args.action == "stats":
        cmd_stats(args)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
