#!/usr/bin/env python3
"""
自我审查与回顾引擎（auto-error-recovery 1.15.0 · self_review 模块）- 交付前自检、定期回顾、
知识过时检测。

注：本文件 docstring 曾以 v0.3.0 标注，那是该模块最近一次功能变更的小版本；
包版本为 1.15.0，历史小版本演进见 CHANGELOG.md。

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
import math
import os
from datetime import datetime, timedelta

from common import (
    bare_invocation,
    JsonArgumentParser,   # 用法错误也守 JSON 契约 + --dry-run 自动只读（v1.6.6）
    force_utf8_output,
    ensure_dir,
    datetime_fromiso,
    ts_sort_key,
    day_bucket,          # 按天分桶单一口径（v1.7.0，主张 A6：ts[:10] 会按记录自带时区分桶）
    is_future_ts,        # 未来时间戳判据单一口径（v1.7.0，主张 A5，与 stats 同一份）
    within_last_days,    # 「近 N 天」相对窗口单一出口（v1.7.5，探针 P13I/P13J：与 metrics --days 同一份）
    date_unverifiable,   # 「有 created_at 但读不懂」= 过时判定被静默豁免（v1.7.0，主张 A4）
    as_status,           # status 读侧归一（v1.7.0，主张 H2）
    as_severity,         # severity 读侧归一（v1.7.0，主张 H3）
    kb_orphan_id,        # 缺 id 条目的孤儿名唯一出口（v1.8.5，G3：与 knowledge_base 同一形状）
    severity_bucket,     # severity 分桶键单出口：空值落 unknown 而不是掉桶（v1.8.5，F8）
    reflection_quality,
    stale_verdict,
    CST,
    error_log_path,
    kb_path,
    reports_dir,
    compute_metrics,   # 效果度量单一出口（与 error_logger metrics 共用）
    record_fingerprint,  # 新旧记录统一指纹（v1.8.6）
    locked,            # guardrails --accept 会写数据目录叠加层，须与其它写路径同一互斥纪律
    read_jsonl_records,  # JSONL 记录读取单一出口（v1.5.2，与 error_logger 共用）
    as_str,              # 字段级脏值归一单一出口（v1.6.1，口径集中到 common）
    is_unresolved,       # 「未解决」单一口径：open 与 resolve 判定的 unresolved（v1.6.6）
    is_generic_guardrail_token,  # 护栏草稿通用词的**绝对**判据（v1.6.7，口径在 common）
    explicit_int,        # 可选整数 CLI 参数的「省略 vs 显式 0」单一口径（v1.6.5）
    success_rate,        # 成功率算式唯一出口（v1.7.9，与 kb._success_rate/kb.cmd_stats 共用）
    success_rate_evidence, EVIDENCE_NOTE, KB_RELIABILITY_NOTE,
    FILE_TEXT_ENCODING,  # 读文本唯一编码（v1.7.9，BOM 是编码层的糖不是数据）
    FILE_WRITE_ENCODING,  # 写文本唯一编码（v1.7.9，回写不得把 BOM 带走）
    MAX_LOOKBACK_DAYS,   # --days 上界（v1.7.3，探针 D4：`--days 1e8` 真崩 OverflowError）
    relevance_gate,      # --min-score 单一口径：记账路径上不得为 0（v1.7.0，主张 S1b）
    strict_json_number,  # 载荷里的数字必须是严格 JSON 可解析的（v1.7.3，探针 D3）
    main_guard,            # CLI 顶层兜底（v1.5.3）：未预期异常也按 JSON 契约回报
    redact_text,           # 文本脱敏单一出口（v1.6.9：反向锁样例落盘前回显/入库都过它）
    record_has_raw_text,   # 「记录里还留着原文吗」的只读判据（v1.6.9，与 kb export 同一份）
    outward_flags,         # 读取侧回显面的唯一计数出口（第十三轮 F2：判据+计数+文案一处做完）
    is_secret_shaped,      # 密钥形状的**大小写无关**判据（v1.7.5 F4/F7：掩码规则的大小写盲区由它补）
    record_has_replacement_chars,  # 「记录里躺着不可恢复的 U+FFFD 吗」同一族只读判据
    REPORT_FILE_RE,        # 本工具生成报告的命名白名单（v1.7.6 移到 common：reclaim 要共用）
    tmp_is_orphan,         # `.tmp` 残留「老到不可能有人在写」才算孤儿（v1.7.6，探针 C4/D2）
    tmp_sibling,           # 原子写 tmp 命名的唯一出口（v1.8.5，第二十六轮 F1：报告是**无锁**产出的）
    note_read_failure,     # 读侧静默的唯一记入点（v1.7.7 T1：读不出来必须点名）
    read_failure_flags,    # 读侧静默的唯一出口（v1.7.7 T1：干净时一个键都不出）
    backup_corrupt,        # 整文件级损坏的留证出口（与 knowledge_base.load_kb 同一份）
)
# 数据文件路径一律走 common 的函数式解析（error_log_path / kb_path / reports_dir），
# 不在 import 时固化——固化会让「先设环境变量还是先 import」变成无人声明的隐式依赖。

# 报告轮转：只清理本工具实际会生成的命名（<日期>-weekly|monthly.{md,json,html}
# 与 <日期>-guardrails.md）。
# 切勿放宽成「任意 <日期>-*.md」——用户手放在 reports/ 里、名带日期的笔记
# （如 2026-09-17-my-notes.md）会因此被误删，违背『用户文件一律不动』的承诺。
# 自定义 --output 路径、或其它命名/后缀的文件一律不在清理范围内。
# v1.4.0：扩展后缀以覆盖 `--format json|html` 的产物——否则那两种格式的报告
# 永远不会被轮转清理（命名不在白名单内），长期会无界堆积。
# v1.7.0（探针 P170B 主张 R1）：同一缺陷类的**第三个漏网命名**——`guardrails` 每次
# 运行都写 `<日期>-guardrails.md`（cmd_guardrails 的固定产物），而白名单里从来没有它，
# 于是 `--keep` 清得掉周报月报、清不掉护栏草稿，且这条白名单的自述恰恰是
# 「只清理本工具实际会生成的命名」。只加 `.md`：护栏报告根本没有 json/html 两种渲染，
# 把三种后缀一并写进来又是另一处「声明了不存在的能力」。
# v1.7.6（第十四轮，探针 _p14c C4 实锤）：白名单还漏**第四种**自己产的命名——被 kill 留在
# 盘上的 `<日期>-weekly.md.tmp`。它完全在本工具的职责范围内（同一个函数写的同一个路径），
# 却对轮转永久免疫。判据本体移到 common.REPORT_FILE_RE（回收面 reclaim 是第二个消费者，
# 「哪些文件名算本工具产的」这种判据写第二遍早晚漂移），此处只是沿用同一名字。
import re as _re

# 报告 kind → 省略 --days 时的默认统计窗口（v1.7.0 · 主张 A2）。
# 单列成常量而不是写进 `or 7`：轮转白名单、断言与文档都要引用同一份口径。
REPORT_KIND_DAYS = {"weekly": 7, "monthly": 30}


def _report_mtime(name):
    """轮转排序用的安全 mtime 键：文件在「列清单」与「动手」之间消失时按最老处理。

    为什么 v1.7.6 必须补这一层：白名单开始认 `<日期>-weekly.md.tmp` 之后，
    「列表里有、真要删时已经没了」成了常态（另一个进程随时会把同一份报告写完并 rename），
    而裸 `os.path.getmtime` 会为此抛 OSError——清理是配角，不许把整条 report 打死。

    v1.7.8（第十七轮 F4，探针 `_p17probe` P4a/P4b 实锤）：**「这次读不到时间」不等于
    「这份报告最旧」**。旧写法对所有 OSError 一律回 `-inf`，倒序排序后它正好落进
    `doomed`——于是一次瞬时的 stat 失败（文件被占用、权限被拒、杀软扫过）就足以让
    **最新的那份报告被删**，而 stderr 一个字节都没有。现在分三档：
      · 文件已消失（FileNotFoundError）→ 按最老排：它本来就要被回收，删除会算成功，不亏；
      · 其余 OSError（读不到）→ 按最新排，**因此绝不进删除名单**（读不出时间就不判新旧），
        并经读侧静默的唯一出口点名，让「这次轮转没动它」是可知的事；
      · 正常 → 真实 mtime。
    """
    _p = os.path.join(reports_dir(), name)
    try:
        return os.path.getmtime(_p)
    except FileNotFoundError:
        return float("-inf")
    except OSError as _exc:
        note_read_failure(_p, _exc)
        return float("inf")


def rotate_reports(keep, dry_run=False):
    """保留最近 keep 份报告，其余删除。返回 (removed_files, kept_count, failed)。

    报告是「可再生的派生产物」，所以不像 purge 那样需要 --yes；
    但删除范围被严格限制在上述命名模式之内，且每次都把删除清单回报出来。

    v1.7.6 三处变化（探针 `_p14c` C4 与 `_p14d` D2 各自实锤）：
    ① 白名单收 `.tmp` 残留，但**只收孤儿**（`common.tmp_is_orphan`，宽限期取锁的陈旧阈值）——
       谁创建谁收尾，进程被 kill 不能把责任一起带走；不这道闸就会删掉并发进程正在写的半截。
    ② 删不掉的**点名**进 `failed`。旧写法把它静默算进 `kept`：实测 keep=1 时一个被占用的
       文件让返回变成 kept=2，而载荷里看不出「其中一份是我删不动的」，用户读到的是
       「轮转执行了」，磁盘上的事实是「没清干净」。
    ③ 消失（FileNotFoundError）算回收成功：盘上已经没有它了，报失败是另一种失真。
    """
    # 「省略 / 显式 0」= 不请求轮转，正当语义；负数**不再被静默当成 0**——
    # v1.7.9（移植轮 P10 实锤）：旧写法 `if not keep or keep <= 0` 一肩挑起三种情况，
    # 于是 `--keep -1` 走到这里被吞掉，载荷照旧回报 kept=0 而盘上还有报告。
    # 负数现在由 CLI 入口的 explicit_int 拒掉并点名，库层这一行只保留「0/None 不轮转」。
    if keep is None or keep <= 0:
        return [], 0, []
    if not os.path.isdir(reports_dir()):
        return [], 0, []
    _rd = reports_dir()
    files = [f for f in os.listdir(_rd)
             if REPORT_FILE_RE.match(f)
             and (not f.endswith(".tmp") or tmp_is_orphan(os.path.join(_rd, f)))]
    if len(files) <= keep:
        return [], len(files), []
    files.sort(key=_report_mtime, reverse=True)
    doomed = files[keep:]
    if dry_run:
        return doomed, len(files) - len(doomed), []
    removed, failed = [], []
    for name in doomed:
        try:
            os.remove(os.path.join(_rd, name))
        except FileNotFoundError:
            pass            # 已经不在盘上：目标达成，与 removed 同一档
        except OSError:
            failed.append(name)     # 占用 / 权限：必须让调用方报出来，不许并进 kept
            continue
        removed.append(name)
    return removed, len(files) - len(removed), failed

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
        "比例与排名是否同时给出样本量、低样本提示，并避免把单次观测当成稳定结论",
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


def _severity_sorted(by_severity):
    """把严重度桶表转成报告正文用的分布列表（枚举优先、枚举外补齐）。

    存在理由（v1.8.5 第二十六轮 F8）：`SEVERITY_ORDER` 是**展示顺序**，不是**白名单**。
    上一版写成 `[(s, by_severity[s]) for s in SEVERITY_ORDER if by_severity[s]]`，
    于是「按枚举顺序呈现」悄悄变成了「只呈现枚举里的」——库里真有的 `blocker`/`info`
    桶在 md/HTML 正文一个字都不提，而 by_severity（同一份数据）数得到它们。
    本仓库对野值的既定口径是「原样成桶、必须看得见，绝不替用户结案」（H2/H3）。

    枚举外的第二段按 `(-数量, 名字)` 排：同为 1 条时靠名字定序。写报告的是可交付
    产物，同一份数据两次生成正文不同＝读者对不上账，也比不了。
    """
    out = [(s, by_severity[s]) for s in SEVERITY_ORDER if by_severity.get(s)]
    rest = [kv for kv in by_severity.items()
            if kv[1] and kv[0] not in SEVERITY_ORDER]
    out.extend(sorted(rest, key=lambda kv: (-kv[1], kv[0])))
    return out


# 进程内读取缓存：path -> ((mtime_ns, size), records)。
# 为什么可以有：self_review 各命令对错误日志**只读**（写入只发生在 reports/ 与知识库），
# 而 session-start 的「盲区」「遗留告警」两段此前各扫一遍同一份 errors.jsonl——
# 同一次运行内多次读取可安全合并为一次磁盘扫描。失效键取 (mtime_ns, size)：
# 外部追加必然改 size、整文件重写必然改 mtime，缓存不可能在同一次命令内返回陈旧数据。
# 命中时返回列表**拷贝**，调用方 append 不会污染缓存本体。
_ERRORS_READ_CACHE = {}


def _load_errors_all():
    path = error_log_path()
    try:
        st = os.stat(path)
        key = (st.st_mtime_ns, st.st_size)
    except FileNotFoundError:
        return []           # 诚实的零：数据目录还没建起来（v1.7.7 T1 的第一类）
    except OSError as _exc:
        # v1.7.7（第十六轮移植落地 T1 · 同类扩散）：stat 都读不通，后面的读取根本不会
        # 发生——这一支如果静默 return []，`read_jsonl_records` 里新加的点名就永远走不到，
        # 「读不出来」重新变成账面同形的「确实没有」。故在此就地记入同一个出口。
        note_read_failure(path, _exc)
        return []
    hit = _ERRORS_READ_CACHE.get(path)
    if hit and hit[0] == key:
        return list(hit[1])
    records = read_jsonl_records(path)
    _ERRORS_READ_CACHE[path] = (key, records)
    return list(records)


def load_errors(since_days=None):
    """读取错误记录（v1.5.2）。

    历史缺陷：本函数曾是与 error_logger._read_records 独立的第二份读取实现，
    且已发生实质漂移——合法 JSON 但非对象的行（如 `[1,2]`）会直接让下游
    rec.get 处 AttributeError 崩（16p 只测了 error_logger 侧，self_review 侧
    的 review / report / trend 一直没人守）；坏行则被静默丢弃而非留证。
    现两侧共用 common.read_jsonl_records 单一出口，缺陷类一并根除。
    """
    records = _load_errors_all()
    # v1.6.6（探针 D3 同类，falsy-0 在 argparse 之下复发）：判断必须是 `is None`，
    # 不是 `not since_days`。上游 explicit_int 已经辛苦分清「省略」与「显式 0」，
    # 而这里用真值判断把那个区分又抹平了——`review --days 0` 拿到的不是空窗口，
    # 而是**全部历史**：0 天窗口变成最大窗口，恰好是使用者想要的反面。
    if since_days is None:
        return records
    # v1.7.5（探针 P13I/P13J）：窗口判定本身搬到 common.within_last_days 单一出口。
    # 下面这段曾是全仓**唯一**一份「近 N 天」实现，于是 error_logger metrics 想按
    # 同一窗口统计时只能改用绝对边界 `--since`——两派对「时间戳解析不了」的记录
    # 处理方向相反（这里保守保留、那边保守排除），同一个「近 30 天」在两个命令里
    # 不是同一个集合（P13J 实测 2 条 vs 1 条）。行为逐字保持：0 = 空窗口、
    # 脏时间戳保留、未来记录保留。
    return within_last_days(records, since_days)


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
    days, days_err = explicit_int(getattr(args, "days", None), 7, "--days",
                                  maximum=MAX_LOOKBACK_DAYS)
    if days_err:
        print(json.dumps({"ok": False, "error": days_err, "days": getattr(args, "days", None)},
                         ensure_ascii=False, indent=2))
        return
    records = load_errors(since_days=days)
    if not records:
        result = {"ok": True, "period_days": days, "total": 0, "message": "该时段内无错误记录。"}
        result.update(read_failure_flags())
        print(json.dumps(result, ensure_ascii=False, indent=2) if args.output == "json" else f"近 {days} 天无错误记录。")
        return

    by_kind = {}
    by_root_cause = {}
    by_type = {}
    unresolved = []
    reflections = []
    # 切片**前**的原文另存一份，只供隐私判据取样（第十三轮探针 P5 实锤：`message[:80]`
    # 会把密钥切成掩不掉的中段，切片后再判即漏报）。打印仍吃切片——读路径不改数据，
    # 也不改写将要打印的文本。
    unresolved_full = []
    reflections_full = []
    for r in records:
        # v1.6.3：聚合键与截取一律经 _as_str——report（782 起）早已是这个口径，
        # review 却还在裸取：`{"type": {"x":1}}` 让 by_type[键] 抛 unhashable、
        # message 给了数字让 [:80] 抛 not subscriptable，整条 review 崩（探针 D07 实锤）。
        # 「同一语义两处实现、然后各自漂移」缺陷类第 N 次命中——这次漂在没被测的那半。
        k = _as_str(r.get("kind"), "error")
        by_kind[k] = by_kind.get(k, 0) + 1
        rc = _as_str(r.get("root_cause"), "unclassified")
        by_root_cause[rc] = by_root_cause.get(rc, 0) + 1
        t = _as_str(r.get("type"), "unknown")
        by_type[t] = by_type.get(t, 0) + 1
        # 与 cmd_report 保持同一写法（一律 .get）：记录缺 id 不得让回顾崩溃
        # v1.6.6：筛「未解决」必须走 common.is_unresolved。`resolve --success false`
        # 写下的状态是 unresolved，而此处只认 open——「处理过且没解决」的那批
        # 恰恰是最该进未解决清单的，却被这个不等价静默漏掉（探针 D4 实锤）。
        if is_unresolved(r):
            _msg_full = _as_str(r.get("message"), "")
            unresolved.append({"id": r.get("id"), "type": t,
                               "message": _msg_full[:80]})
            unresolved_full.append(_msg_full)
        if r.get("reflection"):
            _rf_full = _as_str(r.get("reflection"), "")
            reflections.append({"id": r.get("id"),
                                "reflection": _rf_full[:120]})
            reflections_full.append(_rf_full)

    # 高频根因排序
    top_root_causes = sorted(by_root_cause.items(), key=lambda x: x[1], reverse=True)

    # 读取侧回显面（第十三轮探针 P4b 实锤）：`review --output json` 把 by_type /
    # by_root_cause / by_kind 的**键**（取自记录字段）与未解决清单、反思清单原样打印，
    # 实测「unresolved 含原文=True reflections 含原文=True 计数键=[]」。
    # 载体 = 本次真正打印的文本段：三个聚合字典的键各数一次
    # （top_root_causes 是同一批键的排序视图，不重复计数），加上仍在展示窗口内的
    # 未解决原文（前 10）与反思原文（前 5）的**切片前**取样。
    _ow_review = outward_flags(records=(list(by_kind) + list(by_type) + list(by_root_cause)
                                        + unresolved_full[:10] + reflections_full[:5]))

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
    result.update(_ow_review)
    result.update(read_failure_flags())

    if args.output == "text":
        print(f"=== 近 {days} 天自我回顾 ===")
        print(f"总记录数: {len(records)}")
        print(f"按类型: {json.dumps(by_type, ensure_ascii=False)}")
        print(f"按根因: {json.dumps(by_root_cause, ensure_ascii=False)}")
        print(f"未解决: {len(unresolved)} 条")
        if top_root_causes:
            print(f"\n最主要根因: {top_root_causes[0][0]} ({top_root_causes[0][1]}次)")
            print(f"改进方向: {IMPROVEMENT_MAP.get(top_root_causes[0][0], '需进一步分析')}")
        if _ow_review:
            # 本命令**默认就是 text**，探雷器只挂 JSON 等于「不看 json 就永远不响」。
            print("隐私提示: 本次打印的文本里有 %d 处仍含可被脱敏规则命中的原文，"
                  "清理办法见 --output json 的 raw_text_hint（本命令只数、不改、不改写输出）。"
                  % _ow_review.get("records_with_raw_text", 0))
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
        _guard_dir = os.path.dirname(os.path.abspath(__file__))
        if _guard_dir not in _sys.path:
            _sys.path.insert(0, _guard_dir)  # 去重：避免重复插入让 sys.path 无界增长
        # 上方原本是一行裸 insert：每次调用都插一次，长驻进程里 sys.path 会不断膨胀。
        import knowledge_base
        return knowledge_base.load_kb().get("entries", [])
    except Exception:
        pass
    if not os.path.exists(kb_path()):
        return []
    try:
        # v1.6.4：与 load_kb 同一读法（二进制 + replace 容错解码）——兜底路径
        # 若还用文本模式，坏字节会以 UnicodeDecodeError 从 json.load 里逃逸，
        # 「降级」反而成了新的崩溃点。降级分支必须比首选分支更皮实，不是更脆。
        # v1.7.8（第十七轮 F2，探针 `_p17probe` P2a 实锤）：解码必须和 load_kb 一样用
        # **utf-8-sig**。此前这里是 utf-8 + replace，于是带 BOM 的库（记事本「UTF-8(带 BOM)」
        # 与 PowerShell 5.1 `Out-File -Encoding utf8` 都留 BOM）主路读出 1 条、兜底读出 0 条
        # ——同一个库在一条命令里「有」又在另一条命令里「没有」，正是本仓库反复清掉的
        # 「同一语义两处实现、然后各自漂移」。更要命的是原先一声不出：0 条被
        # stale-check 读成「库里没有过时经验」，违反「未判定 ≠ 干净」。
        with open(kb_path(), "rb") as f:
            kb = json.loads(f.read().decode(FILE_TEXT_ENCODING, errors="replace"))
    except FileNotFoundError:
        return []          # 列进来又消失：诚实的零，不点名（v1.7.7 T1 口径）
    except (json.JSONDecodeError, ValueError, OSError) as _exc:
        # 兜底也读不出来：点名 + 留现场，与 load_kb 的同一支**逐字同口径**
        # （v1.7.8 F2，探针 `_p17probe` P2b 实锤：原先这里只出声、只留个空列表，
        #  现场不改名留证，下一次写入静默盖掉，损坏原因再无从追查——两份实现对
        #  「读到了但用不了」的处理各写一半，正是本仓库反复清的缺陷类）。
        note_read_failure(kb_path(), _exc, scene=backup_corrupt(kb_path()))
        return []
    if not isinstance(kb, dict):
        # 顶层非对象（裸列表/标量）：旧实现接着 kb.get("entries") 直接 AttributeError。
        # 本分支的契约是「降级不崩」，非对象一律按不可信空库处理。
        # v1.7.8（同一支的**静默**收口，探针 P2c）：错误位给判据名而不是异常名
        # （这里没有任何异常抛出），口径同 load_kb 的顶层非对象分支。
        note_read_failure(kb_path(), "顶层不是对象（不是知识库文件格式）",
                          scene=backup_corrupt(kb_path()))
        return []
    safe = []
    # 孤儿名编号**只数对象条目**（v1.8.5 第二十六轮 G3/S4 探针实锤）：上一版用
    # `enumerate` 的原列表下标 `i + 1`，而主路 knowledge_base._normalize_entries
    # 的计数器在非对象条目处 `continue`、不占号。库里只要躺着一条字符串记录，
    # 同一条缺 id 条目就在两个出口拿到两个名字（实测 kb_orphan_0001 vs _0002）——
    # 于是 kb_ref 与报告 kb_ids 成了两套命名空间，幽灵引用判据把真实经验读成不存在。
    n = 0
    for e in kb.get("entries", []):
        if not isinstance(e, dict):
            continue
        n += 1
        e = dict(e)
        # v1.6.5（探针 P-C3）：兜底分支要的是「与 load_kb 同一份字段契约」，
        # 而 setdefault 只在**键缺失**时补——脏数据给的是 `pattern: 123`、
        # `tags: [1,2]`、`error_type: null`，键在值不对，照样流进下游的
        # `entry["pattern"].lower()` / `tag.lower()` / `e["error_type"]` 硬下标。
        # 逐字段口径抄 knowledge_base._normalize_entries：兜底必须等价于主路，不是更松。
        eid = str(e.get("id") or "").strip()
        e["id"] = eid or kb_orphan_id(n)
        for k in ("pattern", "fix"):
            if not isinstance(e.get(k), str):
                e[k] = str(e.get(k) or "")
        tags = e.get("tags")
        e["tags"] = [str(t) for t in tags] if isinstance(tags, list) else []
        et = e.get("error_type")
        e["error_type"] = et if isinstance(et, str) and et else "other"
        if e.get("status") not in ("active", "stale"):
            e["status"] = "active"
        # 计数器与 knowledge_base._normalize_entries 同口径摊平为 int：
        # 本分支 docstring 承诺「补齐结构字段」，此前只补了三个字符串字段，
        # hit_count/success_count/fail_count 给了脏值照样流进下游比较。
        # v1.6.5（探针 P-B1 同源）：JSON 的 Infinity 会被 json.loads 收下，而
        # int(float('inf')) 抛的是 **OverflowError**（不是 ValueError）——它从旧兜底里
        # 逃逸，把「降级不崩」的兜底分支自己搞崩。非有限浮点先按 0 处理。
        for k in ("hit_count", "success_count", "fail_count"):
            raw = e.get(k)
            try:
                v = 0 if isinstance(raw, float) and not math.isfinite(raw) else int(raw or 0)
            except (TypeError, ValueError, OverflowError):
                v = 0
            e[k] = max(v, 0)
        safe.append(e)
    return safe


def cmd_stale_check(args):
    entries = _load_kb_entries()
    if not entries:
        # 空库早退分支**同样给出全部字段**（v1.7.0）：缺 key 的输出形状会让下游按
        # 「字段不存在＝没有此类问题」解读，等于把同一件事写成两套契约。
        print(json.dumps({"ok": True, "stale_candidates": [], "total_active": 0,
                          "date_unverifiable": [], "message": "知识库为空。",
                          **read_failure_flags()},
                         ensure_ascii=False, indent=2))
        return
    now = datetime.now(CST)
    candidates = []
    # 切片**前**的 pattern 另存一份供隐私判据取样（判据吃原文、打印仍吃切片），
    # 理由见 cmd_review 里 unresolved_full 的注释（第十三轮探针 P5）。
    _cand_pattern_full = []
    # 判据豁免留证（v1.7.0，主张 A4）：与 knowledge_base.prune 同一口径、同一理由——
    # created_at 读不懂的条目会被 stale_verdict 保守放过，放过必须出现在输出里。
    date_exempt = []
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
            _cand_pattern_full.append(entry.get("pattern") or "")
        elif date_unverifiable(created):
            date_exempt.append(entry.get("id", ""))
    print(json.dumps({
        "ok": True,
        **read_failure_flags(),
        "stale_candidates": candidates,
        "total_active": sum(1 for e in entries if e.get("status") != "stale"),
        "date_unverifiable": date_exempt,
        "instruction": "对候选条目进行复核：仍有效则保留并更新日期，已过时则用 mark-stale 标记。"
                       + (" 另有 %d 条 created_at 无法解析，本次未参与过时判定，请先修正时间戳。"
                          % len(date_exempt) if date_exempt else ""),
        # 读取侧回显面（第十三轮探针 P10b 实锤）：stale-check 打印候选条目的
        # id/pattern/reason，此前零计数。载体 = 本次真打印的那批 pattern（切片前取样）
        # 与 date_unverifiable 里原样外发的条目 id。
        **outward_flags(entries=_cand_pattern_full + date_exempt),
    }, ensure_ascii=False, indent=2))


def cmd_improvement_plan(args):
    # v1.6.5（探针 P-C10）：`args.days or 30` 里 0 是 falsy——使用者写 `--days 0`
    # 要求「只看今天」，会被静默改成 30 天，产出的计划与他要的不是同一件事。
    days, days_err = explicit_int(getattr(args, "days", None), 30, "--days",
                                  maximum=MAX_LOOKBACK_DAYS)
    if days_err:
        print(json.dumps({"ok": False, "error": days_err, "days": getattr(args, "days", None)},
                         ensure_ascii=False, indent=2))
        return
    records = load_errors(since_days=days)
    if not records:
        # v1.6.5（探针 P-C9）：文案里的「30」此前是硬编码字面量，与上面算出的 days 无关——
        # 传 --days 7 时空库仍报「近30天无错误记录」，是两处真相。
        print(json.dumps({"ok": True, "plan": [], "period_days": days,
                          "message": f"近{days}天无错误记录，继续保持。",
                          **read_failure_flags()},
                         ensure_ascii=False, indent=2))
        return
    by_root_cause = {}
    for r in records:
        # v1.6.5（探针 P-C2）：root_cause 给成列表/字典时，它被直接当 dict 键 →
        # unhashable TypeError 让整条命令崩在统计环节。口径与 report/summary 对齐走 _as_str。
        rc = _as_str(r.get("root_cause"), "unclassified") or "unclassified"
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
        **read_failure_flags(),
        "period_days": days,
        # 分母如实拆开（v1.7.0，主张 H1 同族扩散）：`load_errors` 返回的是**所有 kind**，
        # 而本字段名叫 total_errors。改进计划本身覆盖反馈是合理的（用户纠正正该进计划），
        # 但把 feedback 算进「错误条数」是另一回事——一个名字两种含义会让
        # 「近 30 天有 12 个错误」这类结论里混进根本不是错误的记录。
        # 键名与 `error_logger hotspots` / `guardrails` 同一套：scanned_total / error_total。
        "scanned_total": len(records),
        "error_total": sum(1 for r in records if as_str(r.get("kind"), "error") == "error"),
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
    """消息中的拉丁字面量候选（长度 ≥4）：模块名 / 错误码 / 函数名。

    msg 先经 `_as_str` 归一（v1.6.1）：非字符串消息（如 int 123）曾让
    `re.findall` 抛 TypeError，击穿 guardrails。归一收在此处而非各调用点，
    与「单一出口」纪律一致。

    第十二轮（探针 P12H 主张 H3 实锤）：**先脱敏、再取 token**。
    本函数的两个调用点都在 `_guardrail_drafts` 里：`tok_owner` 索引**直接**吃记录原文，
    `sample_tokens` 吃的是草稿引用的样本片段。产出的 `regex_draft` 会经 `--accept`
    永久写进 `error_patterns.custom.json`（`--list-custom` 整份打印、`session-start`
    每次开场再曝光一遍），口径与指纹（`error_logger._fingerprint`）、反向锁样例
    （`_accept_guardrail` 的 `reverse_lock_evidence`）一致：**外流面与永久物按脱敏后文本计算**，
    逃生阀不放宽这一层。
    ⚠️ 诚实账（第十二轮变异电池实锤，别把这条写成「改了它就挡住泄漏」）：今天的草稿正则
    取自 `sample_tokens`，而其输入 `sample` 已在本函数之外脱敏（同轮的 `sample =` 那行），
    所以**只**把这里退回原文并**不**外流——电池里那一例变异跑完整套 626 项无一条变红。
    真正的泄漏通道是 `sample` 那行（318/319 用行为锁钉住）。本处的脱敏因此是**纵深防御**：
    挡住 `tok_owner` 直吃原文这条已经在跑的路径，以及任何「把 token 从记录原文喂进草稿」的
    未来改法；它由 322 以**结构锁**的方式钉住（findall 的扫描对象必须是 `masked`）。
    副作用是**正向**的：掩码把 `AKIA…` 变成 `AKIA****`，`*` 不在字面量字符类里，
    密钥本体永远进不了 token 集；若某指纹的区分度**只**来自密钥，掩码后 allowed 为空，
    草稿按既有保守路径降级为清单项（宁可给流程建议，也不产出可疑正则）。
    """
    masked, _hits = redact_text(_as_str(msg))
    return {t for t in _re.findall(r"[A-Za-z][A-Za-z0-9_.\-]{3,}", masked)}


def _regex_draft(allowed):
    """用**判别性 token** 拼一条候选正则（整词匹配）。

    为什么必须传判别性 token：初版直接取样本消息里的所有拉丁 token，实测产出
    `(?i)(ModuleNotFoundError|build|module|named|pandas|step)` —— 其中 `build` / `module` /
    `named` / `step` 是**通用词**，任何构建报错都会命中，规则等于没写。
    判别性判据有两层，缺一不可（v1.6.7）：
      ① 语料相对：该 token 只在本指纹的消息里出现过（见 `_guardrail_drafts` 的 tok_owner 索引）；
      ② 绝对：该 token 不在 `GENERIC_GUARDRAIL_TOKENS` 里（只做 ① 时，
        「同一错误连续复发第三次」这种单家族语料会让 `file` / `such` / `directory`
        全部通过 ①，规则照样污染全局分类）。

    为什么必须整词锚定：`|` 拼起来的是**子串**。实测 `(?i)(...|file|...)` 既命中
    "handling the file"，也命中 `myfile` / `filename` 里的 `file`——一条为某个具体
    错误写的规则实际匹配了所有含该字面的文本。这里用
    `(?<![A-Za-z0-9_])` / `(?![A-Za-z0-9_])` 而不是 `\\b`：token 可能以 `.` 或 `-`
    结尾（如 `config.`），`\\b` 在该位置的语义正好相反；且 `\\w` 含中文，
    会让「配置file」这类写法不再命中，反制造漏判。
    """
    toks = sorted(allowed)
    if not toks:
        return ""
    return r"(?i)(" + "|".join(
        r"(?<![A-Za-z0-9_])" + _re.escape(t) + r"(?![A-Za-z0-9_])" for t in toks) + r")"


def _guardrail_drafts(records, min_repeat=_GUARDRAIL_MIN_REPEAT):
    """按指纹聚合复发错误，为每个高频指纹生成一份预防规则草稿。

    **纯函数**（无 IO）：输入记录列表、输出草稿列表，便于直接用构造数据断言。

    只聚合 `kind == "error"` 的记录（v1.7.0，主张 H1 护栏侧，探针 P170B 实锤）：
    docstring 第一句写的就是「复发**错误**」，实现却把 feedback / self_review 记录
    一起算进指纹桶。三条同类**用户纠正**（一条错误都没有）即可凑出 `occurrences>=3`
    的草稿——把「用户说过三次」当成「同一个错误犯了三次」，产出的正则拿去拦的是
    报错，不是意见。feedback 的统计另有出口（review / report 的 by_kind、
    improvement_plan），不该混进护栏判据。kind 缺失或空按 "error" 处理，
    与 _report_data 的 `by_kind` 同一口径，不让老记录因为没写 kind 就整体消失。
    """
    by_fp = {}
    for r in records:
        if _as_str(r.get("kind"), "error") != "error":
            continue
        fp = record_fingerprint(r)
        if fp:
            by_fp.setdefault(fp, []).append(r)

    # 判别性索引：token → 拥有它的指纹集合。用于剔除「谁都命中」的通用词。
    tok_owner = {}
    for fp, rs in by_fp.items():
        for r in rs:
            for t in _tokens_of(r.get("message")):
                tok_owner.setdefault(t, set()).add(fp)

    drafts = []
    for fp, rs in by_fp.items():
        if len(rs) < min_repeat:
            continue
        rs_sorted = sorted(rs, key=lambda r: ts_sort_key(r.get("timestamp", "")))
        # 引用片段同样先脱敏（与 `_tokens_of` 同一轮、同一理由）：`sample_message` 会进
        # guardrails 的 stdout **和** `reports/<日期>-guardrails.md`（落在与周报同一个目录，
        # 而那个目录里的 weekly.md 是「发给别人看的产物」），还会作为 `target` 供人复核。
        # 只在 `_tokens_of` 里脱敏会留下「token 净、片段脏」的半净产物。
        sample = redact_text(_as_str(rs_sorted[-1].get("message"), ""))[0][:_GUARDRAIL_EXCERPT]
        causes = {}
        for r in rs:
            rc = _as_str(r.get("root_cause"), "unclassified") or "unclassified"
            causes[rc] = causes.get(rc, 0) + 1
        top_cause = max(causes.items(), key=lambda x: x[1])[0]

        # 判别性 = ① 只属于本指纹（语料相对）∧ ② 不是英文散文通用词（绝对，v1.6.7）。
        # 只做 ①：单家族语料（同一错误复发第 3 次）里 file/such/directory 全部「相对判别」，
        # 采纳后连不相干报错都会被改判——探针实锤 unknown → missing_file。
        sample_tokens = _tokens_of(sample)
        # 判别性的第 ③ 层（v1.7.5 F7，探针 P13C 实锤）：**长得像密钥的 token 一律不入规则**。
        # 前两层都放行会怎样：`akiaiosfodnn7example` 只属于本指纹（① 过），也不是英文通用词
        # （② 过），于是它被 `_regex_draft` 转义后拼进 `regex_draft` —— 这条草案接着进
        # `reports/<日期>-guardrails.md`（发给别人看的产物）与人审阅后的
        # `--accept`（写进数据目录叠加层，`session-start` 每次开场整份打印）。
        # 也就是说「草案正则」是原文外流面的**写侧**入口，与本轮读侧的接线同源同判据：
        # 判据用 common.is_secret_shaped 那一份，不在这里另列形状表。
        # 代价如实记录：某些错误的**唯一**判别特征就是那个密钥串本身（`token=AKIA…` 型），
        # 剔除后 allowed 变空 → 按既有保守逻辑降级为 checklist_item（只建议、不产出正则），
        # 而不是产出一条内嵌凭据的静态规则——降级是正确行为，由 323 家族的反向半边钉住
        # 「普通 token 照常入规则」，防止这一层被写成「什么都不入」。
        _secret_toks = sorted(t for t in sample_tokens
                              if tok_owner.get(t) == {fp} and is_secret_shaped(t))
        _secret_proof = [t[:4] + "*" * max(0, len(t) - 4) for t in _secret_toks]
        allowed = {t for t in sample_tokens
                   if tok_owner.get(t) == {fp} and not is_generic_guardrail_token(t)
                   and not is_secret_shaped(t)}
        pruned_generic = sorted(t for t in sample_tokens
                                if tok_owner.get(t) == {fp} and is_generic_guardrail_token(t))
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
            # 剔除留证：哪些 token 因「英文通用词」被去掉，人审时可复核判据没有误杀。
            "pruned_generic_tokens": pruned_generic,
            # 同一份留证给密钥形态那一层（v1.7.5 F7）：人审要能看出
            # 「这条草案之所以是清单项而不是正则，是因为它唯一的判别特征是一段凭据」。
            # 存的是**掩码预览**（前 4 字符 + 等长 `*`），原文不回显。
            "pruned_secret_tokens": _secret_proof,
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
                "样本中无可辨别的独有字面量（其余 token 属其它指纹或英文通用词，"
                f"已剔除：{pruned_generic[:8]}）"
                + (f"；另有 {len(_secret_toks)} 个 token 呈密钥形状、不得进入判据"
                   f"（掩码预览：{_secret_proof[:8]}）" if _secret_toks else "")
                + "→ 转正则必然误伤，降级为清单项"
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


def _render_guardrails(drafts, days, min_repeat=_GUARDRAIL_MIN_REPEAT):
    """把草稿渲染成可交付的 Markdown。

    v1.6.6（探针 D4 实锤）：阈值必须由调用方传进来，不能在正文里写死常量。
    `guardrails --min-repeat 5` 生成的是「≥5 次」的草稿集，而文件头当时仍印着
    默认值「≥ 3 次」——报告自述的口径与它实际用的口径不一致，读者据此复核必然对不上数
    （判据用了 A，文案说 B，是「校验对象 ≠ 使用对象」这一缺陷类的文档版）。
    """
    lines = ["# 预防规则草稿（guardrails）", "",
             f"> 生成时间：{datetime.now(CST).strftime('%Y-%m-%d %H:%M')} ｜ "
             f"分析窗口：近 {days} 天 ｜ 触发阈值：同指纹出现 ≥ {min_repeat} 次", "",
             "**本文件是草案，不会被自动采纳。** 每份草案都需人工审阅，"
             "并按其中的「反向锁」要求补一个**不应被命中**的样例后才可写入判据。", ""]
    # 正文点名（v1.7.5 F5，探针 P13F 实锤）：本文件与周报落在**同一个 reports/ 目录**，
    # 是「发给别人看的产物」，而它打印的 fingerprint / sample_message 里可能躺着
    # v1.6.9 之前落盘的历史原文。只数不改的口径与 JSON 出口完全一致——
    # 走 common.outward_flags 那一份判据与文案，不在这里另写一套措辞。
    _ow_md = outward_flags(records=drafts)
    for _hint_key in ("raw_text_hint", "replacement_hint"):
        if _ow_md.get(_hint_key):
            lines += ["> ⚠️ **隐私点名**：%s" % _ow_md[_hint_key], ""]
    if not drafts:
        lines.append(f"近 {days} 天内没有达到阈值（≥ {min_repeat} 次）的重复错误，无需新增护栏。")
        return "\n".join(lines) + "\n"
    lines += [f"共 {len(drafts)} 份草案，按复发次数降序。", ""]
    for i, d in enumerate(drafts, 1):
        lines += [
            f"## {i}. `{d['fingerprint']}` ｜ 复发 {d['occurrences']} 次",
            "",
            f"- 首次 / 最近：{d['first_seen']} → {d['last_seen']}",
            f"- 主导根因：`{_md_inline(d['dominant_root_cause'])}`",
            f"- 可拦截次数（首除外）：**{d['estimated_interceptions']}**",
            f"- 草案类型：**{d['kind']}** → 落点 `{d['target']}`",
            f"- 样本消息：`{_md_inline(d['sample_message'])}`",
            "",
        ]
        if d.get("pruned_generic_tokens"):
            # 剔除留证：让「这条规则为什么不含 file/such」可被人审复核，而不是黑箱。
            lines += ["- 已剔除的通用词（即便只出现在本指纹里也不入规则）：" +
                      " ".join(f"`{_md_inline(t)}`"
                               for t in d["pruned_generic_tokens"][:10]), ""]
        if d.get("pruned_secret_tokens"):
            # 同上，给密钥形状那一层留证（v1.7.5 F7）。这里**只列 id 不改数据**：
            # 列出来确实又把这段文本写进了产物，但它是**库里本来就有的原文**，
            # 而「为什么这条草案没有正则」是人审必须能复核的性质——
            # 与 fingerprint 列在标题里同一取舍，并由上面的隐私点名一行统一说明。
            lines += ["- 已剔除的密钥形态 token（不得进入判据，见文首隐私点名）：" +
                      "%d 个，此处不逐条回显" % len(d["pruned_secret_tokens"]), ""]
        if d["kind"] == "static_rule":
            lines += ["```python",
                      f'{{"regex": r"{d["regex_draft"]}", "category": "<待定>",',
                      ' "priority": <待定>, "strategy": "<待定>", "auto_fixable": <待定>}',
                      "```", ""]
        else:
            lines += [f"- 清单草稿：{_md_inline(d['checklist_draft'])}", ""]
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
    """动态取得 error_analyzer（沿用本文件既有的 sys.path 去重插入纪律）。"""
    import sys as _sys
    _guard_dir = os.path.dirname(os.path.abspath(__file__))
    if _guard_dir not in _sys.path:
        _sys.path.insert(0, _guard_dir)
    import error_analyzer as _ea
    return _ea


def _custom_rule_account(ea=None):
    """「现在有几条自定义判据」的唯一出口（第二十二轮探针 P2 主张 S1 实锤）。

    这个事实本来就有**两个**答案，而载荷里只有一个键 `count`：
      · `--list-custom` 数的是**判据视图**（`load_custom_patterns` 会滤掉缺 regex/category、
        正则编译不过的脏壳）——它回答「分类时真生效的有几条」；
      · `--revoke` / `--accept` 数的是**原始列表**（写回基线，v1.6.3 刻意如此）——
        它回答「文件里存着几条」。
    探针实测：同一个数据目录、同一份叠加层，`--revoke` 报 `count=4` 而 `--list-custom`
    报 `count=1`，差的那 3 条是视图外的脏壳。两个数都对，但**同名不同义**——使用者
    拿其中一个当「我一共有几条判据」就会算错，而那 3 条脏壳此前在任何清单里都不存在
    （读不出来不许等于确实没有，口径同 `load_custom_patterns_raw`）。
    所以这里一次给出两个数并点名差值，各处载荷只从这一个出口取，不再自己 `len()`。
    """
    _ea = ea or _custom_rules_module()
    _raw = _ea.load_custom_patterns_raw()
    _view = _ea.load_custom_patterns()
    return {"count": len(_view),
            "count_effective": len(_view),
            "count_on_disk": len(_raw),
            "count_inactive": len(_raw) - len(_view)}


def _custom_count_keys(ea=None):
    """`--accept` 载荷沿用的 `custom_count*` 键名，数字仍取自 `_custom_rule_account`。

    刻意不另算一遍 `len()`：键名可以有两套（历史契约），数字只能有一处出处。
    """
    _a = _custom_rule_account(ea)
    return {"custom_count": _a["count"],
            "custom_count_on_disk": _a["count_on_disk"],
            "custom_count_inactive": _a["count_inactive"]}


def _list_custom_rules():
    """列出已采纳的自定义判据（含反向锁留证）（workbuddy v1.7.0 移植）。

    为什么必须有：`--accept` 是**可变更分类行为**的操作，但此前没有任何办法查看
    「现在到底多出哪些规则」。不可见的可变更行为是审计盲区。
    """
    ea = _custom_rules_module()
    rules = ea.load_custom_patterns()
    # 视图只构建一次：既进载荷、也进判据（判的就是这次真打印出去的那批对象）。
    _shown = [{
        "regex": r.get("regex", ""),
        "category": r.get("category", ""),
        "priority": r.get("priority"),
        "adopted_at": r.get("adopted_at", ""),
        "adopted_from_fingerprint": r.get("adopted_from_fingerprint", ""),
        "reverse_lock_sample": r.get("reverse_lock_sample", ""),
    } for r in rules]
    _acct = _custom_rule_account(ea)
    _notice = ("自定义判据存在数据目录（不是技能源码），删除该文件即可全部撤销；"
               "单条撤销用 --revoke。")
    if _acct["count_inactive"] > 0:
        # 视图外的存量必须点名：它们不参与分类、不出现在 rules 清单里，但**确实占着那份
        # 文件**，并且会在下一次 --accept/--revoke 的写回里原样带过去。
        _notice += ("另有 %d 条存量规则不在判据视图内（缺 regex/category 或正则编译不过），"
                    "它们不参与分类但仍在文件里，count_on_disk 含它们。"
                    % _acct["count_inactive"])
    return {
        "ok": True,
        "path": ea.custom_patterns_path(),
        **_acct,
        "rules": _shown,
        "notice": _notice,
        # 读取侧回显面（第十三轮探针 P7 实锤）：--list-custom 整份打印叠加层规则，
        # 而 v1.6.9 之前由原文算出的历史指纹就躺在 adopted_from_fingerprint 里。
        **outward_flags(custom_rules=_shown),
    }


def _revoke_custom_rule(regex, dry_run=False):
    """撤销一条已采纳的自定义判据（workbuddy v1.7.0 移植）。

    每个「可变更状态」的操作都需要它的逆操作——否则一条采纳后才发现有害的规则，
    只能靠手工编辑 JSON 才能去掉，而手工编辑正是最容易出错的路径。
    """
    ea = _custom_rules_module()
    # v1.6.3：写回基线改用**原始列表**（load_custom_patterns_raw）。旧写法以
    # load_custom_patterns 的「判据视图」为底——它按设计会过滤缺字段/坏正则的脏规则，
    # 于是撤销 A 的正则时，视图外的 B、C 被连带静默删除（一次逆操作吞掉多条规则）。
    # 撤销的语义是「只删指定那一条」，其余字节原样保留。
    rules = ea.load_custom_patterns_raw()
    kept = [r for r in rules
            if not (isinstance(r, dict) and r.get("regex") == regex)]
    if len(kept) == len(rules):
        # 计数一律走 _custom_rule_account：这里报的是「什么都没撤掉，现有账目如下」，
        # 而不是本函数手上那份原始列表的长度（那会让同一个 count 键在这里等于盘上条数、
        # 在 --list-custom 里等于视图条数）。
        return {"ok": False, "error": f"未找到该正则：{regex!r}（用 --list-custom 查看现有规则）",
                **_custom_rule_account(ea)}
    _removed = len(rules) - len(kept)
    if dry_run:
        # v1.6.5（探针 P-C5）：--dry-run 此前只对「草稿报告」生效，生命周期分支在它就返回了
        # ——使用者以为在演练，实际已经把判据撤掉了。可变更状态的操作必须尊重演练开关。
        return {"ok": True, "dry_run": True, "would_revoke": regex,
                "removed": _removed, "count_on_disk_after": len(kept),
                **_custom_rule_account(ea),
                "path": ea.custom_patterns_path(),
                "notice": "--dry-run：未写入。去掉该参数才真正撤销。"}
    # v1.6.5（探针 P-B10）：写保守——覆盖既有叠加层之前先留一份 `.replaced` 备份。
    # 撤销是「删数据」的写操作，一旦写坏（磁盘满/进程被杀）原判据集合无从 recover。
    bk = ea.backup_custom_patterns()
    ea.save_custom_patterns(kept)
    return {"ok": True, "revoked": regex, "removed": _removed,
            **_custom_rule_account(ea),
            "path": ea.custom_patterns_path(),
            "backup": bk}


def _accept_guardrail(accept_fp, reverse_lock, drafts, records, dry_run=False):
    """采纳一份草稿：校验通过后写入 `error_analyzer` 的数据目录叠加层。

    刻意**不改技能源码**：代码应不可变，自我改写风险高（并发写坏、升级被覆盖）。
    叠加层是显式、可审计、可单独删除的数据。
    """
    # 退化样例（空白串）必须当作「没提供」拒掉（workbuddy v1.7.1 审计移植项）：
    # 原实现只判 `if not reverse_lock:`，而 `"   "` 是真值——一个空白样例就能
    # 空过整道安全闸门，拿到「已校验通过」的采纳结果，而它其实什么都没证明。
    reverse_lock = (reverse_lock or "").strip()
    if not reverse_lock:
        return {"ok": False,
                "error": "--accept 必须同时提供 --reverse-lock <一个不应被该规则命中的样例>",
                "why": ("没有反向锁，就无法证明这条规则不会误伤——"
                        "「能拦住」与「不误伤」是两件事，本命令只接受两者都被证明的规则。"
                        "空白样例不算提供（它证明不了任何事）。")}
    draft = next((d for d in drafts if d["fingerprint"] == accept_fp), None)
    if draft is None:
        draft_fps = {d["fingerprint"] for d in drafts}
        aliases = set()
        for rec in records:
            if _as_str(rec.get("fingerprint"), "").strip() != accept_fp:
                continue
            derived = record_fingerprint(rec)
            if derived in draft_fps:
                aliases.add(derived)
        if len(aliases) == 1:
            accept_fp = next(iter(aliases))
            draft = next(d for d in drafts if d["fingerprint"] == accept_fp)
        elif len(aliases) > 1:
            return {"ok": False,
                    "error": f"旧指纹 {accept_fp} 对应多个结构化草稿，请改用草稿列表中的新指纹",
                    "candidates": sorted(aliases)}
        else:
            return {"ok": False,
                    "error": f"未找到指纹 {accept_fp} 的草稿（可能未达 --min-repeat 阈值）"}
    if draft["kind"] != "static_rule":
        return {"ok": False,
                "error": "该草稿是**清单项**（非正则），无法自动采纳；请人工补进 CHECKLISTS",
                "draft": draft}

    samples = [_as_str(r.get("message"), "") for r in records
               if record_fingerprint(r) == accept_fp]
    ok, why = _validate_guardrail(draft["regex_draft"], samples, reverse_lock)
    if not ok:
        return {"ok": False, "error": why, "fingerprint": accept_fp,
                "regex": draft["regex_draft"], "reverse_lock": reverse_lock}

    # v1.6.9（探针 P169A 主张 C1）：**校验用原文，留证用脱敏后**。
    # 顺序不能反——反向锁要证明的命题是「这条正则命中不了我给的这段良性样例」，
    # 把样例先掩掉再校验，证的是另一条命题（掩码后的字符串当然更难命中），
    # 反向锁就退化成自我确认。而样例本身是一段**真实的错误文本**，
    # 旧密令/内部 token 完全可能写在里面，它会被永久写进
    # error_patterns.custom.json（数据目录叠加层，`--list-custom` 会整份打印，
    # 用户也常把这个文件当配置分享）——所以「入库与回显」这两个出口必须过脱敏。
    # redact_text 幂等，且 `_validate_guardrail` 已返回，此处改写不影响本次判定。
    reverse_lock_evidence, _rl_hits = redact_text(reverse_lock)
    # v1.7.5（第十三轮探针 P7 实锤）：同一口径补到**另外两个会永久躺在叠加层里**的字段。
    # `adopted_from_fingerprint` 存的是指纹原文，而 v1.6.9 之前入库的历史记录，其指纹由
    # **未脱敏文本**算出（`error_logger._fingerprint` 的「先脱敏再取标识」顺序契约是第九轮
    # 才立的，管不到已经落盘的历史指纹）——于是 `--accept <历史指纹>` 会把带着明文密钥的
    # 指纹写进 error_patterns.custom.json，被 `--list-custom` 与每次会话开场的
    # session-start 整份打印；`strategy` 内嵌同一个指纹串，一并过闸。
    # redact_text 幂等：干净指纹逐字节不变（断言 27/189 用的普通指纹不受影响），
    # 只有本来就在泄漏的那批会变形——与第九轮指纹反向锁 269r 的口径一致。
    _fp_evidence, _fp_hits = redact_text(accept_fp)
    _ow_store = bool(_rl_hits or _fp_hits)

    _ea = _custom_rules_module()
    # v1.6.3：与 --revoke 同理——写回基线用原始列表，判据视图的过滤只属于判据侧。
    # 否则一次采纳会连视图外的存量规则一起静默抹掉（「规则丢失」实锤于代码走查）。
    existing = _ea.load_custom_patterns_raw()
    if any(isinstance(p, dict) and p.get("regex") == draft["regex_draft"]
           for p in existing):
        return {"ok": True, "already_present": True, "fingerprint": accept_fp,
                "regex": draft["regex_draft"], **_custom_count_keys(_ea),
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
        "strategy": f"由 guardrails 从复发指纹 {_fp_evidence} 采纳；根因：{draft['dominant_root_cause']}",
        "auto_fixable": False,
        "source": "guardrails",
        "adopted_from_fingerprint": _fp_evidence,
        # 反向锁样例一并留证：日后若该规则误伤，可据此追溯当时的判断依据
        # （v1.6.9 起存脱敏后版本——留证要留「能对上号的那段文本」，不是凭据本身）
        "reverse_lock_sample": reverse_lock_evidence,
        "adopted_at": datetime.now(CST).isoformat(timespec="seconds"),
    })
    if dry_run:
        # v1.6.5（探针 P-C5b）：校验全过、但 --dry-run 下不得落盘——演练的意义就是
        # 「把结论给我看，别改我的判据」。
        _ck = _custom_count_keys(_ea)
        return {"ok": True, "dry_run": True, "would_accept": accept_fp,
                "regex": draft["regex_draft"], "category": category,
                # 演练态的 +1 建立在「这条草稿确实会进判据视图」之上（它已通过
                # _validate_guardrail 的正反两把校验），而基线数字仍来自同一个出口。
                "custom_count_after": _ck["custom_count"] + 1,
                "custom_count_on_disk_after": _ck["custom_count_on_disk"] + 1,
                **_ck,
                "path": _ea.custom_patterns_path(), "reverse_lock": reverse_lock_evidence,
                # 污染必须可见，不得静默（口径同 knowledge_base.cmd_import 的 sanitized）
                "would_redact": _ow_store,
                "notice": "--dry-run：校验通过但未写入。去掉该参数才真正采纳。"}
    # v1.6.5（探针 P-B10）：整体覆盖前留一份 `.replaced`——采纳走的是「读原始列表 →
    # 追加 → 原子写回」，若中途写坏或判据本身是脏文件，无备份就无从回滚。
    _bk = _ea.backup_custom_patterns()
    _ea.save_custom_patterns(existing)
    return {"ok": True, "accepted": accept_fp, "regex": draft["regex_draft"],
            "category": category, **_custom_count_keys(_ea),
            "path": _ea.custom_patterns_path(), "reverse_lock": reverse_lock_evidence,
            "stored_redacted": _ow_store,
            "backup": _bk,
            "notice": "已写入数据目录叠加层，`classify_error` 下次调用即生效（无需改源码）。"}


@locked
def cmd_guardrails(args):
    """复发驱动的预防规则草稿：把「回顾」升级为「生成下一版护栏」。

    只产出草案（`reports/guardrails-<date>.md`），**绝不自动写入判据**——
    与 `auto_fix` 同源：影响面大的动作只建议、不执行。
    """
    days, days_err = explicit_int(getattr(args, "days", None), 30, "--days",
                                  maximum=MAX_LOOKBACK_DAYS)
    min_repeat, mr_err = explicit_int(getattr(args, "min_repeat", None),
                                       _GUARDRAIL_MIN_REPEAT, "--min-repeat")
    # v1.6.5（探针 P-C10）：`x or 默认值` 让显式 `--days 0` / `--min-repeat 0` 被静默
    # 改回默认——与 cmd_query --limit 0 是同一个缺陷类，此处一并收口。
    # 报错时机放在生命周期分支**之后**：--list-custom 根本不读这两个参数，
    # 不该因为它们非法而失败。
    if getattr(args, "list_custom", False):
        print(json.dumps(_list_custom_rules(), ensure_ascii=False, indent=2))
        return
    if days_err or mr_err:
        print(json.dumps({"ok": False, "error": days_err or mr_err,
                          "days": getattr(args, "days", None),
                          "min_repeat": getattr(args, "min_repeat", None)},
                         ensure_ascii=False, indent=2))
        return
    revoke = (getattr(args, "revoke", "") or "").strip()
    if revoke:
        print(json.dumps(_revoke_custom_rule(revoke, dry_run=bool(getattr(args, "dry_run", False))),
                         ensure_ascii=False, indent=2))
        return
    records = load_errors(since_days=days)
    drafts = _guardrail_drafts(records, min_repeat=min_repeat)
    # 采纳路径（v1.6.0）：校验通过后写入 error_analyzer 的数据目录叠加层。
    # 早于报告落盘返回——采纳是独立动作，不需要顺带生成报告。
    accept_fp = (getattr(args, "accept", "") or "").strip()
    if accept_fp:
        print(json.dumps(_accept_guardrail(accept_fp, getattr(args, "reverse_lock", ""),
                                           drafts, records,
                                           dry_run=bool(getattr(args, "dry_run", False))),
                         ensure_ascii=False, indent=2))
        return

    md = _render_guardrails(drafts, days, min_repeat)

    out_path = ""
    if not getattr(args, "dry_run", False):
        ensure_dir()
        rdir = reports_dir()
        os.makedirs(rdir, exist_ok=True)
        out_path = os.path.join(rdir, datetime.now(CST).strftime("%Y-%m-%d") + "-guardrails.md")
        # 原子写：tmp 落在目标同目录（跨卷 os.replace 会失败）——与 cmd_report 同一纪律。
        # 名字走 common.tmp_sibling 唯一出口（v1.8.5 第二十六轮 F1）：本命令**不取写锁**，
        # 两个会话同时收尾就会共用同一个 `<out>.tmp` 互相截断，先跑完的那个把别人的
        # 半成品发布成正式护栏草稿。
        tmp_path = tmp_sibling(out_path)
        try:
            with open(tmp_path, "w", encoding=FILE_WRITE_ENCODING) as f:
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
        **read_failure_flags(),
        "period_days": days,
        "min_repeat": min_repeat,
        # 分母如实拆开（v1.7.0，主张 H1）：草稿只由 kind=="error" 的记录聚合，
        # 而本字段此前叫 total_errors 却等于 len(全部记录)——纯 feedback 的库里
        # 它报 3、draft_count 报 0，同一个输出里两个数字互相打脸。
        # 键名与 `error_logger hotspots` 同一套（scanned_total / error_total）。
        "scanned_total": len(records),
        "error_total": sum(1 for r in records if as_str(r.get("kind"), "error") == "error"),
        "draft_count": len(drafts),
        "path": out_path,
        "drafts": drafts,
        # 读取侧回显面接线（v1.7.5 F5，探针 P13B 实锤：本命令是普查里唯一「原文外发却
        # 零点名」的出口）。载荷打印的正是 `drafts` 这批对象——fingerprint、sample_message、
        # covers_fingerprints 都在里面，所以喂给判据的就是**这一批**（只数这次真打印的那部分），
        # 单位按条：一条草稿里多处原文算 1。
        **outward_flags(records=drafts),
        "notice": ("本命令只产出草案，不会自动写入任何判据。每份草案都需人工审阅，"
                   "并按 reverse_lock_hint 补一个「不应被命中」的样例后才可采纳。"),
    }, ensure_ascii=False, indent=2))


def _kb_summary(entries=None):
    """读取知识库概况（活跃/过时/整体修复成功率），供报告复用。

    `entries` 允许调用方把已读到的快照传进来（v1.7.0）：`_report_data` 现在除了概况
    还要一份 id 快照喂给 metrics 的幽灵引用判据，各读一次就是大库下的两次全量解析
    ——同一份数据读两遍，还可能出现两遍之间内容不同的自相矛盾报告。

    一律走 _load_kb_entries()（内部复用 knowledge_base.load_kb 的规范化出口）：
    此前这里各自 json.load 后直接对 success_count/fail_count 求和，而计数器
    规范化（把 'abc' 这类非数字摊平成 int）只发生在 load_kb 那个出口里——
    绕过它，一条手工编辑的脏条目就能让 report 在 sum() 上 TypeError 崩溃。
    与本文件 _load_kb_entries 的注释是同一条纪律：不得再各自 json.load。
    """
    entries = _load_kb_entries() if entries is None else entries
    active = sum(1 for e in entries if e.get("status") != "stale")
    stale = sum(1 for e in entries if e.get("status") == "stale")
    ts = sum(e.get("success_count", 0) for e in entries)
    tf = sum(e.get("fail_count", 0) for e in entries)
    # v1.7.9（移植轮 P9 结构实锤，主张 R8-4）：这里原来自己写一遍
    # `round(ts / (ts + tf), 3) if (ts + tf) else None`——与 kb._success_rate、
    # kb.cmd_stats 三份同义式，「零样本给 None」全靠三处各自记得才一致。
    # 收成 common.success_rate 单一出口，报告与 stats 从此不可能各说一套。
    return {"active": active, "stale": stale,
            "overall_success_rate": success_rate(ts, tf, ndigits=3),
            "overall_success_rate_evidence": success_rate_evidence(ts, tf)}


# 反思质量口径集中在 common.reflection_quality（此处不再重复定义套话词表，
# 否则会再次漂移：曾经就是因为少了「下次留神」，导致 resolve 判 low 而本报告不标记）


# 字段级「脏数据不得崩」闸门已收敛到 `common.as_str`（v1.6.1 · 口径集中）。
# 上游第二轮审计的教训：只修一个入口 = 同一缺陷类复发——`_report_data` 之外的
# 兄弟入口（compute_metrics / _guardrail_drafts / accept / _unresolved_alerts /
# cmd_hotspots）曾各自裸取字段，共数十条崩溃路径。此处保留别名，
# `_report_data` 等既有调用点不用改。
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


def _md_inline(v):
    """把任意运行时文本压成**一行、不破坏 Markdown 结构**的安全片段（v1.6.5）。

    为什么必须存在：报告的 bullet 与表格行都是按行拼出来的，而 message / reflection
    来自运行时（错误原文、用户反馈），里面完全可以带换行或 `|`。实测（探针 P-C8）
    `"line1\n| line2 | fake | row"` 会原样落进 md ——一个换行把一条记录断成两行，
    跟着的 `| x | y |` 还被渲染器当成一张新表，报告的结构就此失真。
    口径：换行/回车压成空格，竖线转义为 `\\|`（GFM 表格里的标准写法）。
    """
    s = as_str(v, "")
    for ch in ("\r\n", "\n", "\r"):
        s = s.replace(ch, " ")
    return s.replace("|", "\\|")


def _report_data(records, days, kind, now):
    """报告聚合的**单一出口**：md / json / html 三种渲染共用同一份数据。

    为什么必须集中：三种格式若各算一遍聚合，迟早出现「同一份数据、两个格式给出不同数字」
    ——那正是本技能反复出现的缺陷类（同一语义两处实现、然后各自漂移）。
    纯函数（无 IO），便于直接用构造数据断言。
    """
    # 先过滤非对象：本函数是报告聚合的公开入口，不该依赖调用方保证
    # 「records 全是 dict」；过滤后的列表同时喂给下游 compute_metrics
    # （workbuddy v1.7.1 审计移植项）。
    records = [r for r in records if isinstance(r, dict)]
    by_kind, by_type, by_root_cause, by_severity = {}, {}, {}, {}
    unresolved, low_quality = [], []
    per_day = {}
    timeline = []
    # 未来时间戳计数（v1.7.0，主张 A5）：窗口只有下界，一条 dated 在未来的记录会
    # 常驻所有「近 N 天」统计。判据与 stats 同一份（common.is_future_ts），两处各写
    # 一套就是「同一语义两套实现」。这里只报数、不剔除：剔除＝静默丢数据。
    future_dated = 0
    for r in records:
        # 每个字段都经 _as_str 归一（见其 docstring：此处原有 7 条脏值崩溃路径）
        k = _as_str(r.get("kind"), "error")
        by_kind[k] = by_kind.get(k, 0) + 1
        t = _as_str(r.get("type"), "unknown")
        by_type[t] = by_type.get(t, 0) + 1
        rc = _as_str(r.get("root_cause"), "unclassified")
        by_root_cause[rc] = by_root_cause.get(rc, 0) + 1
        # severity / status 走读侧归一（v1.7.0，主张 H2/H3）：报告里的 by_severity
        # 此前按裸值分桶，`"HIGH"` 与 `"high"` 两桶并存，而同一份数据在
        # metrics 的加权里被当成同一种——一份报告两种口径。
        # v1.8.5（第二十六轮 F8）：分桶键改走 severity_bucket 单出口，**空严重度不再
        # 掉桶**。上一版 `if sev:` 一挡，一条有日期、有类型、算进 total 的记录在整份
        # 报告的严重度面里一个字节都不剩：实测 total=4 而 by_severity 各桶相加=3。
        # 更要紧的是同一份数据两种口径——时间线那行写的是 `sev or "unknown"`（看得见
        # "unknown"），分布表里根本没有这一桶，读者对不了账。
        sev = severity_bucket(r.get("severity"))
        by_severity[sev] = by_severity.get(sev, 0) + 1
        # 按天分桶必须经 common.day_bucket（v1.7.0，主张 A6）：`ts[:10]` 取的是
        # **记录自带时区**的那一天，而本报告的 `date`、窗口的起止、trend 的近期/前期
        # 切分全按真实时刻/CST。实测相差 9.5 小时、真实分属两天的两条记录被塞进同一个
        # 桶（23:30+08:00 与 20:00-05:00 都前缀成 2026-09-27）。
        day = day_bucket(r.get("timestamp"))
        if day:
            per_day[day] = per_day.get(day, 0) + 1
        if is_future_ts(r.get("timestamp")):
            future_dated += 1
        if is_unresolved(r):
            unresolved.append({"id": r.get("id"), "type": t,
                               "message": _as_str(r.get("message"), "")[:80]})
        refl = _as_str(r.get("reflection"), "").strip()
        if refl and reflection_quality(refl)[0] != "ok":
            low_quality.append({"id": r.get("id"), "reflection": refl[:60]})
        if k == "error":
            timeline.append({
                "ts": _as_str(r.get("timestamp"), ""),
                # 与分布表同一个键（v1.8.5 F8）：上一版这里另写一份 `sev or "unknown"`，
                # 于是同一条空严重度记录在时间线叫 unknown、在分布表根本不存在。
                "severity": sev,
                "type": t,
                "message": _as_str(r.get("message"), "")[:80],
                "status": as_status(r.get("status")),
            })

    # 时间线按真实发生顺序排：走 common.ts_sort_key（与 query 同一出口），
    # 不能用裸字符串排序——混时区时字典序与时间先后不一致，会让
    # 「按发生顺序」这一陈述在报告里是错的。
    timeline.sort(key=lambda x: ts_sort_key(x.get("ts", "")))

    # 知识库快照只读**一遍**（v1.7.0）：下面既要给报告概况喂 entries，又要给
    # metrics 的幽灵引用判据喂 id 集合。各读一遍＝同一份数据解析两遍（大库下的
    # 实打实开销），更要紧的是两遍之间若库被改写，一份报告里前后两个数字自相矛盾。
    kb_entries = _load_kb_entries()
    kb_ids = [e.get("id") for e in kb_entries if isinstance(e, dict)]

    # 数据完整性探雷器（移植轮 v1.7.2，探针 B1/B2 实锤）：计数在这里算**一次**，
    # md / html 正文与 stdout payload 一律从这份数据取。上一版只有 stdout 带这两个
    # 数字，落盘的报告正文一个字都不提——而 md/html 才是「要发出去的那份产物」，
    # 探针只查 stdout 就看不出来（上游 37c 的同一课，我方当时也栽在同一处）。
    raw_n = sum(1 for r in records if record_has_raw_text(r))
    mangled_n = sum(1 for r in records if record_has_replacement_chars(r))
    data = {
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
        "future_dated": future_dated,
        "unresolved": unresolved,
        "low_quality": low_quality,
        "timeline": timeline,
        "top_causes": sorted(by_root_cause.items(), key=lambda x: x[1], reverse=True),
        # 严重度分布列表（v1.8.5 第二十六轮 F8 探针实锤）：上一版**只按 SEVERITY_ORDER
        # 四个枚举值出列**，于是 `blocker`/`info` 这类「库里真有的野值桶」在 md 的
        # 「严重度分布」行和 HTML 的 SEVERITY 字段里整类消失——by_severity 数得到、
        # 正文一个字都不提（实测 by_severity={'critical':1,'blocker':1,'info':1}，
        # 正文只有 `critical=1`）。这与本仓库既有口径直接冲突：H2/H3 定的就是「野值
        # 原样成桶、必须看得见，绝不替用户结案」。
        # 现按「枚举值优先（严重度降序，读者要的那个顺序）+ 枚举外补齐」两段出列；
        # 补齐段按 (数量降序, 名字升序) 排——数量同为 1 时靠名字定序，否则同一份数据
        # 两次生成的报告正文可能不同（报告是可交付产物，不稳定＝不可比对）。
        "severity_sorted": _severity_sorted(by_severity),
        "kb": _kb_summary(kb_entries),
        # 效果度量（v1.5.0）：与 `error_logger metrics` **共用 common.compute_metrics**。
        # 报告此前只有计数类信息，无法回答「复发率是否下降」——现把度量并入，
        # 让「自我进化」的结论直接出现在可交付报告里。
        # v1.7.0（主张 H6）：把同一份 kb id 快照传给 metrics，幽灵 kb_ref（resolved
        # 记录引用了一条库里根本不存在的经验）才会被点名，而不是继续算进 kb_leverage。
        "metrics": compute_metrics(records, known_kb_ids=kb_ids),
    }
    # 口径与 kb export / stats 完全一致：**只数、不改，干净时一个键都不出**。
    if raw_n:
        data["records_with_raw_text"] = raw_n
    if mangled_n:
        data["records_with_replacement_chars"] = mangled_n
    return data


def _data_integrity_notes(d):
    """把几条只读探雷器整理成**正文要说的话**（md / html 共用同一份文案出口）。

    为什么需要一个共用出口而不是两处各写一句：本仓库反复登记的缺陷类就是
    「同一语义两套实现，然后各自漂移」；而这些句子的**有无**本身就是一条契约
    （干净时必须一句都不出现），写在两处就有两处会漏。
    返回 `[(tag, text), ...]`，干净时为空列表。

    v1.7.8（第十七轮补充实锤 F10，步骤 8 的全 CLI 冒烟抓到）：`read_failures` 以前只进
    stdout 载荷，落盘的三种格式都不提——于是「日志根本读不出来」的报告上写着
    「总记录：0」，而那份产物是发给别人看的：读者按「这一周确实一条错误都没有」安排收尾。
    点名放在最前：它使下面每一个数都变成未判定，顺序即严重度。
    """
    out = []
    rf = d.get("read_failures") or []
    if rf:
        named = "、".join("%s（%s）" % (e.get("file"), e.get("error")) for e in rf)
        out.append(("unreadable",
                    "%d 个数据文件本次根本读不出来：%s。本报告里所有「0 / 空 / 未找到」"
                    "都是**未能读取**而不是「确实没有」——先确认数据目录（AER_DATA_DIR）里"
                    "这些名字没有被同名目录占住、当前用户可读写，修好后重跑同一条命令，"
                    "再决定这份报告能不能发出去。" % (len(rf), named)))
    n = d.get("records_with_replacement_chars")
    if n:
        out.append(("lossy",
                    "%d 条记录的文本含 U+FFFD 替换符——那些位置的原文已不可恢复"
                    "（日志被非 UTF-8 字节污染过，或历史记录写着无法编码回磁盘的游离代理对，"
                    "读取出口按同一口径摊平）。本报告按库内文本忠实渲染、未做改写，"
                    "而这份产物是要发出去的：分享前请人工复核，"
                    "或用 error_logger.py 的 purge / delete 清掉相关条目。" % n))
    n = d.get("records_with_raw_text")
    if n:
        out.append(("raw",
                    "%d 条记录仍带可被脱敏规则命中的原文（v1.6.9 之前入库的历史数据）。"
                    "报告按库内文本忠实渲染、未做脱敏改写——把这份文件发出去就等于把原文发出去。"
                    "分享前请先用 error_logger.py 的 purge / delete 清掉相关条目，或人工复核。" % n))
    return out


def _truncated_note(items, shown, unit="条"):
    """「正文被裁剪了」这一判据与文案的**单一出口**（v1.7.3，第十一轮探针 B4/D5 实锤）。

    此前只有「时间线」一节会说「共 N 条，仅显示前 30 条」，而 md 的 §六 未解决项、
    §七 低质量反思、§四 Top 根因，以及 HTML 的未解决表格与时间线表格都是
    「切前 N 条且不吭声」：实测 12 条未解决的库里正文列了 10 条、一个字不提剩下 2 条，
    读报告的人按「这就是全部」来安排收尾——静默截断等于静默给数据
    （与 v1.7.0 给 hotspots 补 `scanned_total` 同一条口径）。
    概览里的「未解决：N」不算答案：报告是一节一节读的，正文里数得出来的条数
    与它自己声明的总数不一致时，读者只会怀疑总数。
    """
    if len(items) > shown:
        return f"共 {len(items)} {unit}，仅显示前 {shown} {unit}"
    return None


def _md_truncation_note(items, shown, unit="条"):
    """md 渲染形态的分母行（判据取自 `_truncated_note`，此处只管长什么样）。"""
    txt = _truncated_note(items, shown, unit)
    return f"- … {txt}" if txt else None


def _metric_evidence_text(evidence):
    n = evidence.get("sample_size", 0)
    if evidence.get("low_sample"):
        text = f"低样本；样本量 {n}"
    else:
        text = f"样本量 {n}"
    interval = evidence.get("confidence_interval_95")
    if interval:
        text += f"；95% Wilson 区间 [{interval[0]:.1%}, {interval[1]:.1%}]"
    elif n:
        text += "；不提供分布区间"
    return text + "。" + evidence.get("note", "")


def _metric_card(value, evidence):
    return value + '<div class="k">' + _html.escape(_metric_evidence_text(evidence)) + "</div>"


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
    L.append(f"- 知识库：活跃 {kb_info.get('active')} / 过时 {kb_info.get('stale')} / 整体修复成功率 {kb_info.get('overall_success_rate')}"
             f"（{_metric_evidence_text(kb_info.get('overall_success_rate_evidence') or {})}；"
             "score/hits 不代表修复可靠性）")
    if low_quality:
        L.append(f"- ⚠️ 低质量反思：{len(low_quality)} 条（空/过短/套话，建议补全）")
    # 数据完整性提醒（v1.7.2）：探雷器不能只活在 stdout 的 JSON 里——md 是**发出去的那份**。
    # 计数来自 _report_data（单一出口），此处只负责说出来；干净时一条都不加（反向锁）。
    for _di_tag, _di_txt in _data_integrity_notes(d):
        L.append(f"- ⚠️ **数据完整性（{_di_tag}）**：{_di_txt}")
    L.append("")
    L.append("## 二、效果度量（自进化证据）")
    _mt = d["metrics"]
    _lev = _mt.get("kb_leverage") or {}
    _ev = _mt.get("evidence") or {}
    L.append(f"- 复发率（同指纹出现 ≥2 次）：{_fmt_pct(_mt.get('repeat_rate'))}"
             f"（共 {_mt.get('distinct_fingerprints')} 个指纹；"
             f"{_metric_evidence_text(_ev.get('repeat_rate') or {})}）")
    L.append(f"- 假修复率（修复后 7 天内同指纹再现）：{_fmt_pct(_mt.get('regression_rate'))}"
             f"（{_metric_evidence_text(_ev.get('regression_rate') or {})}）")
    L.append(f"- 中位修复耗时（MTTR）：{_fmt_metric(_mt.get('mttr_hours'))} 小时"
             f"（有效耗时{_metric_evidence_text(_ev.get('mttr_hours') or {})}）")
    L.append(f"- 解决率：{_fmt_pct(_mt.get('resolution_rate'))}"
             f"（{_mt.get('resolved_count')}/{_mt.get('total')}；"
             f"{_metric_evidence_text(_ev.get('resolution_rate') or {})}）")
    L.append(f"- 统计说明：{EVIDENCE_NOTE}")
    L.append(f"- 未解决加权（critical=4/high=2/medium=1/low=0.5）："
             f"{_fmt_metric(_mt.get('severity_weighted_open'), 1)}")
    # v1.8.5（第二十六轮 L1·文档诚实面）：这行 bullet 此前写「**负值表示知识库确实有效**」，
    # 把一个「两组各只有 1 条样本时只能取 ±1.0、且任一组为空就是无数据」的观察，
    # 用加粗断言的形态写进了**可直接归档交付的 md 正文**——读者据此对外宣称效果。
    # 现在 bullet 只报读数与其成立条件，结论留给样本量。
    L.append(f"- 知识库杠杆：命中组假修复率 {_fmt_pct(_lev.get('regression_rate_with_kb'))}"
             f" vs 未命中组 {_fmt_pct(_lev.get('regression_rate_without_kb'))}"
             f"（delta={_fmt_pct(_lev.get('delta'))}，样本 "
             f"{_lev.get('resolved_with_kb')}/{_lev.get('resolved_without_kb')} 条；"
             f"负值只表示命中组复发更少，单条样本即可让 delta 取满 ±100%，"
             f"任一组无已解决样本时 delta 为无数据——不构成证明；"
             f"命中组 {_metric_evidence_text((_lev.get('evidence') or {}).get('regression_rate_with_kb') or {})}；"
             f"未命中组 {_metric_evidence_text((_lev.get('evidence') or {}).get('regression_rate_without_kb') or {})}）")
    L.append("")
    L.append("## 三、根因分布")
    L.append("| 根因 | 次数 | 改进方向 |")
    L.append("| --- | --- | --- |")
    for rc, c in top_causes:
        L.append(f"| {_md_inline(rc)} | {c} | {_md_inline(IMPROVEMENT_MAP.get(rc, '需进一步分析'))} |")
    L.append("")
    L.append("## 四、Top 根因与改进方向")
    for i, (rc, c) in enumerate(top_causes[:3], 1):
        L.append(f"{i}. **{_md_inline(rc)}**（{c} 次）：{_md_inline(IMPROVEMENT_MAP.get(rc, '需进一步分析'))}")
    _note = _md_truncation_note(top_causes, 3, "类")
    if _note:
        L.append(_note)
    L.append("")
    L.append("## 五、每日错误数（趋势）")
    for day in sorted(per_day):
        L.append(f"- {day}: {per_day[day]}")
    L.append("")
    if unresolved:
        L.append("## 六、未解决项")
        for u in unresolved[:10]:
            L.append(f"- [{u['id']}] {_md_inline(u['type'])}: {_md_inline(u['message'])}")
        _note = _md_truncation_note(unresolved, 10)
        if _note:
            L.append(_note)
        L.append("")
    if low_quality:
        L.append("## 七、低质量反思（需补全）")
        for lq in low_quality[:10]:
            L.append(f"- [{lq['id']}] {_md_inline(lq['reflection'])}")
        _note = _md_truncation_note(low_quality, 10)
        if _note:
            L.append(_note)
        L.append("")
    if timeline:
        L.append("## 时间线（按发生顺序）")
        L.append("按严重度标记，便于复盘『什么时间、什么级别、是否仍待解决』。")
        for ev in timeline[:30]:
            L.append(f"- [{_md_inline(ev['severity'])}] {_md_inline(ev['type'])}: "
                     f"{_md_inline(ev['message'])}（{_md_inline(ev['status'])}）")
        _note = _md_truncation_note(timeline, 30)
        if _note:
            L.append(_note)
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

    返回 `(html, tpl_state)`：tpl_state 如实区分三种现场——`file`（完好模板）/
    `file-mangled`（模板有坏字节，已按 replace 渲染，正文含 U+FFFD）/
    `skeleton`（模板不可用，用了内置最小骨架）。调用方据此上报，不能让三种情况
    在输出里长成同一个样子（「未判定 ≠ 干净」）。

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
    # 表格裁剪必须说出来（判据与 md 同一个出口 `_truncated_note`）
    _unres_note = _truncated_note(d["unresolved"], 20)
    if _unres_note:
        rows_unres += f'<tr><td colspan="3" class="muted">{esc(_unres_note)}</td></tr>'
    rows_tl = "".join(
        f"<tr><td class=\"mono\">{esc(str(ev.get('ts')))}</td>"
        f"<td><span class=\"sev sev-{esc(str(ev.get('severity')))}\">{esc(str(ev.get('severity')))}</span></td>"
        f"<td>{esc(str(ev.get('type')))}</td><td>{esc(str(ev.get('message')))}</td>"
        f"<td>{esc(str(ev.get('status')))}</td></tr>" for ev in d["timeline"][:50])
    _tl_note = _truncated_note(d["timeline"], 50)
    if _tl_note:
        rows_tl += f'<tr><td colspan="5" class="muted">{esc(_tl_note)}</td></tr>'

    _lev = d["metrics"].get("kb_leverage") or {}
    _ev = d["metrics"].get("evidence") or {}
    _kb_ev = d["kb"].get("overall_success_rate_evidence") or {}
    fields = {
        "TITLE": f"自我进化回顾报告（{'周' if d['kind'] == 'weekly' else '月'}）",
        "DATE": d["date"],
        "GENERATED_AT": d["generated_at"],
        "DAYS": str(d["days"]),
        "TOTAL": str(d["total"]),
        "BY_KIND": (f"错误 {d['by_kind'].get('error', 0)} / 反馈 {d['by_kind'].get('feedback', 0)}"
                    f" / 自检 {d['by_kind'].get('self_review', 0)}"),
        "UNRESOLVED": str(len(d["unresolved"])),
        # v1.6.3：SEVERITY 是全函数里唯一没走 esc 的动态值——severity 经 _as_str 后
        # 仍是「来自运行时的任意字符串」，脏日志里塞 `<img onerror=...>` 会原样进页面。
        # 本函数开头写明「所有插入模板的数据都必须经 html.escape」，此处补上最后一处。
        "SEVERITY": (" / ".join(f"{esc(str(s))}={c}" for s, c in sev_sorted) or "无"),
        "HIGH_SEV": str(d["by_severity"].get("critical", 0) + d["by_severity"].get("high", 0)),
        "KB": (f"活跃 {d['kb'].get('active')} / 过时 {d['kb'].get('stale')}"
               f" / 整体修复成功率 {d['kb'].get('overall_success_rate')}"
               f"（{esc(_metric_evidence_text(_kb_ev))}；score/hits 不代表修复可靠性）"),
        "LOW_QUALITY": str(len(d["low_quality"])),
        "M_REPEAT": _metric_card(_fmt_pct(d["metrics"].get("repeat_rate")), _ev.get("repeat_rate") or {}),
        "M_REGRESSION": _metric_card(_fmt_pct(d["metrics"].get("regression_rate")), _ev.get("regression_rate") or {}),
        "M_MTTR": _metric_card(f"{_fmt_metric(d['metrics'].get('mttr_hours'), 1)} h", _ev.get("mttr_hours") or {}),
        "M_RESOLUTION": _metric_card(_fmt_pct(d["metrics"].get("resolution_rate")), _ev.get("resolution_rate") or {}),
        "METRIC_NOTE": esc(EVIDENCE_NOTE),
        "M_WEIGHTED_OPEN": _fmt_metric(d["metrics"].get("severity_weighted_open"), 1),
        "M_KB_LEVERAGE": (f"命中组 {_fmt_pct(_lev.get('regression_rate_with_kb'))}"
                          f" vs 未命中组 {_fmt_pct(_lev.get('regression_rate_without_kb'))}"
                          # v1.8.5 L1：与上面 bullet 同一口径——只报读数与样本量，
                          # 不再用「负值表示知识库有效」替读者下结论。
                          f"（delta {_fmt_pct(_lev.get('delta'))}，样本 "
                          f"{_lev.get('resolved_with_kb')}/{_lev.get('resolved_without_kb')} 条；"
                          f"命中组 {esc(_metric_evidence_text((_lev.get('evidence') or {}).get('regression_rate_with_kb') or {}))}；"
                          f"未命中组 {esc(_metric_evidence_text((_lev.get('evidence') or {}).get('regression_rate_without_kb') or {}))}）"),
        "CHART": _svg_bar_chart(sorted(d["per_day"].items())),
        "ROWS_ROOT_CAUSE": rows_rc,
        "ROWS_UNRESOLVED": rows_unres or '<tr><td colspan="3" class="muted">无</td></tr>',
        "ROWS_TIMELINE": rows_tl or '<tr><td colspan="5" class="muted">无</td></tr>',
    }

    tpl_path = os.path.join(_template_dir(), "report.html")
    # 移植轮 v1.7.1（上游 v1.7.4 缺陷 3 的同族，我方口径不同）：
    # 模板是**随包发布的文件**，坏字节按 replace 解码后照样能渲染，所以读容错保留；
    # 但「渲染用的到底是完好模板、带乱码的模板、还是内置骨架」必须报出去——
    # 上一版这里 ok:true 而正文里躺着 194 个 U+FFFD，使用者拿到一份乱码产物却毫无察觉。
    # 判据形态与 v1.6.9 的 records_with_raw_text 一致：只读数、不改数、干净时不出字段。
    tpl_state = "file"
    try:
        with open(tpl_path, "rb") as f:
            raw_tpl = f.read()
        try:
            tpl = raw_tpl.decode(FILE_TEXT_ENCODING)
        except UnicodeDecodeError:
            # v1.6.5（探针 P-C4）：坏一个字符不影响其余部分渲染——继续用 replace 读，
            # 不降级成骨架（骨架没有 ROWS_* 表格，那会**少给信息**）。
            tpl = raw_tpl.decode(FILE_TEXT_ENCODING, errors="replace")
            tpl_state = "file-mangled"
    except (OSError, ValueError):
        # 优雅降级：模板缺失时用内置最小骨架，而不是让 report --html 直接失败。
        tpl = ("<!DOCTYPE html><html lang=\"zh\"><head><meta charset=\"utf-8\">"
               "<title>{{TITLE}}</title></head><body>"
               "<h1>{{TITLE}} — {{DATE}}</h1><p>{{TOTAL}} 条记录，未解决 {{UNRESOLVED}}</p>"
               "<h2>效果度量（自进化证据）</h2><div class=\"cards\">"
               "<div class=\"card\"><div class=\"k\">复发率</div><div class=\"v\">{{M_REPEAT}}</div></div>"
               "<div class=\"card\"><div class=\"k\">假修复率</div><div class=\"v\">{{M_REGRESSION}}</div></div>"
               "<div class=\"card\"><div class=\"k\">MTTR</div><div class=\"v\">{{M_MTTR}}</div></div>"
               "<div class=\"card\"><div class=\"k\">解决率</div><div class=\"v\">{{M_RESOLUTION}}</div></div>"
               "</div><p>{{METRIC_NOTE}}</p>{{CHART}}"
               "<p class=\"muted\">（模板缺失，已降级为最小骨架）</p></body></html>")
        tpl_state = "skeleton"
    for k, v in fields.items():
        tpl = tpl.replace("{{" + k + "}}", v)
    # 同一条契约的另一半（移植轮 v1.7.2，探针 B1-html 实锤）：html 通常是**被转发的那份**，
    # 而上一版它和 md 一样只对 stdout 说话、正文一字不提。模板里没有可用的插槽，
    # 就插在 `</body>` 前；用户换成自己的模板（无 </body>）时追加到末尾——
    # 提醒不能因为模板形状而被静默丢掉。
    _di = _data_integrity_notes(d)
    if _di:
        _di_html = ('<div style="border:1px solid #854F0B;padding:10px 14px;margin:18px 0;'
                    'font-size:13px"><b>数据完整性提醒</b><ul>'
                    + "".join("<li><code>%s</code>：%s</li>" % (esc(t), esc(txt))
                              for t, txt in _di) + "</ul></div>")
        tpl = (tpl.replace("</body>", _di_html + "</body>", 1)
               if "</body>" in tpl else tpl + _di_html)
    return tpl, tpl_state


def cmd_report(args):
    """生成可交付的回顾报告并落盘到 reports/。

    三种格式共用**同一份聚合数据**（`_report_data`）：`md`（默认，人读/归档）、
    `json`（机器可读，供外部看板或 CI 消费）、`html`（单文件可视化，可离线打开）。

    窗口天数由 --kind 推导（v1.7.0，探针 P170A 主张 A2）：`--kind monthly` 的窗口
    此前仍是写死的 7 天——使用者按文档跑月报，标题写着「月」而内容只有最近一周，
    20 天前的记录**一条都不出现**（实测月报 total=0，而库里确实有 3 条）。
    「周报=7 天 / 月报=30 天」是 kind 唯一的行为含义，否则它只是个文件名装饰。
    显式 `--days` 永远优先于推导（反向锁）。
    """
    kind = args.kind or "weekly"
    days, days_err = explicit_int(getattr(args, "days", None),
                                  REPORT_KIND_DAYS.get(kind, 7), "--days",
                                  maximum=MAX_LOOKBACK_DAYS)
    if days_err:
        print(json.dumps({"ok": False, "error": days_err, "days": getattr(args, "days", None)},
                         ensure_ascii=False, indent=2))
        return
    # v1.7.9（移植轮探针 P10 实锤，主张 R8-5）：`--keep` 是全仓 18 个整数参数里
    # 两个没走 explicit_int 的入口之一（另一个是 `kb prune --min-hits`）。
    # 旧写法把 `args.keep` 原样交给 rotate_reports，而那里 `if not keep or keep <= 0`
    # 一肩挑起「省略 / 0 / 负数」三种情况并全部当作「不轮转」：实测
    # `report --keep -1` → rc=0、ok:true、`rotated={'keep':-1,'removed':[],'kept':0}`，
    # 而盘上还剩 1 份报告——账面说「保留了 0 份」，磁盘说「有 1 份」，两个都不许成立。
    # 现在负数在动手之前拒绝并点名（与 list --limit / review --days 同一通道）；
    # 0 与省略仍是「不轮转」的正当语义（既有锁 343r 钉着「--keep 0 不出 rotated 键」）。
    keep, keep_err = explicit_int(getattr(args, "keep", None), 0, "--keep")
    if keep_err:
        print(json.dumps({"ok": False, "error": keep_err,
                          "keep": getattr(args, "keep", None)}, ensure_ascii=False))
        return
    fmt = getattr(args, "format", "md") or "md"
    records = load_errors(since_days=days)
    now = datetime.now(CST)
    data = _report_data(records, days, kind, now)
    date_str = data["date"]
    # v1.6.9（探针 P169A 主张 A2 / P169C 主张 F3、F5）：报告是**拿去分享的那份产物**，
    # 而 md / json / html 三种格式一律照库内文本忠实渲染——读路径静默改写数据，
    # 会让「产物与磁盘上的库不一致」这种问题永远查不出来（本仓库的既有裁决）。
    # 但写入口自 v1.6.9 才全面脱敏，本轮之前入库的历史记录里可能仍躺着明文，
    # 所以这里放一个只读数、不改数的**探雷器**：把「窗口内还有几条记录带着原文」
    # 如实报给正在决定「这份报告能不能发出去」的人。判据与 kb export 同一份
    # （common.record_has_raw_text），两处出口各写一套就是「同一语义两套实现」。
    # 计数已上移到 `_report_data`（移植轮 v1.7.2 的单一出口）：stdout 与 md/html 正文
    # 用的就是同一个数，不会再出现「stdout 点名、落盘那份不点名」。
    raw_n = data.get("records_with_raw_text", 0)
    # 移植轮 v1.7.1 同族探雷器（探针 S2 实锤：日志里的历史替字会原样进交付产物，
    # 而报告一路报的都是 ok:true）。两种损失可逆性不同，所以各数各的、各给各的补救动作。
    mangled_n = data.get("records_with_replacement_chars", 0)
    # F10（v1.7.8）：读侧静默也必须进**落盘的那份**——三种格式都从 data 渲染，
    # 所以在这里取一次快照并入 data：json 正文直接带上这两个键，md/html 经
    # `_data_integrity_notes` 同一文案出口说出来。干净时 data 不带键，正文一字不加。
    _rf_rep = read_failure_flags()
    if _rf_rep:
        data.update(_rf_rep)

    if fmt == "json":
        body = json.dumps(data, ensure_ascii=False, indent=2)
        ext = ".json"
        tpl_state = "file"
    elif fmt == "html":
        body, tpl_state = _render_report_html(data)
        ext = ".html"
    else:
        body = _render_report_md(data)
        ext = ".md"
        tpl_state = "file"

    out_path = args.output or os.path.join(reports_dir(), f"{date_str}-{kind}{ext}")
    dry_run = bool(getattr(args, "dry_run", False))
    # v1.6.4 移植上游 v1.7.3 口径（探针 P4 实锤）：--dry-run 此前只让**轮转**走预览，
    # 报告本身照常落盘——与 guardrails --dry-run（只打印不落盘）同名不同义。
    # 统一为「dry-run 一律不落盘」，回报 would_write；不带 --dry-run 行为不变（反向锁 196r）。
    if dry_run:
        rotated = rotate_reports(keep, dry_run=True)
        payload = {"ok": True, "dry_run": True, "would_write": out_path,
                   "kind": kind, "days": days, "format": fmt, "total": len(records),
                   "metrics": data["metrics"], "kb": data["kb"],
                   "records_with_raw_text": raw_n}
        payload.update(read_failure_flags())
        if mangled_n:
            payload["records_with_replacement_chars"] = mangled_n
        if keep:
            payload["rotated"] = {"keep": keep, "removed": rotated[0],
                                  "kept": rotated[1], "dry_run": True}
        print(json.dumps(payload, ensure_ascii=False))
        return
    os.makedirs(reports_dir(), exist_ok=True)
    # 原子写：先写同目录 .tmp 再 os.replace——中断（磁盘满 / 被 kill / Ctrl-C）
    # 只会留下 .tmp（下面清理），绝不把已存在的报告截成半截。
    # v1.0.0 P2 修复：原为裸 `open(out_path,"w")`，与 cmd_export（M-3）同类缺陷；
    # 而 knowledge_base 当时的注释还宣称「库内其余写路径一律 .tmp + os.replace，唯此例外」，
    # 本处正是那个被漏掉的例外。不用 common.atomic_write_json 的原因同 cmd_export：
    # out_path 可能是用户指定的数据目录外路径，而它会先 ensure_dir() 把数据目录建出来。
    # tmp 的**名字**仍走 tmp_sibling 唯一出口（v1.8.5 第二十六轮 F1）：本命令不取写锁，
    # 固定 `<out>.tmp` 时两个并发报告互相截断，先跑完的那个把别人的半成品发布成正式报告。
    tmp_path = tmp_sibling(out_path)
    try:
        with open(tmp_path, "w", encoding=FILE_WRITE_ENCODING) as f:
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
    rotated = rotate_reports(keep, dry_run=bool(getattr(args, "dry_run", False)))
    payload = {"ok": True, "path": out_path, "kind": kind, "days": days,
               "format": fmt, "total": len(records),
               "records_with_raw_text": raw_n}
    if raw_n:
        payload["raw_text_hint"] = (
            "窗口内有 %d 条记录仍带可被脱敏规则命中的原文（v1.6.9 之前入库的历史数据）。"
            "报告按库内文本忠实渲染、未做改写；**这份产物是要发出去的**，"
            "分享前请先用 `error_logger.py purge` / `delete` 清掉相关历史记录，"
            "或人工复核该文件。" % raw_n)
    if mangled_n:
        payload["records_with_replacement_chars"] = mangled_n
        payload["replacement_hint"] = (
            "窗口内有 %d 条记录的文本字段含 U+FFFD 替换符——那些位置的原文已不可恢复"
            "（日志写入前被非 UTF-8 字节污染，或历史记录里写着无法编码回磁盘的游离代理对，"
            "读取出口按同一口径摊平）。报告按库内文本忠实渲染、未做改写，"
            "**这份产物是要发出去的**：分享前请人工复核这些记录，或用 error_logger.py 的 "
            "purge / delete 清掉相关历史条目。" % mangled_n)
    if tpl_state != "file":
        # 三种渲染现场必须能被调用方区分（移植轮 v1.7.1，上游 v1.7.4 缺陷 3 的同族）：
        # 此前模板坏字节被 replace 悄悄吞掉，报告照常 ok:true，用户拿到的是一份乱码页。
        payload["template_degraded"] = tpl_state
        payload["template_hint"] = (
            "templates/report.html 含无法按 UTF-8 解码的字节，已按替换符渲染，正文相应位置是 "
            "U+FFFD（统计数字与表格仍完整）。请把模板恢复成随包发布的那份（UTF-8）后重跑，"
            "或改用 --format md 出报告。"
            if tpl_state == "file-mangled" else
            "templates/report.html 读不到（缺失或不可读），本次用内置最小骨架渲染："
            "根因表 / 未解决清单 / 时间线三张表格不会出现。恢复模板文件后重跑即得完整版。")
    if keep:
        payload["rotated"] = {
            "keep": keep,
            "removed": rotated[0],
            "kept": rotated[1],
            "dry_run": bool(getattr(args, "dry_run", False)),
        }
        # v1.7.6（探针 D2 实锤）：删不动的那几份必须单独点名。旧载荷只有 kept，
        # 于是「被占用的报告」与「按 keep 故意保留的报告」在用户眼里是同一件事，
        # 而前者是要外发的明文产物、后者是本来就该留的。干净时这个键不出现。
        if rotated[2]:
            payload["rotated"]["failed"] = rotated[2]
            payload["rotated"]["failed_hint"] = (
                "以上文件删除失败（多半被占用或只读），仍留在 reports/ 里；"
                "轮转是尽力而为，不会因它们而失败，但**它们还在磁盘上**这件事要你知悉。")
    payload.update(read_failure_flags())
    print(json.dumps(payload, ensure_ascii=False))


def cmd_trend(args):
    """复发趋势：每日错误数时间序列 + 近期 vs 前期根因对比（自进化证明）。"""
    from collections import defaultdict
    days, days_err = explicit_int(getattr(args, "days", None), 30, "--days",
                                  maximum=MAX_LOOKBACK_DAYS)
    if days_err:
        print(json.dumps({"ok": False, "error": days_err, "days": getattr(args, "days", None)},
                         ensure_ascii=False, indent=2))
        return
    records = load_errors(since_days=days)
    if not records:
        print(json.dumps({"ok": True, "period_days": days, "daily": {}, "message": "无记录",
                           **read_failure_flags()}, ensure_ascii=False))
        return
    daily = defaultdict(int)
    rc_recent, rc_prior = defaultdict(int), defaultdict(int)
    now = datetime.now(CST)
    future_dated = 0
    # 切分点 = 窗口正中间那一刻（now - days/2），而非「距今 days/2 天」的截断天数。
    # 旧实现用 `(now - ts).days <= half` 划分：.days 向下取整会让边界那一天
    # （恰好 half 天前的整段）全部偏进「近期」一侧，使两头统计不等宽，
    # 进而让 delta / trend 的方向性结论失真——而 trend 正是用来证明
    # 「同类错误是否下降」的，切分不公等于自证无效。
    boundary = now - timedelta(days=days / 2)
    for r in records:
        ts = _as_str(r.get("timestamp"), "")
        # 按天分桶走 common.day_bucket（v1.7.0，主张 A6）：此前这里是 `ts[:10]`，
        # 取的是**记录自带时区**的那一天，而同一个命令的 recent/prior 切分、
        # period_start、报告的 date 全按真实时刻/CST 算——`daily` 与 `root_cause_trend`
        # 两份口径在同一份输出里互相打脸。与 _report_data.per_day 共用同一个出口，
        # 也顺带消灭了第二份 `[:10]` 实现。
        day = day_bucket(ts)
        if day:
            daily[day] += 1
        if is_future_ts(ts):
            future_dated += 1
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
        **read_failure_flags(),
        "period_days": days,
        "half_window_days": days / 2,
        "period_start": (now - timedelta(days=days)).isoformat(timespec="seconds"),
        "split_at": boundary.isoformat(timespec="seconds"),
        "recent_count": sum(rc_recent.values()),
        "prior_count": sum(rc_prior.values()),
        "daily": dict(sorted(daily.items())),
        # 未来时间戳计数（v1.7.0，主张 A5）：窗口只有下界，所以这些记录会一直留在
        # daily 里。判据与 stats / report 同一份（common.is_future_ts），只报数不剔除。
        "future_dated": future_dated,
        "root_cause_trend": comparison,
        "total": len(records),
    }, ensure_ascii=False, indent=2))


def _blind_spots_data():
    """盲区数据：哪些错误类别 / error_type 完全没有活跃知识库覆盖。

    单一出口：`cmd_blind_spots`（独立命令）与 `cmd_session_start`（会话启动聚合）
    共用本函数。若两处各写一份判据，就会出现「同一份知识库、两个命令给出不同盲区」
    ——那正是本技能反复出现的缺陷类（同一语义两处实现、然后各自漂移）。
    """
    import re as _re
    try:
        import sys as _sys
        _guard_dir = os.path.dirname(os.path.abspath(__file__))
        if _guard_dir not in _sys.path:
            _sys.path.insert(0, _guard_dir)  # 去重：避免重复插入让 sys.path 无界增长
        # 上方原本是一行裸 insert：每次调用都插一次，长驻进程里 sys.path 会不断膨胀。
        import error_analyzer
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
    out.update(read_failure_flags())
    print(json.dumps(out, ensure_ascii=False, indent=2))


# 会话启动时值得优先回顾的严重度（未解决记录中）
_SESSION_ALERT_SEVERITIES = ("critical", "high")


def _unresolved_alerts(limit=5):
    """未解决的高严重度记录，按严重度降序、时间倒序。

    为什么要有：`open` 记录此前只被动等 `query`，会话开场不会主动带到眼前——
    于是「上次遗留的阻断级问题」很容易被忘掉，而它恰恰是最该先处理的。
    """
    order = {s: i for i, s in enumerate(_SESSION_ALERT_SEVERITIES)}
    rows = [
        r for r in load_errors()
        # v1.6.6：本函数的名字就叫「未解决告警」，筛的却只有 open——
        # 一条 critical 记录被 resolve 判为「修复失败」后状态变 unresolved，
        # 于是它从开场预检里凭空消失，而它是本次会话最该先处理的那件事。
        # 口径统一到 common.is_unresolved（open + unresolved）。
        if is_unresolved(r) and as_severity(r.get("severity"), "") in order
    ]
    # 两趟**稳定**排序，避免对 ts_sort_key 的返回值做算术（其返回类型是内部契约，
    # 若哪天由数值改为元组，`-1 * key` 会直接抛栈）。
    # 第一趟：时间倒序（最新在前）；第二趟：严重度升序（critical 在前）。
    # Python 的 sort 稳定，故同严重度内保持时间倒序。
    # v1.7.0（探针 P170A 主张 A1 的第三处调用点）：newest_first 必须显式声明，
    # 否则一条脏时间戳会占住「最新遗留」的位置，把真正最新的遗留问题挤出开场告警。
    rows.sort(key=lambda r: ts_sort_key(r.get("timestamp", ""), newest_first=True),
              reverse=True)
    rows.sort(key=lambda r: order.get(as_severity(r.get("severity"), ""), 9))
    return [
        {
            "id": r.get("id", ""),
            "severity": r.get("severity", ""),
            "type": r.get("type", ""),
            # v1.6.5（探针 P-C1）：message 给成 dict/list 时 `(x or "")[:160]` 会抛
            # TypeError（切片不接受非序列）——开场预检是只读路径，绝不该被一条脏记录打崩。
            "message": _as_str(r.get("message"), "")[:160],
            "timestamp": r.get("timestamp", ""),
            "fingerprint": record_fingerprint(r),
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

    # 参数界（v1.7.0，探针 P170B 主张 S1/S1b）：本命令此前把 `--top` / `--min-score`
    # 原样递给 consult，而这两个出口在别处都是守过的：
    #   · `--top -1` → `scored[:-1]` 是「去掉最后一条」，于是**返回全部库减一条**，
    #     与「最多 3 条」的 help 完全相反；`query --top` 早在 v1.6.5 就走 explicit_int
    #     拦负数，唯独这里漏了（同一缺陷类只修一个入口 = 必然复发）。
    #   · `--min-score 0` + `record=True` → 门禁失效，**每一条活跃经验都被判为命中**
    #     并自增 hit_count。实测 6 条库一次调用从 5 涨到 11：hit_count 本来的语义是
    #     「相关性检索命中次数」（consult docstring 专门论证过这道门禁不能去掉），
    #     就此退化成「脚本运行次数」，而盲区/排序/过时判定全都读它。
    # 口径：top 走 explicit_int（与 query / hotspots 同一出口）；min_score 在记账路径上
    # 必须 >0，判不了就不如不记——所以是直接拒绝，不是静默改成不记账。
    top, top_err = explicit_int(getattr(args, "top", None), 3, "--top")
    min_score, ms_err = relevance_gate(getattr(args, "min_score", None), 0.3,
                                       "--min-score", records_hits=True)
    if top_err or ms_err:
        print(json.dumps({"ok": False, "error": top_err or ms_err,
                          "top": getattr(args, "top", None),
                          "min_score": strict_json_number(getattr(args, "min_score", None))},
                         ensure_ascii=False, indent=2))
        return

    # ① 定向经验检索：走 knowledge_base.consult（与 preflight 同一相关性门禁与记账出口）。
    #    record=True 是刻意的：这是针对当前任务的检索，命中要计数，自检信号才会累积。
    tips = []
    kb_note = ""
    try:
        import sys as _sys
        _guard_dir = os.path.dirname(os.path.abspath(__file__))
        if _guard_dir not in _sys.path:
            _sys.path.insert(0, _guard_dir)
        import knowledge_base as _kb
        query = (args.keywords or "").strip() or task_type
        tips = _kb.consult(query, min_score=min_score, top=top, record=True)
        kb_note = f"以「{query}」为查询串做定向检索（命中已计 hit_count）"
    except Exception as e:
        kb_note = f"知识库检索不可用：{type(e).__name__}: {e}"

    # ② 盲区
    blind = _blind_spots_data()

    # ②b 已采纳的自定义判据（workbuddy v1.7.0 移植，可见性契约）。
    # 为什么必须在会话开场可见：`classify_error` 的行为会受数据目录叠加层影响
    # ——这是**可变更行为**，若不可见就是审计盲区（同一条报错在不同数据目录下
    # 可能被归到不同类别，而使用者毫不知情）。
    try:
        _ea_ss = _custom_rules_module()
        _cust_ss = _ea_ss.load_custom_patterns()
        # 计数取自 `_custom_rule_account`（第二十二轮 F1）：视图外的存量在开场这一面
        # 也必须点名，否则同一个事实在 `--list-custom` 里是「N 条 + 另有 M 条不在视图内」，
        # 在这里只剩「N 条」——两处两张面孔。regexes 用上面已构建的视图（它就是要打印的
        # 那份），数字走单出口，两边不会分叉。
        _acct_ss = _custom_rule_account(_ea_ss)
        custom_rules = {"count": _acct_ss["count"],
                        "count_effective": _acct_ss["count_effective"],
                        "count_on_disk": _acct_ss["count_on_disk"],
                        "count_inactive": _acct_ss["count_inactive"],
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

    # 只数不改的探雷器（第十二轮首建，v1.7.5 收编进 common.outward_flags 这一唯一出口）。
    # 为什么这一处非补不可：本命令是**每次会话开场都跑**的那一条，也是把库里文本
    # 打印得最多的一次——tips 里的 pattern/fix/error_type、告警里的 message/fingerprint、
    # 以及 custom_rules.regexes 里的正则原文，全是**原样回显**的历史文本。
    # 本轮补的两件事：
    # ① 第十二轮这一段只覆盖了 tips 与 alerts 两类载体，`sections.custom_rules.regexes`
    #    直到探针 P6b 才被点名（脏正则躺在叠加层里，每次开场复述一遍而载荷零计数）；
    # ② 这里原本自己写了两遍 `sum(1 for ... if 判据(...))`——第十二轮登记过
    #    「同一语义多套实现」，计数与文案现在都只在那唯一出口里做一次。
    # 键名与拼法保持原样（entries_with_raw_text / records_with_raw_text / raw_text_hint），
    # 断言 320/321 的行为契约不变；提示文案由 _OUTWARD_UNITS 统一，仍同时点名
    # import 清洗通道与 purge/delete 两条补救路径。

    result = {
        "ok": True,
        "task_type": task_type,
        "sections": {
            "experience": {
                "query_note": kb_note,
                "tips": tips,
                "count": len(tips),
                "reliability_note": KB_RELIABILITY_NOTE,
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
    result.update(outward_flags(entries=tips, records=alerts,
                                custom_rules=custom_rules.get("regexes") or []))
    result.update(read_failure_flags())
    print(json.dumps(result, ensure_ascii=False, indent=2))


def main():
    force_utf8_output()
    parser = JsonArgumentParser(description="自我审查与回顾引擎")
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

    p_rep = sub.add_parser("report", help="生成可交付的回顾报告并落盘")
    # v1.7.0（探针 P170A 主张 A2）：默认窗口改成「按 --kind 推导」，故这里必须留 None
    # 表示「用户没写」。写成 default=7 会让「省略」与「显式要 7 天」塌成同一件事，
    # 而 cmd_report 需要区分这两种情况。
    p_rep.add_argument("--days", type=int, default=None,
                       help="统计窗口天数（省略时按 --kind 推导：weekly=7 / monthly=30）")
    p_rep.add_argument("--kind", default="weekly", choices=["weekly", "monthly"])
    p_rep.add_argument("--format", default="md", choices=["md", "json", "html"],
                       help="输出格式：md（人读/归档，默认）/ json（机器可读）/ html（单文件可视化）")
    p_rep.add_argument("--output", default="", help="自定义输出路径（默认 reports/<date>-<kind>.md）")
    p_rep.add_argument("--keep", type=int, default=0,
                       help="报告轮转：只保留最近 N 份（0=不清理；仅清理本工具生成的 <date>-<kind>.md）")
    p_rep.add_argument("--dry-run", action="store_true", help="预览：不落盘、不轮转，只回报 would_write（与 guardrails --dry-run 同口径）")

    p_tr = sub.add_parser("trend", help="复发趋势：每日错误数 + 近期vs前期根因对比")
    p_tr.add_argument("--days", type=int, default=30)

    p_bs = sub.add_parser("blind-spots", help="盲区检测：无知识库覆盖的错误类别/类型")

    p_ss = sub.add_parser("session-start",
                          help="会话启动一次到位：定向经验检索 + 盲区 + 自检清单 + 未解决高严重度遗留项")
    p_ss.add_argument("--task-type", default="general", choices=["code", "document", "data", "general"])
    p_ss.add_argument("--keywords", default="", help="定向检索的关键词（缺省用 task-type 作为查询串）")
    p_ss.add_argument("--min-score", type=float, default=0.3, help="相关性门禁（默认 0.3）")
    p_ss.add_argument("--top", type=int, default=3, help="最多返回几条经验（默认 3）")

    p_gd = sub.add_parser("guardrails",
                          help="复发驱动的预防规则草稿（只产出草案，绝不自动写入判据）")
    p_gd.add_argument("--days", type=int, default=30)
    p_gd.add_argument("--min-repeat", type=int, default=3,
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
        # v1.6.5（探针 P-A10）：同上，裸调用走 JSON 契约出口。
        bare_invocation("self_review.py", sub)


if __name__ == "__main__":
    main_guard(main, "self_review.py")
