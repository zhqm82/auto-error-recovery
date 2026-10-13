#!/usr/bin/env python3
"""
错误记录器 v0.6.0 - 记录错误、根因、反思，支持主动自检和用户反馈捕获。

新增（v0.5.0，合并自豆包版）：
  - delete / purge：按 id 或条件清理记录（带 --dry-run 预览）
  - resolve --kb-id：关联知识库条目，追踪修复成功率
  - log --task：任务标签，跨任务统计
  - log --project：项目命名空间，跨项目关联与隔离
  - 重复错误检测：log 时比对近 7 天记录，标 duplicate_of
  - log --severity：严重度分类（借鉴 error-diagnostics 的 severity 口径）
  - log 自动生成 fingerprint：错误指纹（借鉴 error-diagnostics 的 error.fingerprint）
  - resolve --evidence 硬闸门：--success true 必须附带 --evidence，否则拒绝

新增（v0.6.0）：
  - log 落库 suggested_kb_ids：把「出错时命中过的经验」写进记录本身，为后续回填留证据
  - resolve 自动回填 kb_id：无需手填 --kb-id，即可更新该经验的 success/fail 计数
  - archive：Storage 增长治理——把老记录移出主日志而非删除（区别于 purge 的不可逆删除）

用法:
  python error_logger.py log --type <type> --message "<msg>" --context "<ctx>" [--root-cause <cause>] [--reflection "<text>"] [--tool <tool>] [--cmd "<cmd>"] [--task <task>] [--project <proj>] [--severity <sev>] [--auto-cause]
  python error_logger.py feedback --message "<用户反馈内容>" --context "<当时在做什么>"
  python error_logger.py self-review --finding "<自检发现的问题>" --severity <low|medium|high>
  python error_logger.py query [--limit <n>] [--type <type>] [--root-cause <cause>] [--severity <sev>] [--since <ISOdate>] [--task <task>] [--project <proj>]
  python error_logger.py stats [--since <ISOdate>]
  python error_logger.py resolve --id <id> --resolution "<desc>" --success <true|false> [--root-cause <cause>] [--reflection "<text>"] [--evidence "<证据>"] [--kb-id <kb_id>]
  python error_logger.py delete --id <id> [--dry-run]
  python error_logger.py purge [--kind <kind>] [--status <status>] [--before <ISOdate>] [--dry-run] [--yes]
  python error_logger.py archive [--before <ISOdate>] [--kind <kind>] [--status <status>] [--dry-run]  # 归档老记录，移入 errors.archive.jsonl
"""
import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from collections import Counter

from common import (
    ensure_dir,
    now_iso,
    datetime_fromiso,
    ts_sort_key,
    atomic_write_lines as _atomic_write_lines,
    ROOT_CAUSES,
    LEGACY_ROOT_CAUSES,
    ERROR_TYPES,
    SEVERITIES,
    reflection_quality as _reflection_quality,
    locked,
    LockTimeout,
    error_log_path,
    archive_log_path,
    quarantine_corrupt_line,
    make_record,
)

# 路径一律走 common.error_log_path() / common.archive_log_path()：
# 函数式解析，不在 import 时固化（固化会让「先设环境变量还是先 import」
# 变成无人声明的隐式依赖，测试隔离曾因此只能靠行序侥幸正确）。
# 归档文件：purge 只能「全留」或「删光」，缺少中间层；长期使用时 jsonl 只增不减，
# 而不可逆删除又与「记录优先」冲突。archive 补的就是这个中间层——
# 记录仍可读（`stats` 会报告 archived_total），但不再进入每次全量扫描。


def _archived_count():
    """归档文件中的记录条数（读失败时返回 -1，让「看不到」变成可见异常而非静默为 0）。"""
    if not os.path.exists(archive_log_path()):
        return 0
    try:
        with open(archive_log_path(), "r", encoding="utf-8") as f:
            return sum(1 for ln in f if ln.strip())
    except OSError:
        return -1

# ROOT_CAUSES 已集中到 common.py（此处不再重复定义，避免口径漂移；
# 注意：common.ROOT_CAUSES 不含 unclassified——该值仅用于历史数据兼容，不得作为产出值）


