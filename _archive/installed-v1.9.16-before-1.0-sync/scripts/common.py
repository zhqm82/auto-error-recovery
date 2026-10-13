#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""共享常量与工具（被各脚本 import，避免阈值/分类法漂移）。

数据目录可通过环境变量 AER_DATA_DIR 覆盖，便于测试隔离与用户自定义位置。
"""
import os
import re
import time as _time
import functools
import uuid

# 根因六分类（禁止用 unclassified 作为产出值；仅作历史数据兼容保留在 LEGACY 中）
ROOT_CAUSES = [
    "knowledge_gap",      # 知识缺口：不知道正确做法
    "process_flaw",       # 流程缺陷：步骤遗漏、顺序错误
    "carelessness",       # 粗心大意：拼写、路径、参数错误
    "environment",        # 环境问题：权限、依赖、网络、系统
    "user_feedback",      # 用户反馈：用户纠正或拒绝
    "outdated_knowledge", # 知识过时：用了已废弃的方法
]
# 历史兼容：老数据可能含此值，读取时不报错，但不再主动产出
LEGACY_ROOT_CAUSES = ROOT_CAUSES + ["unclassified"]

# 错误类型受控枚举（error_logger 与 knowledge_base 共用，避免两处口径漂移）
ERROR_TYPES = ["tool_error", "code_error", "logic_error", "validation_error", "other"]

# 严重度受控枚举（v1.5.0 新增，借鉴 error-diagnostics 的 severity 分类，统一口径）
SEVERITIES = ["critical", "high", "medium", "low"]

# 反思质量口径（v1.7.0 集中化）
# 缺陷背景：此前 error_logger.py 与 self_review.py 各持一份套话词表且已发生真实漂移
# （error_logger 含「下次留神」、self_review 不含），导致同一句反思在两个引擎判定相反：
# error_logger 判 low，而 self_review 的 report「低质量反思」章节却不标记。
# 现统一到此处，两个引擎共同引用，杜绝再次漂移。
REFLECTION_MIN_LEN = 12
GENERIC_REFLECTIONS = (
    "下次注意", "注意一下", "下次小心", "以后注意", "多注意", "小心点", "下次留神",
)


def reflection_quality(text):
    """统一的反思质量判定，返回 (quality, reason)；quality ∈ empty|low|ok。

    error_logger.resolve 与 self_review.report 必须共用此函数，
    否则同一份数据在写入时与回顾时会得到不一致的评价。
    """
    t = (text or "").strip()
    if not t:
        return "empty", "反思为空，请填写具体预防措施"
    if len(t) < REFLECTION_MIN_LEN:
        return "low", "反思过短，应写具体可执行措施而非一句话"
    for g in GENERIC_REFLECTIONS:
        if g in t:
            return "low", f"反思含套话（如'{g}'），应写具体动作"
    return "ok", ""

# 过时判定（prune 与 stale-check 共用同一函数，消除 90/180 天口径冲突）
STALE_DAYS = 90       # 命中为 0 且超过此天数 → 可能过时
STALE_MAX_DAYS = 180  # 不论命中，超过此天数 → 复核

DATA_DEFAULT_SUBDIR = "auto-error-recovery"

# 时区：东八区（与豆包版一致，供 datetime_fromiso 归一化 naive 时间）
from datetime import timezone, timedelta
CST = timezone(timedelta(hours=8))


def data_dir():
    """返回数据存储目录，可用 AER_DATA_DIR 覆盖（便于测试隔离）。"""
    override = os.environ.get("AER_DATA_DIR")
    if override:
        return override
    return os.path.join(os.path.expanduser("~"), DATA_DEFAULT_SUBDIR)


# --- 数据文件路径：一律用函数，不要用模块级常量 -------------------------------
# 反例（本版曾有的写法）：LOG_DIR = data_dir(); ERROR_LOG = os.path.join(LOG_DIR, ...)
# 模块级常量在 import 时就固化，此后修改 AER_DATA_DIR 不再生效，
# 于是「先设环境变量还是先 import」变成一条无人声明的隐式依赖——
# 测试隔离曾因此只能靠行序侥幸正确（见 v1.9.7 的隔离护栏，v1.9.9 起由本组函数从根上消除）。
# 函数式解析让路径永远跟随当前环境，代价只是一次 os.path.join。


def error_log_path():
    """errors.jsonl 的完整路径（每次现算，跟随当前 AER_DATA_DIR）。"""
    return os.path.join(data_dir(), "errors.jsonl")


def archive_log_path():
    """errors.archive.jsonl 的完整路径（每次现算）。"""
    return os.path.join(data_dir(), "errors.archive.jsonl")


def kb_path():
    """knowledge_base.json 的完整路径（每次现算）。"""
    return os.path.join(data_dir(), "knowledge_base.json")


def reports_dir():
    """reports/ 目录路径（每次现算）。"""
    return os.path.join(data_dir(), "reports")


def backup_corrupt(path):
    """把损坏的数据文件改名为 <path>.corrupt 留证，返回备份路径（失败返回 ""）。

    为什么必须留现场：脏数据可以在读取时规范化修补（见 knowledge_base._normalize_entries），
    但修补前的原始文件是唯一的证据——不留就被下一次写入静默覆盖，损坏原因再无从追查。
    本版此前只在 knowledge_base.load_kb 里内联了这段逻辑（且只覆盖知识库），
    现集中到此处成为单一出口，并扩展到错误日志。
    """
    backup = path + ".corrupt"
    try:
        if os.path.exists(backup):
            os.remove(backup)
        os.rename(path, backup)
        return backup
    except OSError:
        return ""


def quarantine_corrupt_line(path, raw_line):
    """把逐行读取时无法解析的损坏行追加进 <path>.corrupt-lines 留证，不动主文件。

    为什么不能调用 backup_corrupt：后者会改名**整个**文件，而在「逐行读取、多数行完好」
    的场景下改名整个文件会连好数据一起丢弃。这里只隔离坏行——证据与可用数据两全。
    读取路径务必调用本函数而非 backup_corrupt；backup_corrupt 仅用于「整文件损坏/写前
    保全」这类整文件级场景。
    """
    sidecar = path + ".corrupt-lines"
    try:
        with open(sidecar, "a", encoding="utf-8") as fh:
            fh.write((raw_line or "") + "\n")
    except OSError:
        pass


def make_record(kind, etype="", message="", **extra):
    """构建一条标准记录，公共字段统一填充——记录构造的单一出口。

    为什么必须集中：此前 error_logger.py 的 log / feedback / self-review 各写一份
    字段表，新增字段要改三处，漏一处就造成「同类记录字段不齐」。
    这类漏写真实发生过：feedback 记录长期没有 severity / project / fingerprint，
    导致最有价值的用户反馈信号在 stats.by_severity / by_project 里完全不可见
    （直到 v1.7.0 才发现并补上）。现在新增字段只需改这里一处。
    """
    rec = {
        "id": uuid.uuid4().hex[:12],
        "timestamp": now_iso(),
        "kind": kind,
        "type": etype,
        "message": message,
        "severity": extra.pop("severity", "") or "medium",
        "context": extra.pop("context", "") or "",
        "root_cause": extra.pop("root_cause", "") or "unclassified",
        "reflection": extra.pop("reflection", "") or "",
        "tool": extra.pop("tool", "") or "",
        "command": extra.pop("command", "") or "",
        "task": extra.pop("task", "") or "",
        "project": extra.pop("project", "") or "",
        "fingerprint": extra.pop("fingerprint", "") or "",
        "status": "open",
        "resolution": "",
        "resolved_at": "",
        "evidence": extra.pop("evidence", "") or "",
    }
    rec.update(extra)  # 调用方自定义字段（如 duplicate_of / source）
    return rec


def ensure_dir():
    """确保数据目录存在。"""
    os.makedirs(data_dir(), exist_ok=True)


def now_iso():
    """当前时间的 ISO 格式字符串（东八区，秒精度）。"""
    from datetime import datetime
    return datetime.now(CST).isoformat(timespec="seconds")


def atomic_write_json(path, obj):
    """原子写入 JSON 文件：先写临时文件再 os.replace。"""
    import json
    ensure_dir()
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def atomic_write_lines(path, lines):
    """原子写入行列表（JSONL）：先写临时文件再 os.replace。"""
    ensure_dir()
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for line in lines:
            f.write(line + "\n")
    os.replace(tmp, path)


def ts_sort_key(raw):
    """时间排序键的单一出口：按真实时刻排，不用字符串字典序。

    返回 (0, epoch秒) 或 (1, 0.0)（无法解析/缺失一律排最后，不假定为最早）。
    为什么必须集中：error_logger.cmd_query 与 self_review.cmd_report 的时间线
    都要按时间排序，各自实现就会一处改一处漏——此前两处都是裸字符串排序，
    而本文件已反复写明「ISO 串混时区时字典序≠时间先后」。

    用 .timestamp() 而非裸 datetime 比较：混合 naive/aware 时相减会抛 TypeError，
    而 epoch 秒对两者都有定义。datetime_fromiso 的契约是只抛 ValueError，
    但仍一并兜住 OSError/OverflowError（极端时间戳在部分平台求 epoch 会溢出）。
    """
    try:
        s = raw.strip() if isinstance(raw, str) else ""
        if not s:
            return (1, 0.0)
        return (0, datetime_fromiso(s).timestamp())
    except (ValueError, TypeError, OSError, OverflowError):
        return (1, 0.0)


def stale_verdict(entry, now, min_hits=0):
    """过时判定的唯一出口：prune 与 stale-check 必须共用它。

    此前存在三份 90/180 天阈值副本（knowledge_base.prune / self_review.stale_check /
    旧 common.is_stale），其中 stale_check 还是硬编码字面量，改动一处必漏另一处。

    规则（顺序即优先级，与旧的 stale-check 文案保持一致）：
      1. 命中 <= min_hits 且年龄 > STALE_DAYS   → 长期未被有效复用，可能已过时
      2. 年龄 > STALE_MAX_DAYS                  → 不论命中多少，都需人工复核
    返回 (is_stale, reason)；无法解析创建时间时一律 False（宁可不标记，不误伤）。
    """
    created = entry.get("created_at", "")
    if not created:
        return False, ""
    try:
        created_dt = datetime_fromiso(created)
    except (ValueError, TypeError):
        return False, ""
    age_days = (now - created_dt).days
    hits = entry.get("hit_count", 0)
    try:
        limit = max(int(min_hits or 0), 0)
    except (TypeError, ValueError):
        limit = 0
    if hits <= limit and age_days > STALE_DAYS:
        return True, f"超过{STALE_DAYS}天且命中{hits}次，长期未被有效复用，可能已过时"
    if age_days > STALE_MAX_DAYS:
        return True, f"超过{STALE_MAX_DAYS}天未经复核，建议确认是否仍然适用"
    return False, ""


def is_stale(entry, now, min_hits=0):
    """布尔版便捷封装，等价于 stale_verdict(entry, now, min_hits)[0]。"""
    return stale_verdict(entry, now, min_hits)[0]


def datetime_fromiso(s):
    """ISO 时间解析的唯一出口。契约：成功返回 aware datetime，失败一律抛 ValueError。

    为什么必须「只抛 ValueError」：全部调用方（_ts_ok / stale_verdict /
    _timestamp_sort_key）捕获的都是 (ValueError, TypeError)。只要这里漏出别的异常
    类型，一条脏时间戳就会让 query / stats / stale-check / purge 整个命令崩溃——
    而「脏数据不得崩」正是本技能反复强调、且已有多处断言守护的纪律。
    实测原实现对 'abc' / '2026' / 'x' / '  ' 这类不足 6 字符的输入抛 IndexError
    （降级分支的 txt[-6] 越界）：首轮解析失败后进入 except，才去取 txt[-6] 就越界了。
    故加长度守卫；非字符串 likewise 一并归一到 ValueError，不让 AttributeError 漏出。
    """
    from datetime import datetime
    if not isinstance(s, str):
        raise ValueError("时间戳不是字符串")
    txt = s.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(txt)
    except ValueError:
        # 长度守卫：不足 6 字符时不再尝试剥时区后缀（txt[-6] 会越界抛 IndexError）
        base = txt[:-6] if (len(txt) >= 6 and txt[-6] in "+-" and txt[-3] == ":") else txt
        dt = datetime.fromisoformat(base)  # 仍失败则抛 ValueError，由调用方统一处理
    # naive datetime 附加 CST 时区，避免与 aware datetime 相减时 TypeError
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=CST)
    return dt


# ---------------------------------------------------------------------------
# 外部输入安全闸门（v1.9.0 新增）
# ---------------------------------------------------------------------------
# 为什么必须存在：本技能的每条输入都是「运行时环境吐出来的字符串」，但其中一部分会被
# 拼进可执行命令里——`pip install <name>` 的 name 取自
# `ModuleNotFoundError: No module named '<name>'` 的引号内容，`mkdir` 的目标取自
# `FileNotFoundError: ... '<path>'`。此前隐含假设是「报错文本只是描述，不会被真的执行」，
# 下面两条实测推翻了这个假设：
#   1. --message "ModuleNotFoundError: No module named '../../tmp/evilpkg'"
#      → 产出 `pip install ../../tmp/evilpkg`，pip 会把该本地路径当作安装源；叠加 --yes 即真实执行。
#   2. --message "ModuleNotFoundError: No module named '-r'"
#      → 产出 `pip install -r`，`-r` 被 pip 解析成 flag 而非包名（可指向任意 requirements 文件）。
# 因此必须「先过白名单，再拼命令」；且非法输入连建议文本都不能产出——人一样会复制粘贴。
#
# 包名白名单：PyPI 合法名的保守子集。首字符限定为字母/数字/下划线，其余只允许
# 字母、数字、下划线、点、连字符。这一条同时拦掉：
#   `-xxx` / `-r` → 以 '-' 开头，避免被当作命令行 flag 注入；
#   `../x` `C:\x` → 含 '/' '\'，避免路径穿越；
#   `https://...` `git+...` → 含 ':' '+'，避免拉取远端源覆盖 --index-url；
#   `pkg; <任意命令>` → 含 ';' 与空格，避免多参数/元字符注入。
PACKAGE_NAME_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.\-]*$")
PACKAGE_NAME_MAX = 100
# 路径长度上限：既是部分文件系统的现实约束，也让「超长兜底攻击」无从下手
PATH_MAX_LEN = 400


def safe_package_name(name):
    """校验 pip 包名，返回 (ok, reason)。

    空值一律拒绝，绝不降级放行：宁可让调用方回到「给人工建议」的分支，
    也不能把未经核对的字符串送进 argv。
    """
    # 非字符串一律拒绝：包名的唯一合法形态就是字符串。此前直接 (name or "").strip()，
    # 而 name 取自错误信息 / --analyze-json 的 key_info，可以是数值或列表——
    # 那时 int 有 .strip 吗？没有，于是「校验输入」这步自己先 AttributeError 崩了。
    # 安全闸门本身绝不能成为崩溃点：类型不对就按不合法拒绝，理由明确。
    if not isinstance(name, str):
        return False, f"包名不是字符串（实际类型 {type(name).__name__}），拒绝拼进 pip 命令"
    n = (name or "").strip()
    if not n:
        return False, "包名为空"
    if len(n) > PACKAGE_NAME_MAX:
        return False, f"包名过长（>{PACKAGE_NAME_MAX} 字符），疑似注入或脏数据"
    if not PACKAGE_NAME_RE.match(n):
        return False, (
            f"包名 '{n}' 不符合允许范围（仅 字母/数字/下划线/点/连字符，"
            "且首字符不得为 '.' 或 '-'），拒绝拼进 pip 命令；请人工核实错误信息后手动安装"
        )
    return True, ""


def _symlink_escape_reason(parent, root):
    """逐段解析 `parent`（相对 base `root`）中的已存在符号链接；
    任一软链指向 root 之外即返回拒绝原因，否则返回 ''（安全）。

    为何不用 os.path.realpath：实测部分 Windows 构建上 realpath 不会跟随软链
    （base/evil/sub 里 evil 是软链时，realpath 仍原样返回 base/evil/sub），
    故手动用 os.readlink 逐段解析，确保拦得住「base 内软链指向 base 外」的
    TOCTOU 逃逸（如 base/evil -> D:\\evil）。若运行环境根本不支持软链
    （os.path.islink 对真实软链也返回 False），本函数天然放行——逃逸攻击
    在该环境无从成立，判定交由 commonpath 处理普通越界。
    """
    root_real = os.path.realpath(os.path.abspath(root))
    target_abs = os.path.abspath(os.path.join(root_real, parent))
    rel = os.path.relpath(target_abs, root_real)
    if rel == os.pardir or rel.startswith(os.pardir + os.sep):
        return ""  # 纯越界（无软链）由 commonpath 处理
    comps = [] if rel == os.curdir else rel.split(os.sep)
    cur = root_real
    seen = set()
    for comp in comps:
        if comp in ("", ".", ".."):
            continue
        cand = os.path.join(cur, comp)
        try:
            is_link = os.path.islink(cand)
        except OSError:
            is_link = False
        if is_link:
            try:
                link = os.readlink(cand)
            except OSError:
                return f"无法读取符号链接 {cand}"
            new_base = os.path.abspath(link if os.path.isabs(link) else os.path.join(cur, link))
            key = os.path.realpath(new_base)
            if key in seen:
                return f"符号链接环 {cand}"
            seen.add(key)
            try:
                if os.path.commonpath([new_base, root_real]) != root_real:
                    return f"符号链接 {cand} 指向允许范围之外 {new_base}"
            except ValueError:
                return f"符号链接 {cand} 路径非法"
            cur = new_base
        else:
            cur = cand
    return ""


def safe_create_dir_target(parent, base=None):
    """创建目录前的安全校验，返回 (ok, target, reason)；ok 时 target 为规范化的绝对路径。

    base 默认为当前工作目录：目的是拒绝「一条错误信息决定在本机任意位置建目录」。
    绝对路径落在 base 之外、'..' 逃逸出 base、控制字符、超长路径，一律拒绝。
    调用方若确实需要写到别处，必须显式传 base（对应 auto_fix 的 --root）。

    v1.9.2 安全加固：先逐段解析已存在的符号链接，任一指向 base 之外即拒绝，
    再对普通越界（'..' 逃逸 / 绝对路径落 base 外）做 commonpath 字符串判定。
    此前的实现只用 commonpath 做字符串比较，不解析软链——若 base 内存在指向
    base 之外的软链（如 base/evil -> D:\\evil），字符串层 target 看似落在 base 内，
    os.makedirs 却会跟随软链在 base 之外落盘（TOCTOU 逃逸）。
    """
    if parent is None or not str(parent).strip():
        return False, None, "路径为空"
    p = str(parent)
    if "\x00" in p or any(ord(c) < 32 for c in p):
        return False, None, "路径含非法控制字符"
    if len(p) > PATH_MAX_LEN:
        return False, None, f"路径过长（>{PATH_MAX_LEN} 字符）"
    root = os.path.realpath(os.path.abspath(base or os.getcwd()))
    target = os.path.abspath(os.path.normpath(os.path.join(root, p)))
    # 1) 软链越界检测（手动 readlink，覆盖 realpath 不跟随软链的 Windows 构建）
    esc = _symlink_escape_reason(p, root)
    if esc:
        return False, None, (
            f"目标目录存在越界符号链接：{esc}；如需在此创建请显式指定 --root"
        )
    # 2) 普通越界（'..' 逃逸 / 绝对路径落在 base 外）：字符串层 commonpath 判定
    try:
        if os.path.commonpath([target, root]) != root:
            return False, None, (
                f"目标目录 {target} 越出允许范围 {root}，"
                "如需在此创建请显式指定 --root"
            )
    except ValueError:
        return False, None, "无法判定路径归属（跨盘符或非法路径）"
    return True, target, ""


# ---------------------------------------------------------------------------
# 跨进程写锁
# ---------------------------------------------------------------------------
# 为什么必须存在：所有写路径都不是原子的——KB 是 load→modify→save，errors.jsonl 是 append。
# 实测（Windows，同一 KB 命中同一条经验）：
#   4 并发 log  → KB hit_count 只剩 1/4，errors.jsonl 只剩 3 行（丢 1 条记录）
#   8 并发 log  → hit_count 只剩 1/8，jsonl 丢 0~2 行
#   16 并发 log → hit_count 只剩 2/16，jsonl 丢 2 行
# 「错误记录静默丢失」与本技能第一铁律「记录优先」直接冲突，是所能犯的最坏错误之一，
# 故写路径必须串行化；且拿不到锁时必须显式报错，绝不静默继续写。
LOCK_FILENAME = ".aer.lock"
LOCK_TIMEOUT_SECONDS = 10.0    # 等待写锁的上限
LOCK_STALE_SECONDS = 120.0     # 超过此秒数仍未释放的锁视为持有者已崩溃，可被抢占


def _env_float(name, default):
    """读取数值型环境变量；缺失或非法一律回落默认值（配置不得拖垮主流程）。"""
    try:
        v = float(os.environ.get(name, ""))
    except (TypeError, ValueError):
        return default
    return v if v > 0 else default


class LockTimeout(RuntimeError):
    """获取写锁超时。写路径宁可失败也不静默丢数据。"""


# 进程内可重入深度：error_logger.resolve 内部会调用 knowledge_base.increment_outcome，
# 若锁不可重入，自己会把自己锁死（等自己的锁等到超时）。
_LOCK_DEPTH = {"n": 0}


class file_lock:
    """仅依赖标准库的跨进程互斥锁（O_EXCL 原子创建 + 陈旧锁抢占 + 进程内可重入）。"""

    def __init__(self, timeout=None, stale=None):
        # 超时与陈旧阈值支持环境变量覆盖：默认 10s/120s 面向交互式使用，
        # 而 CI / 沙箱 / 压测需要更短的等待，不必为此改代码。
        self.timeout = _env_float("AER_LOCK_TIMEOUT_SECONDS", LOCK_TIMEOUT_SECONDS) if timeout is None else timeout
        self.stale = _env_float("AER_LOCK_STALE_SECONDS", LOCK_STALE_SECONDS) if stale is None else stale
        self.path = None

    def _try_create(self):
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            return False
        except PermissionError:
            # 写不了就是写不了：再等满 10s 也不会变好，立刻失败并把原因说清楚
            # （首次实战即踩到——运行环境禁止写入数据目录时，旧实现只会干等到超时）
            raise LockTimeout(
                f"无法创建写锁文件（权限被拒）：{self.path}。"
                "请检查数据目录是否可写，或用 AER_DATA_DIR 指定一个有写权限的位置；"
                "不要绕过锁直接读写数据文件。"
            )
        except OSError:
            # 其余 OS 错误（如杀毒软件瞬时占用）可能是暂时的，保留重试直到超时
            return False
        try:
            os.write(fd, f"{os.getpid()} {_time.time()}\n".encode("utf-8"))
        finally:
            os.close(fd)
        return True

    def _break_if_stale(self):
        """清除崩溃进程遗留的锁文件；未超时的锁一律不动。

        判定一律用文件系统 mtime，不看锁文件里写的时间戳——内容可被伪造、
        也可能被时钟回拨带偏，而 mtime 只有在真正写入时才会变。
        """
        age = _lock_age(self.path)
        if age is not None and age > self.stale:
            try:
                os.remove(self.path)
            except OSError:
                pass

    def acquire(self):
        if _LOCK_DEPTH["n"] > 0:      # 进程内重入：计数即可，无需重新抢占
            _LOCK_DEPTH["n"] += 1
            return True
        ensure_dir()
        self.path = os.path.join(data_dir(), LOCK_FILENAME)
        deadline = _time.time() + self.timeout
        while True:
            if self._try_create():
                _LOCK_DEPTH["n"] = 1
                return True
            self._break_if_stale()
            if _time.time() >= deadline:
                raise LockTimeout(_timeout_message(self.path, self.timeout, self.stale))
            _time.sleep(0.02)

    def release(self):
        if _LOCK_DEPTH["n"] <= 0:
            return
        _LOCK_DEPTH["n"] -= 1
        if _LOCK_DEPTH["n"] == 0:
            try:
                os.remove(self.path)
            except OSError:
                pass

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, exc_type, exc, tb):
        self.release()
        return False


def _lock_age(path):
    """锁文件的存活秒数（以文件系统 mtime 为准）；读不到返回 None。"""
    try:
        return max(_time.time() - os.path.getmtime(path), 0.0)
    except OSError:
        return None


def _read_lock_owner(path):
    """读出锁文件里的持有者 pid，返回 (pid, age_seconds)；读不到则为 None。

    年龄必须与 _break_if_stale 用同一把尺子（mtime），否则会出现
    「显示已存活 300 秒却判定未超时」的自相矛盾，让人以为机制坏了。
    """
    try:
        raw = open(path, "r", encoding="utf-8", errors="replace").read().split()
    except OSError:
        raw = []
    pid = raw[0] if raw else None
    return pid, _lock_age(path)


def _timeout_message(path, timeout, stale):
    """超时文案必须能回答两个问题：谁拿着锁？还要等多久？

    首次实战的教训：只写「可能有另一个进程正在写入」，使用者无法区分
    「确实有活进程在写」与「上一次被中断留下的孤儿锁」，只能干等或盲目删锁。
    """
    pid, age = _read_lock_owner(path)
    who = f"持有者 pid={pid}，已存活 {age:.0f}s" if pid else "无法读取持有者信息"
    wait = max(stale - (age or 0), 0)
    return (
        f"获取写锁超时（>{timeout}s）：{path}（{who}）。"
        f"未超过 {stale:.0f}s 陈旧阈值，不会自动抢占——"
        f"若持有者是仍在运行的进程请稍后重试；若是被中断的残留锁，约 {wait:.0f}s 后会自动失效。"
        "切勿绕过锁直接读写数据文件。"
    )


def locked(fn):
    """命令级写锁装饰器：被包住的命令要么串行完成，要么显式超时报错。

    只读命令无需加（atomic_write_json 用 os.replace，读侧永远看到完整快照）。
    """
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with file_lock():
            return fn(*args, **kwargs)
    return wrapper
