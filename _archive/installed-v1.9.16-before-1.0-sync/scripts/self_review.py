#!/usr/bin/env python3
"""
自我审查与回顾引擎 v0.3.0 - 交付前自检、定期回顾、知识过时检测。

新增（v0.3.0）：
  - report --keep N：报告轮转，保留最近 N 份（数据增长治理，避免 reports/ 无限堆积）

用法:
  python self_review.py checklist --task-type <type>  # 输出交付前自检清单
  python self_review.py review [--days <N>] [--output json|text]  # 定期回顾分析
  python self_review.py stale-check  # 检测可能过时的知识
  python self_review.py improvement-plan [--days <N>]  # 生成改进计划
  python self_review.py report [--days <N>] [--kind weekly|monthly] [--output <path>] [--keep <N>] [--dry-run]
"""
import argparse
import json
import os
from datetime import datetime, timezone, timedelta

from common import (
    ensure_dir,
    datetime_fromiso,
    ts_sort_key,
    reflection_quality,
    stale_verdict,
    CST,
    error_log_path,
    kb_path,
    reports_dir,
)
# 数据文件路径一律走 common 的函数式解析（error_log_path / kb_path / reports_dir），
# 不在 import 时固化——固化会让「先设环境变量还是先 import」变成无人声明的隐式依赖。

# 报告轮转：只清理本工具实际会生成的命名（<日期>-weekly.md / <日期>-monthly.md）。
# 切勿放宽成「任意 <日期>-*.md」——用户手放在 reports/ 里、名带日期的笔记
# （如 2026-09-17-my-notes.md）会因此被误删，违背『用户文件一律不动』的承诺。
# 自定义 --output 路径、或其它命名/后缀的 md 一律不在清理范围内。
import re as _re
REPORT_FILE_RE = _re.compile(r"^\d{4}-\d{2}-\d{2}-(weekly|monthly)\.md$")


def rotate_reports(keep, dry_run=False):
    """保留最近 keep 份报告，其余删除。返回 (removed_files, kept_count)。

    报告是「可再生的派生产物」，所以不像 purge 那样需要 --yes；
    但删除范围被严格限制在上述命名模式之内，且每次都把删除清单回报出来。
    """
    if not keep or keep <= 0:
        return [], 0
    if not os.path.isdir(reports_dir()):
        return [], 0
    files = [f for f in os.listdir(reports_dir()) if REPORT_FILE_RE.match(f)]
    if len(files) <= keep:
        return [], len(files)
    files.sort(key=lambda f: os.path.getmtime(os.path.join(reports_dir(), f)), reverse=True)
    doomed = files[keep:]
    if dry_run:
        return doomed, len(files) - len(doomed)
    removed = []
    for name in doomed:
        try:
            os.remove(os.path.join(reports_dir(), name))
            removed.append(name)
        except OSError:
            # 单个文件删不掉（占用/权限）不阻断整体，但也不算进 removed，让结果诚实
            pass
    return removed, len(files) - len(removed)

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

# 根因对应的改进方向（blameless 措辞：聚焦『系统/流程缺什么护栏』而非指责个人）
# 借鉴 postmortem-writing 的无责复盘理念——不归咎于『粗心』，而问『为何没有检查项拦住它』。
IMPROVEMENT_MAP = {
    "knowledge_gap": "知识缺口：任务前建立『关键概念/API 先查证』的强制步骤，而非依赖记忆",
    "process_flaw": "流程缺口：把多步操作固化为检查清单，完成后逐项确认再进入下一步",
    "carelessness": "缺少复核护栏：用结构化自检清单（参数/路径/拼写）替代对个人注意力的依赖",
    "environment": "环境未预检：在方案中加入环境状态检查（权限/依赖/网络），失败前置",
    "user_feedback": "对齐缺位：在重要节点与交付前主动确认是否符合预期，而非默认『应该对了』",
    "outdated_knowledge": "知识陈旧：优先查最新官方文档，并给知识库条目标注有效期，到期自动复核",
    "unclassified": "未归类：先补全上下文与复现步骤，归类后再补系统级改进措施",
}