def _write_record(record):
    ensure_dir()
    with open(error_log_path(), "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def _read_records():
    """安全读取所有记录，损坏的行跳过。"""
    if not os.path.exists(error_log_path()):
        return []
    records = []
    try:
        with open(error_log_path(), "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    # 坏行隔离进 sidecar 留证（不动主文件，好数据照常读取）
                    quarantine_corrupt_line(error_log_path(), line)
                    continue
                if not isinstance(obj, dict):
                    # 合法 JSON 但**不是记录对象**（如 "[1,2]" / "\"abc\"" / "42"）。
                    # 此前只要 json.loads 成功就 append，而下游一律 rec.get(...)：
                    # query / stats / hotspots / _find_duplicate 全线 AttributeError 崩，
                    # 且崩在「读日志」这一步——一条脏行就能让整份错误库不可查询。
                    # 非对象既无法参与任何流程，就与坏行同路径：留证后跳过。
                    quarantine_corrupt_line(error_log_path(), line)
                    continue
                records.append(obj)
    except OSError:
        pass
    return records


def _ts_ok(ts, since="", before=""):
    """时间区间判定的唯一出口：since 取值 >= since，before 取值 < before。

    为什么不能再做裸字符串比较：timestamp 是 ISO 字符串，但**带不同时区后缀时
    字典序与真实时间先后并不一致**。实测两个方向都会错（purge 是破坏性操作，
    误判等同于误删）：
      记录 2026-09-16T02:00:00Z  vs  --before 2026-09-16T10:00:00+08:00
        → 两者真实时间是同一时刻；字符串比较 '02:00:00Z' < '10:00:00+08:00'
          判定 True → 落入删除范围 = 误删（真实语义应保留）。
      记录 2026-09-16T10:00:00+08:00  vs  --before 2026-09-16T03:00:00Z
        → 记录 UTC 02:00 早于 before UTC 03:00，应删除；
          字符串比较 '10:00:00+08:00' >= '03:00:00Z' 判定 True → 保留 = 漏删。
    故一律经 common.datetime_fromiso 归一化后再比，混时区也算得对。

    一律做确定性判定，绝不猜：时间戳缺失或无法解析时保守处理——
      since 侧 → 排除（宁可少列，不把无法判定的记录当"在范围内"）；
      before 侧 → 排除出删除/归档范围（宁可少删，绝不误删）。
    过滤条件本身（since/before）无法解析时同样一律不动，避免整体误删。
    """
    if not since and not before:
        return True
    raw = (ts or "").strip()
    if not raw:
        return False
    try:
        dt = datetime_fromiso(raw)
    except (ValueError, TypeError):
        return False
    if since:
        try:
            if dt < datetime_fromiso(since):
                return False
        except (ValueError, TypeError):
            return False
    if before:
        try:
            if dt >= datetime_fromiso(before):
                return False  # 不早于 before：不属于待归档/待删范围
        except (ValueError, TypeError):
            return False      # 边界无法解析：一律不删
    return True


def _tokenize(text):
    text = (text or "").lower()
    words = re.findall(r"[a-z_][a-z0-9_\-]{2,}", text)
    chinese = re.findall(r"[\u4e00-\u9fff]{2,}", text)
    return set(words) | set(chinese)


def _similarity(a, b):
    """两个文本的 token 相似度（0~1）。"""
    ta = _tokenize(a)
    tb = _tokenize(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / max(len(ta), len(tb))


_FILE_RE = re.compile(r"([A-Za-z]:[\\/][^\s:]+\.\w+|/[^\s:]+\.\w+)")


def _extract_file(message):
    """从错误信息中提取文件路径（用于热点分析）。"""
    m = _FILE_RE.search(message or "")
    return m.group(1) if m else ""


# 异常名 / 关键错误标识（用于 fingerprint 稳定聚合）
_FP_TOKEN_RE = re.compile(r"\b([A-Z][A-Za-z]*Error|E[A-Z]{2,}|No such file|No module named|Permission denied|timed? ?out|connection refused|denied)\b", re.I)


def _fingerprint(msg, etype):
    """生成稳定的错误指纹：error_type + 异常名/关键标识（小写、去空格）。

    借鉴 error-diagnostics 的 error.fingerprint 思路：同类错误（无论具体路径/参数）
    应聚合到同一指纹，用于 hotspots/report 的重复发现。
    """
    m = _FP_TOKEN_RE.search(msg or "")
    if m:
        token = m.group(1).lower().replace(" ", "")
        return f"{etype}:{token}"
    # 无异常名/英文标识时回退：用消息自身的 token 组成稳定签名（_tokenize 已支持中文）。
    # 缺陷背景：此前一律返回 "generic"，导致中文报错（以及 "Assertion failed" 之类
    # 无异常名的英文报错）全部塌缩成同一个指纹 code_error:generic，
    # hotspots.top_fingerprints 因此退化成一个没有区分力的大杂烩桶。
    toks = sorted(_tokenize(msg or ""))
    if toks:
        return f"{etype}:{'-'.join(toks[:3])[:40]}"
    return f"{etype}:generic"


# 反思质量判定已集中到 common.reflection_quality（以 _reflection_quality 别名引用），
# 与 self_review.report 共用同一口径，避免两处词表漂移。


def _consult_kb(message, min_score=0.3, top=2):
    """记录错误时回溯知识库：若已有同类教训，连同已知修复法一起返回。

    这是闭环的关键连接点。过去 log 只比对「自己过去犯过的错」（duplicate_of），
    从不查知识库，于是「教训已入库」与「再次踩坑」之间没有任何连线——
    真实数据里 6 条经验的 hit_count 全为 0，正是这个断点的证据：
    每次出错都是重新踩一遍，而不是被引回已知的修复法。

    命中即累加 hit_count（相关性门禁由 knowledge_base.consult 保证），
    使用者无需额外记得跑 query，闭环自动闭合。
    """
    try:
        import sys as _sys
        _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import knowledge_base
        return knowledge_base.consult(message, min_score=min_score, top=top)
    except Exception:
        # 知识库缺失/损坏不得阻塞错误记录：召回是增益，错误落盘是主线
        return None


def _find_duplicate(message, days=7, threshold=0.6):
    """在近 N 天记录中查找相似错误，返回 (重复记录, 相似度) 或 (None, 0)。"""
    now = datetime_fromiso(now_iso())
    best = None
    best_score = 0.0
    for rec in _read_records():
        if rec.get("kind") != "error":
            continue
        ts = rec.get("timestamp", "")
        if not ts:
            continue
        try:
            ts_dt = datetime_fromiso(ts)
        except (ValueError, TypeError):
            continue
        if (now - ts_dt).days > days:
            continue
        score = _similarity(message, rec.get("message", ""))
        if score > best_score:
            best_score = score
            best = rec
    if best and best_score >= threshold:
        return best, best_score
    return None, 0.0


@locked
def cmd_log(args):
    ensure_dir()
    record = make_record(
        "error", args.type, args.message,
        severity=args.severity,
        context=args.context,
        root_cause=args.root_cause,
        reflection=args.reflection,
        tool=args.tool,
        command=args.cmd,
        task=args.task,
        project=args.project,
        cwd=args.cwd,
        fingerprint=_fingerprint(args.message, args.type),
    )
    # 重复错误检测（近 7 天）
    dup, dup_score = _find_duplicate(args.message, days=7, threshold=0.6)
    if dup:
        record["duplicate_of"] = dup["id"]
        record["duplicate_similarity"] = round(dup_score, 3)
    # 自动归因（--auto-cause 且未显式给 root_cause 时，调 analyzer 预填，减少口径漂移）
    if args.auto_cause and not args.root_cause:
        try:
            import sys as _sys
            _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            import error_analyzer
            _pats = error_analyzer.classify_error(args.message)
            if _pats:
                _ki = error_analyzer.extract_key_info(args.message)
                _rc = error_analyzer.infer_root_cause(_pats[0]["category"], _ki, args.message)
                # infer_root_cause 对未命中任何分类的消息会返回 "unclassified"，
                # 而 CLI 的 --root-cause choices 显式拒绝该值（仅历史数据兼容）。
                # 自动归因不应产出受控枚举之外的值：写成 unclassified 等于口径污染。
                if _rc != "unclassified":
                    record["root_cause"] = _rc
                    record["auto_cause"] = True
        except Exception:
            pass
    # 未命中任何已知模式时（_pats 为空，infer_root_cause 直接回 "unclassified"），
    # 保持默认 "unclassified" 但**不标 auto_cause**：让调用方明确这是「未自动归因」，
    # 而不是自动归因「成功」却落在受控枚举之外。详见 error_analyzer.infer_root_cause。
    # 知识库召回必须排在落盘之前：命中的经验要写进记录本身（suggested_kb_ids），
    # 否则等到 resolve 时已无从知道当初推荐过哪条经验，success/fail 计数永远补不上——
    # 这正是此前 success_count 几乎不增长的根因（接口存在，但没人记得用它）。
    kb_tips = _consult_kb(args.message)
    # isinstance 守卫：知识库本身可能被人手改成 `[{"id":..}, "kb_0002"]` 这类混装结构，
    # 那时 `t.get` 会在「记录错误」这条主线上 AttributeError——错误还没落盘，记录先丢了。
    # 落盘是这个函数的第一职责，取建议 id 只是增益，拿不到就当没有。
    record["suggested_kb_ids"] = [t.get("id") for t in (kb_tips or [])
                                  if isinstance(t, dict) and t.get("id")]
    _write_record(record)
    output = {
        "ok": True,
        "id": record["id"],
        "path": error_log_path(),
        "root_cause": record["root_cause"],
        "severity": record["severity"],
        "fingerprint": record["fingerprint"],
    }
    if record.get("auto_cause"):
        output["auto_cause"] = True
    if dup:
        output["duplicate_warning"] = {
            "duplicate_of": dup["id"],
            "similarity": round(dup_score, 3),
            "warning": "检测到近7天内有相似错误记录，请注意是否重复犯错。",
        }
    kb_tips_ids = record.get("suggested_kb_ids") or []
    if kb_tips:
        output["known_fixes"] = kb_tips
        output["known_fix_ids"] = kb_tips_ids
        output["known_fix_note"] = ("知识库中已有同类教训，先按已知修复法处理；"
                                    "若无效请用 knowledge_base add --force 更新该条目，"
                                    "而不是新增一条重复经验。"
                                    "上述 id 已写入本条记录（suggested_kb_ids），"
                                    "resolve 时会自动回填 success/fail 计数，无需手填 --kb-id。")
    print(json.dumps(output, ensure_ascii=False, indent=2))


@locked
def cmd_feedback(args):
    """记录用户反馈/纠正/拒绝。"""
    ensure_dir()
    # 公共字段由 make_record 统一填充（v1.7.0 之前 feedback 缺
    # severity/project/fingerprint，导致反馈信号在统计里完全不可见；
    # 集中到单一出口后，新增字段不会再漏掉某一类记录）。
    record = make_record(
        "feedback", "user_feedback", args.message,
        context=args.context,
        root_cause="user_feedback",
        task=args.task,
        project=args.project,
        severity=args.severity,
        fingerprint=_fingerprint(args.message, "user_feedback"),
    )
    _write_record(record)
    print(json.dumps({"ok": True, "id": record["id"], "kind": "feedback",
                      "severity": record["severity"]}, ensure_ascii=False))


@locked
def cmd_self_review(args):
    """记录主动自检发现的问题。"""
    ensure_dir()
    record = make_record(
        "self_review", "self_review", args.finding,
        root_cause=args.root_cause,
        reflection=args.reflection,
        task=args.task,
        project=args.project,
        severity=args.severity,
        fingerprint=_fingerprint(args.finding, "self_review"),
    )
    _write_record(record)
    print(json.dumps({"ok": True, "id": record["id"], "kind": "self_review",
                      "severity": record["severity"]}, ensure_ascii=False))


def _timestamp_sort_key(rec):
    """时间排序键：经 datetime 解析后按真实时刻排，不用字符串字典序。

    与本机 `_ts_ok` 的口径保持一致——那里已经写明「ISO 串带不同时区后缀时
    字典序≠时间先后」，但 query 此前仍按裸字符串排序，等于同一个文件里存在两套
    相反结论。query 的语义是「按时间倒序，最新在前」，排错会让用户把旧记录当成最新
    错误优先处理（如 09:30:00Z 实际晚于 10:00:00+08:00，字符串里却排在前面）。
    用 .timestamp() 而非裸 datetime 比较：混合 naive/aware 时相减会抛 TypeError，
    而 epoch 秒对两者都有定义。无法解析时间戳的记录排最后，不假定为最早。
    """
    # 脏数据可能是任意类型（数值 / 列表 / None），一律先摊平成字符串再交解析器：
    # datetime_fromiso 内部做的是 s.replace(...)，收到非 str 会 AttributeError，
    # 而 ValueError/TypeError 捕获不到它——这也是既有断言「损坏行读取不崩」守的场景。
    try:
        v = rec.get("timestamp")
    except AttributeError:  # 记录本身不是 dict
        v = None
    return ts_sort_key(v)


def cmd_query(args):
    # 负数 --limit 必须显式报错：records[:-1] 是合法切片，会静默返回「除最后一条以外的
    # 全部记录」——调用方拿到 count=19 以为自己要的是最多 1 条。静默给错数据是
    # 比崩溃更坏的失败，故一进「过滤前」就挡住。
    if args.limit is not None and args.limit < 0:
        print(json.dumps({"ok": False, "error": "--limit 不能为负数",
                          "limit": args.limit, "hint": "不限制条数请省略 --limit"},
                         ensure_ascii=False, indent=2))
        return
    records = _read_records()
    if args.type:
        records = [r for r in records if r.get("type") == args.type]
    if args.root_cause:
        records = [r for r in records if r.get("root_cause") == args.root_cause]
    if args.severity:
        records = [r for r in records if r.get("severity") == args.severity]
    if args.task:
        records = [r for r in records if r.get("task") == args.task]
    if args.project:
        records = [r for r in records if r.get("project") == args.project]
    if args.since:
        records = [r for r in records if _ts_ok(r.get("timestamp", ""), since=args.since)]
    records.sort(key=_timestamp_sort_key, reverse=True)
    if args.limit:
        records = records[: args.limit]
    print(json.dumps({"ok": True, "count": len(records), "records": records}, ensure_ascii=False, indent=2))


def cmd_stats(args):
    records = _read_records()
    if args.since:
        records = [r for r in records if _ts_ok(r.get("timestamp", ""), since=args.since)]
    by_type = {}
    by_root_cause = {}
    by_kind = {"error": 0, "feedback": 0, "self_review": 0}
    by_status = {"open": 0, "resolved": 0, "unresolved": 0}
    by_severity = {}
    by_task = {}
    by_project = {}
    legacy_root_causes = {}
    unknown_root_causes = {}
    for rec in records:
        t = rec.get("type", "unknown")
        by_type[t] = by_type.get(t, 0) + 1
        rc = rec.get("root_cause", "unclassified")
        by_root_cause[rc] = by_root_cause.get(rc, 0) + 1
        # 口径健康度体检：区分「已知的历史遗留值」与「完全未知的野值」。
        # 前者是曾经写过的口径（如老数据的 unclassified），提示即可；
        # 后者说明有地方绕过了受控枚举在写数据，属于必须修的数据污染。
        if rc and rc not in ROOT_CAUSES:
            if rc in LEGACY_ROOT_CAUSES:
                legacy_root_causes[rc] = legacy_root_causes.get(rc, 0) + 1
            else:
                unknown_root_causes[rc] = unknown_root_causes.get(rc, 0) + 1
        k = rec.get("kind", "error")
        by_kind[k] = by_kind.get(k, 0) + 1
        s = rec.get("status", "open")
        by_status[s] = by_status.get(s, 0) + 1
        sev = rec.get("severity", "")
        if sev:
            by_severity[sev] = by_severity.get(sev, 0) + 1
        tk = rec.get("task", "")
        if tk:
            by_task[tk] = by_task.get(tk, 0) + 1
        pk = rec.get("project", "")
        if pk:
            by_project[pk] = by_project.get(pk, 0) + 1
    payload = {
        "ok": True,
        "total": len(records),
        "by_kind": by_kind,
        "by_type": by_type,
        "by_root_cause": by_root_cause,
        "by_severity": by_severity,
        "by_status": by_status,
        "by_task": by_task,
        "by_project": by_project,
        "log_path": error_log_path(),
        # 归档量必须可见：否则「主日志变少了」会与「记录丢失」难以区分，
        # 掩盖真正的写入失败（本技能最痛的那类静默丢失）。
        "archived_total": _archived_count(),
    }
    if legacy_root_causes or unknown_root_causes:
        payload["vocabulary_health"] = {
            "legacy_root_causes": legacy_root_causes,
            "unknown_root_causes": unknown_root_causes,
            "action": "legacy 为历史遗留口径（可用 analyze 重新归类）；unknown 说明有写入方绕过了受控枚举。",
        }
    print(json.dumps(payload, ensure_ascii=False, indent=2))

def cmd_hotspots(args):
    """失败热点：按 command / tool / 文件路径 / 指纹聚合高频出错点。"""
    records = _read_records()
    if not records:
        print(json.dumps({"ok": True, "hotspots": {}, "message": "无记录"}, ensure_ascii=False))
        return
    cmd_c, tool_c, file_c, fp_c = Counter(), Counter(), Counter(), Counter()
    for r in records:
        if r.get("kind") != "error":
            continue
        c = (r.get("command") or "").strip()
        if c:
            cmd_c[c] += 1
        t = (r.get("tool") or "").strip()
        if t:
            tool_c[t] += 1
        fpath = _extract_file(r.get("message", ""))
        if fpath:
            file_c[fpath] += 1
        fp = (r.get("fingerprint") or "").strip()
        if fp:
            fp_c[fp] += 1
    n = args.top or 5
    topn = lambda c: [{"key": k, "count": v} for k, v in c.most_common(n)]
    print(json.dumps({
        "ok": True,
        "top_commands": topn(cmd_c),
        "top_tools": topn(tool_c),
        "top_files": topn(file_c),
        "top_fingerprints": topn(fp_c),
    }, ensure_ascii=False, indent=2))


@locked
def cmd_resolve(args):
    # 硬闸门：声明修复成功必须附带证据（借鉴 verification-before-completion 的
    # "claims before evidence" 铁律——未验证的修复不计入成功率，避免虚假收敛）。
    success = args.success.lower() == "true"
    if success and not args.evidence:
        print(json.dumps({
            "ok": False,
            "error": "resolve --success true 必须附带 --evidence（修复证据：命令输出/测试通过/复现消失等）",
            "hint": "例如：--evidence \"run_all.py 50/50 PASS，pycache 已自清理\"",
        }, ensure_ascii=False, indent=2))
        return

    records = _read_records()
    if not records:
        print(json.dumps({"ok": False, "error": "log file not found or empty"}, ensure_ascii=False))
        return
    # v1.9.3：提前导入 KB，在记贡献前校验显式 --kb-id 是否真实存在，避免绑定幽灵条目
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import knowledge_base as _kb
    found = False
    out_lines = []
    adopted = None        # 本次需要更新 success/fail 计数的知识库条目
    adopted_auto = False  # 是否由 suggested_kb_ids 自动回填而来
    prev_kb = ""          # 本条记录上次已回写的知识库条目（翻转时用于回退旧贡献）
    prev_outcome = None   # 本条记录上次记录的成败结论（True/False/None）
    for rec in records:
        if rec.get("id") == args.id:
            rec["status"] = "resolved" if success else "unresolved"
            rec["resolution"] = args.resolution
            rec["resolved_at"] = now_iso()
            if args.root_cause:
                rec["root_cause"] = args.root_cause
            if args.reflection:
                rec["reflection"] = args.reflection
            if args.evidence:
                rec["evidence"] = args.evidence
            # v0.6.0：自动回填知识库归属；v1.9.1：记录成败结论以便下次翻转时回退。
            # 此前必须由使用者手填 --kb-id，而 log 阶段已经命中过最相关的经验并在输出里
            # 给了 id，这属于「让人重复一次机器已知的事」，结果是接口形同虚设、
            # success_count 长期停在 0。
            suggested = [i for i in (rec.get("suggested_kb_ids") or []) if i]
            prev_kb = rec.get("kb_adopted", "") or ""
            prev_outcome = rec.get("kb_outcome")  # True / False / None
            # 决定本次回写的知识库条目。v1.9.3 起：显式 --kb-id 必须先校验是否真实存在，
            # 不存在则视为手误，回退到「无显式 id」的常规优先级链
            # （已记录的归属 prev_kb > log 时命中的 suggested_kb_ids[0] > 不关联），
            # 避免把一条错误记录永久绑到一个知识库中并不存在的幽灵条目、并悄悄丢成功计数。
            explicit = (args.kb_id or "").strip()
            explicit_invalid = ""
            if explicit:
                if _kb.entry_exists(explicit):
                    target_kb, adopted_auto = explicit, False
                else:
                    explicit_invalid = explicit  # 记录无效 id 以便输出告警
                    explicit = ""
            if not explicit:
                if prev_kb and _kb.entry_exists(prev_kb):
                    target_kb, adopted_auto = prev_kb, False
                elif suggested:
                    target_kb, adopted_auto = suggested[0], True
                else:
                    target_kb, adopted_auto = None, False
            if target_kb:
                rec["kb_id"] = target_kb
                rec["kb_adopted"] = target_kb
                rec["kb_outcome"] = success   # 记本次结论，供下次翻转回退
                adopted = target_kb
            found = True
        out_lines.append(json.dumps(rec, ensure_ascii=False))
    if not found:
        print(json.dumps({"ok": False, "error": f"id {args.id} not found"}, ensure_ascii=False))
        return
    _atomic_write_lines(error_log_path(), out_lines)
    result = {"ok": True, "id": args.id, "status": "resolved" if success else "unresolved"}
    if args.evidence:
        result["evidence"] = args.evidence
    # 反思质量评分：写入时即提示空/过短/套话
    if args.reflection:
        q, why = _reflection_quality(args.reflection)
        result["reflection_quality"] = q
        if q != "ok":
            result["reflection_warning"] = why
    # 关联知识库条目，更新修复成功率（id 来源：显式 --kb-id，或 log 时命中的 suggested_kb_ids[0]）
    if adopted:
        try:
            # 回退旧贡献再记新贡献，保证一条错误记录对 KB 成功率的净贡献恒为 1：
            # 先记 success 再改记 fail 时若不回退，success_count 会停在 1，成功率虚高。
            updated = _kb.increment_outcome(
                adopted, success,
                prev_kb_id=prev_kb or None,
                prev_success=prev_outcome,
            )
            result["kb_id"] = adopted
            result["kb_updated"] = updated
            if adopted_auto:
                result["kb_auto_adopted"] = True
                result["kb_note"] = ("采用 log 时命中的最相关经验（suggested_kb_ids[0]）："
                                     f"{adopted}。若实际所用与此不符，请用显式 --kb-id 重跑一次修正。")
        except Exception as e:
            result["kb_updated"] = False
            result["kb_error"] = str(e)
    # v1.9.3：显式 --kb-id 不存在时的回退告警（独立于 adopted 分支，即使不关联 KB 也给出提示）
    if explicit_invalid:
        result["kb_id_fallback"] = True
        result["kb_id_invalid"] = explicit_invalid
        if adopted:
            fb = f"自动采用最相关经验 {adopted}" if adopted_auto else f"沿用已记录的归属 {adopted}"
        else:
            fb = "不关联任何知识库条目"
        result["kb_fallback_warning"] = (
            f"显式 --kb-id {explicit_invalid} 在知识库中不存在，已回退到{fb}。"
            "请核对 id 后必要时用正确的 --kb-id 重跑一次修正。")
    print(json.dumps(result, ensure_ascii=False, indent=2))


# ---- verify 安全护栏（与 auto_fix 输入不信任同族）----
_DESTRUCTIVE_RE = re.compile(
    r"\b(rm\s+-rf|rm\s+-r\s+/|mkfs|git\s+push[^\n]*--force|git\s+reset\s+--hard|"
    r"drop\s+(database|table)|truncate\s+table|:\(\)\s*\{|dd\s+if=|>\s*/dev/sd|"
    r"shutdown|reboot)\b", re.I)


def _strip_quoted(cmd):
    """去掉顶层引号段后返回命令串——让破坏性检测「只看真实命令、不看字符串参数」。

    git commit -m "rm -rf /" 里的 rm -rf 只是提交信息文案，若被当成真实命令拒绝重跑，  # audit-ignore
    就会误伤一条本可安全验证的修复。引号内的 ; | & 等（如 python -c "..."）同理是程序参数，
    经 shlex 还原后原样作为 argv 传参，argv 重跑可忠实还原。
    """
    out = []
    in_s = in_d = False
    for ch in cmd:
        if ch == "'" and not in_d:
            in_s = not in_s
            continue
        if ch == '"' and not in_s:
            in_d = not in_d
            continue
        if in_s or in_d:
            continue
        out.append(ch)
    return "".join(out)


def _looks_destructive(cmd):
    # 仅在「非引号内」出现破坏性模式时才拒绝——引号内只是被提及，不是真实要执行的命令
    return bool(_DESTRUCTIVE_RE.search(_strip_quoted(cmd)))


def _has_shell_meta(cmd):
    """扫描命令，仅在「非引号内」出现 shell 元字符时才判为真。

    引号内的 ; | & 等（如 python -c "import sys; sys.exit(0)"）属程序参数，
    经 shlex.split 后原样作为 argv 传参，argv 重跑可忠实还原，不应误拒。
    """
    in_s = in_d = False
    for ch in cmd:
        if ch == "'" and not in_d:
            in_s = not in_s
        elif ch == '"' and not in_s:
            in_d = not in_d
        elif not in_s and not in_d and ch in "|&;><`$()":
            return True
    return False


def _shlex_split(cmd):
    # posix=False：Windows 路径里的反斜杠是路径分隔符而非转义符，
    # 默认 posix 模式会把 C:\Users\... 的反斜杠吃掉导致路径损坏。
    # 但 posix=False 不会像 shell 那样剥掉整段命令外层的引号——
    # aer_wrap 用 shlex.join 产出的 "C:\...\python.exe" -c "code" 会保留
    # 内层引号，导致 -c 收到的仍是带引号的 "code" 而非 code。故这里再剥一层
    # 仅靠引号包裹的整段（Windows 路径绝不会整体被引号包住，故安全）。
    try:
        parts = shlex.split(cmd, posix=False)
    except Exception:
        return None
    if not parts:
        return None
    out = []
    for p in parts:
        if len(p) >= 2 and p[0] == p[-1] and p[0] in "\"'":
            out.append(p[1:-1])
        else:
            out.append(p)
    return out


def cmd_verify(args):
    """重跑捕获的原始命令，自动确认修复是否生效（闭环的「验证」环节）。

    aer_wrap / log --cmd 已把失败命令存进记录。修复后重跑同一命令：
      - exit 0 → 确认修复生效，自动 resolve(--success true) 并附证据（复用 resolve 全链路）；
      - 非 0 → 如实报告仍未修复，绝不标记成功。
    安全护栏：破坏性命令 / 含 shell 特性的命令默认拒绝自动重跑（需 --force）；
    真正执行前必须显式 --yes（避免「记录一下」顺带把命令又跑一遍的副作用）。
    """
    records = _read_records()
    rec = next((r for r in records if r.get("id") == args.id), None)
    if not rec:
        print(json.dumps({"ok": False, "error": f"id {args.id} not found"}, ensure_ascii=False))
        return
    cmd = (rec.get("command") or "").strip()
    if not cmd:
        print(json.dumps({
            "ok": False, "error": "该记录没有捕获到可重跑的命令（log 时未提供 --cmd）",
            "hint": "用 error_logger.py resolve --id <id> --success true --evidence '<人工证据>' 手动确认",
        }, ensure_ascii=False))
        return
    # 安全护栏：破坏性模式或含 shell 特性（管道/重定向/&& 等）默认拒绝，需 --force 覆盖
    if not args.force:
        if _looks_destructive(cmd):
            print(json.dumps({"ok": False, "error": "捕获的命令含破坏性模式，拒绝自动重跑",
                              "cmd": cmd, "hint": "确认安全请用 --force，或手动重跑后 resolve"},
                             ensure_ascii=False))
            return
        if _has_shell_meta(cmd):
            print(json.dumps({"ok": False, "error": "捕获的命令含 shell 特性（管道/重定向/&& 等），argv 重跑无法忠实还原",
                              "cmd": cmd, "hint": "确认要原样重跑请用 --force，或手动重跑后 resolve"},
                             ensure_ascii=False))
            return
    if not args.yes:
        print(json.dumps({"ok": True, "dry_run": True, "would_run": cmd,
                          "note": "未指定 --yes，仅预览。确认要重跑该命令以验证修复请加 --yes"},
                         ensure_ascii=False))
        return
    parts = _shlex_split(cmd)
    if not parts:
        print(json.dumps({"ok": False, "error": "无法用 shlex 还原命令为参数列表，请手动重跑",
                          "cmd": cmd}, ensure_ascii=False))
        return
    print("[verify] 重跑捕获命令: %s" % cmd, file=sys.stderr)
    # 忠实还原：在捕获命令时的工作目录下重跑，否则相对路径命令（./script.py、make 等）
    # 会在错误目录执行，给出误导性的「仍未修复 / 已修复」结论。
    cwd = rec.get("cwd") or None
    if cwd and not os.path.isdir(cwd):
        print(json.dumps({"ok": False, "warning": "记录中的工作目录已不存在，回退到当前目录重跑",
                          "missing_cwd": cwd}, ensure_ascii=False), file=sys.stderr)
        cwd = None
    try:
        r = subprocess.run(parts, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=args.timeout, cwd=cwd)
    except subprocess.TimeoutExpired:
        print(json.dumps({"ok": False, "error": f"重跑超时（{args.timeout}s），未确认修复", "cmd": cmd},
                         ensure_ascii=False))
        return
    except Exception as e:
        print(json.dumps({"ok": False, "error": f"重跑命令失败: {e}", "cmd": cmd}, ensure_ascii=False))
        return
    if r.stdout:
        # 重跑的诊断输出走 stderr：本命令的 JSON 摘要必须独占 stdout，否则调用方
        # json.loads(stdout) 会被命令自身的打印污染（如 python -c "print(...)" 重跑）
        # 而解析失败——这是 verify 被程序化消费时的真实低级坑。
        sys.stderr.write(r.stdout)
    if r.stderr:
        sys.stderr.write(r.stderr)
    if r.returncode == 0:
        evidence = "verify: 重跑捕获命令（%s）exit 0，确认修复生效" % cmd
        # 复用 resolve 全链路（含 KB 成功率自动回填）；以子进程方式调用，
        # 让 resolve 自己的文件锁生效，避免与 verify 的锁嵌套死锁。
        # resolve 要求 --resolution 为必填项，故一并传入。
        rr = subprocess.run(
            [sys.executable, os.path.abspath(__file__), "resolve",
             "--id", args.id, "--resolution", "verify 重跑捕获命令确认修复生效",
             "--success", "true", "--evidence", evidence],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            env=dict(os.environ))
        try:
            res = json.loads(rr.stdout or "{}")
        except Exception:
            res = {}
        print(json.dumps({"ok": True, "verified": True, "exit_code": 0,
                          "resolved": res.get("ok"), "resolution": res},
                         ensure_ascii=False, indent=2))
    else:
        print(json.dumps({"ok": True, "verified": False, "exit_code": r.returncode,
                          "note": "重跑仍失败，修复尚未生效；请勿标记成功，重新审视根因"},
                         ensure_ascii=False, indent=2))


@locked
def cmd_delete(args):
    """按 id 删除单条记录。"""
    records = _read_records()
    if not records:
        print(json.dumps({"ok": False, "error": "log file not found or empty"}, ensure_ascii=False))
        return
    found = False
    out_lines = []
    for rec in records:
        if rec.get("id") == args.id:
            found = True
            continue
        out_lines.append(json.dumps(rec, ensure_ascii=False))
    if not found:
        print(json.dumps({"ok": False, "error": f"id {args.id} not found"}, ensure_ascii=False))
        return
    # v1.7.0 护栏：删除不可逆，必须显式 --yes（或 --dry-run 预览）。
    # 与 auto_fix --yes 的安全哲学一致——靠护栏兜住，而不是靠操作者的注意力。
    if not args.yes and not args.dry_run:
        print(json.dumps({
            "ok": False,
            "error": "删除不可逆，需显式 --yes 确认（或先用 --dry-run 预览）",
            "id": args.id,
            "hint": "例如：error_logger.py delete --id <id> --yes",
        }, ensure_ascii=False, indent=2))
        return
    if args.dry_run:
        print(json.dumps({"ok": True, "dry_run": True, "would_delete": args.id, "message": "预览模式，实际未删除。"}, ensure_ascii=False))
        return
    _atomic_write_lines(error_log_path(), out_lines)
    print(json.dumps({"ok": True, "deleted": args.id, "remaining": len(out_lines)}, ensure_ascii=False))


@locked
def cmd_purge(args):
    """按条件批量删除记录。"""
    records = _read_records()
    if not records:
        print(json.dumps({"ok": False, "error": "log file not found or empty"}, ensure_ascii=False))
        return
    to_delete = []
    out_lines = []
    for rec in records:
        match = True
        if args.kind and rec.get("kind") != args.kind:
            match = False
        if args.status and rec.get("status") != args.status:
            match = False
        if args.before and not _ts_ok(rec.get("timestamp", ""), before=args.before):
            match = False
        if match:
            to_delete.append(rec.get("id"))
        else:
            out_lines.append(json.dumps(rec, ensure_ascii=False))
    # v1.7.0 护栏：批量删除范围大且不可逆，必须显式 --yes（否则只给预览）。
    if not args.yes and not args.dry_run:
        print(json.dumps({
            "ok": False,
            "error": f"批量删除 {len(to_delete)} 条且不可逆，需显式 --yes 确认（或先用 --dry-run 预览）",
            "would_delete_count": len(to_delete),
            "would_delete_ids": to_delete,
            "hint": "例如：error_logger.py purge --status resolved --yes",
        }, ensure_ascii=False, indent=2))
        return
    if args.dry_run:
        print(json.dumps({
            "ok": True, "dry_run": True,
            "would_delete_count": len(to_delete), "would_delete_ids": to_delete,
            "remaining": len(out_lines), "message": "预览模式，实际未删除。",
        }, ensure_ascii=False, indent=2))
        return
    _atomic_write_lines(error_log_path(), out_lines)
    print(json.dumps({
        "ok": True, "deleted_count": len(to_delete), "deleted_ids": to_delete,
        "remaining": len(out_lines),
    }, ensure_ascii=False, indent=2))


@locked
def cmd_archive(args):
    """把符合条件的老记录移出主日志，写入归档文件——注意：是移动，不是删除。

    存在的理由：此前只有「保留」与「purge 不可逆删除」两个极端。errors.jsonl 只增不减，
    每次 stats / query / trend 都要全量扫描；而 purge 一删就再也找不回来，
    与本技能第一铁律「记录优先」正面冲突。归档补的就是这个中间层：
    主日志瘦身，记录本身仍保存在 errors.archive.jsonl，stats 会报告其数量。

    因为数据没有丢失，这里不设 --yes 闸门（这正是它与 purge 的分界线）。
    """
    if not (args.before or args.kind or args.status):
        print(json.dumps({
            "ok": False,
            "error": "archive 必须至少指定一个过滤条件（--before / --kind / --status）",
            "hint": "例如：error_logger.py archive --before 2026-01-01（先 --dry-run 预览）",
        }, ensure_ascii=False, indent=2))
        return
    records = _read_records()
    if not records:
        print(json.dumps({"ok": False, "error": "log file not found or empty"}, ensure_ascii=False))
        return
    keep_lines, moved_lines, moved_ids = [], [], []
    for rec in records:
        move = True
        if args.before and not _ts_ok(rec.get("timestamp", ""), before=args.before):
            move = False
        if args.kind and rec.get("kind") != args.kind:
            move = False
        if args.status and rec.get("status") != args.status:
            move = False
        if move:
            moved_lines.append(json.dumps(rec, ensure_ascii=False))
            moved_ids.append(rec.get("id"))
        else:
            keep_lines.append(json.dumps(rec, ensure_ascii=False))
    if not moved_ids:
        print(json.dumps({"ok": True, "moved_count": 0, "remaining": len(keep_lines),
                          "message": "没有符合过滤条件的记录，主日志未改动。"},
                         ensure_ascii=False, indent=2))
        return
    if args.dry_run:
        print(json.dumps({
            "ok": True, "dry_run": True, "would_move_count": len(moved_ids),
            "sample_ids": moved_ids[:5], "remaining": len(keep_lines),
            "archive_path": archive_log_path(), "message": "预览模式，实际未移动。",
        }, ensure_ascii=False, indent=2))
        return
    ensure_dir()
    try:
        existing = []
        if os.path.exists(archive_log_path()):
            with open(archive_log_path(), "r", encoding="utf-8") as f:
                existing = [ln for ln in f.read().splitlines() if ln.strip()]
    except OSError as e:
        print(json.dumps({"ok": False, "error": f"读取归档文件失败，主日志未改动：{e}"},
                         ensure_ascii=False, indent=2))
        return
    # 两步写必须「全有或全无」：先归档落盘，再收缩主日志。
    # 旧实现直接在第二步调用 _atomic_write_lines(error_log_path(), ...) 且未包裹异常——
    # 一旦收缩主日志失败（磁盘满/中断），这批记录已写入归档却仍留在主日志，
    # 两处同时存在 → stats 重复计数、且「记录优先」被静默破坏（v1.9.2 修复）。
    # 故：先原子写归档；若收缩主日志失败，回滚归档到原状，保证一条记录只在一处。
    try:
        _atomic_write_lines(archive_log_path(), existing + moved_lines)
    except OSError as e:
        print(json.dumps({"ok": False, "error": f"写入归档文件失败，主日志未改动：{e}"},
                         ensure_ascii=False, indent=2))
        return
    try:
        _atomic_write_lines(error_log_path(), keep_lines)
    except OSError as e:
        # 主日志收缩失败：回滚归档到改动前的状态，避免同一批记录同时出现在两处。
        try:
            _atomic_write_lines(archive_log_path(), existing)
        except OSError:
            pass
        print(json.dumps({
            "ok": False,
            "error": f"收缩主日志失败，已回滚归档到原状：{e}",
            "rolled_back": True,
        }, ensure_ascii=False, indent=2))
        return
    print(json.dumps({
        "ok": True, "moved_count": len(moved_ids), "remaining": len(keep_lines),
        "archive_path": archive_log_path(), "archived_total": len(existing) + len(moved_lines),
        "message": "记录已移入归档且未删除；如需彻底清理请另行 purge。",
    }, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(description="错误记录器（含根因分类与反思）")
    sub = parser.add_subparsers(dest="action")

    p_log = sub.add_parser("log", help="记录一条错误")
    p_log.add_argument("--type", required=True, choices=ERROR_TYPES,
                       help="tool_error|code_error|logic_error|validation_error|other（受控枚举，见 common.ERROR_TYPES）")
    p_log.add_argument("--message", required=True, help="错误信息摘要")
    p_log.add_argument("--context", default="", help="上下文描述")
    p_log.add_argument("--root-cause", default="", choices=ROOT_CAUSES, help="根因分类")
    p_log.add_argument("--reflection", default="", help="深层反思：为什么会犯这个错")
    p_log.add_argument("--tool", default="", help="涉及的工具名")
    p_log.add_argument("--cmd", default="", help="涉及的命令/代码")
    p_log.add_argument("--cwd", default=os.getcwd(), help="命令执行时的工作目录（verify 重跑用于忠实还原相对路径命令）")
    p_log.add_argument("--task", default="", help="任务标签")
    p_log.add_argument("--project", default="", help="项目标签（用于跨项目关联与隔离）")
    p_log.add_argument("--severity", default="medium", choices=SEVERITIES, help="严重程度 critical|high|medium|low")
    p_log.add_argument("--auto-cause", action="store_true", help="自动调用 error_analyzer 预填 root_cause（未显式指定时）")

    p_fb = sub.add_parser("feedback", help="记录用户反馈/纠正/拒绝")
    p_fb.add_argument("--message", required=True, help="用户反馈内容")
    p_fb.add_argument("--context", default="", help="当时在做什么")
    p_fb.add_argument("--severity", default="medium", choices=SEVERITIES, help="严重程度 critical|high|medium|low")
    p_fb.add_argument("--project", default="", help="项目标签")
    p_fb.add_argument("--task", default="", help="任务标签")

    p_sr = sub.add_parser("self-review", help="记录主动自检发现的问题")
    p_sr.add_argument("--finding", required=True, help="自检发现的问题描述")
    p_sr.add_argument("--severity", default="medium", choices=SEVERITIES, help="严重程度 critical|high|medium|low")
    p_sr.add_argument("--root-cause", default="", choices=ROOT_CAUSES, help="根因分类")
    p_sr.add_argument("--reflection", default="", help="反思")
    p_sr.add_argument("--project", default="", help="项目标签")
    p_sr.add_argument("--task", default="", help="任务标签")

    p_query = sub.add_parser("query", help="查询记录")
    p_query.add_argument("--limit", type=int, default=20)
    p_query.add_argument("--type", default="")
    p_query.add_argument("--root-cause", default="")
    p_query.add_argument("--severity", default="", choices=SEVERITIES, help="按严重度过滤")
    p_query.add_argument("--since", default="")
    p_query.add_argument("--task", default="")
    p_query.add_argument("--project", default="")

    p_hs = sub.add_parser("hotspots", help="失败热点：按命令/工具/文件/指纹聚合")
    p_hs.add_argument("--top", type=int, default=5)

    sub.add_parser("stats", help="统计").add_argument("--since", default="")

    p_resolve = sub.add_parser("resolve", help="标记已处理")
    p_resolve.add_argument("--id", required=True)
    p_resolve.add_argument("--resolution", required=True)
    p_resolve.add_argument("--success", required=True, choices=["true", "false"], help="true|false（严格校验）")
    p_resolve.add_argument("--root-cause", default="", choices=ROOT_CAUSES)
    p_resolve.add_argument("--reflection", default="")
    p_resolve.add_argument("--evidence", default="", help="修复证据（--success true 时必填）：命令输出/测试通过/复现消失")
    p_resolve.add_argument("--kb-id", default="", help="关联的知识库条目 ID（用于追踪修复成功率）")

    p_verify = sub.add_parser("verify", help="重跑捕获命令，自动确认修复是否生效")
    p_verify.add_argument("--id", required=True)
    p_verify.add_argument("--yes", action="store_true", help="确认真正重跑捕获的命令（缺此项仅预览）")
    p_verify.add_argument("--force", action="store_true", help="覆盖破坏性/ shell 特性命令的拒绝（慎用）")
    p_verify.add_argument("--timeout", type=int, default=120, help="重跑超时秒数（默认 120）")

    p_del = sub.add_parser("delete", help="按 id 删除单条记录（需 --yes 确认）")
    p_del.add_argument("--id", required=True)
    p_del.add_argument("--dry-run", action="store_true", help="预览模式")
    p_del.add_argument("--yes", action="store_true", help="确认删除（不可逆，缺此项则只给预览不执行）")

    p_purge = sub.add_parser("purge", help="按条件批量删除（需 --yes 确认）")
    p_purge.add_argument("--kind", default="", help="error|feedback|self_review")
    p_purge.add_argument("--status", default="", help="open|resolved|unresolved")
    p_purge.add_argument("--before", default="", help="早于该时间戳的记录")
    p_purge.add_argument("--dry-run", action="store_true", help="预览模式")
    p_purge.add_argument("--yes", action="store_true", help="确认批量删除（不可逆，缺此项则只给预览不执行）")

    # archive 与 purge 的差别就是分界线：移动而非销毁，故不需要 --yes，只需 --dry-run 预览
    p_ar = sub.add_parser("archive", help="把老记录移出主日志归档（不删除，无需确认）")
    p_ar.add_argument("--before", default="", help="早于该时间戳的记录")
    p_ar.add_argument("--kind", default="", help="error|feedback|self_review")
    p_ar.add_argument("--status", default="", help="open|resolved|unresolved")
    p_ar.add_argument("--dry-run", action="store_true", help="预览模式")

    args = parser.parse_args()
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
    else:
        parser.print_help()


if __name__ == "__main__":
    try:
        main()
    except LockTimeout as _e:
        # 与 knowledge_base 一致的失败方式：给可执行的下一步，而不是抛栈
        print(json.dumps({
            "ok": False, "error": str(_e), "error_type": "lock_timeout",
            "action": "等待锁自动失效后重试；错误本身尚未被记录，请在锁恢复后重新执行同一条命令。",
        }, ensure_ascii=False, indent=2))
        raise SystemExit(2)
