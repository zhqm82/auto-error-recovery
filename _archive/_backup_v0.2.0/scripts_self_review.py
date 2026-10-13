#!/usr/bin/env python3
"""
自我审查与回顾引擎 v0.2.0 - 交付前自检、定期回顾、知识过时检测。
用法:
  python self_review.py checklist --task-type <type>  # 输出交付前自检清单
  python self_review.py review [--days <N>] [--output json|text]  # 定期回顾分析
  python self_review.py stale-check  # 检测可能过时的知识
  python self_review.py improvement-plan [--days <N>]  # 生成改进计划
"""
import argparse
import json
import os
from datetime import datetime, timezone, timedelta

DATA_DIR = os.path.join(os.path.expanduser("~"), ".doubao", "auto_error_recovery")
ERROR_LOG = os.path.join(DATA_DIR, "errors.jsonl")
KB_FILE = os.path.join(DATA_DIR, "knowledge_base.json")

CST = timezone(timedelta(hours=8))

# 交付前自检清单（按任务类型）
CHECKLISTS = {
    "code": [
        "代码是否能实际运行通过（非语法检查，是真实执行）",
        "边界条件是否处理（空输入、异常值、大文件）",
        "是否有未处理的异常或静默失败",
        "输出是否经过验证（非假设正确）",
        "是否引入了安全漏洞（注入、路径遍历、硬编码密钥）",
        "依赖是否明确声明",
    ],
    "document": [
        "文档结构是否完整（标题、段落、结论）",
        "事实和数字是否有来源支撑",
        "格式是否符合要求（字体、间距、页码）",
        "是否有错别字或语法错误",
        "用户要求的所有部分是否都覆盖",
    ],
    "data": [
        "数据口径是否明确（时间范围、筛选条件、计算方式）",
        "合计是否由明细现算（非手工填写）",
        "是否有空值或异常值未处理",
        "图表数据与原始数据是否一致",
        "单位和格式是否统一",
    ],
    "general": [
        "用户的核心需求是否被准确理解",
        "交付物是否可以直接使用（非半成品/模板）",
        "是否有未验证的假设",
        "是否遗漏了用户明确提到的约束",
        "最终回复是否先给结论再给细节",
    ],
}

# 根因对应的改进方向
IMPROVEMENT_MAP = {
    "knowledge_gap": "补充领域知识，任务前先查证关键概念和API",
    "process_flaw": "建立标准化检查清单，每步完成后确认再进入下一步",
    "carelessness": "执行前复核参数/路径/拼写，交付前走自检清单",
    "environment": "任务开始前确认环境状态，方案中包含环境检查步骤",
    "user_feedback": "交付前主动确认是否符合用户预期，重要节点先对齐",
    "outdated_knowledge": "优先查阅最新官方文档，定期更新知识库中的旧经验",
    "unclassified": "记录完整上下文，后续归类后补充改进措施",
}


def load_errors(since_days=None):
    if not os.path.exists(ERROR_LOG):
        return []
    records = []
    cutoff = ""
    if since_days:
        cutoff = (datetime.now(CST) - timedelta(days=since_days)).isoformat(timespec="seconds")
    try:
        with open(ERROR_LOG, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if cutoff and rec.get("timestamp", "") < cutoff:
                    continue
                records.append(rec)
    except OSError:
        pass
    return records


def cmd_checklist(args):
    task_type = args.task_type if args.task_type in CHECKLISTS else "general"
    items = CHECKLISTS[task_type] + CHECKLISTS["general"]
    # 去重
    seen = set()
    unique = []
    for item in items:
        if item not in seen:
            seen.add(item)
            unique.append(item)
    result = {
        "ok": True,
        "task_type": task_type,
        "checklist": [f"[{' '}] {item}" for item in unique],
        "instruction": "交付前逐项确认，全部打勾后再交付。发现任何一项不通过，先修复再继续。",
    }
    if args.output == "text":
        print(f"=== 交付前自检清单（{task_type}）===")
        for item in result["checklist"]:
            print(item)
        print(f"\n{result['instruction']}")
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))


