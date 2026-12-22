#!/usr/bin/env python3
"""
自我审查与回顾引擎（auto-error-recovery 1.11.3 · self_review 模块）- 交付前自检、定期回顾、
知识过时检测。

注：本文件 docstring 曾以 v0.3.0 标注，那是该模块最近一次功能变更的小版本；
包版本以本文件首行的 `auto-error-recovery <版本>` 标注为准，历史小版本演进见 CHANGELOG.md。

新增（v0.3.0）：
  - report --keep N：报告轮转，保留最近 N 份（数据增长治理，避免 reports/ 无限堆积）

用法:
  python self_review.py checklist --task-type <type>  # 输出交付前自检清单
  python self_review.py review [--days <N>] [--output json|text]  # 定期回顾分析
  python self_review.py stale-check  # 检测可能过时的知识
  python self_review.py improvement-plan [--days <N>]  # 生成改进计划
  python self_review.py report [--days <N>] [--kind weekly|monthly] [--output <path>] [--keep <N>] [--dry-run]
"""
import html as _html
import json
import os
from datetime import datetime, timedelta

from common import (
    JsonArgumentParser,   # 用法错误也守 JSON 契约（v1.9.4）
    bare_invocation,      # 裸调用的统一出口（v1.9.4）
    ensure_dir,
    sibling_module,       # 同目录兄弟脚本的懒导入出口（七处 sys.path 守卫收敛）
    datetime_fromiso,
    ts_sort_key,
    reflection_quality,
    stale_verdict,
    CST,
    kb_path,
    reports_dir,
    compute_metrics,   # 效果度量单一出口（与 error_logger metrics 共用）
    read_records,      # 记录读取单一出口（v1.7.1）
    as_str,            # 字段级脏值归一单一出口（v1.7.2）
    locked,            # guardrails --accept 会写数据目录叠加层，须与其它写路径同一互斥纪律
    # 有损解码点名（v1.8.0 · 口径集中第 12 项）
    count_lossy_records,
    lossy_records_note,
    sanitize_unencodable,   # 写出消毒（v1.8.1）：孤立代理对无法编码
    unencodable_note,
    nonneg_int,        # argparse type= 校验器：非负整数（v1.9.3）
    days_int,          # 时间窗口专用：非负**且有上限**（v1.10.6）——防 timedelta 溢出裸栈
    MAX_WINDOW_DAYS,   # 窗口上限常量（v1.10.6）
    read_failure_note, # 「记录读不了」的机器可读告警（v1.9.5）
    FILE_TEXT_ENCODING,  # 读数据文件的统一编码（v1.10.1 · A-2：剥 BOM）
    success_rate,      # 成功率单一出口（v1.9.8）
    LockTimeout,       # 锁超时的结构化出口（v1.9.8：与 error_logger/knowledge_base 一致）
)
# 数据文件路径一律走 common 的函数式解析（error_log_path / kb_path / reports_dir），
# 不在 import 时固化——固化会让「先设环境变量还是先 import」变成无人声明的隐式依赖。

# 报告轮转：只清理本工具实际会生成的命名（<日期>-weekly|monthly.{md,json,html}）。
# 切勿放宽成「任意 <日期>-*.md」——用户手放在 reports/ 里、名带日期的笔记
# （如 2026-09-17-my-notes.md）会因此被误删，违背『用户文件一律不动』的承诺。
# 自定义 --output 路径、或其它命名/后缀的文件一律不在清理范围内。
# v1.4.0：扩展后缀以覆盖 `--format json|html` 的产物——否则那两种格式的报告
# 永远不会被轮转清理（命名不在白名单内），长期会无界堆积。
# v1.10.8 修复（`--keep` 账实不符 + 目录无界增长）：`guardrails` 同样是本工具
# 产出的报告（见 cmd_guardrails 的 out_path），但旧正则只列 weekly|monthly，
# 于是 `guardrails-*.md` **永不参与轮转**：预置 3 份 guardrails 后跑 `report --keep 2`，
# 载荷报 kept=2 removed=4，而 `ls reports/` 实有 5 项——账面比实际少，且目录无界增长。
# 这同时踩中两条既有纪律：① 上一段注释说明「扩展后缀就是为了长期不无界堆积」，
# guardrails 恰恰漏在这个扩展之外；② v1.9.8 刚修过「账面比实际少」，
# 这里是**同一缺陷的新入口**。
import re as _re
REPORT_FILE_RE = _re.compile(
    r"^\d{4}-\d{2}-\d{2}-(weekly|monthly|guardrails)\.(md|json|html)$")


