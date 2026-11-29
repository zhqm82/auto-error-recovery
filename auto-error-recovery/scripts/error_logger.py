#!/usr/bin/env python3
"""
错误记录器（auto-error-recovery 1.15.0 · error_logger 模块）- 记录错误、根因、反思，
支持主动自检和用户反馈捕获。

注：本文件 docstring 中的版本号曾停留在各功能引入时的小版本（如 v0.6.0），
与包版本不对应，易误导阅读者；现统一以包版本为准，历史小版本演进见 CHANGELOG.md。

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
  python error_logger.py purge [--kind <kind>] [--status <status>] [--before <ISOdate>] [--dry-run] [--yes]   # 无过滤条件时须显式 --all（v1.6.2 闸门）
  python error_logger.py archive [--before <ISOdate>] [--kind <kind>] [--status <status>] [--dry-run]  # 归档老记录，移入 errors.archive.jsonl
  python error_logger.py reclaim [--category <quarantine|scene|backup|archive|tmp>]... [--dry-run] [--yes]  # 盘点/回收本工具创建却无人收尾的留证、现场、回滚副本、归档与半截产物
"""
import json
import os
import re
import shlex
import subprocess
import sys
from collections import Counter

import common  # KB_DATA_DISCLAIMER 等常量经模块属性取用
from common import (
    bare_invocation,
    JsonArgumentParser,   # 用法错误也守 JSON 契约 + --dry-run 自动只读（v1.6.6）
    ensure_dir,
    force_utf8_output,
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
    # v1.8.5（第二十六轮 A4 同类扩散）：此处原有 `LockTimeout` —— 手写的
    # `except LockTimeout` 早在 v1.6.6 收进 main_guard，名字留下再无人引用，
    # 全树死导入普查（探针 _r26_b3d_probe A4 段）把它抓了出来。
    main_guard,          # 入口守卫单一出口（含 LockTimeout 统一文案，v1.6.6）
    error_log_path,
    archive_log_path,
    make_record,
    tokenize as _tokenize,   # 分词单一出口（v1.1.0 · 口径集中第 10 项）
    redact_record,
    compute_metrics,         # 效果度量单一出口（v1.5.0 · 口径集中第 11 项）
    data_dir,                # 数据目录（reclaim 的盘点根，v1.7.6）
    data_dir_evidence,       # 「本工具创建、无人收尾」的载体盘点（v1.7.6 · 第十四轮）
    remove_data_dir_evidence,  # 同一族的回收出口：只按类别删、只报名，不报内容
    EVIDENCE_CATEGORIES,     # 回收类别清单单一来源（拒绝未知类别的判据、盘点与文档共用这一份）
    tmp_defer_reason,        # 「有残留但太新不收」的口径（reclaim 必须点名，不能静默省略）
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

    v1.7.8（第十七轮 F6，探针 `_p17probe_d` F6b 实锤——这正是第十六轮登记的
    「读侧静默家族另一半」）：`-1` 只说明「这个数不能当真」，却分不出是
    **根本读不出来**（同名目录占位、权限被拒）还是**读出来了但内容不可信**（首个非空行
    不是 JSON）——两者的补救通道不同（前者修数据目录，后者要从 `.corrupt`/回滚副本重建），
    而实测两种现场的 `stats` 载荷完全同形、stderr 一个字节都没有。现在两档都经
    读侧静默的唯一记入点点名，`cmd_stats` 已有的 `read_failures` 出口自动接住。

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
        # v1.6.3：errors="replace"——归档文件混入非 UTF-8 字节（GBK 编辑器保存过）时，
        # 严格解码抛 UnicodeDecodeError（继承 ValueError，不被下方 except OSError 接住），
        # 一条坏字节崩掉整个 stats（探针 D05 实锤）。容错解码后坏行必然解析失败，
        # 走「内容不可信 → -1」的既有语义，数字诚实且不崩。
        # v1.7.9（移植轮探针 P1/P2 实锤，主张 R9-4 + B1）：编码走单一出口
        # common.FILE_TEXT_ENCODING（utf-8-sig）而不是裸 "utf-8"。差别的起点是文件头
        # 3 字节 BOM（记事本「UTF-8(带 BOM)」/ PowerShell 5.1 的 `Out-File -Encoding utf8`
        # 都会留）：裸 utf-8 会把 BOM 粘在**第一条记录**的 `{` 前面，`json.loads` 当场失败，
        # 于是「一份完全合法的归档」被这台判据读成「内容不可信」→ 返回 -1。
        # 实测同一份内容只差那 3 字节：`archive` 报 3 条、`stats` 报 -1。
        # 更糟的是这个 -1 会**永久留着**：archive 合并时把整份原文（含 BOM）原样回写，
        # 下一次读还是失败——BOM 是编码层的糖，不是数据，读的时候吃掉。
        with open(archive_log_path(), "r", encoding=common.FILE_TEXT_ENCODING,
                  errors="replace") as f:
            count = 0
            first_checked = False
            for ln in f:
                if not ln.strip():
                    continue
                if not first_checked:
                    first_checked = True
                    # 抽检首个非空行：归档是逐行 JSON，坏文件的第一行就足以暴露问题
                    try:
                        json.loads(ln)
                    except (ValueError, TypeError):
                        # 「读到了但用不了」：与「根本读不了」分档点名（v1.7.8 F6）
                        common.note_read_failure(
                            archive_log_path(), "归档内容不可信（首个非空行不是 JSON）")
                        return -1
                count += 1
            return count
    except OSError as _exc:
        # 「根本读不出来」（同名目录占位 / 权限被拒）：与内容不可信分档点名（v1.7.8 F6）
        common.note_read_failure(archive_log_path(), _exc)
        return -1

# ROOT_CAUSES 已集中到 common.py（此处不再重复定义，避免口径漂移；
# 注意：common.ROOT_CAUSES 不含 unclassified——该值仅用于历史数据兼容，不得作为产出值）


def _write_record(record):
    ensure_dir()
    with open(error_log_path(), "a", encoding=common.FILE_WRITE_ENCODING) as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def _read_records():
    """安全读取所有记录，损坏的行跳过。

    v1.5.2 起为薄委托：读取语义（坏行/非对象行留证跳过）收敛到
    common.read_jsonl_records 单一出口，与 self_review 共用同一实现。
    """
    return common.read_jsonl_records(error_log_path())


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
    # v1.6.3：非字符串时间戳（int/None 以外的脏类型）一律按「无法判定」保守处理。
    # 旧写法 (ts or "").strip() 遇 timestamp=123 直接 AttributeError——purge/archive
    # 的 --before 过滤撞上脏记录会整个命令崩（探针 C01/D01 实锤），与「脏数据不得崩」
    # 纪律相悖；datetime_fromiso 早已把非字符串归一为 ValueError，这里补上同族入口。
    if not isinstance(ts, str):
        return False
    raw = ts.strip()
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


# 路径提取判据已收敛到 `common.extract_file_path`（v1.7.8 · 第十七轮 F1）。
# 历史上加固版住在这里、朴素版住在 error_analyzer.extract_key_info，同一语义两处实现
# 且已漂移（URL 造出假路径 / 空格路径整个漏掉）。这里只留薄委托，禁止再出现第二份守卫——
# 判据本体与它修过的问题（剥 URL、引号内优先、前缀回退吃掉 [Errno 2]）都记在 common。
def _extract_file(message):
    """薄委托：热点分析与 key_info 共用同一个路径判据。"""
    return common.extract_file_path(message)


# 指纹与重复判定的结构化解析只在 common 保留一份；本处别名兼容既有探针。
_FP_IDENT_RE = common._FP_IDENT_RE
_FP_PHRASE_RE = common._FP_PHRASE_RE
_fingerprint = common.error_fingerprint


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
        _guard_dir = os.path.dirname(os.path.abspath(__file__))
        if _guard_dir not in _sys.path:
            _sys.path.insert(0, _guard_dir)  # 去重：避免重复插入让 sys.path 无界增长
        # 上方原本是一行裸 insert：每次调用都插一次，长驻进程里 sys.path 会不断膨胀。
        import knowledge_base
        return knowledge_base.consult(message, min_score=min_score, top=top)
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
    family, discriminator = common.structured_error_signature(message)
    for rec in _read_records():
        if rec.get("kind") != "error":
            continue
        # v1.6.3：无 id 的脏记录不参与重复比对。调用方拿到 dup 后直接取 dup["id"]
        # 写入 duplicate_of——一条缺 id 的历史记录曾让 cmd_log 在**落盘之前** KeyError，
        # 新错误反而没记上（探针 D02 实锤，违反「记录优先」铁律）。判定不参与可以，
        # 让主线死在增益项上不行。
        if not rec.get("id"):
            continue
        ts = rec.get("timestamp", "")
        if not ts:
            continue
        # 天数比较走 common.age_exceeds：`(now - ts).days > days` 会因 .days 向下取整
        # 而把「7 天 22 小时前」也算成近 7 天（窗口实际宽到 8 天）。
        if age_exceeds(ts, now, days):
            continue
        rec_family, rec_discriminator = common.structured_error_signature(rec.get("message", ""))
        if (family and family == rec_family and discriminator and rec_discriminator
                and discriminator != rec_discriminator):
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
    # 长度上限必须落在脱敏**之后**（第二十二轮探针 P3 实锤，M1/M2 两半都红）：
    # `message_limit` 是给「文本不是自己写的」调用方（包装器）用的旋钮，CLI 没有这个
    # 参数——人在命令行里写的消息不该被我们悄悄剪掉。为什么旋钮放在这里而不是让调用方
    # 自己裁：`aer_wrap` 原先在交过来**之前**先裁到 500，于是裁剪点落在任何一条**带长度
    # 下界**的规则内部时，剩下的那截低于下界——规则够不着，判据也够不着。实测两条：
    # 真实 PEM 块整块入库时正文残留 0 段，先裁再掩后残留 4 段共 76 字符的私钥正文；
    # sk-/AKIA/ghp_/xoxb-/JWT 五种定式密钥跨在裁剪线上时，开头 10 个字符逐字躺在盘上
    # 而 record_has_raw_text 判它干净（既没掩，也没人喊）。先掩再裁把泄漏窗口收到
    # 掩码自身的 keep_head（≤5 字符，那是文档写明的设计），且 `redacted`/`redact_rules`
    # 仍是**对完整原文**做的账——调用方预先掩码会让这两个字段在「确实掩过」的记录上
    # 留空，那是另一种失真。
    _limit = getattr(args, "message_limit", None)
    if isinstance(_limit, int) and not isinstance(_limit, bool) and _limit > 0:
        _msg = record.get("message")
        if isinstance(_msg, str) and len(_msg) > _limit:
            record["message"] = _msg[:_limit] + "...(truncated)"
    # 重复错误检测（近 7 天）
    dup, dup_score = _find_duplicate(args.message, days=7, threshold=0.6)
    if dup:
        record["duplicate_of"] = dup["id"]
        record["duplicate_similarity"] = round(dup_score, 3)
    # 自动归因（--auto-cause 且未显式给 root_cause 时，调 analyzer 预填，减少口径漂移）
    if args.auto_cause and not args.root_cause:
        try:
            import sys as _sys
            _guard_dir = os.path.dirname(os.path.abspath(__file__))
            if _guard_dir not in _sys.path:
                _sys.path.insert(0, _guard_dir)  # 去重：避免重复插入让 sys.path 无界增长
            # 上方原本是一行裸 insert：每次调用都插一次，长驻进程里 sys.path 会不断膨胀。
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
        output["known_fix_note"] = (common.KB_DATA_DISCLAIMER + " "
                                    "知识库中已有同类教训，先按已知修复法处理；"
                                    "若无效请用 knowledge_base add --force 更新该条目，"
                                    "而不是新增一条重复经验。"
                                    "上述 id 已写入本条记录（suggested_kb_ids），"
                                    "resolve 时会自动回填 success/fail 计数，无需手填 --kb-id。")
        # 读取侧回显面接线（v1.7.5 F6，探针 P13G 实锤）：`known_fixes` 把经验原文
        # （pattern / fix / error_type / tags）整份打印给调用方，而 `log` 是主流程里
        # **最常跑**的一条命令——auto_fix 与 aer_wrap 的同一段回显都在第十二、十三轮接了线，
        # 唯独它的上游 `log` 没接。普查第一版没抓到这条，是因为夹具喂的 `--message boom`
        # 召不回任何经验（探针走不到被守卫的那行），本轮连同普查一起修。
        output.update(common.outward_flags(entries=kb_tips))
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

    v1.7.0（探针 P170A 主张 A1）：`newest_first=True` 必须显式传给 common.ts_sort_key。
    此前 query 用 `reverse=True` 做倒序，而排序键只有一档「脏值常量」，倒序一翻
    脏记录就从最后跑到最前——配上 `--limit` 就是**一条脏时间戳把真正最新的记录挤出
    结果集**（实测 --limit 2 返回 [脏, 新] 而丢掉次新）。
    """
    # 脏数据可能是任意类型（数值 / 列表 / None），一律先摊平成字符串再交解析器：
    # datetime_fromiso 内部做的是 s.replace(...)，收到非 str 会 AttributeError，
    # 而 ValueError/TypeError 捕获不到它——这也是既有断言「损坏行读取不崩」守的场景。
    try:
        v = rec.get("timestamp")
    except AttributeError:  # 记录本身不是 dict
        v = None
    return ts_sort_key(v, newest_first=True)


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
        # 比较两侧都要走同一份归一（v1.7.0，主张 H3）：args.severity 有 choices 保证
        # 是小写受控值，而记录侧可能是历史脏值 "HIGH"——只在记录侧归一才算得到。
        records = [r for r in records
                   if common.as_severity(r.get("severity"), "") == args.severity]
    if args.task:
        records = [r for r in records if r.get("task") == args.task]
    if args.project:
        records = [r for r in records if r.get("project") == args.project]
    if args.since:
        records = [r for r in records if _ts_ok(r.get("timestamp", ""), since=args.since)]
    records.sort(key=_timestamp_sort_key, reverse=True)
    # v1.0.0 修复：原为 `if args.limit:`，而 `0` 是 falsy——`--limit 0` 会**跳过切片并返回
    # 全部记录**（实测 3 条记录 `--limit 0` 返回 count=3）。这与本函数上方「负数必须显式
    # 报错」的注释所防范的是同一类问题（静默给错数据比崩溃更坏）的另一半：
    # 负数已被挡住，零值仍会静默放大。改为 `is not None` 后，`--limit 0` 语义明确为
    # 「最多 0 条」= 空集；而省略 --limit 时 argparse 给默认值 20，行为不变。
    if args.limit is not None:
        records = records[: args.limit]
    # 读取侧回显面（第十三轮探针 P2 实锤）：query 把**整条记录**原样送出去
    # （message / context / resolution / evidence / fingerprint 等自由文本全在内），
    # 而它此前零计数：同一份数据 stats 报 records_with_raw_text=2，query 通篇 ok:true。
    # 载体 = 切片后真正打印的 records（只数这次真打印的那部分，第十二轮定的口径）。
    _payload_q = {"ok": True, "count": len(records), "records": records}
    _payload_q.update(common.outward_flags(records=records))
    _payload_q.update(common.read_failure_flags())
    print(json.dumps(_payload_q, ensure_ascii=False, indent=2))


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
    # 未来时间戳计数（v1.7.0，探针 P170A 主张 A5）：`--days N` / `--since` 这类窗口
    # 只有**下界**，一条 dated 在未来（时钟漂移、手改、脏时区）的记录因此永远待在
    # 「近 7 天」里，还会在按天分桶中造出一个未来的桶。把它剔出窗口＝静默丢数据，
    # 与本技能「记录优先」的铁律冲突，所以口径是「照算，但把条数如实报出来」。
    future_dated = 0
    for rec in records:
        # v1.6.3：聚合键一律经 common.as_str——`{"root_cause": {"a":1}}` 这类脏记录
        # 曾让 by_root_cause[rc] 抛 unhashable TypeError，整条 stats 崩（探针 D03 实锤）。
        # 与 hotspots/verify/accept 同一口径：转 str 而非丢弃，脏值仍计入总数并落进
        # unknown 词表告警，不伪造、不吞记录。
        t = common.as_str(rec.get("type"), "unknown")
        by_type[t] = by_type.get(t, 0) + 1
        rc = common.as_str(rec.get("root_cause"), "unclassified")
        by_root_cause[rc] = by_root_cause.get(rc, 0) + 1
        # 口径健康度体检：区分「已知的历史遗留值」与「完全未知的野值」。
        # 前者是曾经写过的口径（如老数据的 unclassified），提示即可；
        # 后者说明有地方绕过了受控枚举在写数据，属于必须修的数据污染。
        if rc and rc not in ROOT_CAUSES:
            if rc in LEGACY_ROOT_CAUSES:
                legacy_root_causes[rc] = legacy_root_causes.get(rc, 0) + 1
            else:
                unknown_root_causes[rc] = unknown_root_causes.get(rc, 0) + 1
        k = common.as_str(rec.get("kind"), "error")
        by_kind[k] = by_kind.get(k, 0) + 1
        # status / severity 走读侧归一（v1.7.0，探针 P170A 主张 H2/H3）：此前这里用
        # as_str，等于把 `"Open"` 原样当成一个桶名——by_status 于是出现第四个键
        # "Open"，而 open 计数为 0；同一条记录在 stats 里看得见、在 metrics /
        # review / 开场告警里全部隐形。归一后桶只剩受控取值。
        s = common.as_status(rec.get("status"))
        by_status[s] = by_status.get(s, 0) + 1
        # 分桶键与 self_review 报告**同一个出口**（v1.8.5，第二十六轮 F8）：上一版这里
        # 也写 `if sev:` 跳空值，实测 total=4 而各桶相加=3——「总记录 4 条」和
        # 「严重度分布」两份数字放在同一条 stdout 里对不上账。
        sev = common.severity_bucket(rec.get("severity"))
        by_severity[sev] = by_severity.get(sev, 0) + 1
        tk = common.as_str(rec.get("task"), "")
        if tk:
            by_task[tk] = by_task.get(tk, 0) + 1
        pk = common.as_str(rec.get("project"), "")
        if pk:
            by_project[pk] = by_project.get(pk, 0) + 1
        if common.is_future_ts(rec.get("timestamp")):
            future_dated += 1
    payload = {
        "ok": True,
        "total": len(records),
        "future_dated": future_dated,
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
    # 移植轮 v1.7.2（探针 A1 实锤）：stats 是「把库的现状原样抄给别人看」的那一句出口，
    # 而窗口内「有替字」「仍带原文」的记录此前在这里**一条都不出名**——同一缺陷类的
    # 另一半：report / kb export / kb import 三个出口 v1.7.1 已接探雷器，stats 是唯一漏网的。
    # 实测可见：脏值就在 `by_type` / `by_root_cause` / `by_task` 的**键**上原样打出去，
    # 而 payload 通篇 ok:true。口径与那三个出口完全一致：只数、不改，干净时一个键都不出。
    _mangled_n = sum(1 for rec in records if common.record_has_replacement_chars(rec))
    if _mangled_n:
        payload["records_with_replacement_chars"] = _mangled_n
        payload["replacement_hint"] = (
            "窗口内有 %d 条记录的文本含 U+FFFD 替换符——那些位置的原文已不可恢复"
            "（日志被非 UTF-8 字节污染过，或历史记录写着无法编码回磁盘的游离代理对，"
            "读取出口按同一口径摊平）。统计照常把这些记录计入总数，不做剔除；"
            "需要清理时用 error_logger.py 的 purge / delete。" % _mangled_n)
    _raw_n = sum(1 for rec in records if common.record_has_raw_text(rec))
    if _raw_n:
        payload["records_with_raw_text"] = _raw_n
        payload["raw_text_hint"] = (
            "窗口内有 %d 条记录仍带可被脱敏规则命中的原文（v1.6.9 之前入库的历史数据）。"
            "本命令只统计不改写，而 by_task / by_project / by_root_cause 的**键**就是这些文本，"
            "把这段输出贴进工单或聊天即等于把原文带出去了。分享前请先 purge / delete。" % _raw_n)
    payload.update(common.read_failure_flags())
    print(json.dumps(payload, ensure_ascii=False, indent=2))

def cmd_hotspots(args):
    """失败热点：按 command / tool / 文件路径 / 指纹聚合高频出错点。

    v1.7.0（探针 P170B 主张 H9）：这里原有的「空库早退分支」被删掉了。它单独打印
    `{"ok":true,"hotspots":{},"message":"无记录"}`——一个**别处从不出现**的 `hotspots`
    键，而正常分支给的是 `top_commands/top_tools/top_files/top_fingerprints` 四个列表。
    于是消费方（SKILL.md 教的、跑测脚本真在跑的）按 `top_commands` 取值时，
    日志为空的那一次直接 KeyError / 拿到 None，同一命令两种返回形状。
    第七轮已经下过这个结论：**早退分支本身就是第二份实现**（purge/archive/delete/
    resolve/verify 的空库分支因此被一并删掉），hotspots 是那一类里最后一个漏网的。
    """
    records = _read_records()
    cmd_c, tool_c, file_c, fp_c = Counter(), Counter(), Counter(), Counter()
    error_total = 0
    for r in records:
        if r.get("kind") != "error":
            continue
        error_total += 1
        c = common.as_str(r.get("command"), "").strip()
        if c:
            cmd_c[c] += 1
        t = common.as_str(r.get("tool"), "").strip()
        if t:
            tool_c[t] += 1
        fpath = _extract_file(common.as_str(r.get("message"), ""))
        if fpath:
            file_c[fpath] += 1
        fp = common.record_fingerprint(r)
        if fp:
            fp_c[fp] += 1
    # v1.6.5（探针 P-A6）：`args.top or 5` 把显式的 `--top 0` 静默改成 5 并照常返回条目
    # ——与 cmd_query 里 `--limit 0` 修过的同一个缺陷类。0 就是「不要条目」。
    n, err = common.explicit_int(args.top, 5, "--top")
    if err:
        print(json.dumps({"ok": False, "error": err, "top": args.top}, ensure_ascii=False))
        return
    topn = lambda c: [{"key": k, "count": v} for k, v in c.most_common(n)]
    _printed_hs = {"top_commands": topn(cmd_c), "top_tools": topn(tool_c),
                   "top_files": topn(file_c), "top_fingerprints": topn(fp_c)}
    print(json.dumps({
        "ok": True,
        **common.read_failure_flags(),
        # 分母必须可见（v1.7.0，主张 H9 的第二半）：`--top 3` 只回 3 条时，读的人无从
        # 知道「一共就 3 个热点」还是「120 个里截了前 3 个」。截断没有分母＝静默给数据。
        # scanned_total 另有一用：本命令按 kind=="error" 聚合，纯 feedback 库里
        # 「零热点」与「零错误记录」是两件事，只有两个数一起报出来才可区分。
        "scanned_total": len(records),
        "error_total": error_total,
        "distinct": {"commands": len(cmd_c), "tools": len(tool_c),
                     "files": len(file_c), "fingerprints": len(fp_c)},
        "top_commands": _printed_hs["top_commands"],
        "top_tools": _printed_hs["top_tools"],
        "top_files": _printed_hs["top_files"],
        "top_fingerprints": _printed_hs["top_fingerprints"],
        "ranking_note": "按出现次数降序；单次条目也会列出，低频不等于稳定热点；并列顺序不代表优先级。",
        # 读取侧回显面（第十三轮探针 P3 实锤）：这四个列表的**键本身**就是库内文本
        # ——command / tool / 文件路径 / 指纹全取自记录字段，脏值原样打进 top_commands。
        # 判据载体 = most_common(n) 切片后真正留下的那批键（只数真打印的部分，不是全库）。
        **common.outward_flags(records=[d["key"]
                                        for _lst in _printed_hs.values() for d in _lst]),
    }, ensure_ascii=False, indent=2))


# 效果度量的计算已收敛到 `common.compute_metrics`（单一出口，v1.5.0 · 口径集中第 11 项）：
# `error_logger metrics` 与 `self_review report` 共用同一份实现——若各算一遍，
# 迟早出现「同一个指标、两个命令给出不同数字」。
# 下方保留 `_compute_metrics` 别名，供既有自检断言（21h/21i/21j）继续读取。
_compute_metrics = compute_metrics

def _kb_ids_or_none():
    """当前知识库的 id 快照；**读不到就返回 None（未判定），不返回空集**。

    为什么这个区分是本质而不是风格：空集会让 `dangling_kb_refs` 报「每条引用都是幽灵」，
    None 才如实表达「这次没法判」。KB 损坏 / 尚未创建都是常态，把它们判成
    「用户的历史引用全部无效」正是本仓库反复防范的伪造数据。
    """
    try:
        import sys as _sys
        _dir = os.path.dirname(os.path.abspath(__file__))
        if _dir not in _sys.path:
            _sys.path.insert(0, _dir)
        import knowledge_base
        return [e.get("id") for e in knowledge_base.load_kb().get("entries", [])]
    except Exception:
        return None


def cmd_metrics(args):
    """效果度量：把「不重复犯错」从口号变成可验证的数字。

    `--days`（v1.7.5，探针 P13I/P13J 实锤）：本命令此前只有绝对边界 `--since`，
    而「近 N 天」在仓库里另有一份实现（`self_review.load_errors`）。两派对
    「时间戳解析不了」的记录处理方向相反（那边保守保留、`--since` 保守排除），
    于是 `report --days 30` 里的指标与 `metrics` 报的同一个指标名可以给出两个数——
    第十三轮全量回归里 26c 变红就是这个形态（库里留着一条 2020 年的未解决记录时，
    `severity_weighted_open` 一边 1.0 一边 3.0）。现在两边共用
    `common.within_last_days`，使用者能把两个命令放到**同一个窗口**下对比，
    「report 是否自己另算了一遍度量」这条契约才真的可检验；缺省仍是全量（不改旧行为）。
    """
    days, days_err = common.explicit_int(getattr(args, "days", None), None, "--days",
                                         maximum=common.MAX_LOOKBACK_DAYS)
    if days_err:
        print(json.dumps({"ok": False, "error": days_err,
                          "days": getattr(args, "days", None)},
                         ensure_ascii=False, indent=2))
        return
    records = _read_records()
    if args.since:
        records = [r for r in records if _ts_ok(r.get("timestamp", ""), since=args.since)]
    # 先绝对边界、再相对窗口：两者都给出时取交集，且这条顺序就是唯一口径
    # （`--since` 侧解析不了的记录已被排除，`within_last_days` 的「保守保留」
    # 无从再加回来——判得了的才谈得上保留）。
    records = common.within_last_days(records, days)
    data = _compute_metrics(records, known_kb_ids=_kb_ids_or_none())
    data["ok"] = True
    data["since"] = args.since or None
    # 分母必须自己说出来：全量（days=None）与近 N 天是两个数字，读者无从猜。
    data["days"] = days
    data.update(common.read_failure_flags())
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
    # v1.6.7：删掉此处的 `if not records: → "log file not found or empty"` 早退分支。
    # 它是「同一语义两套实现」的实锤：resolve 按 id 找记录，日志为空时正确答案就是
    # 下面那条 `id ... not found`（verify 一直只有这一条），旧分支却把「没记录」
    # 说成「文件没找到」——调用方据此以为工具坏了，而冷启动本就没有记录。
    # v1.9.3：提前导入 KB，在记贡献前校验显式 --kb-id 是否真实存在，避免绑定幽灵条目
    import sys as _sys
    _guard_dir = os.path.dirname(os.path.abspath(__file__))
    if _guard_dir not in _sys.path:
        _sys.path.insert(0, _guard_dir)  # 去重：避免重复插入让 sys.path 无界增长
    # 上方原本是一行裸 insert：每次调用都插一次，长驻进程里 sys.path 会不断膨胀。
    import knowledge_base as _kb
    found = False
    out_lines = []
    adopted = None        # 本次需要更新 success/fail 计数的知识库条目
    adopted_auto = False  # 是否由 suggested_kb_ids 自动回填而来
    prev_kb = ""          # 本条记录上次已回写的知识库条目（翻转时用于回退旧贡献）
    prev_outcome = None   # 本条记录上次记录的成败结论（True/False/None）
    # v1.6.9：`out_lines.append` 在 for 循环体内，循环结束后 `rec` 会停在**最后一条**
    # 记录上。循环外任何 `rec.get(...)` 都是在读一条无关记录（探针实锤：resolve 的
    # evidence 回显拿到空串）。需要跨循环使用的值必须绑定到匹配的那一条。
    matched_rec = None
    prev_outcome_unreadable = ""   # 历史 kb_outcome 读不成时，把它的形状带进载荷（v1.7.9）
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
            # v1.6.5（探针 P-A7）：脏记录里 suggested_kb_ids 可以是 123 这样的标量，
            # 而 `for i in (rec.get(...) or [])` 对着 int 直接 TypeError——崩在 resolve
            # 这条**写路径**上，等于一条脏历史把「结掉它」永久锁死（as_list 单一出口）。
            suggested = [common.as_str(i, "") for i in common.as_list(rec.get("suggested_kb_ids")) if i]
            prev_kb = rec.get("kb_adopted", "") or ""
            # v1.7.9（移植轮探针 P5r 实锤，主张 R9-5）：这里原来直接把记录字段交给
            # `_adjust_outcome` 的真值判定，而 `kb_outcome` 是**历史记录字段**——手写、
            # 老版本或别的写入方都能留下字符串 "false"，truthy 之下「上次失败」被读成
            # 「上次成功」，回退进错桶、成功率算反（实测 0.833 → 0.667）。
            # 现在过归一族单一出口 as_bool：判得出才拿它回退旧贡献；判不出来按「无历史结论」
            # 处理（不回退），并把这件事点名到载荷里——静默不回退等于这条记录的净贡献
            # 可能是 2 而不是 1，那正是本函数要防的虚高。
            prev_outcome_raw = rec.get("kb_outcome")  # True / False / None
            prev_outcome = common.as_bool(prev_outcome_raw, None)
            if (prev_outcome is None and prev_kb
                    and prev_outcome_raw is not None
                    and prev_outcome_raw != ""):
                prev_outcome_unreadable = common.as_str(prev_outcome_raw, "")[:40]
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
            matched_rec = rec
            found = True
        out_lines.append(json.dumps(rec, ensure_ascii=False))
    if not found:
        print(json.dumps({"ok": False, "error_type": "not_found",
                          "error": f"id {args.id} not found"}, ensure_ascii=False))
        return
    _atomic_write_lines(error_log_path(), out_lines)
    result = {"ok": True, "id": args.id, "status": "resolved" if success else "unresolved"}
    if prev_outcome_unreadable:
        # 只说「有这么一件事」，不回显这个脏值本身：它来自记录、没有任何正当用途
        # 需要原样吐给用户，而回显面规矩是「屏幕上的内容必须与落盘的内容同一份」。
        result["kb_prev_outcome_unreadable"] = True
        result["kb_prev_outcome_hint"] = (
            "该记录的历史 kb_outcome 不是可判定的布尔值，本次无法回退上一次的贡献："
            "如果这条记录此前关联过知识库条目，它对该条目成功率的净贡献可能是 2 而不是 1。"
            "修法：重新 resolve 一次（同一 --kb-id、同一 --success），或人工核对该条经验的计数。")
    if args.evidence:
        # v1.6.9（探针 P169A 主张 B1 / P169B 实锤 resolve --evidence → stdout）：
        # 这里曾回显 `args.evidence` **入参原文**，而落盘的那条 evidence 已被上面的
        # redact_record 掩好——于是同一次调用里「盘上是掩码、屏幕上是明文」。
        # 屏幕上的明文会进终端历史、进会话记录、被复制粘贴出去，是真实外流面。
        # 回显的唯一正确对象是「我们实际写下去的那个值」：直接取 rec 的脱敏后字段，
        # 顺带把「回显 ≠ 落盘」这一类缺陷（本仓库反复出现的「校验对象 ≠ 使用对象」）
        # 从根上关掉——以后无论脱敏规则怎么扩，回显自动跟随。
        # 注意取的是 matched_rec（命中那条）而不是循环变量 rec：循环结束后 rec 停在
        # 最后一条记录上，多条日志时这里会回显出空串或别人的 evidence。
        result["evidence"] = (matched_rec or {}).get("evidence", "")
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
    r"(?:\brm\s+-rf|\brm\s+-[a-z]*f[a-z]*r|\brm\s+-[a-z]*r[a-z]*f|\brm\s+-r\s+/|"
    r"\bmkfs\b|"
    r"\bgit\s+push[^\n]*(?:--force|\s-f(?:\s|$))|\bgit\s+reset\s+--hard|\bgit\s+clean\b[^\n]*-\w*f|"
    r"\bdrop\s+(?:database|table)\b|\btruncate\s+table\b|"
    r":\(\)\s*\{|\bdd\s+if=|>\s*/dev/(?:sd|nvme|hd|vd)|"
    r"\bterraform\s+destroy\b|\bkubectl\s+delete\b|"
    r"\bdocker\s+(?:system\s+prune|volume\s+rm|container\s+rm)\b|"
    r"\bshutdown\b|\breboot\b|"
    # v1.6.2 Windows 删除三件套：del/rd 带 /s（递归）、Remove-Item 带 -recurse、format 盘符。
    # del/rd 是 cmd 内建、单独 argv 重跑本就不会生效，这里补的是纵深防御——护栏的假想敌
    # 不止 subprocess(argv)，还有未来把命令拼进 shell 的调用方。
    # v1.6.3 收紧：del 分支旧写法 `(?:/[a-z]*s[a-z]*)` 见 s 即中，把
    # `del /usr/local/bin/app` 这类 Unix 路径误判成 /s 开关（探针 B03 实锤）——cmd 的
    # 开关实际只有 1~2 个字母，故收紧为「若干 1~2 字母开关 + 独立的 /s」。
    # v1.6.5（探针 P-F2）：cmd.exe 的开关并不要求在目标之前，`del C:\x /s /q` 同样递归删，
    # 而旧写法只认「开关在前」。补一条「目标之后出现独立的 /s 词」的分支；仍要求 /s 后
    # 是空白或结尾，所以 `del /srv/data` 这类 Unix 路径不会被误伤（/s 后紧跟 rv）。
    r"\b(?:del|rd)\s+(?:/[a-z]{1,2}\s+)*/s(?:\s|$)|"
    r"\b(?:del|rd)\b[^\n]*\s/s(?:\s|$)|"
    # v1.6.3：format 分支旧写法要求盘符后必须有空白，`format C:`（命令结尾）漏判；
    # 也不认 `format.com C:` 这类带扩展名调用。补齐结尾形态与 .exe/.com 后缀。
    r"\bformat(?:\.\w{2,3})?\s+[a-z]:(?:\s|$)|"
    r"\bremove-item\b[^\n]*-(?:r|re|rec|recur|recurs|recurse)(?:\s|$))", re.I)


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
    # v1.6.6（探针 P20 实锤旁路）：前缀表原来只有 ba|z|k|c|da|fi，
    # 于是 `tcsh -c "rm -rf /x"`、`ash -c "..."` 整条不进第 2 层判据——
    # 而 tcsh/ash/mksh/yash/loksh 的 -c 与 bash 完全同性质（把参数当命令串执行）。
    # 前缀表按**真实存在的 shell 可执行名**逐个列举，不铺开通用单字母：
    # 反例是 `grep -c pattern ish`（ish 只是被搜的文件名）、以及以 sh 结尾的普通词，
    # 表外一个字母都不补——这一层每放宽一点就是永久旁路，每误伤一点都会被学会绕过。
    # 边界锚点 `(?:^|[\s/\\])` + 行尾锚点保证前缀紧贴 sh 且整段自成一个 token。
    r"(?:^|[\\/\s])(?:lok|xon|ba|zb|ya|sc|tc|po|mk|fi|da|z|k|c|d|a)?sh(?:\.exe)?$|"
    r"(?:^|[\\/\s])(?:cmd|powershell|pwsh)(?:\.exe)?$", re.I)

# shell 的「内联脚本」开关：-c / -Command / /c / /k。
# 仅在 shell 命令上生效；python/node 的 -c 不在此列（那是源码而非命令）。
# v1.6.2：判据从「整 token 全等正则」升级为 _inline_flag_hit（全等 / flag=值 / 粘连值），
# 堵 `sh -c"rm -rf /x"` 这类把值直接粘在开关后的旁路。
# v1.6.3：补 -enc / -encodedcommand（powershell 把 Base64 载荷直接执行——载荷内容对任何
# 文本判据都不可见，与 -c 同性质，一律按「引号内会被真执行」拒绝）；并启用短选项簇
# 规则（见 _inline_flag_hit 的 bundle 参数）：`bash -lc "rm -rf /x"` 把 c 藏在 -lc 里
# 曾是实锤旁路（探针 A01–A03）。
_SHELL_INLINE_FLAGS = ("-c", "-command", "/c", "/k", "-enc", "-encodedcommand")

# v1.6.5（第五轮审计，断言 199r 实锤误伤）：PowerShell 的开关语义与 POSIX shell 不同，
# 不能共用「短选项簇」判据——
#   · POSIX：`bash -lc "..."` 里簇中的 c 承接操作数 ⇒ 必须按字符扫（bundle 规则）。
#   · PowerShell：没有短选项簇，但 binder 接受**长选项的前缀缩写**，
#     -c / -co / -com / -command 都指向 -Command，-e / -en / -enc / -encodedcommand
#     都指向 -EncodedCommand ⇒ 判据必须按「是否为内联开关词的前缀」扫。
# 用 POSIX 的 bundle 规则扫 PowerShell，会把 -Scope / -Color / -Config 这类纯读取
# 长选项里的字母 c 当成内联开关，于是 `powershell.exe Get-ExecutionPolicy -Scope CurrentUser`
# 这种完全无害的调用被整条拒跑（误伤方向虽 fail-closed，但会让人学会绕过护栏）。
_PS_HOST_RE = re.compile(r"^(?:powershell|pwsh)(?:\.exe)?$", re.I)
_PS_INLINE_WORDS = ("command", "encodedcommand")


def _ps_inline_flag_hit(tok):
    """PowerShell 参数是否为「把载荷交给引擎内联执行」的开关（含前缀缩写形态）。"""
    t = tok.strip("\"'").lower()
    if _inline_flag_hit(t, _SHELL_INLINE_FLAGS):
        return True
    if t.startswith("-") and not t.startswith("--") and len(t) > 1:
        body = t[1:]
        if body.isalpha() and any(w.startswith(body) for w in _PS_INLINE_WORDS):
            return True
    return False

# 会**把参数当命令/语句再执行一次**的数据库客户端（v1.9.19 新增）。
# 与 sh -c 同性质：`mysql -e "drop database prod"` 的引号内是 **SQL 语句**，
# 会被数据库引擎真的执行——不是「被提及的文案」，也不能当「数据」放行。
# 判据与 shell 一致：客户端名 + 内联执行开关同时成立才拦。
#   mysql/mariadb: -e / --execute    psql: -c / --command
#   sqlite3:      直接把 SQL 作为位置参数（无开关），故另行处理（见 _sql_inline_exec_reason）
_DB_CLIENT_RE = re.compile(r"^(?:mysql|mariadb|psql|sqlite3)(?:\.exe)?$", re.I)
_DB_INLINE_FLAGS = ("-e", "--execute", "-c", "--command")

# v1.6.3：sqlcmd（SQL Server 命令行）同族旁路——探针 A11/A12 实锤：
# `sqlcmd -Q "DROP TABLE users"` 被去引号削成 'sqlcmd -Q '，而引擎会真的执行该批处理。
# 单列而不并进 _DB_CLIENT_RE：-q/-Q 只对 sqlcmd 是「内联执行」，对 mysql 是别的语义，
# 混用会新增误伤。-i（执行脚本文件）不列——与 `sh script.sh` 同级，执行层重跑文件是既有接受面。
_SQLCMD_RE = re.compile(r"^sqlcmd(?:\.exe)?$", re.I)
_SQLCMD_INLINE_FLAGS = ("-q",)


def _inline_flag_hit(tok, flags, bundle=False):
    """tok 是否为内联执行开关——含全等、`flag=值`、`flag粘连值` 三种形态（v1.6.2）。

    旧实现用整 token 正则（`^(?:-e|--execute|...)$`），于是
    `mysql --execute="drop database prod"`、`mysql -e"drop database prod"`、
    `sh -c"rm -rf /x"` 全部绕过判据层——而执行层 shlex 剥引号后引擎会**真的执行**
    粘在开关后的语句。与 _shell_reexec_reason 的既有原则一致：判据与执行事实同源。
    粘连形态要求开关后首个字符不是字母数字（引号、=、括号等），避免 `-cmd`/`-color`
    这类真实长选项被误伤；方向上宁可多拦（--force 有人工出口），不可漏拦。

    v1.6.3 新增 bundle 形态（仅 shell 判据启用）：getopt 约定下短选项簇里出现 c
    即由 c 承接操作数——`bash -lc "rm -rf /x"`、`bash -cl "rm -rf /x"` 都会真的执行
    引号内命令（探针 A01–A03 实锤旁路）。限制「纯字母 + 总长≤6」防误伤：
    `-version` 这类长拼写、`--color=...` 这类长选项都不落进来。

    v1.6.6（探针 P18 实锤误伤）：长度上限从 6 收到 4（即簇内字母 ≤3）。
    `bash -norc setup.sh` 里那串字母是 **bash 自己认得的长选项名**（单横线写法），
    不是 n/o/r/c 四个短选项的簇——实测 `bash -norc /tmp/s.sh` 正常按脚本运行，
    `bash -norc 'echo hi'` 报的是「No such file or directory」（把它当**文件名**），
    也就是说 c 并没有承接操作数。旧上限 6 让这条纯启动参数写法整条进第 2 层被判内联。
    真实旁路形态（-lc / -cl / -ic / -lrc，簇内字母 ≤3）仍全部落在新窗口内。
    """
    t = tok.strip("\"'").lower()
    for f in flags:
        if t == f or t.startswith(f + "="):
            return True
        if t.startswith(f) and len(t) > len(f) and not t[len(f)].isalnum():
            return True
    if bundle and len(t) <= 4 and t.startswith("-") and not t.startswith("--") \
            and t[1:].isalpha() and "c" in t[1:]:
        return True
    return False

# sqlite3 无内联开关：其语法是 `sqlite3 [OPTIONS] FILENAME [SQL...]`，
# 第 2 个及之后的位置参数会被拼成 SQL 直接交给引擎执行（与 mysql -e 同性质）。
# 判据：程序名为 sqlite3 且其后**至少还有 2 个**「非选项前缀」位置参数（FILENAME + 至少 1 段 SQL）。
# 注意是 2 而非 1——程序名不计入这个尾巴。此处曾误写「至少 2 个位置参数（含程序名）」，
# 若照此实现会把 `sqlite3 mydb.db`（仅进入交互式会话、无 SQL）也误拒，
# 故实现为「sqlite3 之后 >= 2」（见下方 _sql_inline_exec_reason，与本注释保持一致）。
_SQLITE_RE = re.compile(r"^sqlite3(?:\.exe)?$", re.I)

# 命令包装前缀（v1.8.5，第二十六轮 C4）：这些程序自己不做坏事，只是**换个身份执行后面的命令**。
# 判据层必须认识它们，否则任何「加个 sudo / env 前缀」的写法都能绕过按位置写的守卫。
# 名单与上游一致（其 `_WRAPPER_PROGS`），并按我方判据的实际需要收敛为「会吃掉一个前缀段」的那些：
# 不含 shell 内联族（sh/bash/cmd/powershell 由 `_shell_reexec_reason` 独立管），避免两套判据抢同一条命令。
_CMD_WRAPPERS = frozenset((
    "sudo", "doas", "env", "command", "nohup", "setsid", "stdbuf",
    "nice", "ionice", "time", "timeout", "xargs",
))


def _tokens(cmd):
    """拆出参数列表用于判据；拆不出来时返回 None（调用方按保守方向处理）。

    ⚠️ 与 `_shlex_split` 的分工（L-4，刻意保留两套，勿合并）：
      · 本函数用于**护栏判据**：不剥外层引号。判据必须看见「引号内是被执行的命令」
        ——`sh -c "rm -rf /x"` 的引号内容正是真正会被执行的命令，剥掉就判不出来。
      · `_shlex_split` 用于**实际执行**：把引号只当定界符剥掉（shlex.join 的精确逆元），
        否则 `-c` 的参数会连外层引号一起传给解释器，代码被当成字符串、RC 变成 0
        （验证逻辑因此被「假绿」骗过）。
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
    cleaned = [p.strip("\"'") for p in parts]
    low = [os.path.basename(c).lower() for c in cleaned]
    # v1.6.3 位置判据：开关必须出现在客户端 token **之后**。
    # 旧写法「开关在任意处 + 客户端名在任意处」会误伤——`grep -c pattern sh` 里
    # -c 是 grep 的参数、sh 只是被搜索的文件名（探针 B01 实锤误拒）。真实 argv 语义中
    # 只有跟在 shell 后面的 -c/-lc 才是内联脚本；方向不变：任一客户端 token 之后
    # 出现内联开关即拒（`sudo -u root sh -c ...` 等仍全部覆盖）。
    shell_at = [i for i, g in enumerate(low) if _SHELL_RE.search(g)]
    # v1.6.5：PowerShell 宿主走自己的开关判据（前缀缩写、无短选项簇），
    # 其余 shell 保持 POSIX bundle 规则；两条判据各管各的宿主，互不放宽。
    ps_at = [i for i in shell_at if _PS_HOST_RE.match(low[i])]
    posix_shell_at = [i for i in shell_at if i not in ps_at]
    db_at = [i for i, g in enumerate(low) if _DB_CLIENT_RE.match(g)]
    sqlcmd_at = [i for i, g in enumerate(low) if _SQLCMD_RE.match(g)]
    if not (shell_at or db_at or sqlcmd_at):
        return ""
    shell_flag_at = [i for i, p in enumerate(parts)
                     if _inline_flag_hit(p, _SHELL_INLINE_FLAGS, bundle=True)]
    ps_flag_at = [i for i, p in enumerate(parts) if _ps_inline_flag_hit(p)]
    db_flag_at = [i for i, p in enumerate(parts)
                  if _inline_flag_hit(p, _DB_INLINE_FLAGS)]
    sqlcmd_flag_at = [i for i, p in enumerate(parts)
                      if _inline_flag_hit(p, _SQLCMD_INLINE_FLAGS)]

    def _flag_after(prog_at, flag_at):
        return any(f > p for p in prog_at for f in flag_at)

    # 两个条件须**同时**成立：光有 shell（`sh script.sh`）是普通调用；
    # 光有 -c 也不是 shell 脚本（可能是 grep -c）。只有「shell 在前、开关在后」的组合
    # 才会再次解释参数。
    if _flag_after(posix_shell_at, shell_flag_at) or _flag_after(ps_at, ps_flag_at):
        return ("捕获的命令是 shell 内联脚本（如 sh -c / bash -lc / cmd /c / powershell -enc），"
                "引号或编码载荷内内容会被 shell 再次解析执行，argv 重跑无法安全判定")
    if _flag_after(db_at, db_flag_at) or _flag_after(sqlcmd_at, sqlcmd_flag_at):
        return ("捕获的命令是数据库客户端内联语句（如 mysql -e / psql -c / sqlcmd -Q），"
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
      `sqlite3 mydb.db`                 → sqlite3 之后只有 [mydb.db]，进入交互式会话 ✅
    实现：取全部「非选项前缀」的位置参数，**在列表里定位 sqlite3 那一个 token**，
    再看它**之后**是否还有 ≥2 个位置参数。注意 parts 来自 shlex.split(posix=False)，
    会保留引号，故按 strip 去引号后再判前缀。
    选项带独立取值（如 -cmd ".tables"）会被计入位置参数，从而让判据更保守（宁可拒绝），
    不会造成漏判——可接受。

    v1.8.5（第二十六轮 C4 实锤，本轮唯一护栏旁路）：旧实现写死「positional[0] 必须是
    sqlite3」，于是任何包装前缀都能把它挪离第 0 位而整条判据落空——
    `env sqlite3 db.sqlite "DELETE FROM t"` 与 `sudo sqlite3 db.sqlite "DROP TABLE t"`
    实测双双 rc=0 放行，重跑时 SQL 真的执行。而同文件 `_rm_split_flags_reason`（:1239）
    与 `_git_dangerous_reason`（:1269）早就是「先找程序名 token、位置无关」的口径，
    **同族三处判据自相矛盾**——这就是「同一缺陷类只修一个入口必然复发」的又一现。
    现改为：在位置参数里定位 sqlite3 那一个 token，允许它前面出现**已知包装前缀**
    （`_CMD_WRAPPERS`）；前缀自己带的取值（`sudo -u bob`、`env FOO=1`、`timeout 300`）
    不必逐个建模——只要这一段前缀里点到了包装程序名，就认定这是被包装的 sqlite3。
    为什么不写成「位置参数里**任何一处**出现 sqlite3 就拒」：那会新造误伤——
    `echo sqlite3 db "SQL"` 这类把 sqlite3 当**数据**打印的命令本来无害，
    而护栏误伤与护栏旁路同样是缺陷（本轮 S8 就是同一条教训的反向面）。
    反向锁（既有 T15 与 :3886-3888 复锁组）：`sqlite3 aer_probe.db`、`sqlite3 mydb.db`、
    `psql -f script.sql`、`grep -c "pattern" f.txt` 必须仍然放行。
    """
    positional = [p for p in parts if not p.strip("\"'").startswith("-")]

    def _name(tok):
        return os.path.basename(tok.strip("\"'")).lower()

    for i, tok in enumerate(positional):
        if not _SQLITE_RE.match(_name(tok)):
            continue
        if i > 0 and not any(_name(p) in _CMD_WRAPPERS for p in positional[:i]):
            return ""  # sqlite3 出现在中途，而前面没有任何包装前缀 = 它只是别人的参数/数据
        # FILENAME 之后仍有内容 → 该内容会被当 SQL 执行
        if len(positional) - i - 1 >= 2:
            return ("捕获的命令是 sqlite3 内联 SQL（FILENAME 之后的位置参数会被引擎执行），"
                    "argv 重跑无法安全判定")
        return ""  # 只带 FILENAME（或什么都没带）= 进入交互式会话，无内联 SQL
    return ""


def _rm_split_flags_reason(cmd):
    """rm 把 r/f 拆成多个参数或用引号包裹时的旁路（v1.6.2）。

    _DESTRUCTIVE_RE 在文本（且去引号后）上匹配：
      · `rm -r -f /x` —— 没有连续的 `-rf` 字样，四个 rm 分支全部落空；
      · `rm "-rf" /x` —— 引号段被 _strip_quoted 整段删掉，只剩 `rm  /x`。
    而执行层 `_shlex_split` 剥引号/拆参数后 rm 会**真的**递归强删。文本层判据
    天然看不全 argv 语义，故此处按 argv 判：程序名含 rm（sudo 之后的也算）且
    所有选项参数字母并集同时含 r 与 f → 拒。
    反向锁（既有 T 组）：`rm -r ./build`（无 f）、`rm file.txt` 必须仍然放行。
    """
    parts = _tokens(cmd)
    if not parts:
        return ""  # 与第 2 层一致：解析不出的引号残缺命令，执行层 _shlex_split 同样会拒
    cleaned = [p.strip("\"'") for p in parts]
    low = [os.path.basename(c).lower() for c in cleaned if c]
    # v1.6.3 位置判据（同 _shell_reexec_reason）：只看 rm token **之后**的选项。
    # `grep -r -f patterns rm` 的 -r/-f 属于 grep、rm 只是被搜索文件名（探针 B02 实锤误拒）。
    rm_at = [i for i, g in enumerate(low) if g in ("rm", "rm.exe")]
    if not rm_at:
        return ""
    start = rm_at[0]
    flag_chars = set()
    for c in cleaned[start + 1:]:
        if c.startswith("-"):
            flag_chars.update(ch.lower() for ch in c.lstrip("-"))
    if "r" in flag_chars and "f" in flag_chars:
        return ('捕获的命令是 rm 且 r/f 拆成多个参数或裹在引号里'
                '（如 rm -r -f / rm "-rf"），文本层模式判不出来，argv 重跑会真的递归强删')
    return ""


def _git_dangerous_reason(cmd):
    """git 全局选项插在子命令前面时的 argv 层补判（v1.6.3）。

    文本层的 `git\\s+push` / `git\\s+clean` 都要求子命令紧跟 git，而 git 允许
    `git -C /repo clean -fxd`、`git -c foo=bar push --force` 这类全局选项插入
    （探针 A09/A10 实锤旁路）。本层按 argv 找子命令 token，再看其**之后**是否出现
    高危参数：push --force / -f(簇)、clean -f*(簇)、reset --hard。
    子命令 token 前若还有 `-c k v` 这类带独立取值的选项，取值会被当成一个普通
    token 跳过（不匹配子命令名即无影响），判据只紧不松。
    反向锁（探针 B08）：`git -C /repo status` 必须放行。
    """
    parts = _tokens(cmd)
    if not parts:
        return ""
    cleaned = [p.strip("\"'") for p in parts]
    low = [os.path.basename(c).lower() for c in cleaned if c]
    git_at = [i for i, g in enumerate(low) if g in ("git", "git.exe")]
    if not git_at:
        return ""
    reason = "捕获的命令是 git 高危子命令（全局选项插入形态），文本层相邻模式判不出来，argv 重跑会真的执行"
    for i in range(git_at[0] + 1, len(cleaned)):
        t = cleaned[i]
        if t.startswith("-"):
            continue
        sub = os.path.basename(t.lower())
        rest = cleaned[i + 1:]
        if sub == "push":
            for a in rest:
                al = a.lower().strip("\"'")
                core = al.lstrip("-")
                if core.startswith("force"):
                    return reason
                if al.startswith("-") and not al.startswith("--") \
                        and "f" in core and set(core) <= set("ufqv"):
                    return reason
        elif sub == "clean":
            for a in rest:
                al = a.lower().strip("\"'")
                core = al.lstrip("-")
                if al.startswith("-") and not al.startswith("--") \
                        and "f" in core and set(core) <= set("fdxqin"):
                    return reason
        elif sub == "reset":
            for a in rest:
                if a.lower().strip("\"'").startswith("--hard"):
                    return reason
    return ""


# PowerShell 删除系别名（v1.6.3）：ri/rm/del/erase/rd/rmdir 都映射到 Remove-Item，
# 文本层的 `remove-item ... -recurse` 认不出别名写法（探针 A13：
# `powershell ri c:\proj -recurse` 放行）。只认「powershell/pwsh 之后第一个位置参数
# 恰为别名 + 其后出现 -recurse/-r」这一窄形态，避免把普通词 "ri" 全局误伤。
# v1.6.5（探针 P-F3）：完整命令名 remove-item 也在表内——文本层要求字面 `-recurse`，
# 而 PowerShell 接受前缀缩写，`powershell Remove-Item c:\p -r` 会真的递归删。
_PS_ALIAS_RM = ("ri", "rm", "del", "erase", "rd", "rmdir", "remove-item")

# PowerShell 宿主的「取值型长选项」（v1.6.6，探针 P16 实锤）：这类开关后面那个看起来像
# 子命令的 token 其实是**它的参数值**——`powershell -ExecutionPolicy Bypass ri C:\p -recurse`
# 里 Bypass 是 -ExecutionPolicy 的值。上一版把第一个非 `-` 开头 token 当子命令位、判完就 break，
# 于是真别名整条看不见。宿主参数是固定白名单，按前缀缩写认，命中就连同取值一起跳过。
_PS_HOST_VALUE_OPTS = ("version", "workingdirectory", "configurationname", "custompipename",
                       "inputformat", "outputformat", "executionpolicy", "threadingmodel",
                       "settingsfile", "psconsolefile", "command", "encodedcommand", "file")

# Remove-Item 里「会递归进子目录」的参数名。-Redescend 与 -Recurse 同义（配合通配符下钻），
# 一并算作递归删除证据。
_PS_RECURSE_WORDS = ("recurse", "redescend")


def _ps_switch_core(tok):
    """把 PowerShell 开关摊成 (开关名, 冒号内联值或 None)：`-Recurse:1` → ("recurse", "1")。

    v1.6.6（探针 P19）：`ri c:\\proj -recurse:1` 会真的递归删，而上一版拿整个 `-recurse:1`
    去比对前缀——"recurse:1" 不是 "recurse" 的前缀 → 漏判。PowerShell 的冒号写法是
    「开关与其值的粘连形态」，判据必须先拆开再比。
    """
    core = tok.lstrip("-").lower()
    if ":" in core:
        head, _, tail = core.partition(":")
        return head, tail
    return core, None


def _ps_bool_false(v):
    """冒号内联值是否明确表示「关」：`-Recurse:$false` / `-r:0`（v1.6.6 反向锁）。"""
    v = v.strip().strip("\"'").lower()
    if v.startswith("$"):
        v = v[1:]
    return v in ("false", "0")


def _is_ps_host(tok):
    """token 是否 PowerShell 宿主（v1.6.5，探针 P-F4：`powershell.exe ri ... -recurse` 漏判）。

    Windows 上最常见的写法就带 .exe，而上一版的判据只认裸名 'powershell'/'pwsh'，
    basename 归一后仍是 'powershell.exe' → 整层落空。宿主名必须与别名层同口径归一。
    """
    return os.path.basename(tok).lower() in ("powershell", "pwsh",
                                             "powershell.exe", "pwsh.exe")


def _ps_recurse_reason(rest):
    """删除系别名之后的开关串里是否有「真的打开递归」的证据。"""
    for a in rest:
        al = a.lower().strip("\"'")
        if not al.startswith("-") or al.startswith("--"):
            continue
        core, inline = _ps_switch_core(al)
        if not core or not any(w.startswith(core) for w in _PS_RECURSE_WORDS):
            continue
        if inline is not None and _ps_bool_false(inline):
            continue  # -Recurse:$false 明确不递归，不是删除证据
        return ("捕获的命令是 PowerShell 删除系命令带递归"
                "（如 powershell ri <路径> -recurse、Remove-Item <路径> -r、-recurse:1），"
                "别名、前缀缩写与冒号内联值都等价于 Remove-Item -Recurse，argv 重跑会真的递归删")
    return ""


def _powershell_alias_reason(cmd):
    parts = _tokens(cmd)
    if not parts:
        return ""
    cleaned = [p.strip("\"'") for p in parts]
    ps_at = [i for i, c in enumerate(cleaned) if c and _is_ps_host(c)]
    if not ps_at:
        return ""
    j = ps_at[0] + 1
    while j < len(cleaned):
        tok = cleaned[j].lower()
        if not tok:
            j += 1
            continue
        if not tok.startswith("-"):
            # 走到这里说明这个 token 是**子命令位**（不是任何开关的取值）。
            # 不是删除系别名 → 本层无话可说，判完即止（保持「只看第一个位置参数」的窄口径）。
            if os.path.basename(tok) in _PS_ALIAS_RM:
                return _ps_recurse_reason(cleaned[j + 1:])
            return ""
        core, inline = _ps_switch_core(tok)
        if (inline is None and core
                and any(o.startswith(core) for o in _PS_HOST_VALUE_OPTS)):
            j += 2  # 取值型宿主开关：开关与它的值一起跳过（探针 P16）
            continue
        j += 1
    return ""


def _unbalanced_quote_reason(cmd):
    """引号不配对 → 无法判定「哪段是文案、哪段是真命令」，一律拒绝重跑（v1.6.5）。

    探针 P-F1 实锤的判据盲区：`git status " ; rm -rf /tmp/x` 只有一个裸双引号，
    `_strip_quoted` / `_has_shell_meta` 的开关机位从它起翻成「在引号内」，于是其后的
    整段被当作文案削掉——破坏性模式与 shell 元字符两层同时看不见 `rm -rf`。
    执行层本身不会中招（shlex 对不闭合引号抛 ValueError → _shlex_split 返回 None →
    verify 拒绝重跑），但**判据层给出「无风险」这个结论是错的**：任何把
    _verify_guard_reasons 当安全信号消费的调用方都会被误导，故按 fail-closed 补判据。

    v1.6.6（探针 P17 实锤的误伤）：**转义引号不算开关机位**。`git commit -m "含 \\" 的文案"`
    里的 `\\"` 是文案的一部分，shell 不会用它结束引号段；上一版按裸字符计数，奇数个转义引号
    就把一条完全配对的命令判成残缺、永久拒绝重跑。判据改用「前面连着奇数个反斜杠 → 被转义」，
    而 `git status " ; rm -rf /x` 这类真残缺仍然命中（尾部没有可吞掉的转义，机位翻不回来自）。
    """
    in_s = in_d = False
    bs = 0  # 紧邻当前字符之前的连续反斜杠数
    for ch in cmd:
        if ch == "\\":
            bs += 1
            continue
        escaped = bs % 2 == 1  # 奇数个反斜杠 → 本字符是被转义的那个引号
        bs = 0
        if escaped:
            continue
        if ch == "'" and not in_d:
            in_s = not in_s
        elif ch == '"' and not in_s:
            in_d = not in_d
        bs = 0
    if in_s or in_d:
        return ("捕获的命令引号不配对，无法判定哪部分是文案、哪部分是真命令，"
                "argv 重跑无法安全判定（这条命令本身也不完整）")
    return ""


def _verify_guard_reasons(cmd):
    """返回「不应自动重跑」的理由列表；空列表 = 允许重跑。

    **八类判据**，任一命中即拒绝（设计意图见 test/run_all.py，护栏相关断言已覆盖到 T16）。
    每条末尾的「产出：`_函数名`」是**给机器读的**：断言 190 从本函数 AST 取出实际被调用的
    产出函数集合，与这里点名的集合做**双向**比对（少点名=漏一层、多点名=幽灵层），
    所以加/删判据时这一行的函数名必须同步——口径漂移会立刻报红，而不是靠人记。

      1. 破坏性模式：在**去引号后的文本**上匹配——`rm -rf /` 拒、`git commit -m "...rm -rf..."` 放。
         产出：`_looks_destructive`
      1b. rm 的 argv 层补判（v1.6.2，v1.6.3 加位置约束）：`rm -r -f` / `rm "-rf"` 在文本层
          看不出来，按 rm token 之后的参数判。产出：`_rm_split_flags_reason`
      1c. git 的 argv 层补判（v1.6.3）：全局选项插入（`git -C repo clean -fxd`）让文本层
          「子命令紧跟 git」的相邻模式落空。产出：`_git_dangerous_reason`
      1d. PowerShell 删除系别名（v1.6.3；v1.6.5 扩到 remove-item 全名与 .exe 宿主名；
          v1.6.6 跳过取值型宿主开关、认 `-recurse:1` 冒号内联值）：
          `powershell ri <路径> -recurse`、`powershell.exe Remove-Item <路径> -r`、
          `powershell -ExecutionPolicy Bypass ri C:\\p -recurse` 都等价递归删。
          产出：`_powershell_alias_reason`
      2. shell 内联脚本（sh -c / bash -lc / cmd /c / powershell -enc ...）：引号或 Base64
         载荷内是**命令**而非文案，一律拒。（补的就是「第 1 层因去引号而看不见引号内真命令」
         这个旁路。v1.6.3 起要求开关位于 shell token 之后，且认短选项簇 -lc/-ic。）
         产出：`_shell_reexec_reason`
      3. 数据库客户端内联语句：mysql -e / psql -c / sqlcmd -Q（引号内 SQL 由引擎执行）
         以及 sqlite3 的 FILENAME 之后位置参数 SQL——同属「引号/参数会被再次解释执行」。
         产出：`_shell_reexec_reason`（与第 2 层同一个函数：两者是同一性质的两种载体）
      4. 顶层 shell 元字符（非引号内的 | & ; > < ` $ ( ) 及**换行**）：argv 重跑无法忠实
         还原，拒。（v1.6.3：换行此前不算元字符，`git push⏎--force` 借文本层的 [^\\n] 边界绕过。）
         产出：`_has_shell_meta`
      5. 引号不配对（v1.6.5）：`git status " ; rm -rf /x` 这类残缺命令里，第 1/4 层的
         「引号内=文案」机位会被单个裸引号一路翻到底，其后的真命令整段被削掉看不见。
         判据无法解析即按最保守方向处理——拒绝重跑。产出：`_unbalanced_quote_reason`

    为什么第 1 层保留「去引号」语义：T6 明确要求「引号内的 rm -rf 只是被提及（如提交信息）
    不应拒绝重跑」。第 2/3 层正是为堵住它带来的旁路而存在——互补，缺一不可。
    """
    reasons = []
    if _looks_destructive(cmd):
        reasons.append("捕获的命令含破坏性模式")
    rm_reason = _rm_split_flags_reason(cmd)
    if rm_reason:
        reasons.append(rm_reason)
    git_reason = _git_dangerous_reason(cmd)
    if git_reason:
        reasons.append(git_reason)
    ps_reason = _powershell_alias_reason(cmd)
    if ps_reason:
        reasons.append(ps_reason)
    quote_reason = _unbalanced_quote_reason(cmd)
    if quote_reason:
        reasons.append(quote_reason)
    shell_reason = _shell_reexec_reason(cmd)
    if shell_reason:
        reasons.append(shell_reason)
    if _has_shell_meta(cmd):
        reasons.append("捕获的命令含 shell 特性（管道/重定向/换行等），argv 重跑无法忠实还原")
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
        elif not in_s and not in_d and ch in "|&;><`$()\n\r":
            return True
    return False


def _shlex_split(cmd):
    """把命令文本还原成参数列表——**写侧 shlex.join 的精确逆元**（v1.8.5，D1 移植轮实锤）。

    旧写法是 `shlex.split(posix=False)` 再「剥掉整段被引号包住的参数」凑合，
    而写侧 aer_wrap 用 shlex.join 编码——它产的是 POSIX 引用，值里的单引号编成
    `'"'"'` 惯用法。非 POSIX 解析器看不懂这个惯用法：它把引号当字面量留在 token 里，
    于是 `git commit -m "don't do it"` 还原成 6 个参数（一个撇号把参数劈成三段）。
    verify 照着这组参数重跑的是**另一条命令**，却按 exit 0 判「已修复」并自动 resolve，
    连记录状态和知识库成功率一起改（探针 _r26_d1_probe 端到端实锤）。

    现在的口径（与 shlex.join 一一对应，不再需要「再剥一层」这种补丁）：
      · 只在引号**外**的空白处分参数；引号内的一切（空白、`;`、`$`）都是字面量；
      · 单双引号只作定界符、不进值；相邻的引号段与裸段**拼接成一个参数**
        ——这正是 `'"'"'` 惯用法所需的还原规则；
      · **不处理反斜杠转义**：Windows 路径里的 `\\` 是分隔符不是转义符，
        posix=True 会把 `C:\\Users\\x` 吃成 `C:Usersx`（这条坑旧注释里就记着，原样保留）；
      · 引号不闭合或没有任何参数 → None，调用方按「无法忠实还原」拒绝重跑，
        绝不照着猜出来的参数跑一条别的命令。
    """
    toks = []
    cur = []
    quote = ""      # "" 表示当前在引号外；"'" / '"' 表示在对应引号内
    started = False  # 当前参数是否已经开始——用来区分「一个空串参数」和「根本没有参数」
    for ch in cmd:
        if quote:
            if ch == quote:
                quote = ""
            else:
                cur.append(ch)
            continue
        if ch in "\"'":
            quote = ch
            started = True
            continue
        if ch.isspace():
            if started:
                toks.append("".join(cur))
                cur = []
                started = False
            continue
        cur.append(ch)
        started = True
    if quote:
        return None  # 引号不闭合：文本残缺，还原结果不可信
    if started:
        toks.append("".join(cur))
    return toks or None


def cmd_verify(args):
    """重跑捕获的原始命令，自动确认修复是否生效（闭环的「验证」环节）。

    aer_wrap / log --cmd 已把失败命令存进记录。修复后重跑同一命令：
      - exit 0 → 确认修复生效，自动 resolve(--success true) 并附证据（复用 resolve 全链路）；
      - 非 0 → 如实报告仍未修复，绝不标记成功。
    安全护栏：破坏性命令 / 把引号内当代码执行的命令 / 含 shell 特性的命令，
    默认一律拒绝自动重跑（需 --force）；真正执行前必须显式 --yes
    （避免「记录一下」顺带把命令又跑一遍的副作用）。
    另有一条不给 --force 出口的闸：命令文本被脱敏掩码改写过的记录根本不重跑
    （重跑的是另一条命令，见下方 command_masked 分支）。
    """
    # --timeout 参数界（v1.7.3，第十一轮探针 D2 实锤）：`--timeout 0` / `-1` 此前原样进了
    # `subprocess.run(timeout=...)`，命令刚启动就被判超时，输出却是
    # `{"ok": false, "error": "重跑超时（0s），未确认修复"}`——把「参数写错」说成了
    # 「修复没有生效」。这是 aer_wrap v1.6.6 已经修过的**同一个缺陷类**
    # （「用法错误不得伪装成命令失败」），当时只修了包装器、漏了 verify 这条更常被
    # 调用的重跑路径（同一缺陷类只修一个入口 = 必然复发）。
    # 判在动任何东西之前：参数非法与记录内容、护栏、--yes 都无关。
    timeout, timeout_err = common.explicit_int(getattr(args, "timeout", None), 120, "--timeout")
    # 0 与负数同罪，且这里必须比 explicit_int 更严：explicit_int 刻意放行显式 0
    # （对「条数」类参数 0 是正当语义：`--top 0` = 不要条目），但**时长** 0 不是
    # 「不设超时」，是「立刻杀」——`subprocess.run(timeout=0)` 让命令刚 fork 就超时。
    if not timeout_err and timeout <= 0:
        timeout_err = ("--timeout 必须是正整数秒（实际 %r）：0 或负数不是「不限时长」，"
                       "而是让重跑命令刚启动就被判定超时并杀死" % (timeout,))
    if timeout_err:
        print(json.dumps({
            "ok": False,
            "error_type": "usage_error",
            "error": timeout_err,
            "hint": "--timeout 必须是正整数秒（默认 120）。0 或负数会让重跑命令刚启动就被判定"
                    "超时并杀死，报出来的「未确认修复」不是关于修复的结论，是参数错误。",
        }, ensure_ascii=False, indent=2))
        return
    records = _read_records()
    rec = next((r for r in records if r.get("id") == args.id), None)
    if not rec:
        print(json.dumps({"ok": False, "error_type": "not_found",
                          "error": f"id {args.id} not found"}, ensure_ascii=False))
        return
    cmd = common.as_str(rec.get("command"), "").strip()
    if not cmd:
        print(json.dumps({
            "ok": False, "error": "该记录没有捕获到可重跑的命令（log 时未提供 --cmd）",
            "hint": "用 error_logger.py resolve --id <id> --success true --evidence '<人工证据>' 手动确认",
        }, ensure_ascii=False))
        return
    # 命令文本被脱敏改写过的记录，一律不重跑、也不预览（v1.8.5，D1 同类扩散 D1b 实锤）。
    # `command` 在 `_REDACT_FIELDS` 里：命令带 AWS key / Bearer 之类的形状时，
    # 入库那一刻文本就被抹成等长掩码，verify 从这里还原参数重跑的是
    # **凭证被抹掉的那条命令**——探针实测：原始命令 exit 1（还没修好），
    # 掩码版 exit 0，于是 verify 报 verified=true 并把记录自动 resolve、回填 KB 成功率。
    # 这条闸没有 --force 出口：--force 表达的是「我核对过重跑是否安全」，
    # 它没法让一份被改写的文本变回原命令，结论照样不是关于那条命令的事实。
    # 只认 `command_masked` 这个专用键，不拿 `redacted` 凑——后者任何字段命中都置真，
    # 会把「只有消息里有密钥、命令本身干净」的记录一起误拒。
    # 新记录由 make_record 明确写 command_masked=False；v1.8.5 之前的历史记录没有这个键。
    # 历史记录若同时有脱敏痕迹且命令含掩码星号，就无法证明它是原命令，必须拒绝重跑。
    _command_masked = rec.get("command_masked")
    if _command_masked is None and (rec.get("redacted") is True or rec.get("redact_rules")) \
            and "*" in cmd:
        _command_masked = True
    if _command_masked is True:
        print(json.dumps({
            "ok": False,
            "error_type": "not_rerunnable",
            "error": "这条记录里的命令文本被脱敏改写过（凭证已掩码），无法忠实重跑",
            "redact_rules": rec.get("redact_rules") or [],
            "hint": "请手动重跑当初那条命令（带真实凭证），再用 "
                    "error_logger.py resolve --id %s --success true --evidence '<人工证据>' 确认；"
                    "掩码是等长的，命令行里少一个字符就是另一条命令，"
                    "所以这里的任何结论都不适用于你当初的失败" % (args.id,),
        }, ensure_ascii=False, indent=2))
        return
    # 读取侧回显面（第十三轮探针 P9 实锤）：verify 把记录里的 command **原样**打进自己的
    # JSON——dry_run 的 would_run、拒绝重跑的 cmd、超时与异常回显都是它。此前这些载荷
    # 零计数（--dry-run 实测键集只有 ['dry_run','guard_note','note','ok','would_run']），
    # 于是「预览一下要跑什么」成了把凭据贴回屏幕的一条通道。
    # 逐分支只传**该分支真正打印的那几段**，不做整包 spread（口径同第十二轮）。
    _ow_cmd = common.outward_flags(records=[cmd])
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
                "guard_note": "破坏性检测是尽力而为的黑名单，不是安全边界；--force 前请逐条人工核对命令",
                "hint": "确认安全请用 --force，或手动重跑后用 resolve 附人工证据",
                **_ow_cmd,
            }, ensure_ascii=False, indent=2))
            return
    if not args.yes:
        print(json.dumps({"ok": True, "dry_run": True, "would_run": cmd,
                          "guard_note": "破坏性检测是尽力而为的黑名单，不是安全边界；预览请核对命令本身",
                          "note": "未指定 --yes，仅预览。确认要重跑该命令以验证修复请加 --yes",
                          **_ow_cmd},
                         ensure_ascii=False))
        return
    parts = _shlex_split(cmd)
    if not parts:
        print(json.dumps({"ok": False, "error": "无法用 shlex 还原命令为参数列表，请手动重跑",
                          "cmd": cmd, **_ow_cmd}, ensure_ascii=False))
        return
    print("[verify] 重跑捕获命令: %s" % cmd, file=sys.stderr)
    # 忠实还原：在捕获命令时的工作目录下重跑，否则相对路径命令（./script.py、make 等）
    # 会在错误目录执行，给出误导性的「仍未修复 / 已修复」结论。
    # v1.7.9（移植轮探针 P6r 实锤，主张 R9-2）：cwd 是**从记录里读出来的字段**，
    # 旧写法 `rec.get("cwd") or None` 只挡空值，挡不住形状——`{"cwd": {"x":1}}`
    # 或 `{"cwd": ["a"]}` 会一路走到 `os.path.isdir()`，在那里抛 TypeError，
    # 整条 verify 崩在重跑**之前**。用户看到的是「脚本自己崩了」，而 verify 唯一的产出
    # 是「修复有没有生效」——一条脏历史把验证永久锁死，与 as_list 修的是同一族。
    # 口径：非字符串的 cwd 不是「一个不存在的路径」，而是「没有可用的路径」，
    # 所以不经 isdir 猜测（把 dict 变成 str 再判「目录不存在」是替用户编一个假现场），
    # 直接按缺失处理、在当前目录重跑，并在 stderr 点名（stdout 必须留给纯 JSON）。
    raw_cwd = rec.get("cwd")
    cwd = raw_cwd if isinstance(raw_cwd, str) and raw_cwd else None
    if raw_cwd is not None and not isinstance(raw_cwd, str):
        print(json.dumps({"ok": True,
                          "warning": "记录里的工作目录字段不是字符串，本次在当前目录重跑",
                          "cwd_field_type": type(raw_cwd).__name__},
                         ensure_ascii=False), file=sys.stderr)
    if cwd and not os.path.isdir(cwd):
        print(json.dumps({"ok": False, "warning": "记录中的工作目录已不存在，回退到当前目录重跑",
                          "missing_cwd": cwd,
                          # cwd 同样取自记录、也只有这个分支把它打印出去，故单独取样
                          **common.outward_flags(records=[cwd])},
                         ensure_ascii=False), file=sys.stderr)
        cwd = None
    try:
        # 重跑用的、以及超时文案里报出的，都必须是上面过完参数界的那个值——
        # 读 args.timeout 会绕过这道闸，把判据变成摆设（同一数字只留一个来源）。
        r = subprocess.run(parts, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, cwd=cwd)
    except subprocess.TimeoutExpired:
        print(json.dumps({"ok": False, "error": f"重跑超时（{timeout}s），未确认修复", "cmd": cmd,
                          **_ow_cmd}, ensure_ascii=False))
        return
    except Exception as e:
        print(json.dumps({"ok": False, "error": f"重跑命令失败: {e}", "cmd": cmd,
                          **_ow_cmd}, ensure_ascii=False))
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
    # v1.6.7：同 resolve——空日志时正确回答是「该 id 不存在」，不是「文件没找到」。
    found = False
    out_lines = []
    for rec in records:
        if rec.get("id") == args.id:
            found = True
            continue
        out_lines.append(json.dumps(rec, ensure_ascii=False))
    if not found:
        print(json.dumps({"ok": False, "error_type": "not_found",
                          "error": f"id {args.id} not found"}, ensure_ascii=False))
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
    """按条件批量删除记录。

    v1.6.2 闸门：与 archive 对齐——必须至少给一个过滤条件。
    不带过滤的 purge 一条 `--yes` 就清空全部历史（含未处理项），而「漏写过滤」
    比「真想全清」常见得多；确要全清必须显式 `--all --yes` 双确认。
    """
    if not (args.before or args.kind or args.status) and not getattr(args, "all", False):
        print(json.dumps({
            "ok": False,
            "error_type": "usage_error",
            "error": "purge 必须至少指定一个过滤条件（--before / --kind / --status）；"
                     "确要清空全部请显式加 --all（并仍需 --yes）",
            "hint": "例如：error_logger.py purge --status resolved --yes",
        }, ensure_ascii=False, indent=2))
        return
    records = _read_records()
    # v1.6.7：删除此处原有的 `if not records: → "log file not found or empty"` 早退分支。
    # 它让同一个命令对同一个结果给出两种相反裁决：日志里有 5 条但都不匹配 →
    # `ok:true deleted_count:0`；日志为空（`archive --before` 之后的正常状态）→
    # `ok:false` 且文案像「工具坏了」。归档后再清一次就报错，是链路自己断自己。
    # 现在两条路同归一处：0 条可删就照实报 0。
    to_delete = []
    out_lines = []
    for rec in records:
        match = True
        if args.kind and rec.get("kind") != args.kind:
            match = False
        # status 过滤走读侧归一（v1.7.0，主张 H2 同族扩散）：`--status open` 的语义是
        # 「筛掉未解决的记录」，而记录侧可能是手写/导入的 `"Open"`——裸相等比较会让它
        # 躲过清理，与 stats / metrics / review 看得见它相矛盾（同一筛选两套口径）。
        # 野值（如 `"wip"`）经 as_status 原样保留，因此**不会**被 open 误伤，
        # 归一只收紧「本该匹配」的那一类。
        if args.status and common.as_status(rec.get("status")) != args.status:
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
    if not to_delete:
        # v1.6.7：与 archive 的 `if not moved_ids` 短路同构——「什么都没删」不该有
        # 任何磁盘副作用。旧实现即便 0 命中也会整文件重写一遍，把读取时已隔离留证的
        # 坏行从主文件里物理抹掉（归档侧不会，因为它先短路）。
        print(json.dumps({
            "ok": True, "deleted_count": 0, "deleted_ids": [],
            "remaining": len(out_lines),
            "message": "没有符合过滤条件的记录，主日志未改动。",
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
            "error_type": "usage_error",
            "error": "archive 必须至少指定一个过滤条件（--before / --kind / --status）",
            "hint": "例如：error_logger.py archive --before 2026-01-01（先 --dry-run 预览）",
        }, ensure_ascii=False, indent=2))
        return
    records = _read_records()
    # v1.6.7：去掉 `if not records: → "log file not found or empty"` 早退分支。空日志时
    # 下面那条 `if not moved_ids` 已经给出正确裁决（ok:true / moved_count:0 / 主日志未改动），
    # 两处并存等于「同一语义两套实现」，而其中一套把「没有记录」报成「文件读不到」。
    keep_lines, moved_lines, moved_ids = [], [], []
    for rec in records:
        move = True
        if args.before and not _ts_ok(rec.get("timestamp", ""), before=args.before):
            move = False
        if args.kind and rec.get("kind") != args.kind:
            move = False
        # 与 purge 同一归一口径（v1.7.0，主张 H2 同族扩散，见 purge 处注释）。
        if args.status and common.as_status(rec.get("status")) != args.status:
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
            # v1.7.9（探针 P2 实锤）：编码走 FILE_TEXT_ENCODING——BOM 在读取这一层就被吃掉，
            # 于是下面「原样回写归档」不会再像旧写法那样把 BOM 一起带回磁盘（那是 -1 永久的原因）。
            with open(archive_log_path(), "r",
                      encoding=common.FILE_TEXT_ENCODING) as f:
                existing = [ln for ln in f.read().splitlines() if ln.strip()]
    except UnicodeDecodeError as e:
        # v1.6.3：归档含非 UTF-8 字节（GBK 编辑器保存过）时严格解码抛 UnicodeDecodeError
        # ——它不是 OSError，旧兜底接不住，一条坏字节崩掉整条 archive（探针 D06 实锤）。
        # 这里**不能**用 errors="replace" 续读：本函数会把 existing 原样回写归档，
        # 容错解码会把好字节永久换成 U+FFFD——「不损坏数据」优先于「命令必须成功」，
        # 故拒绝执行并如实报告，主日志保持未动。
        print(json.dumps({"ok": False, "error": f"归档文件含非 UTF-8 字节，拒绝合并回写"
                                                f"（主日志未改动）：{e}"},
                         ensure_ascii=False, indent=2))
        return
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
        # v1.7.8（第十七轮 F7，探针 `_p17probe_d` F7 实锤）：这一层的回滚失败原先是
        # `except OSError: pass`，然后**照样**打印「已回滚归档到原状 / rolled_back: true」。
        # 实测注入两次写失败后：载荷说已回滚，磁盘上归档 2 行、主日志 3 行、
        # 同一条记录在两个文件里各存一份——「账面说没事」比报错更误导，
        # 而本技能的全部价值就是账面可信。回滚成不成必须各报各的。
        try:
            _atomic_write_lines(archive_log_path(), existing)
            rolled_back = True
            rollback_error = None
        except OSError as rb:
            rolled_back = False
            rollback_error = str(rb)
        payload = {
            "ok": False,
            "error": ("收缩主日志失败"
                      + ("，已回滚归档到原状" if rolled_back else "，且归档回滚**也失败**")
                      + "：%s" % e),
            "rolled_back": rolled_back,
        }
        if not rolled_back:
            payload["rollback_error"] = rollback_error
            payload["duplicate_records"] = len(moved_ids)
            payload["message"] = (
                "这批 %d 条记录现在**同时存在于主日志与归档两处**（回滚没成功，主日志也没收缩）。"
                "后果不是丢数据而是重复计：主日志照常全量扫描，归档另存一份。"
                "请勿在未处理的情况下重复 archive（每重复一次就多一份）；"
                "先修好主日志所在目录的可写性，再重跑一次 archive（同一批记录会以新归档内容覆盖，"
                "重跑前先跑 stats 看 archived_total 是否已包含它们）。"
                % len(moved_ids))
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    print(json.dumps({
        "ok": True, "moved_count": len(moved_ids), "remaining": len(keep_lines),
        "archive_path": archive_log_path(),
        # v1.7.9（移植轮探针 P1 实锤，主张 R9-4）：归档条数走 `_archived_count()`
        # 这**同一个**判据，不再在本函数里用 `len(existing) + len(moved_lines)` 自己算一份。
        # 旧写法是「同一件事两份口径」：探针里同一份归档内容只差文件头 3 字节 BOM，
        # `archive` 报 3、`stats` 报 -1，两条命令各说各话而用户无法判断哪个能当真。
        # 算式在「读得动」时与判据同值，读不动时它却照报一个漂亮的数——
        # 单出口让「归档不可信」这个结论在两条命令里同时出现，或同时不出现。
        "archived_total": _archived_count(),
        # v1.7.6（探针 _p14c C1 / _p14d D3 实锤）：这里原来写「如需彻底清理请另行 purge」，
        # 而 cmd_purge 只读主日志（_read_records → error_log_path），**永远扫不到归档**——
        # 实测照这句提示跑 `purge --all --yes` 得到 deleted_count:0，归档逐字节不变。
        # 一条命令的成功输出把操作者指给一个做不到的命令，比不提更糟：
        # 人会以为清理已经完成。改指本轮新增的回收出口。
        "message": "记录已移入归档且未删除；归档不再进入全量扫描，但**仍占磁盘且含原文**。"
                   "彻底清理请走 error_logger.py reclaim --category archive --yes。",
    }, ensure_ascii=False, indent=2))


# 每个回收类别「删掉之后就没了的东西」——必须与 `SKILL.md` 数据存储清单同口径，
# 由断言逐条比对（文案与判据分家是本仓库反复清掉的缺陷类）。
RECLAIM_CATEGORY_LOSS = {
    "quarantine": "坏行逐条留证（*.corrupt-lines）：删掉后损坏原因再无从追查，"
                  "但同一条坏行若仍在主文件里，下次读取会重新留证。",
    "scene": "整文件损坏现场（*.corrupt）：删掉后这份「坏之前的原样」永久消失。",
    "backup": "整体覆盖前的回滚副本（*.replaced）：删掉后 import --mode replace / "
              "guardrails --revoke 就无法回退到上一版内容。",
    "archive": "归档记录（errors.archive.jsonl）：purge 从不碰它；删掉即彻底消失，"
               "与 purge 的不可逆删除同级。",
    "tmp": "半截产物与探测残留（reports/<日期>-*.tmp、.aer.lock.probe-*）：本工具自己创建、"
           "除本命令外无人收尾；reports 的 .tmp 只收「老到不可能还有人在写」的孤儿。",
}


@locked
def cmd_reclaim(args):
    """回收「只有本工具会创建、却没有任何命令会删」的磁盘残留（v1.7.6 · 第十四轮）。

    为什么必须有这条命令（四支探针一致实锤，见 references/version_notes.md 第 35 节）：
    本工具会写下坏行留证 `*.corrupt-lines`、整文件损坏现场 `*.corrupt`、整体覆盖前的
    回滚副本 `*.replaced`、归档 `errors.archive.jsonl`、被 kill 留下的 `reports/*.tmp`
    与写锁探测残留 `.aer.lock.probe-*`——**全部只创建、无回收**。于是 `SKILL.md` 写明的
    补救通道做完之后（purge / delete / export→import replace），读侧报警归零、`ok:true`
    照发，而那段原文逐字留在这些文件里（`_p14a` R1、`_p14c` C3、`_p14d` D3）：
    「已处置」成了文档性假象。谁创建的东西谁负责收尾。

    三条闸门，一条都不能少：
    ① **默认只盘点**——不带 `--category` 时一个文件都不动；
    ② 删除必须 `--yes` **且**点名类别（一次误操作同时抹掉证据 + 回滚副本 + 归档，
       是没有人能在事后追认的动作；与 purge 的「必须带过滤条件或显式 --all」同一哲学）；
    ③ 载荷里**只有文件名与字节数，永不读内容**。这些文件存在的全部理由就是「原文证据」，
       把内容打印出去等于新开一条外流面，与第十二、十三轮收紧回显的全部结论相反；
       也因此它**不走** common.outward_flags——那个出口统计「这次真打印出去的文本」，
       而这些载体只存在于磁盘上、永远不出现在 stdout（结构锁钉住）。

    每个类别删掉的是什么，必须在删之前说清楚（`warnings`）：证据没了 ⇒ 损坏原因再无从查；
    回滚副本没了 ⇒ `import --mode replace` 之后无法回退；归档没了 ⇒ 记录彻底消失。
    """
    wanted = list(args.category or [])
    unknown = [c for c in wanted if c not in EVIDENCE_CATEGORIES]
    if unknown:
        print(json.dumps({
            "ok": False,
            "error_type": "usage_error",
            "error": "未知回收类别：%s" % "、".join(unknown),
            "valid_categories": list(EVIDENCE_CATEGORIES),
            "hint": "例如：error_logger.py reclaim --category quarantine --yes"
                    "（先用不带 --yes 的形态看清单）",
        }, ensure_ascii=False, indent=2))
        return
    if args.yes and not wanted:
        # 「--yes 但不说删哪些」故意拒绝：默认值不该决定一次不可逆操作的删除范围。
        print(json.dumps({
            "ok": False,
            "error_type": "usage_error",
            "error": "回收不可逆，--yes 必须与至少一个 --category 同时给出",
            "valid_categories": list(EVIDENCE_CATEGORIES),
            "hint": "先跑 error_logger.py reclaim（只盘点），再决定要收哪一类。",
        }, ensure_ascii=False, indent=2))
        return
    inv = data_dir_evidence()
    payload = {"ok": True, "action": "reclaim", "data_dir": data_dir(),
               "count": inv["count"], "bytes": inv["bytes"],
               "by_category": inv["by_category"], "items": inv["items"],
               "content_printed": False,
               "note": "清单只有文件名与字节数：这些载体的内容就是原文证据，"
                       "本命令永不把它打印出来。"}
    if inv["deferred_count"]:
        # 「没进清单」也要点名：否则一次 0 条的盘点会让用户以为残留已清空。
        payload["deferred"] = inv["deferred"]
        payload["deferred_note"] = ("以下 %d 项在回收范围内、但这次判定还未过孤儿宽限期，"
                                    "故未列入清单、也不会删除：%s"
                                    % (inv["deferred_count"], tmp_defer_reason()))
    if inv["unreadable"]:
        # 同一条哲学的另一半：「没读到」也不是「没有残留」。变异电池 m04 实锤原先这里
        # 会吐一份 count=0 的空清单，读起来与「磁盘干净」不可区分（未判定 ≠ 干净，v1.7.0）。
        # 只报哪一层与错误类型，仍然不报任何内容。
        payload["unreadable"] = inv["unreadable"]
        payload["unreadable_note"] = ("以下 %d 层目录这次**读不到**（%s），所以 count=%d 只表示"
                                      "「读到的范围内没有残留」，不表示数据目录已经清空；"
                                      "请把这一层恢复可读后重新盘点。"
                                      % (len(inv["unreadable"]),
                                         "、".join("%s=%s" % (u["scope"], u["error"])
                                                   for u in inv["unreadable"]),
                                         inv["count"]))
    if not wanted:
        payload["removed"] = []
        payload["hint"] = ("未删除任何文件。确认要收哪一类后加 --category（可重复）与 --yes，"
                           "例如 reclaim --category quarantine tmp --yes。")
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    will = [it["name"] for it in inv["items"] if it["category"] in set(wanted)]
    payload["categories"] = wanted
    payload["warnings"] = {c: RECLAIM_CATEGORY_LOSS[c] for c in wanted}
    if not args.yes or args.dry_run:
        payload["preview"] = True
        payload["will_remove"] = will
        payload["will_remove_bytes"] = sum(it["bytes"] or 0 for it in inv["items"]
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
        # 删不掉就点名——本轮整条透镜就是「回收面不能靠 ignore 假装成功」。
        payload["failed_hint"] = ("以上文件删除失败（多半被占用或只读），仍留在磁盘上；"
                                  "命令不因此报错，但它们**还在**。")
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def main():
    force_utf8_output()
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

    p_mt = sub.add_parser("metrics",
                          help="效果度量：复发率/假修复率/MTTR/解决率/知识库杠杆/未解决加权")
    p_mt.add_argument("--since", default="", help="只统计该时刻之后的记录（ISO，缺省=全部）")
    # 与 self_review 的 --days 同一个窗口出口（common.within_last_days），缺省 None=全量。
    p_mt.add_argument("--days", type=int, default=None,
                      help="只统计近 N 天的记录（与 self_review report/review 同一窗口口径；缺省=全部）")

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
    p_purge.add_argument("--all", action="store_true",
                         help="显式允许无过滤条件清空全部记录（v1.6.2 闸门；默认 purge 必须带 --before/--kind/--status 之一）")

    # archive 与 purge 的差别就是分界线：移动而非销毁，故不需要 --yes，只需 --dry-run 预览
    p_ar = sub.add_parser("archive", help="把老记录移出主日志归档（不删除，无需确认）")
    p_ar.add_argument("--before", default="", help="早于该时间戳的记录")
    p_ar.add_argument("--kind", default="", help="error|feedback|self_review")
    p_ar.add_argument("--status", default="", help="open|resolved|unresolved")
    p_ar.add_argument("--dry-run", action="store_true", help="预览模式")

    # reclaim 与 purge 的分界：purge 删的是**记录**（主日志里的行），reclaim 收的是
    # 「工具自己写下的旁路文件」——留证、现场、回滚副本、归档、半截产物。
    # 类别清单来自 common.EVIDENCE_CATEGORIES（同一判据也用于盘点与文档清单），
    # 这里不写 choices=：拒绝逻辑只留 cmd_reclaim 一份实现，两处拒绝就是两处会漂移的口径。
    p_re = sub.add_parser("reclaim",
                          help="盘点/回收本工具创建却无人收尾的留证与备份残留（默认只盘点）")
    p_re.add_argument("--category", action="append", default=[],
                      help="回收类别 quarantine|scene|backup|archive|tmp（可重复；省略=只盘点不删）")
    p_re.add_argument("--yes", action="store_true",
                      help="确认不可逆回收（必须与至少一个 --category 同时给出）")
    p_re.add_argument("--dry-run", action="store_true", help="预览：零磁盘改动")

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
        # v1.6.5（探针 P-A10）：裸调用不再打印纯文本帮助 + rc 0——那违反
        # 「stdout 恒为带 ok 字段的 JSON」契约。见 common.bare_invocation。
        bare_invocation("error_logger.py", sub)


if __name__ == "__main__":
    # v1.6.6：入口守卫统一走 common.main_guard。此前本文件与 knowledge_base 各自
    # 手写了一份 `except LockTimeout`，两份**文案不同**（这里多一句「错误本身尚未被记录」），
    # 而 self_review / auto_fix / error_analyzer / aer_wrap 四个入口压根没有这个分支——
    # 同一场锁争用在 guardrails 里报的是 `error_type: unhandled_exception` + rc 1
    # （探针 B13 实锤），调用方按 error_type 分支就把「排队失败」误判成「工具坏了」。
    # 「同一语义多处实现 → 各自漂移」是本技能反复在清理的缺陷类，这次清到自己身上。
    main_guard(main, "error_logger.py")