def cmd_review(args):
    days = args.days or 7
    records = load_errors(since_days=days)
    if not records:
        result = {"ok": True, "period_days": days, "total": 0, "message": "该时段内无错误记录。"}
        print(json.dumps(result, ensure_ascii=False, indent=2) if args.output == "json" else f"近 {days} 天无错误记录。")
        return

    by_kind = {}
    by_root_cause = {}
    by_type = {}
    unresolved = []
    reflections = []
    for r in records:
        k = r.get("kind", "error")
        by_kind[k] = by_kind.get(k, 0) + 1
        rc = r.get("root_cause", "unclassified")
        by_root_cause[rc] = by_root_cause.get(rc, 0) + 1
        t = r.get("type", "unknown")
        by_type[t] = by_type.get(t, 0) + 1
        if r.get("status") == "open":
            unresolved.append({"id": r["id"], "type": t, "message": r.get("message", "")[:80]})
        if r.get("reflection"):
            reflections.append({"id": r["id"], "reflection": r["reflection"][:120]})

    # 高频根因排序
    top_root_causes = sorted(by_root_cause.items(), key=lambda x: x[1], reverse=True)

    result = {
        "ok": True,
        "period_days": days,
        "total": len(records),
        "by_kind": by_kind,
        "by_type": by_type,
        "by_root_cause": by_root_cause,
        "top_root_causes": top_root_causes,
        "unresolved_count": len(unresolved),
        "unresolved": unresolved[:10],
        "reflections_count": len(reflections),
        "reflections": reflections[:5],
    }

    if args.output == "text":
        print(f"=== 近 {days} 天自我回顾 ===")
        print(f"总记录数: {len(records)}")
        print(f"按类型: {json.dumps(by_type, ensure_ascii=False)}")
        print(f"按根因: {json.dumps(by_root_cause, ensure_ascii=False)}")
        print(f"未解决: {len(unresolved)} 条")
        if top_root_causes:
            print(f"\n最主要根因: {top_root_causes[0][0]} ({top_root_causes[0][1]}次)")
            print(f"改进方向: {IMPROVEMENT_MAP.get(top_root_causes[0][0], '需进一步分析')}")
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))


def cmd_stale_check(args):
    if not os.path.exists(KB_FILE):
        print(json.dumps({"ok": True, "stale_candidates": [], "message": "知识库为空。"}, ensure_ascii=False, indent=2))
        return
    try:
        with open(KB_FILE, "r", encoding="utf-8") as f:
            kb = json.load(f)
    except (json.JSONDecodeError, OSError):
        print(json.dumps({"ok": True, "stale_candidates": [], "message": "知识库文件损坏，无法读取。"}, ensure_ascii=False, indent=2))
        return
    now = datetime.now(CST)
    candidates = []
    for entry in kb.get("entries", []):
        if entry.get("status") == "stale":
            continue
        hits = entry.get("hit_count", 0)
        created = entry.get("created_at", "")
        age_days = 0
        if created:
            try:
                age_days = (now - datetime.fromisoformat(created)).days
            except (ValueError, TypeError):
                pass
        # 超过 90 天且命中为 0，或超过 180 天
        if (age_days > 90 and hits == 0) or age_days > 180:
            candidates.append({
                "id": entry["id"],
                "pattern": entry["pattern"][:60],
                "age_days": age_days,
                "hits": hits,
                "reason": "长期未命中，可能已过时" if hits == 0 else "超过180天，建议复核",
            })
    print(json.dumps({
        "ok": True,
        "stale_candidates": candidates,
        "total_active": sum(1 for e in kb["entries"] if e.get("status") != "stale"),
        "instruction": "对候选条目进行复核：仍有效则保留并更新日期，已过时则用 mark-stale 标记。",
    }, ensure_ascii=False, indent=2))


def cmd_improvement_plan(args):
    days = args.days or 30
    records = load_errors(since_days=days)
    if not records:
        print(json.dumps({"ok": True, "plan": [], "message": "近30天无错误记录，继续保持。"}, ensure_ascii=False, indent=2))
        return
    by_root_cause = {}
    for r in records:
        rc = r.get("root_cause", "unclassified")
        by_root_cause[rc] = by_root_cause.get(rc, 0) + 1
    sorted_causes = sorted(by_root_cause.items(), key=lambda x: x[1], reverse=True)
    plan = []
    for i, (cause, count) in enumerate(sorted_causes[:3], 1):
        plan.append({
            "priority": i,
            "root_cause": cause,
            "frequency": count,
            "improvement": IMPROVEMENT_MAP.get(cause, "需要进一步分析"),
            "action": f"针对 {cause} 类错误，在后续任务中重点防范，预计可减少 {count} 次同类错误。",
        })
    print(json.dumps({
        "ok": True,
        "period_days": days,
        "total_errors": len(records),
        "improvement_plan": plan,
    }, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(description="自我审查与回顾引擎")
    sub = parser.add_subparsers(dest="action")

    p_cl = sub.add_parser("checklist", help="输出交付前自检清单")
    p_cl.add_argument("--task-type", default="general", choices=["code", "document", "data", "general"])
    p_cl.add_argument("--output", default="text", choices=["json", "text"])

    p_rv = sub.add_parser("review", help="定期回顾分析")
    p_rv.add_argument("--days", type=int, default=7)
    p_rv.add_argument("--output", default="text", choices=["json", "text"])

    sub.add_parser("stale-check", help="检测可能过时的知识")

    p_ip = sub.add_parser("improvement-plan", help="生成改进计划")
    p_ip.add_argument("--days", type=int, default=30)

    args = parser.parse_args()
    if args.action == "checklist":
        cmd_checklist(args)
    elif args.action == "review":
        cmd_review(args)
    elif args.action == "stale-check":
        cmd_stale_check(args)
    elif args.action == "improvement-plan":
        cmd_improvement_plan(args)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