def rotate_reports(keep, dry_run=False):
    """保留最近 keep 份报告，其余删除。返回 `(removed, kept, failed, unreadable)`。

    ⚠️ `failed` 是 v1.9.1 新增的第三个返回值。缺陷背景：旧实现是
    `except OSError: pass`——单个文件删不掉（被占用 / 权限）时既不阻断整体、
    **也不告诉任何人**，而 `kept = len(files) - len(removed)` 会把它算成「保留」，
    于是「我主动保留的」与「我删不掉只好留下的」在账面上长得一模一样。
    这与 `common._release_lock_file` 是**同一缺陷类**（删除失败被静默吞掉，
    留下一个没人知道的孤儿），故按同一口径修：**失败必须点名**。
    `kept` 的语义保持不变（仍在盘上的份数），`failed ⊆ kept`。

    报告是「可再生的派生产物」，所以不像 purge 那样需要 --yes；
    但删除范围被严格限制在上述命名模式之内，且每次都把删除清单回报出来。
    """
    if not keep or keep <= 0:
        return [], 0, [], []
    if not os.path.isdir(reports_dir()):
        return [], 0, [], []
    files = [f for f in os.listdir(reports_dir()) if REPORT_FILE_RE.match(f)]
    # ⚠️ 排序键必须**分三档**，不能直接 `sort(key=os.path.getmtime)`（v1.9.4 修复；
    # 由下游分支第十七轮的 F4 指出，并在本仓库复现）。
    # 旧实现把 `getmtime` 直接当排序键，两种失败形态都致命：
    #   · 读不到 mtime（权限/占用）→ **整个轮转抛异常崩掉**（实测 PermissionError），
    #     比「删错一份」更糟：连 `report` 命令都跑不出来；
    #   · 若把读不到的那份当「最旧」，轮转**删掉的正是最新那一份**。
    # 现按对方的三档口径分开：
    #   ① 消失（列进 listdir 又 stat 不到）→ **诚实的零**，既不排也不点名；
    #   ② 非普通文件（目录等）→ 点名形态，不进排序；
    #   ③ 读不了 → 点名错误名，不进排序。
    # 后两类一律**不进排序**，故永不会被轮转删除（宁可不删，不可删错）。
    entries, unreadable = [], []
    for _name in files:
        _p = os.path.join(reports_dir(), _name)
        try:
            if not os.path.isfile(_p):
                unreadable.append("%s（不是普通文件）" % _name)
                continue
            entries.append((os.path.getmtime(_p), _name))
        except FileNotFoundError:
            continue                      # ① 列进来又消失 = 诚实的零
        except OSError as _e:
            unreadable.append("%s（%s）" % (_name, type(_e).__name__))
    entries.sort(key=lambda _t: _t[0], reverse=True)
    files = [_n for _m, _n in entries]
    if unreadable:
        import sys as _sys
        _sys.stderr.write("[aer] 报告轮转：%d 份无法参与排序（已跳过，不会被删除）：%s\n"
                          % (len(unreadable), "、".join(unreadable[:5])))
    # ⚠️ `kept` 必须把 `unreadable` 也算进去（v1.9.8 修复）。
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
        return doomed, _on_disk - len(doomed), [], unreadable
    removed, failed = [], []
    for name in doomed:
        try:
            os.remove(os.path.join(reports_dir(), name))
            removed.append(name)
        except FileNotFoundError:
            # 已经不在了 = 目的达成，算删除成功（与 _release_lock_file 同一口径）
            removed.append(name)
        except OSError:
            # 单个文件删不掉（占用/权限）不阻断整体，但**必须点名**：
            # 旧实现一句 pass，于是它被 kept 静默吸收，看起来与「我主动保留的」一样。
            failed.append(name)
    if failed:
        import sys as _sys
        _sys.stderr.write("[aer] 报告轮转有 %d 份删不掉（占用/权限），仍留在 reports/：%s\n"
                          % (len(failed), "、".join(failed[:5])))
    return removed, _on_disk - len(removed), failed, unreadable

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
    """读取错误记录（可选时间窗口）。

    v1.7.1：读循环收敛到 `common.read_records()`（单一出口）。
    此前本函数自写一份读循环且**不过滤「合法 JSON 但非对象」的行**，
    于是一行 `"abc"` 就让 report / trend / review / improvement-plan /
    session-start / guardrails 六个命令全线 AttributeError 崩溃
    （上架前审计发现；error_logger 侧因已有该过滤而安然无恙）。
    """
    records = read_records()
    # ⚠️ 判据必须是 `is None`，不能是 `not since_days`（v1.9.3 修复）。
    # 缺陷背景：`not 0` 为真 → `--days 0` 会**跳过整个过滤**、返回**全部**记录，
    # 而报告载荷里印的却是 `days: 0` —— 于是「声称 0 天窗口、实给无界数据」，
    # 比修前（静默换成 7 天、载荷也印 7）更不自洽。
    # 这与 `error_logger.cmd_query --limit` 的修复是**同一缺陷类**：
    # 那里早已改成 `is not None` 并写明「负数已被挡住，零值仍会静默放大」——
    # 判据是对的，只是没推广到本函数。
    # 语义：`None` = 不设窗口（调用方明确要全量）；`0` = 零天窗口（诚实返回空集）。
    if since_days is None:
        return records
    # v1.10.6 兜底：argparse 侧已用 days_int 挡住超大值（rc=2 + JSON 用法错误），
    # 但本函数也**可被程序化调用**（会话内嵌用法、未来的 API），那时不经过 argparse。
    # 没有这道闸，`timedelta(days=<超大>)` 抛 OverflowError 会**击穿读路径**，
    # 让 report / review / improvement-plan / guardrails / trend 五个命令同时裸栈。
    # 判据放在**出口自身**而非依赖调用方守规矩，与本项目既有纪律一致。
    try:
        _days = int(since_days)
    except (TypeError, ValueError):
        return records
    _days = max(0, min(_days, MAX_WINDOW_DAYS))
    cutoff_dt = datetime.now(CST) - timedelta(days=_days)
    kept = []
    for rec in records:
        # 时间窗口比较必须经 datetime_fromiso，不能裸比字符串：
        # timestamp 是 ISO 串，混时区时字典序与真实先后不一致
        # （与 error_logger._ts_ok 同源的缺陷，曾在此处漏网）。
        try:
            if datetime_fromiso(rec.get("timestamp", "")) < cutoff_dt:
                continue
        except (ValueError, TypeError):
            pass  # 时间无法解析时保守保留
        kept.append(rec)
    return kept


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
    days = args.days  # 显式 0 = 零天窗口（v1.9.3；负数已由 nonneg_int 挡住）
    records = load_errors(since_days=days)
    if not records:
        result = {"ok": True, "period_days": days, "total": 0, "message": "该时段内无错误记录。"}
        result.update(read_failure_note())
        # 读失败时**必须走 JSON**（v1.9.5）：那句「近 N 天无错误记录。」是**谎话**——
        # 事实是「日志读不了」，两者结论相反。故只要有读失败，就一律输出 JSON。
        if args.output == "json" or result.get("records_unreadable"):
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(f"近 {days} 天无错误记录。")
        return

    by_kind = {}
    by_root_cause = {}
    by_type = {}
    unresolved = []
    reflections = []
    for r in records:
        # 字段一律经 _as_str 归一（v1.7.3）：kind / root_cause / type 被直接当 dict 键，
        # 脏值（list/dict）会抛 unhashable TypeError；message / reflection 非字符串时
        # 切片会抛 TypeError。实测本命令共 8 条崩溃路径。
        k = _as_str(r.get("kind"), "error")
        by_kind[k] = by_kind.get(k, 0) + 1
        rc = _as_str(r.get("root_cause"), "unclassified")
        by_root_cause[rc] = by_root_cause.get(rc, 0) + 1
        t = _as_str(r.get("type"), "unknown")
        by_type[t] = by_type.get(t, 0) + 1
        # 与 cmd_report 保持同一写法（一律 .get + 归一）：记录缺 id 不得让回顾崩溃
        if _as_str(r.get("status"), "") == "open":
            unresolved.append({"id": r.get("id"), "type": t,
                               "message": _as_str(r.get("message"), "")[:80]})
        if r.get("reflection"):
            reflections.append({"id": r.get("id"),
                                "reflection": _as_str(r.get("reflection"), "")[:120]})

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
        result.update(read_failure_note())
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
        return sibling_module("knowledge_base").load_kb().get("entries", [])
    except Exception:
        pass
    if not os.path.exists(kb_path()):
        return []
    try:
        # 与 knowledge_base.load_kb 同一读法（v1.7.3）：二进制读 + 容错解码。
        # 缺陷背景：本降级分支原为文本模式读 + `except (JSONDecodeError, OSError)`，
        # 而非 UTF-8 字节抛的 UnicodeDecodeError 继承自 ValueError 而非 OSError，会穿透。
        with open(kb_path(), "rb") as f:
            kb = json.loads(f.read().decode(FILE_TEXT_ENCODING, errors="replace"))
    except (json.JSONDecodeError, OSError):
        return []
    if not isinstance(kb, dict):
        # 顶层非对象（裸列表 / 标量）时 kb.get 会 AttributeError（v1.7.3 修复）。
        # knowledge_base.load_kb 已有同样的守卫；本降级分支此前漏了。
        return []
    safe = []
    for i, e in enumerate(kb.get("entries", [])):
        if not isinstance(e, dict):
            continue
        e = dict(e)
        e.setdefault("id", f"kb_orphan_{i + 1:04d}")
        e.setdefault("pattern", "")
        e.setdefault("fix", "")
        # 计数器同样归一（v1.7.3）：本函数 docstring 自述「降级路径同样必须补齐结构字段」，
        # 但此前只补了 id/pattern/fix —— 脏计数器仍会让 `_kb_summary` 的 sum()
        # 与 `stale_verdict` 的比较抛 TypeError，等于把崩溃点留在兜底分支上。
        for _k in ("hit_count", "success_count", "fail_count"):
            try:
                e[_k] = int(e.get(_k, 0))
            except (TypeError, ValueError):
                e[_k] = 0
        # v1.10.9 修复（降级路径与主路径口径分叉）：本分支此前只补 id/pattern/fix 与
        # 三个计数器，**不补 status / error_type**。而 knowledge_base._normalize_entries
        # 会把非法 status 归一成 "active"。于是同一份脏库：
        #   走主路径 → status="active"；走降级路径 → status 原样（如 "weird"）
        # 而 _blind_spots_data 用 `e.get("status") != "stale"` 判定盲区，
        # 两条路径给出**不同的盲区集合**——而降级路径正是「knowledge_base 导入失败时」
        # 才走的，恰是最需要口径一致的时候。
        # 口径必须与主路径**逐字段一致**：降级不是「少做点」，是「换个入口做同一件事」。
        if e.get("status") not in ("active", "stale"):
            e["status"] = "active"
        if not isinstance(e.get("error_type"), str):
            e["error_type"] = str(e.get("error_type") or "")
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
    days = args.days  # 显式 0 = 零天窗口（v1.9.3）
    records = load_errors(since_days=days)
    if not records:
        # v1.10.8 修复（文案与实际窗口矛盾）：硬编码「近30天」，而调用方可能传
        # `--days 7`（实测输出「近30天无错误记录」，同批 period_days 却缺席、
        # CLI 实际用的是 7 天窗口）。文案说谎比文案缺失更糟——使用者会照着
        # 「我最近 30 天没问题」去判断趋势，而事实是 7 天。
        # 同文件 cmd_review 的同类分支用的就是 f-string 插值（见其 `近 {days} 天`），
        # 此处属**同一语义两处实现**，按既有纪律对齐。
        print(json.dumps({"ok": True, "plan": [], "days": days,
                          "message": "近 %d 天无错误记录，继续保持。" % days},
                         ensure_ascii=False, indent=2))
        return
    by_root_cause = {}
    for r in records:
        # 归一（v1.7.3）：root_cause 被直接当 dict 键，脏值抛 unhashable TypeError
        rc = _as_str(r.get("root_cause"), "unclassified")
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


# --- D5：复发驱动的预防规则草稿（v1.3.0）------------------------------------
# 为什么必须有：`improvement-plan` 产出的是**给人读的建议文本**，不是**可执行护栏**。
# 技能承诺「不重复犯错」，但在本命令之前，没有任何机制阻止同一个 fingerprint 第三次出现
# ——闭环止于「报告」，未回到「护栏」。
#
# ⚠️ 只产出**草稿**，绝不自动写入。理由与 `auto_fix` 同源：
#    自动生成的正则极易过拟合（只覆盖样本、误伤正常文本），而 `error_analyzer` 的判据
#    直接影响分类结果与既有断言。故本命令给出草案 + **必须附带的反向锁提示**，
#    由人审后手工采纳。
_GUARDRAIL_MIN_REPEAT = 3   # 同一指纹出现 ≥ 此数才值得生成护栏
_GUARDRAIL_EXCERPT = 140    # 草稿中引用的消息片段长度


def _tokens_of(msg):
    """消息中的拉丁字面量候选（长度 ≥4）：模块名 / 错误码 / 函数名。"""
    return {t for t in _re.findall(r"[A-Za-z][A-Za-z0-9_.\-]{3,}", msg or "")}


def _regex_draft(allowed):
    """用**判别性 token** 拼一条候选正则。

    为什么必须传判别性 token：初版直接取样本消息里的所有拉丁 token，实测产出
    `(?i)(ModuleNotFoundError|build|module|named|pandas|step)` —— 其中 `build` / `module` /
    `named` / `step` 是**通用词**，任何构建报错都会命中，规则等于没写。
    判别性判据：该 token 只在本指纹的消息里出现过（见 `_guardrail_drafts` 的 tok_owner 索引）。
    """
    toks = sorted(allowed)
    if not toks:
        return ""
    return r"(?i)(" + "|".join(_re.escape(t) for t in toks) + r")"


