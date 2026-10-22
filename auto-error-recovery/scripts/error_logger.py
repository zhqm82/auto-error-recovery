#!/usr/bin/env python3
"""
错误记录器（auto-error-recovery 1.11.2 · error_logger 模块）- 记录错误、根因、反思，
支持主动自检和用户反馈捕获。

注：本文件 docstring 中的版本号曾停留在各功能引入时的小版本（如 v0.6.0），
与包版本 1.9.10 不对应，易误导阅读者；现统一以包版本为准，历史小版本演进见 CHANGELOG.md。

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

后续新增（v1.x，现属 1.0.0）：
  - verify：重跑捕获的原始命令，自动确认修复是否生效（exit 0 → 自动 resolve 并附证据）

用法:
  python error_logger.py log --type <type> --message "<msg>" --context "<ctx>" [--root-cause <cause>] [--reflection "<text>"] [--tool <tool>] [--cmd "<cmd>"] [--task <task>] [--project <proj>] [--severity <sev>] [--auto-cause]
  python error_logger.py feedback --message "<用户反馈内容>" --context "<当时在做什么>"
  python error_logger.py self-review --finding "<自检发现的问题>" --severity <low|medium|high>
  python error_logger.py query [--limit <n>] [--type <type>] [--root-cause <cause>] [--severity <sev>] [--since <ISOdate>] [--task <task>] [--project <proj>]
  python error_logger.py stats [--since <ISOdate>]
  python error_logger.py hotspots [--top <n>]
  python error_logger.py resolve --id <id> --resolution "<desc>" --success <true|false> [--root-cause <cause>] [--reflection "<text>"] [--evidence "<证据>"] [--kb-id <kb_id>]
  python error_logger.py verify --id <id> [--timeout <sec>] [--force] [--yes]
  python error_logger.py delete --id <id> [--dry-run] [--yes]
  python error_logger.py purge [--kind <kind>] [--status <status>] [--before <ISOdate>] [--dry-run] [--yes]
  python error_logger.py archive [--before <ISOdate>] [--kind <kind>] [--status <status>] [--dry-run]  # 归档老记录，移入 errors.archive.jsonl
  python error_logger.py reclaim [--category <quarantine|scene|tmp|lock-probe|archive>]... [--dry-run] [--yes]  # 盘点/回收本工具创建却无人收尾的旁路载体
"""
import json
import os
import re
import shlex
import subprocess
import sys
from collections import Counter

from common import (
    JsonArgumentParser,   # 用法错误也守 JSON 契约（v1.9.4）
    bare_invocation,      # 裸调用的统一出口（v1.9.4）
    ensure_dir,
    sibling_module,       # 同目录兄弟脚本的懒导入出口（七处 sys.path 守卫收敛）
    now_iso,
    datetime_fromiso,
    ts_sort_key,
    age_exceeds,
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
    make_record,
    tokenize as _tokenize,   # 分词单一出口（v1.1.0 · 口径集中第 10 项）
    redact_record,
    compute_metrics,      # 效果度量单一出口（v1.5.0 · 口径集中第 11 项）
    read_records,         # 记录读取单一出口（v1.7.1）
    as_str,               # 字段级脏值归一单一出口（v1.7.3：hotspots 等入口补齐）
    nonneg_int,           # argparse type= 校验器：非负整数（v1.9.3，挡住负数与「0 被当缺省」）
    extract_file_path,    # 路径提取单一出口（v1.9.4：与 error_analyzer 共用一份判据）
    FILE_TEXT_ENCODING,   # 读数据文件的统一编码（v1.10.1 · A-2：剥 BOM）
    read_failure_note,    # 「记录读不了」的机器可读告警（v1.9.5：接入只读巡检出口）
    # 旁路载体的盘点与回收（v1.10.0 · P3-1）：reclaim 的单一出口
    data_dir,
    RECLAIM_CATEGORIES,
    RECLAIM_LOSS,
    _reclaim_tmp_grace,
    data_dir_evidence,
    remove_data_dir_evidence,
    as_bool,              # 脏布尔值归一单一出口（v1.9.9：kb_outcome 不得交给真值语义）
    # 有损解码点名（v1.8.0 · 口径集中第 12 项）：容错读入的 U+FFFD 必须能被数出来
    count_lossy_records,
    lossy_records_note,
)

# 路径一律走 common.error_log_path() / common.archive_log_path()：
# 函数式解析，不在 import 时固化（固化会让「先设环境变量还是先 import」
# 变成无人声明的隐式依赖，测试隔离曾因此只能靠行序侥幸正确）。
# 归档文件：purge 只能「全留」或「删光」，缺少中间层；长期使用时 jsonl 只增不减，
# 而不可逆删除又与「记录优先」冲突。archive 补的就是这个中间层——
# 记录仍可读（`stats` 会报告 archived_total），但不再进入每次全量扫描。


def _archived_count():
    """归档文件中的记录条数。

    返回：正常为条数；**读失败或内容不可信一律返回 -1**，让「看不到 / 不可信」变成
    可见异常而非静默报一个正常数字。

    v1.0.0 修复：原实现只 `sum(1 for ln in f if ln.strip())`——**只数非空行、完全不解析**，
    于是归档文件被写坏（半截行 / 非 JSON 文本）时仍会报出一个「看起来正常」的条数
    （实测：把归档覆盖为 'not json at all' 后仍报 archived_total=1）。
    这与本函数上方「归档量必须可见，否则记录丢失会被掩盖」的初衷部分相悖：
    数字可见了，但数字本身不再可信。
    现对**首个非空行**做一次 JSON 可解析性抽检（成本 O(1)，不随文件增长），
    不可解析即返回 -1，把「归档文件损坏」与「归档为空」区分开。
    """
    if not os.path.exists(archive_log_path()):
        return 0
    try:
        # 二进制读 + 容错解码：归档含非 UTF-8 字节时（同 errors.jsonl 的成因），
        # 文本模式会抛 UnicodeDecodeError —— 继承自 ValueError 而非 OSError，
        # 穿透下方的 `except OSError` → stats 直接崩溃。
        # 与 common.read_records 属同一缺陷类，统一采用同一读法。
        with open(archive_log_path(), "rb") as f:
            count = 0
            first_checked = False
            for ln in f.read().decode(FILE_TEXT_ENCODING, errors="replace").splitlines():
                if not ln.strip():
                    continue
                if not first_checked:
                    first_checked = True
                    # 抽检首个非空行：归档是逐行 JSON，坏文件的第一行就足以暴露问题
                    try:
                        json.loads(ln)
                    except (ValueError, TypeError):
                        return -1
                count += 1
            return count
    except OSError:
        return -1

# ROOT_CAUSES 已集中到 common.py（此处不再重复定义，避免口径漂移；
# 注意：common.ROOT_CAUSES 不含 unclassified——该值仅用于历史数据兼容，不得作为产出值）