# 严重度排序（报告按此顺序呈现，critical 在前）
SEVERITY_ORDER = ["critical", "high", "medium", "low"]


def load_errors(since_days=None):
    if not os.path.exists(error_log_path()):
        return []
    records = []
    cutoff_dt = None
    if since_days:
        cutoff_dt = datetime.now(CST) - timedelta(days=since_days)
    try:
        with open(error_log_path(), "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                # 时间窗口比较必须经 datetime_fromiso，不能裸比字符串：
                # timestamp 是 ISO 串，混时区时字典序与真实先后不一致
                # （与 error_logger._ts_ok 同源的缺陷，曾在此处漏网）。
                # 字符串比较会把「真实落在窗口内」的记录错误排除，
                # 直接让 review / report / trend 的统计与自进化趋势失真。
                if cutoff_dt is not None:
                    try:
                        if datetime_fromiso(rec.get("timestamp", "")) < cutoff_dt:
                            continue
                    except (ValueError, TypeError):
                        pass  # 时间无法解析时保守保留，宁可多统计也不静默丢记录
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
        # 与 cmd_report 保持同一写法（一律 .get）：记录缺 id 不得让回顾崩溃
        if r.get("status") == "open":
            unresolved.append({"id": r.get("id"), "type": t, "message": r.get("message", "")[:80]})
        if r.get("reflection"):
            reflections.append({"id": r.get("id"), "reflection": r.get("reflection", "")[:120]})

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


def _load_kb_entries():
    """读取知识库条目，优先复用 knowledge_base.load_kb()（KB 读取的唯一出口）。

    为什么不能再各自 json.load：knowledge_base.load_kb 在出口做字段规范化，
    保证 id/pattern 等结构字段一定存在。此前本模块直接 json.load 后用
    `entry["id"]` / `entry["pattern"]` 硬下标，一旦 import replace 引入脏数据
    （缺 id 或缺 pattern），stale-check 会直接 KeyError 崩溃——
    knowledge_base 侧已修的崩溃点，若这里各读各的就会留下第二个入口。
    降级路径同样必须补齐结构字段，不能把崩溃风险留在兜底分支上。
    """
    try:
        import sys as _sys
        _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import knowledge_base
        return knowledge_base.load_kb().get("entries", [])
    except Exception:
        pass
    if not os.path.exists(kb_path()):
        return []
    try:
        with open(kb_path(), "r", encoding="utf-8") as f:
            kb = json.load(f)
    except (json.JSONDecodeError, OSError):
        return []
    safe = []
    for i, e in enumerate(kb.get("entries", [])):
        if not isinstance(e, dict):
            continue
        e = dict(e)
        e.setdefault("id", f"kb_orphan_{i + 1:04d}")
        e.setdefault("pattern", "")
        e.setdefault("fix", "")
        safe.append(e)
    return safe


def cmd_stale_check(args):
    entries = _load_kb_entries()
    if not entries:
        print(json.dumps({"ok": True, "stale_candidates": [], "message": "知识库为空。"}, ensure_ascii=False, indent=2))
        return
    now = datetime.now(CST)
    candidates = []
    for entry in entries:
        if entry.get("status") == "stale":
            continue
        hits = entry.get("hit_count", 0)
        created = entry.get("created_at", "")
        age_days = 0
        # 判定统一走 common.stale_verdict（此前此处硬编码 90/180 两个字面量，
        # 与 knowledge_base.prune 各持一份阈值——改一处必漏另一处）。
        # age_days 仅为展示保留，判定不再自行实现。
        if created:
            try:
                age_days = (now - datetime_fromiso(created)).days
            except (ValueError, TypeError):
                pass
        flagged, reason = stale_verdict(entry, now)
        if flagged:
            candidates.append({
                "id": entry.get("id", ""),
                "pattern": (entry.get("pattern") or "")[:60],
                "age_days": age_days,
                "hits": hits,
                "reason": reason,
            })
    print(json.dumps({
        "ok": True,
        "stale_candidates": candidates,
        "total_active": sum(1 for e in entries if e.get("status") != "stale"),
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


def _kb_summary():
    """读取知识库概况（活跃/过时/整体修复成功率），供报告复用。

    一律走 _load_kb_entries()（内部复用 knowledge_base.load_kb 的规范化出口）：
    此前这里各自 json.load 后直接对 success_count/fail_count 求和，而计数器
    规范化（把 'abc' 这类非数字摊平成 int）只发生在 load_kb 那个出口里——
    绕过它，一条手工编辑的脏条目就能让 report 在 sum() 上 TypeError 崩溃。
    与本文件 _load_kb_entries 的注释是同一条纪律：不得再各自 json.load。
    """
    entries = _load_kb_entries()
    if not entries:
        return {"active": 0, "stale": 0, "overall_success_rate": None}
    active = sum(1 for e in entries if e.get("status") != "stale")
    stale = sum(1 for e in entries if e.get("status") == "stale")
    ts = sum(e.get("success_count", 0) for e in entries)
    tf = sum(e.get("fail_count", 0) for e in entries)
    rate = round(ts / (ts + tf), 3) if (ts + tf) else None
    return {"active": active, "stale": stale, "overall_success_rate": rate}


# 反思质量口径集中在 common.reflection_quality（此处不再重复定义套话词表，
# 否则会再次漂移：曾经就是因为少了「下次留神」，导致 resolve 判 low 而本报告不标记）


def cmd_report(args):
    """生成可交付的 Markdown 回顾报告并落盘到 reports/。"""
    days = args.days or 7
    kind = args.kind or "weekly"
    records = load_errors(since_days=days)
    now = datetime.now(CST)
    date_str = now.strftime("%Y-%m-%d")

    by_kind, by_type, by_root_cause, by_severity = {}, {}, {}, {}
    unresolved, low_quality = [], []
    per_day = {}
    timeline = []
    for r in records:
        k = r.get("kind", "error")
        by_kind[k] = by_kind.get(k, 0) + 1
        t = r.get("type", "unknown")
        by_type[t] = by_type.get(t, 0) + 1
        rc = r.get("root_cause", "unclassified")
        by_root_cause[rc] = by_root_cause.get(rc, 0) + 1
        sev = r.get("severity", "")
        if sev:
            by_severity[sev] = by_severity.get(sev, 0) + 1
        ts = (r.get("timestamp") or "")[:10]
        if ts:
            per_day[ts] = per_day.get(ts, 0) + 1
        if r.get("status") == "open":
            unresolved.append({"id": r.get("id"), "type": t, "message": (r.get("message") or "")[:80]})
        refl = (r.get("reflection") or "").strip()
        if refl and reflection_quality(refl)[0] != "ok":
            low_quality.append({"id": r.get("id"), "reflection": refl[:60]})
        if k == "error":
            timeline.append({
                "ts": r.get("timestamp", ""),
                "severity": sev or "unknown",
                "type": t,
                "message": (r.get("message") or "")[:80],
                "status": r.get("status", "open"),
            })

    top_causes = sorted(by_root_cause.items(), key=lambda x: x[1], reverse=True)
    kb_info = _kb_summary()

    L = []
    L.append(f"# 自我进化回顾报告（{'周' if kind == 'weekly' else '月'}）— {date_str}")
    L.append("")
    L.append("## 一、概览")
    L.append(f"- 统计周期：近 {days} 天")
    L.append(f"- 总记录：{len(records)}（错误 {by_kind.get('error', 0)} / 反馈 {by_kind.get('feedback', 0)} / 自检 {by_kind.get('self_review', 0)}）")
    L.append(f"- 未解决：{len(unresolved)}")
    sev_sorted = [(s, by_severity.get(s, 0)) for s in SEVERITY_ORDER if by_severity.get(s, 0)]
    if sev_sorted:
        L.append(f"- 严重度分布：{' / '.join(f'{s}={c}' for s, c in sev_sorted)}")
        crit_high = by_severity.get("critical", 0) + by_severity.get("high", 0)
        L.append(f"- 高严重度（critical+high）：{crit_high} 条")
    L.append(f"- 知识库：活跃 {kb_info.get('active')} / 过时 {kb_info.get('stale')} / 整体修复成功率 {kb_info.get('overall_success_rate')}")
    if low_quality:
        L.append(f"- ⚠️ 低质量反思：{len(low_quality)} 条（空/过短/套话，建议补全）")
    L.append("")
    L.append("## 二、根因分布")
    L.append("| 根因 | 次数 | 改进方向 |")
    L.append("| --- | --- | --- |")
    for rc, c in top_causes:
        L.append(f"| {rc} | {c} | {IMPROVEMENT_MAP.get(rc, '需进一步分析')} |")
    L.append("")
    L.append("## 三、Top 根因与改进方向")
    for i, (rc, c) in enumerate(top_causes[:3], 1):
        L.append(f"{i}. **{rc}**（{c} 次）：{IMPROVEMENT_MAP.get(rc, '需进一步分析')}")
    L.append("")
    L.append("## 四、每日错误数（趋势）")
    for d in sorted(per_day):
        L.append(f"- {d}: {per_day[d]}")
    L.append("")
    if unresolved:
        L.append("## 五、未解决项")
        for u in unresolved[:10]:
            L.append(f"- [{u['id']}] {u['type']}: {u['message']}")
        L.append("")
    if low_quality:
        L.append("## 六、低质量反思（需补全）")
        for lq in low_quality[:10]:
            L.append(f"- [{lq['id']}] {lq['reflection']}")
        L.append("")
    if timeline:
        L.append("## 时间线（按发生顺序）")
        L.append("按严重度标记，便于复盘『什么时间、什么级别、是否仍待解决』。")
        # 时间线按真实发生顺序排：走 common.ts_sort_key（与 query 同一出口），
        # 不能用裸字符串排序——混时区时字典序与时间先后不一致，会让
        # 「按发生顺序」这一陈述在报告里是错的。
        tl_sorted = sorted(timeline, key=lambda x: ts_sort_key(x.get("ts", "")))
        for ev in tl_sorted[:30]:
            L.append(f"- [{ev['severity']}] {ev['type']}: {ev['message']}（{ev['status']}）")
        if len(tl_sorted) > 30:
            L.append(f"- … 共 {len(tl_sorted)} 条，仅显示前 30 条")
        L.append("")
    L.append("---")
    L.append(f"_由 auto-error-recovery 生成 · {date_str}_")
    md = "\n".join(L)

    os.makedirs(reports_dir(), exist_ok=True)
    out_path = args.output or os.path.join(reports_dir(), f"{date_str}-{kind}.md")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(md)
    rotated = rotate_reports(getattr(args, "keep", 0), dry_run=bool(getattr(args, "dry_run", False)))
    payload = {"ok": True, "path": out_path, "kind": kind, "days": days, "total": len(records)}
    if getattr(args, "keep", 0):
        payload["rotated"] = {
            "keep": args.keep,
            "removed": rotated[0],
            "kept": rotated[1],
            "dry_run": bool(getattr(args, "dry_run", False)),
        }
    print(json.dumps(payload, ensure_ascii=False))


def cmd_trend(args):
    """复发趋势：每日错误数时间序列 + 近期 vs 前期根因对比（自进化证明）。"""
    from collections import defaultdict
    days = args.days or 30
    records = load_errors(since_days=days)
    if not records:
        print(json.dumps({"ok": True, "period_days": days, "daily": {}, "message": "无记录"}, ensure_ascii=False))
        return
    daily = defaultdict(int)
    rc_recent, rc_prior = defaultdict(int), defaultdict(int)
    now = datetime.now(CST)
    half = max(1, days / 2)
    for r in records:
        ts = r.get("timestamp", "")
        day = ts[:10]
        if day:
            daily[day] += 1
        rc = r.get("root_cause", "unclassified")
        try:
            # 同 stale_check：走 common.datetime_fromiso 兼容 naive 时间戳
            age = (now - datetime_fromiso(ts)).days
        except (ValueError, TypeError):
            age = 0
        if age <= half:
            rc_recent[rc] += 1
        else:
            rc_prior[rc] += 1
    comparison = []
    for rc in set(rc_recent) | set(rc_prior):
        prior, recent = rc_prior.get(rc, 0), rc_recent.get(rc, 0)
        delta = recent - prior
        comparison.append({
            "root_cause": rc, "prior": prior, "recent": recent, "delta": delta,
            "trend": "down" if delta < 0 else ("up" if delta > 0 else "flat"),
        })
    comparison.sort(key=lambda x: x["delta"])
    print(json.dumps({
        "ok": True,
        "period_days": days,
        "half_window_days": half,
        "daily": dict(sorted(daily.items())),
        "root_cause_trend": comparison,
        "total": len(records),
    }, ensure_ascii=False, indent=2))


def cmd_blind_spots(args):
    """盲区检测：哪些错误类别 / error_type 完全没有活跃知识库覆盖。"""
    import re as _re
    try:
        import sys as _sys
        _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import error_analyzer
    except Exception:
        error_analyzer = None
    if os.path.exists(kb_path()):
        try:
            with open(kb_path(), "r", encoding="utf-8") as f:
                kb_entries = json.load(f).get("entries", [])
        except (json.JSONDecodeError, OSError):
            kb_entries = []
    else:
        kb_entries = []
    active = [e for e in kb_entries if e.get("status") != "stale"]

    covered_cats = set()
    if error_analyzer:
        for pat in error_analyzer.ERROR_PATTERNS:
            cat = pat["category"]
            if cat in covered_cats:
                continue
            rx = _re.compile(pat["regex"])
            for e in active:
                if rx.search(e.get("pattern", "")) or rx.search(e.get("fix", "")):
                    covered_cats.add(cat)
                    break
    all_cats = []
    if error_analyzer:
        for p in error_analyzer.ERROR_PATTERNS:
            if p["category"] not in all_cats:
                all_cats.append(p["category"])
    blind_cats = [c for c in all_cats if c not in covered_cats]

    from common import ERROR_TYPES
    covered_types = set(e.get("error_type") for e in active if e.get("error_type"))
    blind_types = [t for t in ERROR_TYPES if t not in covered_types]

    print(json.dumps({
        "ok": True,
        "blind_categories": blind_cats,
        "blind_error_types": blind_types,
        "covered_categories": sorted(covered_cats),
        "covered_error_types": sorted(covered_types),
        "active_entries": len(active),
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

    p_rep = sub.add_parser("report", help="生成可交付的 Markdown 回顾报告并落盘")
    p_rep.add_argument("--days", type=int, default=7)
    p_rep.add_argument("--kind", default="weekly", choices=["weekly", "monthly"])
    p_rep.add_argument("--output", default="", help="自定义输出路径（默认 reports/<date>-<kind>.md）")
    p_rep.add_argument("--keep", type=int, default=0,
                       help="报告轮转：只保留最近 N 份（0=不清理；仅清理本工具生成的 <date>-<kind>.md）")
    p_rep.add_argument("--dry-run", action="store_true", help="预览模式（配合 --keep 使用，不实际删除）")

    p_tr = sub.add_parser("trend", help="复发趋势：每日错误数 + 近期vs前期根因对比")
    p_tr.add_argument("--days", type=int, default=30)

    p_bs = sub.add_parser("blind-spots", help="盲区检测：无知识库覆盖的错误类别/类型")

    args = parser.parse_args()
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
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