def _guardrail_drafts(records, min_repeat=_GUARDRAIL_MIN_REPEAT):
    """按指纹聚合复发错误，为每个高频指纹生成一份预防规则草稿。

    **纯函数**（无 IO）：输入记录列表、输出草稿列表，便于直接用构造数据断言。
    """
    by_fp = {}
    # 本函数与 `compute_metrics` 是同一缺陷类的两个入口（v1.7.2 审计发现：
    # 上轮只给 `_report_data` 加了归一，此处与 compute_metrics 仍裸取字段，
    # 共 50 条崩溃路径）。所有字段一律经 `_as_str`。
    for r in records:
        fp = _as_str(r.get("fingerprint"), "").strip()
        if fp:
            by_fp.setdefault(fp, []).append(r)

    # 判别性索引：token → 拥有它的指纹集合。用于剔除「谁都命中」的通用词。
    tok_owner = {}
    for fp, rs in by_fp.items():
        for r in rs:
            for t in _tokens_of(_as_str(r.get("message"), "")):
                tok_owner.setdefault(t, set()).add(fp)

    drafts = []
    for fp, rs in by_fp.items():
        if len(rs) < min_repeat:
            continue
        rs_sorted = sorted(rs, key=lambda r: ts_sort_key(_as_str(r.get("timestamp"), "")))
        sample = _as_str(rs_sorted[-1].get("message"), "")[:_GUARDRAIL_EXCERPT]
        causes = {}
        for r in rs:
            rc = _as_str(r.get("root_cause"), "unclassified") or "unclassified"
            causes[rc] = causes.get(rc, 0) + 1
        top_cause = max(causes.items(), key=lambda x: x[1])[0]

        allowed = {t for t in _tokens_of(sample) if tok_owner.get(t) == {fp}}
        regex_draft = _regex_draft(allowed)
        # 有字面量、但**没有判别性字面量**（全是通用词）→ 静态规则不可靠，降级为清单项。
        # 这是刻意的保守：宁可产出「流程性」建议，也不产出一条会误伤一切的宽泛正则。
        static = bool(regex_draft)

        draft = {
            "fingerprint": fp,
            "occurrences": len(rs),
            "first_seen": _as_str(rs_sorted[0].get("timestamp"), ""),
            "last_seen": _as_str(rs_sorted[-1].get("timestamp"), ""),
            "dominant_root_cause": top_cause,
            "sample_message": sample,
            "kind": "static_rule" if static else "checklist_item",
            "covers_fingerprints": [fp],
            # 首次发生无法被预防，故可拦截次数 = 次数 - 1
            "estimated_interceptions": len(rs) - 1,
        }
        if static:
            draft["regex_draft"] = regex_draft
            draft["discriminative_tokens"] = sorted(allowed)
            draft["target"] = "error_analyzer.ERROR_PATTERNS（新增一条，含 category/priority/strategy）"
        else:
            draft["checklist_draft"] = (
                "把「" + (sample[:40] or fp) + "」对应的前置动作补进交付前自检清单"
                f"（根因：{top_cause}）"
            )
            draft["downgrade_reason"] = (
                "样本中无可辨别的独有字面量（或仅含通用词），转正则必然误伤 → 降级为清单项"
            )
            draft["target"] = "self_review.CHECKLISTS（对应 task-type 下新增一条）"
        # 反向锁提示是**强制项**：没有它，草稿就是「只证明了能拦、没证明不误伤」。
        draft["reverse_lock_hint"] = (
            "采纳前必须给出至少一个**不应被该规则命中**的样例"
            "（如正常文本里提到同一 token），并把它加进套件；否则规则只被证明了会拦、"
            "没被证明不误伤。"
        )
        drafts.append(draft)

    drafts.sort(key=lambda d: (-d["occurrences"], d["fingerprint"]))
    return drafts


def _render_guardrails(drafts, days):
    """把草稿渲染成可交付的 Markdown。"""
    lines = ["# 预防规则草稿（guardrails）", "",
             f"> 生成时间：{datetime.now(CST).strftime('%Y-%m-%d %H:%M')} ｜ "
             f"分析窗口：近 {days} 天 ｜ 触发阈值：同指纹出现 ≥ {_GUARDRAIL_MIN_REPEAT} 次", "",
             "**本文件是草案，不会被自动采纳。** 每份草案都需人工审阅，"
             "并按其中的「反向锁」要求补一个**不应被命中**的样例后才可写入判据。", ""]
    if not drafts:
        lines.append(f"近 {days} 天内没有达到阈值（≥ {_GUARDRAIL_MIN_REPEAT} 次）的重复错误，无需新增护栏。")
        return "\n".join(lines) + "\n"
    lines += [f"共 {len(drafts)} 份草案，按复发次数降序。", ""]
    for i, d in enumerate(drafts, 1):
        lines += [
            f"## {i}. `{d['fingerprint']}` ｜ 复发 {d['occurrences']} 次",
            "",
            f"- 首次 / 最近：{d['first_seen']} → {d['last_seen']}",
            f"- 主导根因：`{d['dominant_root_cause']}`",
            f"- 可拦截次数（首除外）：**{d['estimated_interceptions']}**",
            f"- 草案类型：**{d['kind']}** → 落点 `{d['target']}`",
            f"- 样本消息：`{d['sample_message']}`",
            "",
        ]
        if d["kind"] == "static_rule":
            lines += ["```python",
                      f'{{"regex": r"{d["regex_draft"]}", "category": "<待定>",',
                      ' "priority": <待定>, "strategy": "<待定>", "auto_fixable": <待定>}',
                      "```", ""]
        else:
            lines += [f"- 清单草稿：{d['checklist_draft']}", ""]
        lines += [f"> ⚠️ **反向锁**：{d['reverse_lock_hint']}", ""]
    return "\n".join(lines) + "\n"


def _validate_guardrail(regex, samples, reverse_lock):
    """采纳前的**强制**校验。返回 (ok, reason)。

    三条都必须过：
      ① 正则必须能编译；
      ② 必须命中**至少一条**该指纹的历史消息（否则它拦不住本来要拦的东西）；
      ③ **必须不命中反向锁样例**（否则会误伤）。

    第 ③ 条是本命令存在的意义——没有它，「采纳」等于把一条**未被证明不误伤**的规则
    写进判据，而判据直接影响分类结果。
    """
    try:
        rx = _re.compile(regex)
    except _re.error as e:
        return False, f"正则无法编译：{e}"
    if not any(rx.search(m or "") for m in samples):
        return False, "正则未命中该指纹的任何历史消息——它拦不住本来要拦的东西"
    if reverse_lock and rx.search(reverse_lock):
        return False, (f"正则命中了反向锁样例 {reverse_lock!r}——说明它会误伤，**拒绝采纳**。"
                       "请收窄正则，或换一个更有代表性的反向锁样例。")
    return True, "ok"


def _custom_rules_module():
    """动态取得 error_analyzer（懒导入避免模块级成环；sys.path 守卫见 common.sibling_module）。"""
    return sibling_module("error_analyzer")


def _list_custom_rules():
    """列出已采纳的自定义判据（含反向锁留证）。

    为什么必须有：`--accept` 是**可变更分类行为**的操作，但此前没有任何办法查看
    「现在到底多出哪些规则」。不可见的可变更行为是审计盲区。
    """
    ea = _custom_rules_module()
    rules = ea.load_custom_patterns()
    return {
        "ok": True,
        "path": ea.custom_patterns_path(),
        "count": len(rules),
        "rules": [{
            "regex": r.get("regex", ""),
            "category": r.get("category", ""),
            "priority": r.get("priority"),
            "adopted_at": r.get("adopted_at", ""),
            "adopted_from_fingerprint": r.get("adopted_from_fingerprint", ""),
            "reverse_lock_sample": r.get("reverse_lock_sample", ""),
        } for r in rules],
        "notice": ("自定义判据存在数据目录（不是技能源码），删除该文件即可全部撤销；"
                   "单条撤销用 --revoke。"),
    }


def _revoke_custom_rule(regex):
    """撤销一条已采纳的自定义判据。

    每个「可变更状态」的操作都需要它的逆操作——否则一条采纳后才发现有害的规则，
    只能靠手工编辑 JSON 才能去掉，而手工编辑正是最容易出错的路径。
    """
    ea = _custom_rules_module()
    rules = ea.load_custom_patterns()
    kept = [r for r in rules if r.get("regex") != regex]
    if len(kept) == len(rules):
        return {"ok": False, "error": f"未找到该正则：{regex!r}（用 --list-custom 查看现有规则）",
                "count": len(rules)}
    ea.save_custom_patterns(kept)
    return {"ok": True, "revoked": regex, "removed": len(rules) - len(kept),
            "count": len(kept), "path": ea.custom_patterns_path()}