def _write_record(record):
    ensure_dir()
    with open(error_log_path(), "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def _read_records():
    """安全读取所有记录，损坏/非对象的行跳过。

    v1.7.1：读循环收敛到 `common.read_records()`（单一出口）。
    此前本函数与 `self_review.load_errors` 各写一份读循环，只有本函数过滤了
    「合法 JSON 但非对象」的行——另一侧漏过滤，导致 self_review 的六个命令
    被一行脏数据全线击穿（上架前审计发现）。两处实现必然漂移，故收敛。
    """
    return read_records()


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
    # v1.9.10：`timestamp` 是**手工可编辑**的记录字段，必须经 as_str 归一。
    # 缺陷背景：旧写法 `(ts or "").strip()` —— 非字符串（dict/list/int/bool）时
    # `ts or ""` 得到**非空的原值**，随后 `.strip()` 抛
    # `AttributeError: 'dict' object has no attribute 'strip'`。
    # 可达路径（实测 rc=1 + 裸栈）：
    #   `archive --before ...` / `purge --before ...` / `query --since ...` /
    #   `stats --since ...` / `metrics --since ...` —— **5 个命令**。
    # 为什么 v1.9.2 的两层探针没抓到：探针从未给这些命令传时间过滤参数，
    # 于是 `if args.before and ...` 短路、`_ts_ok` 根本没被调用
    # —— **不是字段没扫，是「到达那一行的参数组合」没扫**。
    raw = as_str(ts, "").strip()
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


def _records_since(since):
    """读取全部记录并按 `--since` 过滤 —— query / stats / metrics 共用的单一出口。

    收敛理由（2026-10-13）：这段「读 + since 过滤」此前在三个命令里各写一遍；
    再增一处带 `--since` 的命令时极易只改一处（本仓库的高频缺陷类）。
    """
    records = _read_records()
    if since:
        records = [r for r in records if _ts_ok(r.get("timestamp", ""), since=since)]
    return records


# 分词已收敛到 common.tokenize（v1.1.0 · 口径集中第 10 项）：
# 本文件此前与 knowledge_base 各持一份实现（正则相同，但缓存只加在对方、None 守卫只加在本处），
# 属「同一语义两处独立实现、然后各自漂移」的缺陷类。现以 `tokenize as _tokenize` 引用单一出口。
# 行为差异说明：旧实现 `set(words) | set(chinese)`，新出口返回同样的 set；None 守卫保留。


def _similarity(a, b):
    """两个文本的 token 相似度（0~1）。"""
    ta = _tokenize(a)
    tb = _tokenize(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / max(len(ta), len(tb))


# 路径提取判据**已收进 common.extract_file_path 一份**（v1.9.4）。
# 此处只留薄委托：本文件与 error_analyzer 曾经各持一套正则，导致同一条报错
# 在 hotspots 与 analyze 里落到**不同的文件名**（「同一语义两处实现」第七次复发）。
# 判据本体、以及它为何长那样的完整说明，见 common.py 的同名区块。
# 结构锁（断言 47h）要求：这条正则**只允许出现在 common.py**。


def _extract_file(message):
    """本地文件路径提取的**薄委托**（v1.9.4）：判据本体只在 common.extract_file_path。

    保留这个名字是因为它是 hotspots 的既有入口，且断言 19e / 19h 直接调用它——
    改名会让「判据搬家」看起来像「行为变更」，而这里**语义一字未改**。
    """
    return extract_file_path(message)


# 异常名 / 错误码（用于 fingerprint 稳定聚合）—— **刻意拆成两条正则**：
#
# 缺陷背景（v1.7.3 修复）：原实现把两类模式合成一条并统一加 `re.I`：
#   r"\b([A-Z][A-Za-z]*Error|E[A-Z]{2,}|No such file|...)\b"  (re.I)
# 于是**普通英文词**被当成错误标识：
#   `[A-Z][A-Za-z]*Error` 在 re.I 下匹配 `error`；`E[A-Z]{2,}` 匹配 `echo`/`exit`/`end`。
# 实测：`"some error happened"` → 指纹 `code_error:error`，
# `"echo hello world"` → `code_error:echo`，`"exit code 1"` → `code_error:exit`。
# 后果：大量**互不相关**的错误塌缩进同一个指纹，
# hotspots.top_fingerprints 与 repeat_rate / regression_rate 失去区分力——
# 而回退分支（下面 `_tokenize` 那条）本来就是为消灭「大杂烩桶」才加的。
#
# 拆法：靠**大小写**做判据。
#   ① 异常名 / 错误码**区分大小写**：真实报错写 `ValueError` / `ENOENT`，
#      而 `error` / `echo` / `exit` 是小写普通词 —— 大小写正是可靠的分界；
#   ② 英文短语**不区分大小写**（`No such file` 也可能写成 `no such file`）。
_FP_EXC_RE = re.compile(r"\b([A-Z][A-Za-z]*Error|E[A-Z0-9]{2,})\b")
# v1.9.9：把末位的裸 `denied` 收紧为 `access (?:is )?denied`。
# 缺陷背景：裸 `denied` 是**普通英文词**，与 v1.7.3 修掉的 `error`/`echo`/`exit`
# 属同一缺陷类——实测 4 条互不相关的消息全部塌缩进同一个指纹：
#   "user denied the permission request" / "access denied for user alice" /
#   "the server denied our request to upload" / "print denied"  →  code_error:denied
# 后果同 v1.7.3：hotspots.top_fingerprints 与 repeat_rate / regression_rate
# **失去区分力**。而真正需要兜住的两条英文短语是 `Permission denied`（已在列）
# 与 `Access denied` / `Access is denied`（Windows 常见），后者正是当初加裸 `denied`
# 的动机——故收紧为带 `access` 前缀的形式，兼顾两者。
_FP_PHRASE_RE = re.compile(
    r"\b(No such file|No module named|Permission denied|access (?:is )?denied"
    r"|timed? ?out|connection refused)\b",
    re.I)


def _fingerprint(msg, etype):
    """生成稳定的错误指纹：error_type + 异常名/关键标识（小写、去空格）。

    借鉴 error-diagnostics 的 error.fingerprint 思路：同类错误（无论具体路径/参数）
    应聚合到同一指纹，用于 hotspots/report 的重复发现。
    """
    m = _FP_EXC_RE.search(msg or "") or _FP_PHRASE_RE.search(msg or "")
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
        return sibling_module("knowledge_base").consult(
            message, min_score=min_score, top=top)
    except Exception:
        # 知识库缺失/损坏不得阻塞错误记录：召回是增益，错误落盘是主线
        return None


def _find_duplicate(message, days=7, threshold=0.6):
    """在近 N 天记录中查找相似错误，返回 (重复记录, 相似度) 或 (None, 0)。

    只比对 kind == "error" 的记录：用户反馈与自检发现是**另一种信号**，
    把它们当作「重复错误」会让「重复犯错」的判定被无关文本污染。
    """
    best = None
    best_score = 0.0
    now = now_iso()
    for rec in _read_records():
        if rec.get("kind") != "error":
            continue
        ts = rec.get("timestamp", "")
        if not ts:
            continue
        # 天数比较走 common.age_exceeds：`(now - ts).days > days` 会因 .days 向下取整
        # 而把「7 天 22 小时前」也算成近 7 天（窗口实际宽到 8 天）。
        if age_exceeds(ts, now, days):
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
        no_redact=getattr(args, "no_redact", False),
    )
    # v1.10.6：结构化 argv 一并落盘（仅 aer_wrap 会提供，见 aer_wrap._record 的说明）。
    # 存在的原因是「文本往返有损」：cmd_str 由 shlex.join 生成，其 POSIX 转义
    # `'"'"'` 无法被 verify 侧的 shlex.split(posix=False) 还原，参数边界会被劈开，
    # 于是 verify 重跑的是**另一条命令**却因 exit 0 被判「已修复」。argv 是唯一无损载体。
    # 三重守卫：必须是 list、必须非空、元素必须全是 str（手工编辑的库字段可能是别的形状）。
    _argv = getattr(args, "command_argv", None)
    if isinstance(_argv, (list, tuple)) and _argv and all(isinstance(x, str) for x in _argv):
        record["command_argv"] = list(_argv)
    # 重复错误检测（近 7 天）
    dup, dup_score = _find_duplicate(args.message, days=7, threshold=0.6)
    if dup:
        # v1.10.6 修复（P1 · 直接绕过「记录优先」第一铁律）：errors.jsonl 是
        # **可手工编辑的明文**，缺 id 的脏记录真实存在（本文件多处为此加了 as_str 归一）。
        # 相似度命中这种记录时 `dup["id"]` 抛 KeyError，而崩溃发生在 `_write_record`
        # **之前** —— 实测日志行数不变：**这次错误根本没被记下来**，只在 stdout 留一张
        # 裸 traceback。落盘是这个函数的第一职责，拿不到关联 id 就当「无可关联的重复记录」。
        _dup_id = as_str(dup.get("id"), "").strip()
        if _dup_id:
            record["duplicate_of"] = _dup_id
        record["duplicate_similarity"] = round(dup_score, 3)
    # 自动归因（--auto-cause 且未显式给 root_cause 时，调 analyzer 预填，减少口径漂移）
    if args.auto_cause and not args.root_cause:
        try:
            _ea = sibling_module("error_analyzer")
            _pats = _ea.classify_error(args.message)
            if _pats:
                _ki = _ea.extract_key_info(args.message)
                _rc = _ea.infer_root_cause(_pats[0]["category"], _ki, args.message)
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
            "duplicate_of": as_str(dup.get("id"), "").strip(),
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
        no_redact=getattr(args, "no_redact", False),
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
        no_redact=getattr(args, "no_redact", False),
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
    # 负数 --limit 已由 argparse 的 `type=nonneg_int` 在**解析期**挡住（v1.9.9）：
    # rc=2 + `error_type=usage_error`，与 `--top` / `--days` / `--n` 等全部数值参数同口径。
    # 此处原先有一份手写检查，理由是「`records[:-1]` 是合法切片，会静默返回除最后一条以外
    # 的全部记录」。判据本身是对的，但**它与 argparse 是同一语义的两处实现**，于是产生了
    # 「同一参数两种非法取值、两种 rc」的分裂（见 main() 里 `--limit` 处的注释）。
    # 收敛到 argparse 一处后，这里不再需要第二份判据。
    records = _records_since(args.since)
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
    records.sort(key=_timestamp_sort_key, reverse=True)
    # v1.0.0 修复：原为 `if args.limit:`，而 `0` 是 falsy——`--limit 0` 会**跳过切片并返回
    # 全部记录**（实测 3 条记录 `--limit 0` 返回 count=3）。这与本函数上方「负数必须显式
    # 报错」的注释所防范的是同一类问题（静默给错数据比崩溃更坏）的另一半：
    # 负数已被挡住，零值仍会静默放大。改为 `is not None` 后，`--limit 0` 语义明确为
    # 「最多 0 条」= 空集；而省略 --limit 时 argparse 给默认值 20，行为不变。
    if args.limit is not None:
        records = records[: args.limit]
    # 「记录读不了」必须进 payload（v1.9.5）：只回 `count: 0` 会让调用方
    # 把「读不出来」读成「确实没有」——两者账面同形，而结论相反。
    _out = {"ok": True, "count": len(records), "records": records}
    _out.update(read_failure_note())
    print(json.dumps(_out, ensure_ascii=False, indent=2))


def cmd_stats(args):
    records = _records_since(args.since)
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
        # 字段一律经 as_str 归一（v1.7.3）。
        # 缺陷背景：错误记录是**可手工编辑**的明文 JSONL，7 个字段被直接当作 dict 键
        # （type / root_cause / kind / status / severity / task / project）。
        # 实测：任一字段为 list/dict 时抛 `TypeError: unhashable type` ——
        # 整个 stats 崩溃。这与 _report_data / _guardrail_drafts / _unresolved_alerts
        # 是**同一缺陷类**，本轮统一补齐到 CLI 入口。
        t = as_str(rec.get("type"), "unknown")
        by_type[t] = by_type.get(t, 0) + 1
        rc = as_str(rec.get("root_cause"), "unclassified")
        by_root_cause[rc] = by_root_cause.get(rc, 0) + 1
        # 口径健康度体检：区分「已知的历史遗留值」与「完全未知的野值」。
        # 前者是曾经写过的口径（如老数据的 unclassified），提示即可；
        # 后者说明有地方绕过了受控枚举在写数据，属于必须修的数据污染。
        if rc and rc not in ROOT_CAUSES:
            if rc in LEGACY_ROOT_CAUSES:
                legacy_root_causes[rc] = legacy_root_causes.get(rc, 0) + 1
            else:
                unknown_root_causes[rc] = unknown_root_causes.get(rc, 0) + 1
        k = as_str(rec.get("kind"), "error")
        by_kind[k] = by_kind.get(k, 0) + 1
        s = as_str(rec.get("status"), "open")
        by_status[s] = by_status.get(s, 0) + 1
        sev = as_str(rec.get("severity"), "")
        if sev:
            by_severity[sev] = by_severity.get(sev, 0) + 1
        tk = as_str(rec.get("task"), "")
        if tk:
            by_task[tk] = by_task.get(tk, 0) + 1
        pk = as_str(rec.get("project"), "")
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
    # 有损解码点名（v1.8.0）：容错读入把无法解码的字节落成 U+FFFD，读不崩但内容已永久丢字。
    # **干净时该方法返回空 dict，键根本不出现** —— 否则「每次都有告警」等于没有告警。
    payload.update(lossy_records_note(count_lossy_records(records)))
    payload.update(read_failure_note())
    print(json.dumps(payload, ensure_ascii=False, indent=2))

def cmd_hotspots(args):
    """失败热点：按 command / tool / 文件路径 / 指纹聚合高频出错点。"""
    records = _read_records()
    if not records:
        _empty = {"ok": True, "hotspots": {}, "message": "无记录"}
        _empty.update(read_failure_note())
        print(json.dumps(_empty, ensure_ascii=False))
        return
    cmd_c, tool_c, file_c, fp_c = Counter(), Counter(), Counter(), Counter()
    for r in records:
        if as_str(r.get("kind"), "") != "error":
            continue
        # 字段一律经 as_str 归一（v1.7.3）：错误记录是**可手工编辑**的明文文件，
        # command / tool / message / fingerprint 为 int / list 时，
        # 裸 `.strip()` 会抛 AttributeError、`_URL_RE.sub` 会抛 TypeError，
        # 整个 hotspots 崩溃。与 _report_data 走同一出口。
        c = as_str(r.get("command"), "").strip()
        if c:
            cmd_c[c] += 1
        t = as_str(r.get("tool"), "").strip()
        if t:
            tool_c[t] += 1
        fpath = _extract_file(as_str(r.get("message"), ""))
        if fpath:
            file_c[fpath] += 1
        fp = as_str(r.get("fingerprint"), "").strip()
        if fp:
            fp_c[fp] += 1
    # 显式 0 = 空集，不再被 `or` 静默替换成默认值（v1.9.3）。负数由 argparse 的
    # `type=nonneg_int` 在入口挡住（旧写法 `args.top or 5` 会让 `--top -1` 变成 `[:-1]`）。
    n = args.top
    topn = lambda c: [{"key": k, "count": v} for k, v in c.most_common(n)]
    _out = {
        "ok": True,
        "top_commands": topn(cmd_c),
        "top_tools": topn(tool_c),
        "top_files": topn(file_c),
        "top_fingerprints": topn(fp_c),
    }
    _out.update(read_failure_note())
    print(json.dumps(_out, ensure_ascii=False, indent=2))


# 效果度量的计算已收敛到 `common.compute_metrics`（单一出口，v1.5.0 · 口径集中第 11 项）：
# `error_logger metrics` 与 `self_review report` 共用同一份实现——若各算一遍，
# 迟早出现「同一个指标、两个命令给出不同数字」。
# 下方保留 `_compute_metrics` 别名，供既有自检断言（21h/21i/21j）继续读取。
_compute_metrics = compute_metrics

def cmd_metrics(args):
    """效果度量：把「不重复犯错」从口号变成可验证的数字。"""
    records = _records_since(args.since)
    data = _compute_metrics(records)
    data["ok"] = True
    data["since"] = args.since or None
    data.update(read_failure_note())
    print(json.dumps(data, ensure_ascii=False, indent=2))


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
    _kb = sibling_module("knowledge_base")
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
            # v1.9.9：`suggested_kb_ids` 是手工可编辑字段，非列表时不可迭代。
            # 缺陷背景：旧写法 `(rec.get("suggested_kb_ids") or [])` —— `123 or []` 得到 `123`，
            # 于是 `for i in 123` 抛 `TypeError: 'int' object is not iterable`。
            # 实测 `resolve`（**写路径**）在 `suggested_kb_ids: 123` 上 rc=1 + 裸栈：
            # 记录改了一半、KB 计数也没记，而调用方只看到一堆栈。
            # 与 v1.9.2 修 `tokenize` 是同一缺陷类（脏数据击穿写路径），
            # 只是入口不同——故这里按「不可迭代即视为没有建议」处理，不猜测其语义。
            _raw_sug = rec.get("suggested_kb_ids")
            if not isinstance(_raw_sug, (list, tuple)):
                _raw_sug = []
            suggested = [i for i in _raw_sug if i]
            prev_kb = rec.get("kb_adopted", "") or ""
            # v1.9.9：`kb_outcome` 必须**严格**是 bool 或 None，不得交给 truthiness。
            # 缺陷背景：它由本工具写成 `rec["kb_outcome"] = success`（真 bool），但字段
            # 手工可编辑。`_adjust_outcome` 用 `if success:` 判方向，于是脏值按真值走：
            # 实测把 `kb_outcome` 改成 `0`（假值）后，旧贡献**不回退** ——
            # 库中 success_count 停在 1 而真实应为 0 → **成功率虚高**，
            # 正是 `increment_outcome` docstring 明确要防的那件事
            # （「翻转结果时旧计数残留导致成功率虚高」）。
            # 归一（而非「一律当 None」）：`as_bool` 把 JSON 里无歧义的脏形态
            # （`"true"` / `"false"` / `"0"` / `"1"`）映射回其显然的含义，
            # 其余才回落 None。
            # ⚠️ 为什么不能简单视为 None：对照实验显示那**不比旧实现好** ——
            # 「上次为 success、脏值是真值」时不回退会让 success_count 停在原地，
            # 同样是成功率虚高。只有归一能给出正确结果（见 common.as_bool 的实测表）。
            prev_outcome = as_bool(rec.get("kb_outcome"))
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
            # 敏感信息脱敏（v1.1.0）：resolve 回写的 resolution / reflection / evidence
            # 同样经过脱敏单一出口。redact_record 幂等，对已在 make_record 阶段脱过敏的字段
            # 是空操作，故无需区分「首次写入」与「更新」。
            redact_record(rec)
            found = True
        out_lines.append(json.dumps(rec, ensure_ascii=False))
    if not found:
        print(json.dumps({"ok": False, "error": f"id {args.id} not found"}, ensure_ascii=False))
        return
    # 写盘失败（磁盘满 / 只读目录）必须返回结构化 JSON，不能把 traceback 泄到 stderr。
    # 缺陷背景（v1.7.3 修复）：本行原为裸调用，OSError 直接穿透 ——
    # 违反「失败返回结构化 JSON」；同文件的 cmd_archive 早已包裹（见其注释），
    # 三处 resolve/delete/purge 漏了（同一缺陷类）。
    try:
        _atomic_write_lines(error_log_path(), out_lines)
    except OSError as e:
        print(json.dumps({"ok": False, "error": f"写入日志失败，原文件未改动：{e}"},
                         ensure_ascii=False, indent=2))
        return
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
# v1.9.19 修复：旧写法用 \b(...)\b 整体包裹整个模式组，而 \b 只在「单词字符↔非单词字符」
# 的交界处成立。不同分支的末字符性质不同，一律套同一个尾部 \b 会让其中几个分支**永不命中**：
#   · `dd\s+if=` 以 '=' 结尾（非单词字符），后面常紧跟 '/'（也是非单词字符）
#     → '=' 与 '/' 之间**没有**词边界，`\b` 不成立 → `dd if=/dev/zero of=/dev/sda` 漏判。
#   · `>\s*/dev/sd` 以 'd'(单词字符) 结尾，若后面紧跟非单词字符才有 \b；接 'a' 时无边界。
# 实测确认：'dd if=/dev/zero of=/dev/sda' 在旧模式下 search 返回 None。
# 修法：把前导 \b 下移到各分支内部（仅加在真正以单词字符开头处），并删掉整体尾部 \b——
# 由各分支自身的结构（如 '=' / '/dev/sd'）保证匹配精度，不依赖全局词边界。
# 注意：以**完整单词**结尾的分支（mkfs/shutdown/reboot/truncate table 等）必须自带尾部 \b，
# 否则 '\breboot' 会误命中 'echo rebooted'（第一次修复即踩到此坑，由本次复读发现）。
_DESTRUCTIVE_RE = re.compile(
    # rm 递归删除：**不再枚举 `-rf` / `-r /` 两种写法**。
    # v1.10.5 修复（P0 护栏绕过）：旧写法只认「rm -rf」和「rm -r /」，于是
    # `rm -r -f /tmp/build`、`rm -fr /tmp/x`、`rm --recursive --force /` 全部漏判 →
    # verify --yes 会**真的执行**删除（实测 ALLOWED）。
    # 改为能力判定：「rm」之后任一选项里带 r（递归），即视为递归删除。
    #   rm -rf ✅  rm -r -f ✅  rm -fr ✅  rm -f -r ✅  rm -r ✅  rm -Rf ✅  rm --recursive ✅
    # 刻意**不**要求同时出现 -f：rm -r 在非交互下同样是真实删除。
    # 取舍：单横线长写法（如 rm -interactive）会被一并拦下——方向是「宁可误拒」，
    #       误拒可用 --force 放行，漏判则是不可逆删除，故接受这一点噪声。
    r"(?:\brm\b(?=[^\n]*\s-{1,2}[a-z]*r)|\bmkfs\b|"
    # git push：补单横线短写法 -f（旧写法只认 --force，`git push -f origin main` 漏判）
    r"\bgit\s+push[^\n]*?(?:--force\b|-f\b)|"
    r"\bgit\s+reset\s+--hard|"
    # git clean -fd / -xfd：同样会删未跟踪文件
    r"\bgit\s+clean\b[^\n]*?\s-[a-z]*f|"
    r"\bdrop\s+(?:database|table)\b|\btruncate\s+table\b|"
    r":\(\)\s*\{"
    # dd：补 of=（真正**写盘**的那一半；旧写法只匹配 if=，等于拦住了读、漏掉了写）
    r"|\bdd\s+(?:if|of)=|>\s*/dev/sd|"
    r"\bshutdown\b|\breboot\b|"
    # Windows / PowerShell 同族（本技能主战场是 Windows，漏掉等于没拦）
    r"\bRemove-Item\b[^\n]*-(?:Recurse|Force)\b|"
    r"\bformat\s+[a-z]:)", re.I)


# 会**把参数当 shell 脚本再解析一次**的 shell。这类命令的 `-c` 参数是命令串而非数据，
# 故「引号内是否提到 rm -rf」与「是否真的执行 rm -rf」在语义上等价——护栏必须拒绝。
# 为什么只列 shell、不列 python/node/perl：
#   `sh -c "rm -rf /x"` → argv = [sh, -c, "rm -rf /x"]，sh 会把该串当脚本执行 rm -rf ❌
#   `python -c "print(1)"` → argv = [python, -c, "print(1)"]，python 把该串当 **python 源码**，
#                             不会把其中的 'rm -rf' 当命令跑（除非代码里显式 os.system）✅
# 两者性质不同：前者引号内是「命令」，后者引号内是「源码」。既有回归护栏
# （test/run_all.py T1–T3 / T5 / T6）明确要求 python -c 允许重跑，正是基于这个区分；
# 而 `sh -c "<危险命令>"` 是真实旁路（v1.9.18 修复），必须单独拦截。
_SHELL_RE = re.compile(
    # v1.10.5 修复（P0 护栏绕过）：shell 名单**不再枚举**。
    # 旧写法 `(?:ba|z|k|c|da|fi)?sh` 只覆盖 sh/bash/zsh/ksh/csh/dash/fish，
    # 于是 `tcsh -c "rm -rf /x"`（BusyBox/BSD 常见的 tcsh、ash）整体漏判 →
    # argv 重跑会真的执行（实测 ALLOWED）。
    # 改为否定式（能力）判定：程序名以 sh 结尾即视为 shell —— tcsh/ash/dash/ksh/…
    # 全部自动覆盖，新出现的 *sh 也自动覆盖，不需要再回来加名单。
    # 取舍：像 `wish`（Tcl/Tk）这类以 sh 结尾但不是 shell 的程序会被一并拦下，
    #       方向仍是「宁可误拒」（--force 可放行）。
    # 保留原有的路径前缀分支，使本正则对 basename（"sh"）与完整路径（"/bin/sh"、"C:\\Program Files\\Git\\usr\\bin\\bash.exe"）
    # 都能命中——调用方虽已取 basename，但护栏判据不应依赖调用方守规矩。
    r"(?:^|[\\/\s])[a-z0-9_+.\-]*sh(?:\.exe)?$|"
    # 非 *sh 家族的 shell：cmd 是 Windows 批处理；powershell/pwsh 是 PowerShell
    # （pwsh 也能被上面的 *sh 分支命中，此处显式列出只为可读性）
    r"(?:^|[\\/\s])(?:cmd|powershell)(?:\.exe)?$",
    re.I)

# shell 的「内联脚本」开关：-c / /c / /k / -Command / PowerShell 的编码命令开关。
# 仅在 shell 命令上生效；python/node 的 -c 不在此列（那是源码而非命令）。
#
# v1.10.5 修复（P0 护栏绕过）：旧写法 `^(?:-c|-command|/c|/k)$` 要求**全等**，
# 于是三个真实旁路全部漏判（实测均 ALLOWED）：
#   1. `sh -lc "rm -rf /x"` —— 组合短选项（login+c），`-lc` ≠ `-c`
#      （这正是 v1.9.18 修 `sh -c` 时漏掉的同族形态：修一次漏一类）
#   2. `powershell -EncodedCommand <base64>` —— 载荷对去引号与元字符两层护栏**完全不透明**
#   3. `powershell -enc` / `-ec` / `-e` —— 上者的缩写形式
# 修法：从「全等」改为「前缀/形状」判定。
# 取舍：`-e[a-z]*` 会连 `sh -e script.sh`（errexit，非内联脚本）一并拦下；
#       方向是「宁可误拒」，--force 可放行；漏判则是任意脚本被执行，不可接受。
_SHELL_INLINE_FLAG_RE = re.compile(
    r"^(?:-[a-z]*c|-command|-e[a-z]*|/c|/k)$", re.I)

# 会**把参数当命令/语句再执行一次**的数据库客户端（v1.9.19 新增）。
# 与 sh -c 同性质：`mysql -e "drop database prod"` 的引号内是 **SQL 语句**，
# 会被数据库引擎真的执行——不是「被提及的文案」，也不能当「数据」放行。
# 判据与 shell 一致：客户端名 + 内联执行开关同时成立才拦。
#   mysql/mariadb: -e / --execute    psql: -c / --command
#   sqlite3:      直接把 SQL 作为位置参数（无开关），故另行处理（见 _sql_inline_exec_reason）
_DB_CLIENT_RE = re.compile(r"^(?:mysql|mariadb|psql|sqlite3)(?:\.exe)?$", re.I)
_DB_INLINE_FLAG_RE = re.compile(r"^(?:-e|--execute|-c|--command)$", re.I)

# sqlite3 无内联开关：其语法是 `sqlite3 [OPTIONS] FILENAME [SQL...]`，
# 第 2 个及之后的位置参数会被拼成 SQL 直接交给引擎执行（与 mysql -e 同性质）。
# 判据：程序名为 sqlite3 且「非选项位置参数」**至少 3 个**（程序名 + FILENAME + 至少 1 段 SQL）。
# 注意是 3 而非 2——程序名本身也是一个位置参数。此处曾误写「至少 2 个」，
# 若照此实现会把 `sqlite3 mydb.db`（仅进入交互式会话、无 SQL）也误拒，故实现为 `>= 3`
# （见下方 _sql_inline_exec_reason 的 `len(positional) < 3`，与本注释保持一致）。
_SQLITE_RE = re.compile(r"^sqlite3(?:\.exe)?$", re.I)

# 只做「转发」的前缀程序：真正的程序名在它们**之后**。
# 护栏判据必须穿透这一层，否则 `sudo <危险命令>` 会让整条判据失效
# ——v1.10.5 实测：sudo sqlite3 db "drop table t" 在剥离前 prog 取到 "sudo" 而漏判。
# 收窄为「已知的转发器」而非泛化的「第一个非选项参数」：
# `env FOO=bar cmd` 里 FOO=bar 是环境变量赋值而非程序名，若一并跳过会把 FOO=bar
# 误当程序名；宁可漏这一种，也不要把「非选项参数」一律丢弃（会误放过 `myprog -flag rm -r`）。
_WRAPPER_PROGS = frozenset({
    "sudo", "doas", "env", "command", "nohup", "setsid",
    "stdbuf", "nice", "ionice", "time", "timeout", "xargs",
})


def _tokens(cmd):
    """拆出参数列表用于判据；拆不出来时返回 None（调用方按保守方向处理）。

    ⚠️ 与 `_shlex_split` 的分工（L-4，刻意保留两套，勿合并）：
      · 本函数用于**护栏判据**：不剥外层引号。判据必须看见「引号内是被执行的命令」
        ——`sh -c "rm -rf /x"` 的引号内容正是真正会被执行的命令，剥掉就判不出来。
      · `_shlex_split` 用于**实际执行**：剥一层首尾引号，否则 `-c` 的参数会连外层引号
        一起传给解释器，代码被当成字符串、RC 变成 0（验证逻辑因此被「假绿」骗过）。
    两者用途不同、剥引号规则也不同，强行统一会削弱护栏。
    合并前必须回归 T8 / T15 / T16 等全部护栏断言。
    """
    try:
        return shlex.split(cmd, posix=False)
    except Exception:
        return None


def _shell_reexec_reason(cmd):
    """命令是否为「内联执行」形态——引号内内容会被某个解释器**真的执行**。

    覆盖两类（v1.9.19 扩充第二类）：
      1. shell 内联脚本：sh -c / bash -c / cmd /c / powershell -Command …
      2. 数据库客户端内联语句：mysql -e / psql -c …（SQL 由引擎执行）
    两者共有的性质是「引号内是命令/语句，不是数据」——护栏与执行必须用同一套事实。

    v1.9.18 修复的真实旁路：旧实现在 _strip_quoted（去掉引号内容）的结果上匹配破坏性
    模式，于是 `sh -c "rm -rf /x"` 只看得到 'sh -c '，判定安全并允许 argv 重跑；
    而 subprocess.run(['sh','-c','rm -rf /x']) 会**真的执行 rm -rf**。
    护栏与执行因此用了两套事实——护栏看「去引号后的文本」，执行看「引号里的脚本」。

    v1.9.19 补的同类旁路：`mysql -e "drop database prod"` 同样被去引号削成 'mysql -e '，
    而引擎会真的执行 drop database。说明「会内联执行的分析」不止 shell 一种——
    凡「客户端名 + 内联开关」的组合，引号内都是命令而非文案。

    `_strip_quoted` 本身是合理设计（T6：git commit -m "rm -rf /" 里的 rm -rf 只是文案，
    不该拒绝重跑），但它不能用在「内联执行」上：那种情况下引号内**不是文案而是命令**。
    """
    parts = _tokens(cmd)
    if not parts:
        return ""
    # 去掉可能的 sudo/env 前缀后取真正的程序名，否则 'sudo sh -c ...' 会漏判
    progs = [os.path.basename(p.strip("\"'")).lower() for p in parts
             if not p.strip("\"'").startswith("-")]
    if not progs:
        return ""
    has_shell = any(_SHELL_RE.search(g) for g in progs)
    has_db = any(_DB_CLIENT_RE.match(g) for g in progs)
    has_inline = any(_SHELL_INLINE_FLAG_RE.match(p.strip("\"'")) for p in parts)
    has_db_inline = any(_DB_INLINE_FLAG_RE.match(p.strip("\"'")) for p in parts)
    # 两个条件须**同时**成立：光有 shell（`sh script.sh`）是普通调用；
    # 光有 -c 也不是 shell 脚本（可能是 grep -c）。只有组合才再次解释参数。
    if has_shell and has_inline:
        return ("捕获的命令是 shell 内联脚本（如 sh -c / bash -c / cmd /c），"
                "引号内内容会被 shell 再次解析执行，argv 重跑无法安全判定")
    if has_db and has_db_inline:
        return ("捕获的命令是数据库客户端内联语句（如 mysql -e / psql -c），"
                "引号内 SQL 会被引擎真的执行，argv 重跑无法安全判定")
    sqlite_reason = _sql_inline_exec_reason(parts)
    if sqlite_reason:
        return sqlite_reason
    return ""


def _sql_inline_exec_reason(parts):
    """sqlite3 把 FILENAME 之后的位置参数当 SQL 执行——同 mysql -e 的旁路（v1.9.19 新增）。

    sqlite3 的语法是 `sqlite3 [OPTIONS] FILENAME [SQL...]`：没有 -e/-c 开关，
    但 FILENAME 之后的位置参数会被拼成一条 SQL 交给引擎执行。
    因此判据不是「客户端名 + 开关」，而是「客户端名 + FILENAME 之后还有位置参数」：
      `sqlite3 db.sqlite "drop table t"` → 位置参数 [sqlite3, db.sqlite, drop table t]
        → FILENAME 之后仍有 SQL → 引擎会真的执行 drop table ❌
      `sqlite3 mydb.db`                 → 位置参数只有 [sqlite3, mydb.db]，进入交互式会话 ✅
    实现：先取全部「非选项前缀」的位置参数，再要求「第 1 个是 sqlite3」且「总数 ≥ 3」
    （即 程序名 + FILENAME + 至少 1 段 SQL）。注意 parts 来自 shlex.split(posix=False)，
    会保留引号，故按 strip 去引号后再判前缀。
    选项带独立取值（如 -cmd ".tables"）会被计入位置参数，从而让判据更保守（宁可拒绝），
    不会造成漏判——可接受。
    """
    positional = [p for p in parts if not p.strip("\"'").startswith("-")]
    # v1.10.5 修复（P0 护栏绕过）：先剥掉 sudo/env 等**包装前缀**再取真正的程序名。
    # 旧实现直接取 positional[0]，于是 `sudo sqlite3 db.sqlite "drop table t"`
    # 的 positional[0] 是 "sudo" 而非 "sqlite3" → 判据直接返回 "" → 放行
    # → argv 重跑真的执行 DROP TABLE（实测 ALLOWED）。
    # 注意这与 _shell_reexec_reason:906 的既有做法（「去掉可能的 sudo/env 前缀」）
    # 是**同一套事实却写了两遍**，shell 路径做了前缀剥离、sqlite3 路径没做 —— 自相矛盾。
    # 此处按同一口径剥离；两边仍各自实现，但口径已对齐（彻底收敛见后续重构）。
    _idx = 0
    while _idx < len(positional):
        _base = os.path.basename(positional[_idx].strip("\"'")).lower()
        _base = _base[:-4] if _base.endswith(".exe") else _base
        if _base in _WRAPPER_PROGS:
            _idx += 1
            continue
        break
    positional = positional[_idx:]
    if len(positional) < 3:
        return ""  # 只有程序名（或程序名+FILENAME），无内联 SQL
    prog = os.path.basename(positional[0].strip("\"'")).lower()
    if not _SQLITE_RE.match(prog):
        return ""
    # FILENAME 之后仍有内容 → 该内容会被当 SQL 执行
    return ("捕获的命令是 sqlite3 内联 SQL（FILENAME 之后的位置参数会被引擎执行），"
            "argv 重跑无法安全判定")


def _verify_guard_reasons(cmd):
    """返回「不应自动重跑」的理由列表；空列表 = 允许重跑。

    **四类判据**，任一命中即拒绝（设计意图见 test/run_all.py，护栏相关断言已覆盖到 T16）：
      1. 破坏性模式：在**去引号后的文本**上匹配——`rm -rf /` 拒、`git commit -m "...rm -rf..."` 放。
      2. shell 内联脚本（sh -c / bash -c / cmd /c ...）：引号内是**命令**而非文案，一律拒。
         （补的就是「第 1 层因去引号而看不见引号内真命令」这个旁路。）
      3. 数据库客户端内联语句：mysql -e / psql -c（引号内 SQL 由引擎执行）
         以及 sqlite3 的 FILENAME 之后位置参数 SQL——同属「引号/参数会被再次解释执行」。
      4. 顶层 shell 元字符（非引号内的 | & ; > < ` $ ( )）：argv 重跑无法忠实还原，拒。

    为什么第 1 层保留「去引号」语义：T6 明确要求「引号内的 rm -rf 只是被提及（如提交信息）
    不应拒绝重跑」。第 2/3 层正是为堵住它带来的旁路而存在——互补，缺一不可。
    """
    reasons = []
    if _looks_destructive(cmd):
        reasons.append("捕获的命令含破坏性模式")
    shell_reason = _shell_reexec_reason(cmd)
    if shell_reason:
        reasons.append(shell_reason)
    if _has_shell_meta(cmd):
        reasons.append("捕获的命令含 shell 特性（管道/重定向/&& 等），argv 重跑无法忠实还原")
    return reasons


def _looks_destructive(cmd):
    """是否含破坏性模式（在去引号后的文本上判定——引号内只是被提及，不是真实命令）。

    与 _shell_reexec_reason 配合：前者查「真实命令文本」，后者查「引号内是否被当命令执行」。
    单用本函数会被 sh -c 旁路；单去引号的反面（在完整串上匹配）会误伤 commit 文案。
    """
    return bool(_DESTRUCTIVE_RE.search(_strip_quoted(cmd)))


def _strip_quoted(cmd):
    """去掉顶层引号段后返回命令串——让破坏性检测「只看真实命令、不看字符串参数」。

    git commit -m "rm -rf /" 里的 rm -rf 只是提交信息文案，若被当成真实命令拒绝重跑，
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
    安全护栏：破坏性命令 / 把引号内当代码执行的命令 / 含 shell 特性的命令，
    默认一律拒绝自动重跑（需 --force）；真正执行前必须显式 --yes
    （避免「记录一下」顺带把命令又跑一遍的副作用）。
    """
    records = _read_records()
    rec = next((r for r in records if r.get("id") == args.id), None)
    if not rec:
        print(json.dumps({"ok": False, "error": f"id {args.id} not found"}, ensure_ascii=False))
        return
    # 字段一律经 as_str 归一（v1.9.2）：`command` 是手工可编辑的库字段，可能是数值/列表，
    # 而裸 `(rec.get("command") or "").strip()` 对非字符串抛
    # `AttributeError: 'int' object has no attribute 'strip'` ——
    # 实测（CLI 层逐字段矩阵探针）`verify` 在 `command=123` / `command=["dirty"]` 上直接崩。
    # 与 hotspots / stats 走同一归一出口，避免「同一缺陷类在别处漏网」。
    cmd = as_str(rec.get("command"), "").strip()
    if not cmd:
        print(json.dumps({
            "ok": False, "error": "该记录没有捕获到可重跑的命令（log 时未提供 --cmd）",
            "hint": "用 error_logger.py resolve --id <id> --success true --evidence '<人工证据>' 手动确认",
        }, ensure_ascii=False))
        return
    # 安全护栏：判据与执行事实同源（详见 _verify_guard_reasons 的说明）。
    # 旧实现先去掉引号内容再匹配破坏性模式，使 `sh -c "rm -rf /x"` 成为结构性旁路。
    if not args.force:
        guard_reasons = _verify_guard_reasons(cmd)
        if guard_reasons:
            print(json.dumps({
                "ok": False,
                "error": "拒绝自动重跑：" + "；".join(guard_reasons),
                "cmd": cmd,
                "reasons": guard_reasons,
                "hint": "确认安全请用 --force，或手动重跑后用 resolve 附人工证据",
            }, ensure_ascii=False, indent=2))
            return
    if not args.yes:
        print(json.dumps({"ok": True, "dry_run": True, "would_run": cmd,
                          "note": "未指定 --yes，仅预览。确认要重跑该命令以验证修复请加 --yes"},
                         ensure_ascii=False))
        return
    # v1.10.6：argv 优先，文本往返只作**兜底**。
    # 旧实现只用 `_shlex_split(cmd)` 还原 argv，而 cmd_str 由 aer_wrap 的 shlex.join 生成
    # （POSIX 转义 `'"'"'`），posix=False 的 split 不认识该转义 → 参数边界被劈开。
    # 实测 `-- echo "it's"` 还原成 ['echo', 'it', "'", 's']，verify 执行了另一条命令，
    # exit 0 后又自动 resolve —— **由往返损失造出的假成功**。
    # 有结构化 argv 时直接用它（无损）；老记录没有该字段时回退文本解析（保持向后兼容）。
    parts = None
    argv_src = None
    _argv = rec.get("command_argv")
    if isinstance(_argv, (list, tuple)) and _argv and all(isinstance(x, str) for x in _argv):
        parts = list(_argv)
        argv_src = "command_argv"
    if not parts:
        parts = _shlex_split(cmd)
        argv_src = "command_text"
    if not parts:
        print(json.dumps({"ok": False, "error": "无法用 shlex 还原命令为参数列表，请手动重跑",
                          "cmd": cmd}, ensure_ascii=False))
        return
    # argv_source 随诊断行一并打出：出现「重跑结果与预期不符」时，
    # 第一眼就能分辨是走了无损的 command_argv 还是文本往返兜底。
    print("[verify] 重跑捕获命令: %s（argv 来源：%s）" % (cmd, argv_src), file=sys.stderr)
    # 忠实还原：在捕获命令时的工作目录下重跑，否则相对路径命令（./script.py、make 等）
    # 会在错误目录执行，给出误导性的「仍未修复 / 已修复」结论。
    # v1.9.9：`cwd` 是手工可编辑字段，必须经 as_str 归一。
    # 缺陷背景：v1.9.2 修好了同一函数里的 `command` 字段（`as_str(...).strip()`），
    # 却**漏掉了紧邻的兄弟字段 `cwd`** —— `os.path.isdir` 只捕获
    # `(OSError, ValueError)`，**不捕获 TypeError**，于是 `cwd: ["a"]` / `cwd: {"k":1}`
    # 直接抛 `TypeError: _path_isdir: path should be string, bytes, os.PathLike or integer`
    # → rc=1 + 裸栈，违反「stdout 恒为带 ok 的 JSON」契约。
    # **又一次「只修一个入口」**：同一个读路径、同一类脏数据，修了一个字段忘了另一个。
    # 字段完整性由断言 54a（逐字段点亮）盯着，其字段表**从 make_record 源码推导**，
    # 不再手抄——手抄的那张表曾漏掉 9 个字段，正是本条与下一条得以存活的原因。
    cwd = as_str(rec.get("cwd"), "") or None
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
        # v1.10.6 修复（P1 · 顶层 ok 与内层 resolved 自相矛盾 + stderr 被吞）：
        # 旧实现无论 resolve 成败，顶层一律打 "ok": true，且 rr.stderr 被 capture_output
        # 吞掉后**从不输出**。后果：resolve 因锁超时/参数错误崩溃时，调用方按 ok 判定
        # 认为「修复已确认并落库」，而记录其实仍是 open —— 一个**假的成功结论**。
        # 两种失败（业务失败 ok:false / 裸异常 rc≠0）的可观测性必须一致：
        # 都把 ok 置 False、都把 stderr 原样转发到本命令的 stderr。
        _resolved_ok = res.get("ok") is True
        _fail = []
        if rr.returncode != 0:
            _fail.append("resolve 子进程退出码 %d（非 0）" % rr.returncode)
        if not _resolved_ok:
            _fail.append("resolve 未确认落库（ok=%r）" % (res.get("ok"),))
        if _fail:
            if rr.stderr:
                sys.stderr.write(rr.stderr)
            print(json.dumps({
                "ok": False,
                # verified 仍为 True：命令**确实** exit 0 了，这是两个正交的事实，
                # 复用同一个 ok 会让「重跑成功但未落库」被读成「已修复已入库」。
                "verified": True,
                "exit_code": 0,
                "resolved": False,
                "error": "重跑已 exit 0，但自动 resolve 失败：%s；记录可能仍是 open，"
                         "请用 resolve 手动确认。" % "；".join(_fail),
                "resolve_stderr": (rr.stderr or "")[-2000:],
                "resolution": res,
            }, ensure_ascii=False, indent=2))
            return
        print(json.dumps({"ok": True, "verified": True, "exit_code": 0,
                          "resolved": True, "resolution": res},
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
    try:
        _atomic_write_lines(error_log_path(), out_lines)
    except OSError as e:
        print(json.dumps({"ok": False, "error": f"写入日志失败，原文件未改动：{e}"},
                         ensure_ascii=False, indent=2))
        return
    print(json.dumps({"ok": True, "deleted": args.id, "remaining": len(out_lines)}, ensure_ascii=False))


@locked
def cmd_purge(args):
    """按条件批量删除记录。"""
    # 与 `archive` 对齐的护栏（v1.7.3 修复）：**必须**给出过滤条件。
    # 缺陷背景：archive 强制「至少一个过滤条件」，purge 却没有 ——
    # 两个破坏性命令的护栏不对称，而 purge 是**不可逆**的那一个：
    # `purge --yes` 不带任何参数即清空整份日志，一个漏写参数就会造成全量丢失。
    # 确要清空全部记录请**显式**加 --all（把危险动作写成显式意图，而不是靠省略参数达成）。
    if not (args.before or args.kind or args.status):
        if not getattr(args, "all", False):
            print(json.dumps({
                "ok": False,
                "error": "purge 必须至少指定一个过滤条件（--before / --kind / --status）；"
                         "确要清空全部记录请显式加 --all",
                "hint": "例如：error_logger.py purge --status resolved --yes（先 --dry-run 预览）",
            }, ensure_ascii=False, indent=2))
            return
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
    try:
        _atomic_write_lines(error_log_path(), out_lines)
    except OSError as e:
        print(json.dumps({"ok": False, "error": f"写入日志失败，原文件未改动：{e}"},
                         ensure_ascii=False, indent=2))
        return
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
            with open(archive_log_path(), "rb") as f:
                # 同上：容错解码，避免非 UTF-8 字节让 archive 崩在「读旧归档」这一步
                existing = [ln for ln in
                            f.read().decode(FILE_TEXT_ENCODING, errors="replace").splitlines()
                            if ln.strip()]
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
        #
        # ⚠️ 回滚**自己也会失败**，而账面必须说实话（v1.9.4 修复；由下游分支第十七轮的
        # F7 指出，并在本仓库复现）。旧实现把回滚包在 `except OSError: pass` 里，
        # 然后**无条件**打印 `"rolled_back": True` —— 实测（mock 让回滚那次也失败）：
        # 载荷照样说「已回滚归档到原状」，而磁盘上归档仍是改动后的态。
        # 用户按这份账面走下一步（例如以为可以安全重试）就是**二次损坏**。
        # 故：成功才报 True；失败必须带 `rollback_error` 并给出可执行的下一步。
        rollback_error = ""
        try:
            _atomic_write_lines(archive_log_path(), existing)
        except OSError as _rb:
            rollback_error = "%s: %s" % (type(_rb).__name__, _rb)
        payload = {"ok": False, "rolled_back": not rollback_error}
        if rollback_error:
            payload["error"] = f"收缩主日志失败，且回滚归档也失败：{e}"
            payload["rollback_error"] = rollback_error
            payload["rollback_hint"] = (
                "归档文件当前处于**不一致态**（同一批记录可能同时存在于主日志与归档）。"
                "请先确认磁盘空间/权限，再手工核对 %s 与主日志，切勿直接重试 archive。"
                % archive_log_path())
        else:
            payload["error"] = f"收缩主日志失败，已回滚归档到原状：{e}"
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    print(json.dumps({
        "ok": True, "moved_count": len(moved_ids), "remaining": len(keep_lines),
        "archive_path": archive_log_path(),
        # v1.9.9：`archived_total` 必须与 `stats` **同一出口**（`_archived_count`）。
        # 旧写法是 `len(existing) + len(moved_lines)` —— 原始行数，**把坏行也算成有效记录**，
        # 且永不为 -1。实测同一份磁盘状态：
        #   · `archive` 报 3（1 行坏内容 + 2 条刚移动）
        #   · `stats`   报 -1（首行不可解析 → 「不可信」哨兵）
        # 同一个键、同一份事实、两个答案 —— 正是本仓库反复复发的
        # 「同一语义两处实现」。`_archived_count` 的存在理由本就是「归档量必须可信」，
        # 故此处改为复用同一出口（写完后重读，代价 O(文件) 可接受）。
        "archived_total": _archived_count(),
        "message": "记录已移入归档且未删除；如需彻底清理请另行 purge。",
    }, ensure_ascii=False, indent=2))


def cmd_reclaim(args):
    """回收「只有本工具会创建、却没有任何命令会删」的磁盘残留（v1.10.0 · P3-1）。

    为什么必须有这条命令：本工具会写下坏行留证 `*.corrupt-lines`、整文件损坏现场
    `*.corrupt`、原子写半截产物 `*.tmp`、写锁探测孤儿 `.aer.lock.probe-*`，
    以及只增不减的归档 `errors.archive.jsonl` —— **全部只创建、无回收**。
    而 `purge` / `delete` / `archive` 都只动主文件：使用者按 `SKILL.md` 的补救通道
    处置完之后，读侧报警归零、`ok:true` 照发，而那段**原文**逐字留在这些文件里
    ——「已处置」成了文档性假象。**谁创建的东西谁负责收尾。**

    三条闸门，一条都不能少（与 `purge` 的「必须带过滤条件」同一哲学）：
      ① **默认只盘点**：不带 `--category` 时一个文件都不动；
      ② 删除必须 `--yes` **且**点名类别 —— 一次误操作同时抹掉证据 + 归档，
         是没有人能在事后追认的动作；
      ③ 载荷里**只有文件名与字节数，永不读内容**。这些载体存在的全部理由就是
         「原文证据」，把内容打印出去等于新开一条外流面，与本技能历轮收紧回显的
         全部结论相反。故载荷带 `content_printed: false`（断言 56f 钉住）。

    ⚠️ **`.aer.lock` 绝不列入**（活锁：删它会破坏互斥 → 并发写静默丢记录 →
    直接违反第一铁律）。命名范围闸把它排除在外，由断言 56e 逐项点亮。
    """
    # v1.10.9 修复（重复给 --category 时**前值被静默丢弃**）：
    # 旧用 `nargs="+"`（store 动作），argparse 对同一 dest 重复给 flag 是**后值覆盖前值**：
    #   reclaim --category quarantine --category tmp --dry-run
    #   → 实测 categories == ['tmp']，quarantine 整类被静默丢掉。
    # 方向上是安全的（删得比用户想的少），但**账面与用户意图不符且零告警**——
    # 用户会以为两类都清过了。而本命令的文档串与 help 都写着「可写多个」。
    # 改 `append` 后每次给 flag 各得一个列表（因 nargs="+" 是「列表的列表」），此处摊平并**保序去重**。
    _cats = []
    for _grp in (args.category or []):
        for _c in (_grp if isinstance(_grp, list) else [_grp]):
            if _c not in _cats:
                _cats.append(_c)
    wanted = list(_cats)
    # `--yes` 但不说删哪些：**故意拒绝** —— 默认值不该决定一次不可逆操作的删除范围。
    if args.yes and not wanted:
        print(json.dumps({
            "ok": False, "error_type": "usage_error",
            "error": "回收不可逆，--yes 必须与至少一个 --category 同时给出",
            "valid_categories": list(RECLAIM_CATEGORIES),
            "hint": "先跑 error_logger.py reclaim（只盘点），再决定要收哪一类。",
        }, ensure_ascii=False, indent=2))
        return
    inv = data_dir_evidence()
    payload = {
        "ok": True, "action": "reclaim", "data_dir": data_dir(),
        "count": inv["count"], "bytes": inv["bytes"],
        "by_category": inv["by_category"], "items": inv["items"],
        # 显式声明「没有打印任何内容」：本命令的载荷只有文件名与字节数。
        "content_printed": False,
        "note": "清单只有文件名与字节数：这些载体的内容就是原文证据，本命令永不把它打印出来。",
    }
    if inv["deferred_count"]:
        # 「没进清单」也要点名：否则一次 0 条的盘点会让使用者以为残留已清空。
        payload["deferred"] = inv["deferred"]
        payload["deferred_note"] = (
            "以下 %d 项在回收范围内、但**判定为还很新**（`*.tmp` 可能是并发写入的中间态），"
            "故未列入清单、也不会被删除。宽限期 %.0fs，可经 "
            "`AER_RECLAIM_TMP_GRACE_SECONDS` 覆盖。" % (inv["deferred_count"], _reclaim_tmp_grace()))
    if inv["unreadable"]:
        # 同一条哲学的另一半：「没读到」不是「没有残留」。
        payload["unreadable"] = inv["unreadable"]
        payload["unreadable_note"] = (
            "以下 %d 项这次**读不到**（非普通文件或 stat 失败），故未列入清单、也不会被删除；"
            "`count=%d` 只表示「读到的范围内没有残留」，**不表示数据目录已经清空**。"
            % (len(inv["unreadable"]), inv["count"]))
    if not wanted:
        payload["removed"] = []
        payload["hint"] = ("未删除任何文件。确认要收哪一类后加 --category（可重复）与 --yes，"
                           "例如 reclaim --category quarantine tmp --yes。")
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    will = [it["name"] for it in inv["items"] if it["category"] in set(wanted)]
    payload["categories"] = wanted
    # 每类删掉什么、后果是什么，必须在删**之前**说清。
    payload["warnings"] = {c: RECLAIM_LOSS[c] for c in wanted}
    if not args.yes or args.dry_run:
        payload["preview"] = True
        payload["will_remove"] = will
        payload["will_remove_bytes"] = sum(it["bytes"] for it in inv["items"]
                                           if it["name"] in set(will))
        payload["removed"] = []
        payload["action_note"] = ("预览：未删除任何文件。" +
                                  ("--dry-run 一律不落盘。" if args.dry_run else
                                   "加 --yes 才真的回收。"))
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    removed, failed, freed = remove_data_dir_evidence(wanted)
    payload["preview"] = False
    payload["removed"] = removed
    payload["failed"] = failed
    payload["bytes_freed"] = freed
    if failed:
        # 删不掉就点名 —— 本轮的整条纪律就是「回收面不能靠 ignore 假装成功」。
        payload["failed_hint"] = ("以上文件删除失败（多半被占用或只读），**仍留在磁盘上**；"
                                  "命令不因此报错，但它们还在。")
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def main():
    parser = JsonArgumentParser(description="错误记录器（含根因分类与反思）")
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
    p_log.add_argument("--no-redact", action="store_true",
                       help="跳过敏感信息脱敏（默认脱敏；跳过会在记录上标 redact_skipped）")

    p_fb = sub.add_parser("feedback", help="记录用户反馈/纠正/拒绝")
    p_fb.add_argument("--message", required=True, help="用户反馈内容")
    p_fb.add_argument("--context", default="", help="当时在做什么")
    p_fb.add_argument("--severity", default="medium", choices=SEVERITIES, help="严重程度 critical|high|medium|low")
    p_fb.add_argument("--project", default="", help="项目标签")
    p_fb.add_argument("--task", default="", help="任务标签")
    p_fb.add_argument("--no-redact", action="store_true", help="跳过敏感信息脱敏（会标 redact_skipped）")

    p_sr = sub.add_parser("self-review", help="记录主动自检发现的问题")
    p_sr.add_argument("--finding", required=True, help="自检发现的问题描述")
    p_sr.add_argument("--severity", default="medium", choices=SEVERITIES, help="严重程度 critical|high|medium|low")
    p_sr.add_argument("--root-cause", default="", choices=ROOT_CAUSES, help="根因分类")
    p_sr.add_argument("--reflection", default="", help="反思")
    p_sr.add_argument("--project", default="", help="项目标签")
    p_sr.add_argument("--task", default="", help="任务标签")
    p_sr.add_argument("--no-redact", action="store_true", help="跳过敏感信息脱敏（会标 redact_skipped）")

    p_query = sub.add_parser("query", help="查询记录")
    # v1.9.9：改 `nonneg_int`。旧写法 `type=int` 放行负数，再由 `cmd_query` 手写一段
    # 检查兜住——于是**同一个参数**的两种非法取值给出**两种出口**：
    #   `--limit abc` → argparse（rc=2 + error_type=usage_error）
    #   `--limit -1`  → 手写检查（rc=0 + **无 error_type**）
    # 按 rc 判成败的调用方会把「参数被拒」读成「成功」。这正是 v1.9.4 收敛
    # 「stdout 恒为带 ok 的 JSON」时**没做完的另一半**（只统一了 stdout 形态，没统一 rc）。
    # `nonneg_int` 的 docstring 本就以 `--limit` 为「判据对但没推广」的先例，
    # 本轮把它推广到这里——负数在解析期即被挡住，手写检查随之删除。
    p_query.add_argument("--limit", type=nonneg_int, default=20)
    p_query.add_argument("--type", default="")
    p_query.add_argument("--root-cause", default="")
    p_query.add_argument("--severity", default="", choices=SEVERITIES, help="按严重度过滤")
    p_query.add_argument("--since", default="")
    p_query.add_argument("--task", default="")
    p_query.add_argument("--project", default="")

    p_hs = sub.add_parser("hotspots", help="失败热点：按命令/工具/文件/指纹聚合")
    p_hs.add_argument("--top", type=nonneg_int, default=5)

    sub.add_parser("stats", help="统计").add_argument("--since", default="")

    p_mt = sub.add_parser("metrics",
                          help="效果度量：复发率/假修复率/MTTR/解决率/知识库杠杆/未解决加权")
    p_mt.add_argument("--since", default="", help="只统计该时刻之后的记录（ISO，缺省=全部）")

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
    # v1.9.9：改 `nonneg_int`。旧写法放行 `--timeout -1`，而它会被原样交给
    # `subprocess.run(timeout=-1)` —— 实测立刻超时并报「重跑超时（-1s）」。
    # 报错本身是诚实的（不是静默失败），但**非法输入被静默接受**违反了
    # 「显式给的值必须被尊重；非法值必须显式拒绝」这一本技能对参数的总口径。
    p_verify.add_argument("--timeout", type=nonneg_int, default=120, help="重跑超时秒数（默认 120）")

    p_del = sub.add_parser("delete", help="按 id 删除单条记录（需 --yes 确认）")
    p_del.add_argument("--id", required=True)
    p_del.add_argument("--dry-run", action="store_true", help="预览模式")
    p_del.add_argument("--yes", action="store_true", help="确认删除（不可逆，缺此项则只给预览不执行）")

    p_purge = sub.add_parser("purge", help="按条件批量删除（需 --yes 确认）")
    p_purge.add_argument("--kind", default="", help="error|feedback|self_review")
    p_purge.add_argument("--status", default="", help="open|resolved|unresolved")
    p_purge.add_argument("--before", default="", help="早于该时间戳的记录")
    p_purge.add_argument("--dry-run", action="store_true", help="预览模式")
    p_purge.add_argument("--all", action="store_true",
                         help="显式确认「清空全部记录」（不带过滤条件时必须加，防漏写参数误删全量）")
    p_purge.add_argument("--yes", action="store_true", help="确认批量删除（不可逆，缺此项则只给预览不执行）")

    # archive 与 purge 的差别就是分界线：移动而非销毁，故不需要 --yes，只需 --dry-run 预览
    p_ar = sub.add_parser("archive", help="把老记录移出主日志归档（不删除，无需确认）")
    p_ar.add_argument("--before", default="", help="早于该时间戳的记录")
    p_ar.add_argument("--kind", default="", help="error|feedback|self_review")
    p_ar.add_argument("--status", default="", help="open|resolved|unresolved")
    p_ar.add_argument("--dry-run", action="store_true", help="预览模式")

    # reclaim：盘点/回收本工具创建却无人收尾的旁路载体（v1.10.0 · P3-1）。
    # `--category` 用 `choices=` —— 非法类别由 argparse 在解析期挡住（rc=2 + usage_error），
    # 与 `--type` / `--severity` / `--root-cause` 同口径，不必在命令体内再写一份校验。
    p_rc = sub.add_parser("reclaim", help="盘点/回收旁路载体（默认只盘点；删除须 --yes + --category）")
    # `nargs="+"` 而非 `action="append"`：允许 `--category quarantine tmp --yes`
    # 这种自然的写法（`append` 只吃一个值，多写一个会被 argparse 判成「无法识别的参数」）。
    # `choices=` 仍然逐值校验 —— 非法类别由 argparse 在解析期挡住（rc=2 + usage_error）。
    p_rc.add_argument("--category", nargs="+", action="append",
                      choices=RECLAIM_CATEGORIES,
                      help="要回收的类别（可写多个值，也可重复给该 flag）。"
                           "省略则**只盘点**：%s" % "|".join(RECLAIM_CATEGORIES))
    p_rc.add_argument("--dry-run", action="store_true", help="预览模式（一律不落盘）")
    p_rc.add_argument("--yes", action="store_true",
                      help="确认回收（不可逆；必须与至少一个 --category 同时给出）")

    args = parser.parse_args()
    # 子命令分派表（2026-10-13 重构）：新增命令只在此登记一处。
    # 此前是 13/10/9 条 if/elif 链 —— 同一形态重复数十行，漏写一条只会静默落到
    # `bare_invocation`，而登记表让「有哪些命令」在一处可见。
    _handlers = {
        "log": cmd_log, "feedback": cmd_feedback, "self-review": cmd_self_review,
        "query": cmd_query, "hotspots": cmd_hotspots, "stats": cmd_stats,
        "metrics": cmd_metrics, "resolve": cmd_resolve, "verify": cmd_verify,
        "delete": cmd_delete, "purge": cmd_purge, "archive": cmd_archive,
        "reclaim": cmd_reclaim,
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
        # 与 knowledge_base 一致的失败方式：给可执行的下一步，而不是抛栈
        print(json.dumps({
            "ok": False, "error": str(_e), "error_type": "lock_timeout",
            "action": "等待锁自动失效后重试；错误本身尚未被记录，请在锁恢复后重新执行同一条命令。",
        }, ensure_ascii=False, indent=2))
        raise SystemExit(2)