def _accept_guardrail(accept_fp, reverse_lock, drafts, records):
    """采纳一份草稿：校验通过后写入 `error_analyzer` 的数据目录叠加层。

    刻意**不改技能源码**：代码应不可变，自我改写风险高（并发写坏、升级被覆盖）。
    叠加层是显式、可审计、可单独删除的数据。
    """
    # 退化样例（空白串）必须当作「没提供」拒掉。
    # 缺陷背景（上架前审计发现 D）：原实现只判 `if not reverse_lock:`，
    # 而 `"   "` 是真值 —— 于是一个空白样例就能**空过**整道安全闸门，
    # 拿到「已校验通过」的采纳结果，而它其实什么都没证明。
    # v1.9.10：`reverse_lock` 经 `_as_str` 归一。它是 `_accept_guardrail` 的**入参**
    # （CLI 侧来自 `args.reverse_lock`，但本函数也被断言 30 **进程内直接调用**）——
    # 非字符串会一路走到 `_validate_guardrail` 的 `rx.search(reverse_lock)` 上抛
    # `TypeError: expected string or bytes-like object`。出口自保，不靠调用方守规矩。
    reverse_lock = _as_str(reverse_lock, "").strip()
    if not reverse_lock:
        return {"ok": False,
                "error": "--accept 必须同时提供 --reverse-lock <一个不应被该规则命中的样例>",
                "why": ("没有反向锁，就无法证明这条规则不会误伤——"
                        "「能拦住」与「不误伤」是两件事，本命令只接受两者都被证明的规则。"
                        "空白样例不算提供（它证明不了任何事）。")}
    draft = next((d for d in drafts if d["fingerprint"] == accept_fp), None)
    if draft is None:
        return {"ok": False,
                "error": f"未找到指纹 {accept_fp} 的草稿（可能未达 --min-repeat 阈值）"}
    if draft["kind"] != "static_rule":
        return {"ok": False,
                "error": "该草稿是**清单项**（非正则），无法自动采纳；请人工补进 CHECKLISTS",
                "draft": draft}

    # v1.9.10：`fingerprint` 是手工可编辑字段，比较前必须经 `_as_str` 归一。
    # 缺陷背景：旧写法 `(r.get("fingerprint") or "").strip()` —— dict/list 时
    # `or ""` 不生效（非空即真），`.strip()` 抛 AttributeError。
    # 可达路径（实测 rc=1 + 裸栈）：3 条同脏指纹的记录凑出 `static_rule` 草稿后
    # `guardrails --accept "<草稿指纹>" --reverse-lock <样例>`。
    # 注意本文件其余处**都**用了 `_as_str`（`_guardrail_drafts` / `_report_data` /
    # `compute_metrics`）—— **这一处是漏网的唯一一处**，
    # 正是「同一缺陷类只修了一部分」的又一实例。
    samples = [_as_str(r.get("message"), "") for r in records
               if _as_str(r.get("fingerprint"), "").strip() == accept_fp]
    ok, why = _validate_guardrail(draft["regex_draft"], samples, reverse_lock)
    if not ok:
        return {"ok": False, "error": why, "fingerprint": accept_fp,
                "regex": draft["regex_draft"], "reverse_lock": reverse_lock}

    _ea = _custom_rules_module()
    existing = _ea.load_custom_patterns()
    if any(p.get("regex") == draft["regex_draft"] for p in existing):
        return {"ok": True, "already_present": True, "fingerprint": accept_fp,
                "regex": draft["regex_draft"], "custom_count": len(existing),
                "path": _ea.custom_patterns_path()}

    # category 尽量继承内置规则（若样本已命中某内置模式）；否则标 custom 待人工细化。
    category = "custom"
    try:
        _builtin = [p for p in _ea.ERROR_PATTERNS
                    if _re.search(p["regex"], draft["sample_message"])]
        if _builtin:
            category = _builtin[0]["category"]
    except Exception:
        pass

    existing.append({
        "regex": draft["regex_draft"],
        "category": category,
        # priority=2（次具体）：它是「具体复发错误」，但不如内置的具体信号（1）确定。
        "priority": 2,
        "strategy": f"由 guardrails 从复发指纹 {accept_fp} 采纳；根因：{draft['dominant_root_cause']}",
        "auto_fixable": False,
        "source": "guardrails",
        "adopted_from_fingerprint": accept_fp,
        # 反向锁样例一并留证：日后若该规则误伤，可据此追溯当时的判断依据
        "reverse_lock_sample": reverse_lock,
        "adopted_at": datetime.now(CST).isoformat(timespec="seconds"),
    })
    _ea.save_custom_patterns(existing)
    return {"ok": True, "accepted": accept_fp, "regex": draft["regex_draft"],
            "category": category, "custom_count": len(existing),
            "path": _ea.custom_patterns_path(), "reverse_lock": reverse_lock,
            "notice": "已写入数据目录叠加层，`classify_error` 下次调用即生效（无需改源码）。"}


@locked
def cmd_guardrails(args):
    """复发驱动的预防规则草稿：把「回顾」升级为「生成下一版护栏」。

    只产出草案（`reports/guardrails-<date>.md`），**绝不自动写入判据**——
    与 `auto_fix` 同源：影响面大的动作只建议、不执行。
    """
    # 显式 0 = 零天窗口（v1.9.8 修复）。旧写法 `getattr(args, "days", 30) or 30`
    # 把 `--days 0` 静默换成 30 —— 这是 v1.9.3 那一轮修复的**漏网**：
    # 当时改掉了 5 处 `args.days or N`，而这一处是 `getattr(...) or N` 形态，
    # 元守卫 `45e` 只找 `Attribute or Constant`，**看不见 `Call or Constant`**。
    # 实测：`guardrails --days 0` 的载荷印 `period_days: 30`（谎报窗口）。
    # 本轮同时扩展 `45e` 覆盖 `getattr(args, ...) or N`，并新增 `53b` 行为锁。
    days = getattr(args, "days", 30)
    # 显式 0 = 无门槛（每条指纹都出草稿），不再被 `or` 静默替换成默认值（v1.9.3）。
    min_repeat = getattr(args, "min_repeat", _GUARDRAIL_MIN_REPEAT)
    # 生命周期路径（v1.7.0）：查看 / 撤销已采纳的自定义判据。
    # 早于草稿计算返回——它们是纯粹的「查看/撤销」动作，不需要先算草稿。
    if getattr(args, "list_custom", False):
        print(json.dumps(_list_custom_rules(), ensure_ascii=False, indent=2))
        return
    revoke = (getattr(args, "revoke", "") or "").strip()
    if revoke:
        print(json.dumps(_revoke_custom_rule(revoke), ensure_ascii=False, indent=2))
        return

    records = load_errors(since_days=days)
    drafts = _guardrail_drafts(records, min_repeat=min_repeat)

    # 采纳路径（v1.6.0）：校验通过后写入 error_analyzer 的数据目录叠加层。
    # 早于报告落盘返回——采纳是独立动作，不需要顺带生成报告。
    accept_fp = (getattr(args, "accept", "") or "").strip()
    if accept_fp:
        print(json.dumps(_accept_guardrail(accept_fp, getattr(args, "reverse_lock", ""),
                                           drafts, records), ensure_ascii=False, indent=2))
        return

    md = _render_guardrails(drafts, days)

    out_path = ""
    if not getattr(args, "dry_run", False):
        ensure_dir()
        rdir = reports_dir()
        os.makedirs(rdir, exist_ok=True)
        out_path = os.path.join(rdir, datetime.now(CST).strftime("%Y-%m-%d") + "-guardrails.md")
        # 原子写：tmp 落在目标同目录（跨卷 os.replace 会失败）——与 cmd_report 同一纪律。
        tmp_path = out_path + ".tmp"
        # 写出消毒（v1.8.1）：同 cmd_report —— 孤立代理对会让写 UTF-8 抛
        # UnicodeEncodeError，而它继承自 ValueError， 接不住。
        md, _ = sanitize_unencodable(md)
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                f.write(md)
            os.replace(tmp_path, out_path)
        except OSError as e:
            try:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            except OSError:
                pass
            print(json.dumps({"ok": False, "error": f"草稿写入失败：{e}", "path": out_path},
                             ensure_ascii=False))
            return

    print(json.dumps({
        "ok": True,
        "period_days": days,
        "min_repeat": min_repeat,
        "total_errors": len(records),
        "draft_count": len(drafts),
        "path": out_path,
        "drafts": drafts,
        "notice": ("本命令只产出草案，不会自动写入任何判据。每份草案都需人工审阅，"
                   "并按 reverse_lock_hint 补一个「不应被命中」的样例后才可采纳。"),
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
    # v1.9.8：改走 common.success_rate 单一出口（本语义全库三处实现之一）。
    # 此前它与 cmd_stats / _success_rate 各写一份 —— 靠**巧合**一致。
    _rate = success_rate(ts, tf)
    rate = round(_rate, 3) if _rate is not None else None
    return {"active": active, "stale": stale, "overall_success_rate": rate}


# 反思质量口径集中在 common.reflection_quality（此处不再重复定义套话词表，
# 否则会再次漂移：曾经就是因为少了「下次留神」，导致 resolve 判 low 而本报告不标记）


# 字段级「脏数据不得崩」闸门已收敛到 `common.as_str`（v1.7.2 · 口径集中）：
# 本文件原有一个同名私有实现，只被 `_report_data` 使用；而 `compute_metrics` 与
# `_guardrail_drafts` 两个入口**未覆盖**，共 50 条脏值崩溃路径（上架前审计第二轮发现）。
# **只修一个入口 = 同一缺陷类复发**，故提到 common 供所有入口共用。
_as_str = as_str


def _fmt_metric(v, digits=2):
    """指标格式化：None → 「无数据」。

    **不把 None 显示成 0**——0 会伪造成「零复发」「零耗时」这类虚假结论，
    而 None 表达的是「无数据」，两者必须可区分（与 compute_metrics 的契约一致）。
    """
    if v is None:
        return "无数据"
    return f"{v:.{digits}f}" if isinstance(v, float) else str(v)


def _fmt_pct(v):
    """比率格式化：None → 「无数据」，否则百分比（一位小数）。"""
    return "无数据" if v is None else f"{v * 100:.1f}%"


def _report_data(records, days, kind, now):
    """报告聚合的**单一出口**：md / json / html 三种渲染共用同一份数据。

    为什么必须集中：三种格式若各算一遍聚合，迟早出现「同一份数据、两个格式给出不同数字」
    ——那正是本技能反复出现的缺陷类（同一语义两处实现、然后各自漂移）。
    纯函数（无 IO），便于直接用构造数据断言。
    """
    # 先过滤非对象：本函数是报告聚合的公开入口，不该依赖调用方保证「records 全是 dict」。
    # 过滤后的列表同时喂给 `compute_metrics`（否则那一侧会因同样的原因崩）。
    records = [r for r in records if isinstance(r, dict)]
    by_kind, by_type, by_root_cause, by_severity = {}, {}, {}, {}
    unresolved, low_quality = [], []
    per_day = {}
    timeline = []
    for r in records:
        # 每个字段都经 _as_str 归一（见其 docstring：此处原有 7 条脏值崩溃路径）
        k = _as_str(r.get("kind"), "error")
        by_kind[k] = by_kind.get(k, 0) + 1
        t = _as_str(r.get("type"), "unknown")
        by_type[t] = by_type.get(t, 0) + 1
        rc = _as_str(r.get("root_cause"), "unclassified")
        by_root_cause[rc] = by_root_cause.get(rc, 0) + 1
        sev = _as_str(r.get("severity"), "")
        if sev:
            by_severity[sev] = by_severity.get(sev, 0) + 1
        ts = _as_str(r.get("timestamp"), "")[:10]
        if ts:
            per_day[ts] = per_day.get(ts, 0) + 1
        if r.get("status") == "open":
            unresolved.append({"id": r.get("id"), "type": t,
                               "message": _as_str(r.get("message"), "")[:80]})
        refl = _as_str(r.get("reflection"), "").strip()
        if refl and reflection_quality(refl)[0] != "ok":
            low_quality.append({"id": r.get("id"), "reflection": refl[:60]})
        if k == "error":
            timeline.append({
                "ts": _as_str(r.get("timestamp"), ""),
                "severity": sev or "unknown",
                "type": t,
                "message": _as_str(r.get("message"), "")[:80],
                "status": _as_str(r.get("status"), "open"),
            })

    # 时间线按真实发生顺序排：走 common.ts_sort_key（与 query 同一出口），
    # 不能用裸字符串排序——混时区时字典序与时间先后不一致，会让
    # 「按发生顺序」这一陈述在报告里是错的。
    timeline.sort(key=lambda x: ts_sort_key(x.get("ts", "")))

    # v1.10.8 修复（三格式口径不一致 · 严重度凭空消失）：
    # 旧写法 `[(s, by_severity.get(s,0)) for s in SEVERITY_ORDER if by_severity.get(s,0)]`
    # 只遍历 SEVERITY_ORDER，**枚举之外**的严重度被整体丢弃。而 by_severity 是按记录
    # 实际取值统计的：若记录含 `severity:"blocker"` ×7 与 `"info"` ×1，json 载荷里
    # by_severity 四项齐全，而 md 与 html 用 severity_sorted 渲染 →
    # **blocker/info 共 8 条在两种人读格式里彻底消失**。三种格式对同一份数据给出
    # 不同答案，正是本文件反复写明要消灭的缺陷类。
    # 修法：已枚举的按 SEVERITY_ORDER 在前（保住严重度优先的阅读顺序），
    # **其余按计数降序追加**，保证 by_severity 每一项至少出现一次。
    _sev_sorted = [(s, by_severity.get(s, 0)) for s in SEVERITY_ORDER
                  if by_severity.get(s, 0)]
    _sev_rest = sorted(((s, n) for s, n in by_severity.items()
                        if n and s not in SEVERITY_ORDER),
                       key=lambda x: (-x[1], x[0]))

    return {
        "days": days,
        "kind": kind,
        "date": now.strftime("%Y-%m-%d"),
        "generated_at": now.strftime("%Y-%m-%d %H:%M"),
        "total": len(records),
        "by_kind": by_kind,
        "by_type": by_type,
        "by_root_cause": by_root_cause,
        "by_severity": by_severity,
        "per_day": per_day,
        "unresolved": unresolved,
        "low_quality": low_quality,
        "timeline": timeline,
        "top_causes": sorted(by_root_cause.items(), key=lambda x: x[1], reverse=True),
        # 严重度展示顺序：已枚举在前（见上方 _sev_sorted 的来由）
        "severity_sorted": _sev_sorted + _sev_rest,
        "kb": _kb_summary(),
        # 效果度量（v1.5.0）：与 `error_logger metrics` **共用 common.compute_metrics**。
        # 报告此前只有计数类信息，无法回答「复发率是否下降」——现把度量并入，
        # 让「自我进化」的结论直接出现在可交付报告里。
        "metrics": compute_metrics(records),
        # 有损解码点名（v1.8.0）：容错读入把无法解码的字节落成 U+FFFD，
        # 读不崩但内容已永久丢字。**干净时该方法返回空 dict，键根本不出现。**
        # 三格式共用本出口，故一次接线即覆盖 md / json / html。
        **lossy_records_note(count_lossy_records(records)),
        # 「记录读不了」必须进**正文**（v1.9.5，对方 F10）：`report --output` 落盘的
        # md/html/json 是**发给别人看的产物**，收件人拿不到 stdout。
        # 只报 stdout 等于「对着自己念了一遍，收件人什么也没看到」——
        # 而读报告的人会据「总记录：0」下「今天没有错误」的结论。
        # 三格式共用本出口，故一次接线即覆盖全部。
        **read_failure_note(),
    }


def _render_report_md(d):
    """把聚合数据渲染为 Markdown（保持与历史输出一致）。"""
    date_str = d["date"]
    kind = d["kind"]
    days = d["days"]
    by_kind, by_severity = d["by_kind"], d["by_severity"]
    unresolved, low_quality, timeline = d["unresolved"], d["low_quality"], d["timeline"]
    per_day, top_causes, kb_info = d["per_day"], d["top_causes"], d["kb"]

    L = []
    L.append(f"# 自我进化回顾报告（{'周' if kind == 'weekly' else '月'}）— {date_str}")
    L.append("")
    L.append("## 一、概览")
    L.append(f"- 统计周期：近 {days} 天")
    L.append(f"- 总记录：{d['total']}（错误 {by_kind.get('error', 0)} / 反馈 {by_kind.get('feedback', 0)} / 自检 {by_kind.get('self_review', 0)}）")
    L.append(f"- 未解决：{len(unresolved)}")
    sev_sorted = d["severity_sorted"]
    if sev_sorted:
        L.append(f"- 严重度分布：{' / '.join(f'{s}={c}' for s, c in sev_sorted)}")
        crit_high = by_severity.get("critical", 0) + by_severity.get("high", 0)
        L.append(f"- 高严重度（critical+high）：{crit_high} 条")
    L.append(f"- 知识库：活跃 {kb_info.get('active')} / 过时 {kb_info.get('stale')} / 整体修复成功率 {kb_info.get('overall_success_rate')}")
    if low_quality:
        L.append(f"- ⚠️ 低质量反思：{len(low_quality)} 条（空/过短/套话，建议补全）")
    # 有损解码点名（v1.8.0）：报告是**可交付产物**，在有损数据上生成却不说明，
    # 使用者会把「报告正常」当成「数据正常」。干净时 d 里没有该键，本节不出现。
    # 「记录读不了」点名（v1.9.5，对方 F10）：**放在最前**——它比有损更严重，
    # 有损是「内容变形」，读不了是「这份报告的分母根本不可信」。
    # 没有这一行，收件人会据「总记录：0」下「今天没有错误」的结论。
    if d.get("records_unreadable"):
        # ⚠️ 只印 `read_error_hint`（它已含「「0 条」不代表没有记录」整句 + 可执行的下一步），
        # **不再**在它前面再拼一遍本地自拟的同义句 —— 否则同一件事印两遍（对方 F8 的形态；
        # 实测 md 里该句出现 2 次而 html/json 各 1 次）。v1.10.1 · A-2。
        L.append(f"- 🛑 **记录读不了**：{d['records_unreadable']}（{d.get('read_error', '')}）。"
                 f"{d.get('read_error_hint', '')}")
    if d.get("records_with_replacement_chars"):
        L.append(f"- ⚠️ **有损解码**：{d['records_with_replacement_chars']} 条记录含 U+FFFD"
                 f"（容错解码的不可逆替换符），内容**已永久丢失**。{d.get('replacement_hint', '')}")
    L.append("")
    L.append("## 二、效果度量（自进化证据）")
    _mt = d["metrics"]
    _lev = _mt.get("kb_leverage") or {}
    L.append(f"- 复发率（同指纹出现 ≥2 次）：{_fmt_pct(_mt.get('repeat_rate'))}"
             f"（共 {_mt.get('distinct_fingerprints')} 个指纹）")
    L.append(f"- 假修复率（修复后 7 天内同指纹再现）：{_fmt_pct(_mt.get('regression_rate'))}")
    L.append(f"- 中位修复耗时（MTTR）：{_fmt_metric(_mt.get('mttr_hours'))} 小时")
    L.append(f"- 解决率：{_fmt_pct(_mt.get('resolution_rate'))}"
             f"（{_mt.get('resolved_count')}/{_mt.get('total')}）")
    L.append(f"- 未解决加权（critical=4/high=2/medium=1/low=0.5）："
             f"{_fmt_metric(_mt.get('severity_weighted_open'), 1)}")
    L.append(f"- 知识库杠杆：命中组假修复率 {_fmt_pct(_lev.get('regression_rate_with_kb'))}"
             f" vs 未命中组 {_fmt_pct(_lev.get('regression_rate_without_kb'))}"
             f"（delta={_fmt_pct(_lev.get('delta'))}；**负值表示知识库确实有效**）")
    L.append("")
    L.append("## 三、根因分布")
    L.append("| 根因 | 次数 | 改进方向 |")
    L.append("| --- | --- | --- |")
    for rc, c in top_causes:
        L.append(f"| {rc} | {c} | {IMPROVEMENT_MAP.get(rc, '需进一步分析')} |")
    L.append("")
    L.append("## 四、Top 根因与改进方向")
    for i, (rc, c) in enumerate(top_causes[:3], 1):
        L.append(f"{i}. **{rc}**（{c} 次）：{IMPROVEMENT_MAP.get(rc, '需进一步分析')}")
    L.append("")
    L.append("## 五、每日错误数（趋势）")
    for day in sorted(per_day):
        L.append(f"- {day}: {per_day[day]}")
    L.append("")
    if unresolved:
        L.append("## 六、未解决项")
        for u in unresolved[:10]:
            L.append(f"- [{u['id']}] {u['type']}: {u['message']}")
        L.append("")
    if low_quality:
        L.append("## 七、低质量反思（需补全）")
        for lq in low_quality[:10]:
            L.append(f"- [{lq['id']}] {lq['reflection']}")
        L.append("")
    if timeline:
        L.append("## 时间线（按发生顺序）")
        L.append("按严重度标记，便于复盘『什么时间、什么级别、是否仍待解决』。")
        for ev in timeline[:30]:
            L.append(f"- [{ev['severity']}] {ev['type']}: {ev['message']}（{ev['status']}）")
        if len(timeline) > 30:
            L.append(f"- … 共 {len(timeline)} 条，仅显示前 30 条")
        L.append("")
    L.append("---")
    L.append(f"_由 auto-error-recovery 生成 · {date_str}_")
    return "\n".join(L)


def _svg_bar_chart(pairs, width=560, height=140, bar_gap=6):
    """手写 SVG 柱状图（零依赖；不引绘图库）。

    为什么手写而不是引库：本技能的定位是**零第三方依赖的确定性引擎**，
    为一个报告图引入 matplotlib/plotly 会破坏该定位，也会给「无 Python 环境」的
    降级路径增加负担。
    """
    if not pairs:
        return '<p class="muted">（该周期内无数据）</p>'
    n = len(pairs)
    max_v = max(v for _, v in pairs) or 1
    slot = max(1.0, (width - 40) / n)
    bar_w = max(2.0, slot - bar_gap)
    parts = [f'<svg viewBox="0 0 {width} {height}" width="100%" role="img" '
             f'aria-label="每日记录数">']
    for i, (label, v) in enumerate(pairs):
        h = (height - 34) * (v / max_v)
        x = 32 + i * slot
        y = height - 22 - h
        parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{h:.1f}" '
                     f'fill="#378ADD" rx="2"><title>{_html.escape(str(label))}: {v}</title></rect>')
    parts.append(f'<line x1="28" y1="{height - 22}" x2="{width - 4}" y2="{height - 22}" '
                 f'stroke="#B4B2A9" stroke-width="0.5"/>')
    step = max(1, n // 6)
    for i, (label, _v) in enumerate(pairs):
        if i % step == 0 or i == n - 1:
            parts.append(f'<text x="{32 + i * slot + bar_w / 2:.1f}" y="{height - 8}" '
                         f'font-size="10" fill="#5F5E5A" text-anchor="middle">'
                         f'{_html.escape(str(label)[5:])}</text>')
    parts.append('</svg>')
    return "".join(parts)


def _template_dir():
    """模板目录（与 scripts/ 同级）。"""
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "templates")


def _render_report_html(d):
    """渲染为**单文件 HTML**（内联 CSS/SVG，零外部资源，可离线打开）。

    ⚠️ 所有插入模板的数据都必须经 `html.escape`——错误消息来自运行时，
    含 `<` / `&` 时既不转义会破坏页面结构，也构成注入面。
    """
    esc = _html.escape
    sev_sorted = d["severity_sorted"]
    rows_rc = "".join(
        f"<tr><td><code>{esc(str(rc))}</code></td><td class=\"num\">{c}</td>"
        f"<td>{esc(str(IMPROVEMENT_MAP.get(rc, '需进一步分析')))}</td></tr>"
        for rc, c in d["top_causes"]) or '<tr><td colspan="3" class="muted">无数据</td></tr>'
    rows_unres = "".join(
        f"<tr><td><code>{esc(str(u.get('id')))}</code></td><td>{esc(str(u.get('type')))}</td>"
        f"<td>{esc(str(u.get('message')))}</td></tr>" for u in d["unresolved"][:20])
    rows_tl = "".join(
        f"<tr><td class=\"mono\">{esc(str(ev.get('ts')))}</td>"
        f"<td><span class=\"sev sev-{esc(str(ev.get('severity')))}\">{esc(str(ev.get('severity')))}</span></td>"
        f"<td>{esc(str(ev.get('type')))}</td><td>{esc(str(ev.get('message')))}</td>"
        f"<td>{esc(str(ev.get('status')))}</td></tr>" for ev in d["timeline"][:50])

    _lev = d["metrics"].get("kb_leverage") or {}
    fields = {
        "TITLE": f"自我进化回顾报告（{'周' if d['kind'] == 'weekly' else '月'}）",
        "DATE": d["date"],
        "GENERATED_AT": d["generated_at"],
        "DAYS": str(d["days"]),
        "TOTAL": str(d["total"]),
        "BY_KIND": (f"错误 {d['by_kind'].get('error', 0)} / 反馈 {d['by_kind'].get('feedback', 0)}"
                    f" / 自检 {d['by_kind'].get('self_review', 0)}"),
        "UNRESOLVED": str(len(d["unresolved"])),
        "SEVERITY": (" / ".join(f"{s}={c}" for s, c in sev_sorted) or "无"),
        "HIGH_SEV": str(d["by_severity"].get("critical", 0) + d["by_severity"].get("high", 0)),
        "KB": (f"活跃 {d['kb'].get('active')} / 过时 {d['kb'].get('stale')}"
               f" / 整体修复成功率 {d['kb'].get('overall_success_rate')}"),
        "LOW_QUALITY": str(len(d["low_quality"])),
        # 有损解码点名（v1.8.0）：HTML 也是可交付产物，干净时显示「正常」而不是空 ——
        # 「有字段但为空」比「没有字段」更不容易被误读为「一切正常」。
        "LOSSY": (f"⚠️ {d['records_with_replacement_chars']} 条记录含 U+FFFD，内容已永久丢失"
                  if d.get("records_with_replacement_chars") else "正常"),
        # 「记录读不了」（v1.9.5，对方 F10）：与 LOSSY 同一位置、同一三态口径。
        # 干净时显示「正常」，读不到时把路径与错误名一并印在**要发出去的文件**里。
        "READABLE": (f"🛑 读不了 {d['records_unreadable']}（{d.get('read_error', '')}）"
                     "——本报告的「0 条」不代表没有记录"
                     if d.get("records_unreadable") else "正常"),
        "M_REPEAT": _fmt_pct(d["metrics"].get("repeat_rate")),
        "M_REGRESSION": _fmt_pct(d["metrics"].get("regression_rate")),
        "M_MTTR": f"{_fmt_metric(d['metrics'].get('mttr_hours'), 1)} h",
        "M_RESOLUTION": _fmt_pct(d["metrics"].get("resolution_rate")),
        "M_WEIGHTED_OPEN": _fmt_metric(d["metrics"].get("severity_weighted_open"), 1),
        "M_KB_LEVERAGE": (f"命中组 {_fmt_pct(_lev.get('regression_rate_with_kb'))}"
                          f" vs 未命中组 {_fmt_pct(_lev.get('regression_rate_without_kb'))}"
                          f"（delta {_fmt_pct(_lev.get('delta'))}，负值表示知识库有效）"),
        "CHART": _svg_bar_chart(sorted(d["per_day"].items())),
        "ROWS_ROOT_CAUSE": rows_rc,
        "ROWS_UNRESOLVED": rows_unres or '<tr><td colspan="3" class="muted">无</td></tr>',
        "ROWS_TIMELINE": rows_tl or '<tr><td colspan="5" class="muted">无</td></tr>',
    }

    tpl_path = os.path.join(_template_dir(), "report.html")
    try:
        with open(tpl_path, "r", encoding="utf-8") as f:
            tpl = f.read()
    except (OSError, UnicodeDecodeError):
        # 优雅降级：模板缺失时用内置最小骨架，而不是让 report --html 直接失败。
        # v1.7.4：显式加上 UnicodeDecodeError —— 它继承自 **ValueError 而非 OSError**，
        # 只写 `except OSError` 时「模板编码坏」会穿透，**降级路径形同虚设**
        # （模板被非 UTF-8 编辑器保存过即可触发）。
        tpl = ("<!DOCTYPE html><html lang=\"zh\"><head><meta charset=\"utf-8\">"
               "<title>{{TITLE}}</title></head><body>"
               "<h1>{{TITLE}} — {{DATE}}</h1><p>{{TOTAL}} 条记录，未解决 {{UNRESOLVED}}</p>"
               "<p>记录可读性：{{READABLE}}</p>"
               "{{CHART}}<p class=\"muted\">（模板缺失，已降级为最小骨架）</p></body></html>")
    for k, v in fields.items():
        tpl = tpl.replace("{{" + k + "}}", v)
    return tpl


def cmd_report(args):
    """生成可交付的回顾报告并落盘到 reports/。

    三种格式共用**同一份聚合数据**（`_report_data`）：`md`（默认，人读/归档）、
    `json`（机器可读，供外部看板或 CI 消费）、`html`（单文件可视化，可离线打开）。
    """
    days = args.days  # 显式 0 = 零天窗口（v1.9.3；负数已由 nonneg_int 挡住）
    kind = args.kind or "weekly"
    fmt = getattr(args, "format", "md") or "md"
    records = load_errors(since_days=days)
    now = datetime.now(CST)
    data = _report_data(records, days, kind, now)
    date_str = data["date"]

    if fmt == "json":
        body = json.dumps(data, ensure_ascii=False, indent=2)
        ext = ".json"
    elif fmt == "html":
        body = _render_report_html(data)
        ext = ".html"
    else:
        body = _render_report_md(data)
        ext = ".md"

    # --dry-run 语义统一（v1.7.3 修复）：与 `guardrails --dry-run` 一致 —— **不落盘**。
    # 缺陷背景：原实现只让「轮转」走预览，**报告文件照样写入** —— 用户看到
    # `--dry-run` 会以为「预览模式没有任何写入」，实际数据目录里多了一个文件。
    # 现改为：既不写报告、也不删轮转，只回报「本会写到哪里」。
    # 注意顺序：先算出 out_path（不建目录、不写文件），再决定是否落盘。
    out_path = args.output or os.path.join(reports_dir(), f"{date_str}-{kind}{ext}")
    if getattr(args, "dry_run", False):
        print(json.dumps({
            "ok": True, "dry_run": True, "would_write": out_path,
            "kind": kind, "days": days, "format": fmt, "total": len(records),
            "message": "预览模式，报告未落盘、轮转未执行。",
        }, ensure_ascii=False))
        return

    os.makedirs(reports_dir(), exist_ok=True)
    # 原子写：先写同目录 .tmp 再 os.replace——中断（磁盘满 / 被 kill / Ctrl-C）
    # 只会留下 .tmp（下面清理），绝不把已存在的报告截成半截。
    # v1.0.0 P2 修复：原为裸 `open(out_path,"w")`，与 cmd_export（M-3）同类缺陷；
    # 而 knowledge_base 当时的注释还宣称「库内其余写路径一律 .tmp + os.replace，唯此例外」，
    # 本处正是那个被漏掉的例外。不用 common.atomic_write_json 的原因同 cmd_export：
    # out_path 可能是用户指定的数据目录外路径，tmp 必须落在它自己的目录里，
    # 否则跨卷 os.replace 会失败。
    tmp_path = out_path + ".tmp"
    # 写出前消毒（v1.8.1）：记录里可能含**孤立代理对**（JSON 转义 `\ud800` 是合法 JSON，
    # json.loads 会产出它），而写 UTF-8 时抛 `UnicodeEncodeError` ——
    # 它继承自 **ValueError 而非 OSError**，`except OSError` 接不住，
    # md / json / html **三种格式一起崩**（实测复现）。
    # 口径与容错解码一致：能写的照写，写不了的部分**点名**（unencodable_chars）。
    body, _unc = sanitize_unencodable(body)
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            f.write(body)
        os.replace(tmp_path, out_path)
    except OSError as e:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass
        print(json.dumps({"ok": False, "error": f"报告写入失败：{e}", "path": out_path},
                         ensure_ascii=False))
        return
    rotated = rotate_reports(getattr(args, "keep", 0), dry_run=bool(getattr(args, "dry_run", False)))
    payload = {"ok": True, "path": out_path, "kind": kind, "days": days,
               "format": fmt, "total": len(records)}
    # 有损解码点名（v1.8.0）：stdout 也要带 —— 只回一个文件路径的话，
    # 调用方不打开文件就不知道这份报告是在**有损数据**上生成的。
    payload.update(lossy_records_note(count_lossy_records(records)))
    # 写出时被替换的字符数（v1.8.1）：孤立代理对无法编码，已换成 U+FFFD
    payload.update(unencodable_note(_unc))
    # 「记录读不了」（v1.9.5）：正文已由 `_report_data` 带出，stdout 也要带
    payload.update(read_failure_note())
    if getattr(args, "keep", 0):
        payload["rotated"] = {
            "keep": args.keep,
            "removed": rotated[0],
            "kept": rotated[1],
            "dry_run": bool(getattr(args, "dry_run", False)),
        }
        if rotated[3]:
            # 「无法参与排序」的那些必须点名（v1.9.4）：它们被**跳过**了，
            # 既不算 removed 也不算 failed，不点名就等于静默无视。
            payload["rotated"]["unreadable"] = rotated[3]
            payload["rotated"]["unreadable_note"] = (
                "以下报告文件无法参与排序（非普通文件或 mtime 读不到），已跳过、不会被删除；"
                "请检查其形态与权限。")
        # 删不掉的必须点名（v1.9.1）。口径同 `_release_lock_file`：
        # **干净时不出键**——否则「每次都有的告警」等于没有告警。
        if rotated[2]:
            payload["rotated"]["failed"] = rotated[2]
            payload["rotated"]["failed_note"] = (
                "以下报告文件删不掉（被占用或权限不足），仍留在 reports/ 目录；"
                "它们不计入「主动保留」，可稍后重试轮转或手工删除。")
    print(json.dumps(payload, ensure_ascii=False))


def cmd_trend(args):
    """复发趋势：每日错误数时间序列 + 近期 vs 前期根因对比（自进化证明）。"""
    from collections import defaultdict
    days = args.days  # 显式 0 = 零天窗口（v1.9.3）
    records = load_errors(since_days=days)
    if not records:
        _empty = {"ok": True, "period_days": days, "daily": {}, "message": "无记录"}
        _empty.update(read_failure_note())
        print(json.dumps(_empty, ensure_ascii=False))
        return
    daily = defaultdict(int)
    rc_recent, rc_prior = defaultdict(int), defaultdict(int)
    now = datetime.now(CST)
    # 切分点 = 窗口正中间那一刻（now - days/2），而非「距今 days/2 天」的截断天数。
    # 旧实现用 `(now - ts).days <= half` 划分：.days 向下取整会让边界那一天
    # （恰好 half 天前的整段）全部偏进「近期」一侧，使两头统计不等宽，
    # 进而让 delta / trend 的方向性结论失真——而 trend 正是用来证明
    # 「同类错误是否下降」的，切分不公等于自证无效。
    boundary = now - timedelta(days=days / 2)
    for r in records:
        # 归一（v1.7.3）：timestamp 非字符串时 ts[:10] 抛 TypeError；
        # root_cause 脏值作 defaultdict 键抛 unhashable TypeError。
        ts = _as_str(r.get("timestamp"), "")
        day = ts[:10]
        if day:
            daily[day] += 1
        rc = _as_str(r.get("root_cause"), "unclassified")
        try:
            dt = datetime_fromiso(ts)
        except (ValueError, TypeError):
            dt = None
        # 无法解析时间的记录不进任何一侧（不猜），但仍计入 daily 与 total
        if dt is None:
            continue
        if dt >= boundary:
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
        "half_window_days": days / 2,
        "period_start": (now - timedelta(days=days)).isoformat(timespec="seconds"),
        "split_at": boundary.isoformat(timespec="seconds"),
        "recent_count": sum(rc_recent.values()),
        "prior_count": sum(rc_prior.values()),
        "daily": dict(sorted(daily.items())),
        "root_cause_trend": comparison,
        "total": len(records),
        **read_failure_note(),
    }, ensure_ascii=False, indent=2))


def _blind_spots_data():
    """盲区数据：哪些错误类别 / error_type 完全没有活跃知识库覆盖。

    单一出口：`cmd_blind_spots`（独立命令）与 `cmd_session_start`（会话启动聚合）
    共用本函数。若两处各写一份判据，就会出现「同一份知识库、两个命令给出不同盲区」
    ——那正是本技能反复出现的缺陷类（同一语义两处实现、然后各自漂移）。
    """
    # v1.9.8：删掉此处的 `import re as _re` —— 文件顶部已有同名的模块级导入，
    # 函数内再导一次是同一件事的两处写法（本仓库的高频缺陷类）。
    try:
        error_analyzer = sibling_module("error_analyzer")
    except Exception:
        error_analyzer = None
    # 一律走 _load_kb_entries()（它复用 knowledge_base.load_kb 的规范化出口）。
    # 本命令此前是这条纪律的**唯一漏网处**：自行 json.load 后直接 `e.get("status")`，
    # 而导入/手工编辑可能把非对象值（如 [1,2]、"str"）写进 entries——那时这里会
    # AttributeError 抛栈，且崩溃点在「读库」这一步，看上去像文件损坏而非数据问题。
    # 走规范化出口后，非对象条目在出口处即被丢弃，本命令只面对结构完整的 dict。
    active = [e for e in _load_kb_entries() if e.get("status") != "stale"]

    covered_cats = set()
    if error_analyzer:
        for pat in error_analyzer.all_patterns():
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
        for p in error_analyzer.all_patterns():
            if p["category"] not in all_cats:
                all_cats.append(p["category"])
    blind_cats = [c for c in all_cats if c not in covered_cats]

    from common import ERROR_TYPES
    covered_types = set(e.get("error_type") for e in active if e.get("error_type"))
    blind_types = [t for t in ERROR_TYPES if t not in covered_types]

    return {
        "blind_categories": blind_cats,
        "blind_error_types": blind_types,
        "covered_categories": sorted(covered_cats),
        "covered_error_types": sorted(covered_types),
        "active_entries": len(active),
    }


def cmd_blind_spots(args):
    """盲区检测：哪些错误类别 / error_type 完全没有活跃知识库覆盖。"""
    out = {"ok": True}
    out.update(_blind_spots_data())
    print(json.dumps(out, ensure_ascii=False, indent=2))


# 会话启动时值得优先回顾的严重度（未解决记录中）
_SESSION_ALERT_SEVERITIES = ("critical", "high")


def _unresolved_alerts(limit=5):
    """未解决的高严重度记录，按严重度降序、时间倒序。

    为什么要有：`open` 记录此前只被动等 `query`，会话开场不会主动带到眼前——
    于是「上次遗留的阻断级问题」很容易被忘掉，而它恰恰是最该先处理的。
    """
    order = {s: i for i, s in enumerate(_SESSION_ALERT_SEVERITIES)}
    # 字段一律经 _as_str 归一（v1.7.3 修复）。
    # 缺陷背景：本函数被 `cmd_session_start` **无保护直调**，而 severity / status /
    # timestamp 等字段若为脏值（int / list / dict），
    # `x in order` 与 `order.get(x)` 会抛 unhashable TypeError、
    # `ts_sort_key` 会抛 TypeError —— 实测 12 字段 × 4 脏形态 = **48 条崩溃路径**，
    # 且**整个会话启动**随之崩溃，违反「脏数据不得崩」硬纪律。
    # 与 _report_data / _guardrail_drafts 走同一出口（本项目已有 as_str 单一出口）。
    rows = [
        r for r in load_errors()
        if _as_str(r.get("status"), "") == "open"
        and _as_str(r.get("severity"), "") in order
    ]
    # 两趟**稳定**排序，避免对 ts_sort_key 的返回值做算术（其返回类型是内部契约，
    # 若哪天由数值改为元组，`-1 * key` 会直接抛栈）。
    # 第一趟：时间倒序（最新在前）；第二趟：严重度升序（critical 在前）。
    # Python 的 sort 稳定，故同严重度内保持时间倒序。
    rows.sort(key=lambda r: ts_sort_key(_as_str(r.get("timestamp"), "")), reverse=True)
    rows.sort(key=lambda r: order.get(_as_str(r.get("severity"), ""), 9))
    return [
        {
            "id": _as_str(r.get("id"), ""),
            "severity": _as_str(r.get("severity"), ""),
            "type": _as_str(r.get("type"), ""),
            "message": _as_str(r.get("message"), "")[:160],
            "timestamp": _as_str(r.get("timestamp"), ""),
            "fingerprint": _as_str(r.get("fingerprint"), ""),
        }
        for r in rows[:limit]
    ]


def cmd_session_start(args):
    """会话启动的一次性预检：把「三条铁律」压成一条命令。

    为什么要有：`SKILL.md` 的铁律要求会话开始先跑 preflight 与 blind-spots，
    但那是三条独立命令（preflight / blind-spots / checklist），模型容易漏跑或只跑一条——
    而**捕获率是整条闭环的闸门**：开场没跑预检，本次会话就会重复已知错误，
    闭环从第一步就断了。一次调用输出四段，既降低漏跑概率，也省两次调用。

    四段：① 定向经验检索（计命中，与 preflight --keywords 同一记账语义）
          ② 盲区（复用 _blind_spots_data 单一出口）
          ③ 自检清单（按 task-type）
          ④ 未解决的高严重度遗留项（此前完全没有的能力）
    """
    task_type = args.task_type if args.task_type in CHECKLISTS else "general"

    # ① 定向经验检索：走 knowledge_base.consult（与 preflight 同一相关性门禁与记账出口）。
    #    record=True 是刻意的：这是针对当前任务的检索，命中要计数，自检信号才会累积。
    tips = []
    kb_note = ""
    try:
        _kb = sibling_module("knowledge_base")
        query = (args.keywords or "").strip() or task_type
        tips = _kb.consult(query, min_score=args.min_score, top=args.top, record=True)
        kb_note = f"以「{query}」为查询串做定向检索（命中已计 hit_count）"
    except Exception as e:
        kb_note = f"知识库检索不可用：{type(e).__name__}: {e}"

    # ② 盲区
    blind = _blind_spots_data()

    # ②b 已采纳的自定义判据（v1.7.0）。
    # 为什么必须在会话开场可见：自 v1.6.0 起 `classify_error` 的行为会受数据目录叠加层
    # 影响——这是**可变更行为**，若不可见就是审计盲区（同一条报错在不同数据目录下
    # 可能被归到不同类别，而使用者毫不知情）。
    try:
        _ea_ss = _custom_rules_module()
        _cust_ss = _ea_ss.load_custom_patterns()
        custom_rules = {"count": len(_cust_ss),
                        "regexes": [r.get("regex", "") for r in _cust_ss],
                        "path": _ea_ss.custom_patterns_path()}
    except Exception as e:
        custom_rules = {"count": 0, "regexes": [],
                        "error": f"{type(e).__name__}: {e}"}

    # ③ 自检清单
    items = CHECKLISTS[task_type] + CHECKLISTS["general"]
    seen = set()
    checklist = []
    for item in items:
        if item not in seen:
            seen.add(item)
            checklist.append(item)

    # ④ 未解决的高严重度遗留项
    alerts = _unresolved_alerts()

    result = {
        "ok": True,
        "task_type": task_type,
        "sections": {
            "experience": {
                "query_note": kb_note,
                "tips": tips,
                "count": len(tips),
            },
            "blind_spots": blind,
            "custom_rules": custom_rules,
            "checklist": {
                "items": [f"[{' '}] {i}" for i in checklist],
                "instruction": "交付前逐项确认，全部打勾后再交付。",
            },
            "unresolved_alerts": {
                "items": alerts,
                "count": len(alerts),
                "note": "上次遗留的高严重度未解决项，建议先处理。",
            },
        },
        "instruction": ("会话开始：先看 experience 是否已有同类教训可直接复用；"
                        "再确认 blind_spots 中本次任务涉及的类别（无经验覆盖＝高风险）；"
                        "unresolved_alerts 若非空，优先处理；交付前走 checklist。"),
    }
    result.update(read_failure_note())
    print(json.dumps(result, ensure_ascii=False, indent=2))


def main():
    parser = JsonArgumentParser(description="自我审查与回顾引擎")
    sub = parser.add_subparsers(dest="action")

    p_cl = sub.add_parser("checklist", help="输出交付前自检清单")
    p_cl.add_argument("--task-type", default="general", choices=["code", "document", "data", "general"])
    p_cl.add_argument("--output", default="text", choices=["json", "text"])

    p_rv = sub.add_parser("review", help="定期回顾分析")
    p_rv.add_argument("--days", type=days_int, default=7)
    p_rv.add_argument("--output", default="text", choices=["json", "text"])

    sub.add_parser("stale-check", help="检测可能过时的知识")

    p_ip = sub.add_parser("improvement-plan", help="生成改进计划")
    p_ip.add_argument("--days", type=days_int, default=30)

    p_rep = sub.add_parser("report", help="生成可交付的回顾报告并落盘")
    p_rep.add_argument("--days", type=days_int, default=7)
    p_rep.add_argument("--kind", default="weekly", choices=["weekly", "monthly"])
    p_rep.add_argument("--format", default="md", choices=["md", "json", "html"],
                       help="输出格式：md（人读/归档，默认）/ json（机器可读）/ html（单文件可视化）")
    p_rep.add_argument("--output", default="", help="自定义输出路径（默认 reports/<date>-<kind>.md）")
    # v1.9.8：改 nonneg_int（旧写法 type=int 放行负数，而负数在任何一处都没有合理语义
    # —— `keep <= 0` 会静默变成「不轮转」，与 `0` 的行为**相同**却看不出来）。
    # 与 --days / --top / --n / --min-hits 统一口径。
    p_rep.add_argument("--keep", type=nonneg_int, default=0,
                       help="报告轮转：只保留最近 N 份（0=不清理；仅清理本工具生成的 <date>-<kind>.md）")
    p_rep.add_argument("--dry-run", action="store_true", help="预览模式（配合 --keep 使用，不实际删除）")

    p_tr = sub.add_parser("trend", help="复发趋势：每日错误数 + 近期vs前期根因对比")
    p_tr.add_argument("--days", type=days_int, default=30)

    p_bs = sub.add_parser("blind-spots", help="盲区检测：无知识库覆盖的错误类别/类型")

    p_ss = sub.add_parser("session-start",
                          help="会话启动一次到位：定向经验检索 + 盲区 + 自检清单 + 未解决高严重度遗留项")
    p_ss.add_argument("--task-type", default="general", choices=["code", "document", "data", "general"])
    p_ss.add_argument("--keywords", default="", help="定向检索的关键词（缺省用 task-type 作为查询串）")
    p_ss.add_argument("--min-score", type=float, default=0.3, help="相关性门禁（默认 0.3）")
    p_ss.add_argument("--top", type=nonneg_int, default=3, help="最多返回几条经验（默认 3）")

    p_gd = sub.add_parser("guardrails",
                          help="复发驱动的预防规则草稿（只产出草案，绝不自动写入判据）")
    p_gd.add_argument("--days", type=days_int, default=30)
    p_gd.add_argument("--min-repeat", type=nonneg_int, default=3,
                      help="同一指纹出现 ≥ N 次才生成草稿（默认 3）")
    p_gd.add_argument("--dry-run", action="store_true", help="只打印结果，不落盘")
    p_gd.add_argument("--accept", default="",
                      help="采纳指定指纹的草稿（写入数据目录叠加层，不改源码）")
    p_gd.add_argument("--reverse-lock", default="",
                      help="反向锁样例：一个**不应被该规则命中**的文本。采纳时必填且必须校验通过")
    p_gd.add_argument("--list-custom", action="store_true",
                      help="列出已采纳的自定义判据（含反向锁留证）")
    p_gd.add_argument("--revoke", default="",
                      help="撤销一条已采纳的自定义判据（按正则原文匹配）")

    args = parser.parse_args()
    # 子命令分派表（2026-10-13 重构）：新增命令只在此登记一处。
    # 此前是 13/10/9 条 if/elif 链 —— 同一形态重复数十行，漏写一条只会静默落到
    # `bare_invocation`，而登记表让「有哪些命令」在一处可见。
    _handlers = {
        "checklist": cmd_checklist, "review": cmd_review,
        "stale-check": cmd_stale_check, "improvement-plan": cmd_improvement_plan,
        "report": cmd_report, "trend": cmd_trend, "blind-spots": cmd_blind_spots,
        "session-start": cmd_session_start, "guardrails": cmd_guardrails,
    }
    _handler = _handlers.get(args.action)
    if _handler is None:
        bare_invocation(parser)   # 裸调用 / 未知子命令：统一出口
    else:
        _handler(args)


if __name__ == "__main__":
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
        raise SystemExit(2)
