#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""共享常量与工具（被各脚本 import，避免阈值/分类法漂移）。

数据目录可通过环境变量 AER_DATA_DIR 覆盖，便于测试隔离与用户自定义位置。
"""
import argparse
import errno
import json
import os
import re
import sys
import time as _time
import functools
import uuid

# 读「本工具自己的数据文件」的统一编码（v1.10.1 · A-2）：
# `utf-8-sig` 对**无 BOM 文件与 `utf-8` 完全等价**，但对带 BOM 的文件会**剥掉 BOM**——
# 否则 `json.loads` 见到首字符 `\ufeff` 直接抛，表现为「知识库整库不可见 / 日志首行被隔离」。
# 触发场景：用户在 Windows 记事本（默认「UTF-8 带 BOM」）编辑过数据文件后保存。
# 所有「读文件字节 → 解析」处一律用它；元守卫 `57d` 禁止再用裸 `utf-8`。
FILE_TEXT_ENCODING = "utf-8-sig"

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
    # v1.9.10：出口自身归一。此前是 `(text or "").strip()` —— 入参不是字符串时
    # （如 `reflection: 123`）直接 AttributeError。当前两个调用方恰好都已归一
    # （`error_logger` 传 CLI 串、`self_review` 传 `_as_str(...)`），
    # 但**「口径集中」的出口不该依赖调用方守规矩**：判据只有一个出口，
    # 就意味着**只有这里需要自保**。`_text_or_empty` 是「非字符串当空串」的唯一定义处。
    t = _text_or_empty(text).strip()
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


# ---------------------------------------------------------------------------
# 旁路载体的盘点与回收（`reclaim` 的单一出口，v1.10.0）
# ---------------------------------------------------------------------------
# 为什么必须有这条出口：本工具会写下若干**只创建、无回收**的文件 ——
# 坏行留证 `<path>.corrupt-lines`、整文件损坏现场 `<path>.corrupt`、
# 原子写半截产物 `<path>.tmp`、写锁探测孤儿 `.aer.lock.probe-<pid>-<ns>`，
# 以及只增不减的归档 `errors.archive.jsonl`。
# 前几类**保留未脱敏的原文**（`SKILL.md`「数据存储」已声明「外发前按含明文处理」），
# 而 `purge` / `delete` / `archive` 都只动主文件 —— 这些载体此前只能手工删。
#
# 三条闸门（与 `purge` 的「必须带过滤条件」同一哲学）：
#   ① **默认只盘点**：不带 `--category` 时一个文件都不动；
#   ② 删除必须 `--yes` **且**点名类别（一次误操作同时抹掉证据与归档，是没人能事后追认的）；
#   ③ 载荷里**只有文件名与字节数，永不读内容** —— 这些载体存在的全部理由就是「原文证据」，
#      把内容打印出去等于新开一条外流面。
#
# ⚠️ **绝不列入**：`.aer.lock`（**活锁**：删它会破坏互斥，让并发写静默丢记录，
# 直接违反第一铁律）、`errors.jsonl` / `knowledge_base.json`（主数据）、
# `reports/*.md`（已有 `rotate_reports` 专责）。
RECLAIM_CATEGORIES = ("quarantine", "scene", "tmp", "lock-probe", "archive")
RECLAIM_LOSS = {
    "quarantine": "坏行**原文**消失：日志损坏的原因再无从追查（内容未脱敏）",
    "scene": "整文件损坏现场消失：原始损坏文件不可再取证（内容未脱敏）",
    "tmp": "半截产物消失（不影响任何已落盘的数据）",
    "lock-probe": "写锁探测的孤儿文件消失（不影响写锁本身）",
    "archive": "归档记录**彻底消失**、不可恢复 —— 本命令唯一会丢数据的类别",
}
# 命名范围闸：只认本工具真正创建过的命名模板。
# ⚠️ `.aer.lock` **不匹配任何一条**（`\.tmp` 要求以 .tmp 结尾；`lock-probe` 要求 `.probe-`），
# 由断言 56e 逐项点亮守住这一点。
_RECLAIM_MATCHERS = (
    ("quarantine", re.compile(r"^[^/\\]+\.corrupt-lines$")),
    ("scene", re.compile(r"^[^/\\]+\.corrupt$")),
    ("tmp", re.compile(r"^[^/\\]+\.tmp$")),
    ("lock-probe", re.compile(r"^\.aer\.lock\.probe-\d+-\d+$")),
    ("archive", re.compile(r"^errors\.archive\.jsonl$")),
)
RECLAIM_TMP_GRACE_SECONDS = 60.0


def _reclaim_tmp_grace():
    """`.tmp` 的孤儿宽限期（秒），可经 `AER_RECLAIM_TMP_GRACE_SECONDS` 覆盖。

    为什么只有 `.tmp` 需要宽限期：它是**原子写的中间态**，正常情况下存在几毫秒就被
    `os.replace` 消化。一个「很新」的 `.tmp` 很可能属于**正在并发写入的另一个进程** ——
    删掉它会让那次写入失败（不损坏已落盘数据，但会让别人莫名其妙地报错）。
    超过宽限期仍在的才是真孤儿（SIGKILL 留下的）。
    """
    return _env_float("AER_RECLAIM_TMP_GRACE_SECONDS", RECLAIM_TMP_GRACE_SECONDS)


def _reclaim_scopes():
    """盘点范围：`(scope 名, 目录, 是否允许全部类别)`。

    只覆盖**数据目录**（根 + `reports/`）。用户 `--out` 指定的**目录外**路径不在范围内
    —— 本命令只盘点它自己的数据目录，不做全盘扫描。
    """
    return (("data_dir", data_dir(), True), ("reports", reports_dir(), False))


def _reclaim_classify(name, allow_all):
    for cat, rx in _RECLAIM_MATCHERS:
        if rx.match(name) and (allow_all or cat == "tmp"):
            return cat
    return None


def data_dir_evidence():
    """盘点数据目录里的旁路载体。**只读元数据，永不读文件内容。**

    返回 `{count, bytes, by_category, items, deferred, deferred_count, unreadable}`。
    每个候选按**三档**处理（口径与 `rotate_reports` 一致）：
      · **消失**（列进 `listdir` 又 `stat` 不到）→ **诚实的零**，既不列也不点名；
      · **非普通文件**（目录等）→ 进 `unreadable`（点名形态），**不删**；
      · **读不了**（`stat` 抛 `OSError`）→ 进 `unreadable`（点名错误名），**不删**。
    `tmp` 另有第四档：**太新** → 进 `deferred`（点名但不删），见 `_reclaim_tmp_grace`。

    ⚠️ **命名范围闸放在判形态之前**：先按命名模板认出「这是不是本工具创建的载体」，
    再判它是不是普通文件。顺序反了的话，一个恰好叫 `x.corrupt-lines` 的**目录**
    会被报成「形态异常」，而它其实与我们的载体毫无关系。
    """
    items, deferred, unreadable = [], [], []
    for scope, root, allow_all in _reclaim_scopes():
        if not os.path.isdir(root):
            continue
        try:
            names = sorted(os.listdir(root))
        except OSError as e:
            unreadable.append({"scope": scope, "error": "%s: %s" % (type(e).__name__, e)})
            continue
        for name in names:
            cat = _reclaim_classify(name, allow_all)
            if cat is None:
                continue
            rel = name if scope == "data_dir" else "%s/%s" % (scope, name)
            p = os.path.join(root, name)
            try:
                if not os.path.isfile(p):
                    unreadable.append({"scope": scope, "name": rel, "error": "不是普通文件"})
                    continue
                size = os.path.getsize(p)
                age = _time.time() - os.path.getmtime(p)
            except FileNotFoundError:
                continue                       # ① 列进来又消失 = 诚实的零
            except OSError as e:
                unreadable.append({"scope": scope, "name": rel,
                                   "error": "%s: %s" % (type(e).__name__, e)})
                continue
            if cat == "tmp" and age < _reclaim_tmp_grace():
                deferred.append({"name": rel, "bytes": size, "age_s": round(age, 1)})
                continue
            items.append({"category": cat, "name": rel, "bytes": size, "path": p})
    by_cat = {}
    for it in items:
        d = by_cat.setdefault(it["category"], {"count": 0, "bytes": 0})
        d["count"] += 1
        d["bytes"] += it["bytes"]
    return {"count": len(items), "bytes": sum(i["bytes"] for i in items),
            "by_category": by_cat, "items": items,
            "deferred": deferred, "deferred_count": len(deferred),
            "unreadable": unreadable}


def remove_data_dir_evidence(categories):
    """回收指定类别的载体，返回 `(removed, failed, bytes_freed)`。

    ⚠️ 本函数**自己重新盘点一次**（不复用调用方的清单）：两次之间磁盘可能已变，
    拿旧清单删除等于按过期地图拆房子。代价是一次 `listdir`，可忽略。

    **删不掉必须逐项点名**，不用 `pass` 假装收尾完成 —— 本轮的整条纪律就是
    「回收面不能靠 ignore 假装成功」。
    """
    want = set(categories)
    removed, failed, freed = [], [], 0
    for it in data_dir_evidence()["items"]:
        if it["category"] not in want:
            continue
        try:
            os.remove(it["path"])
        except FileNotFoundError:
            removed.append(it["name"])          # 已消失 = 目标已达成
            continue
        except OSError as e:
            failed.append({"name": it["name"],
                           "error": "%s: %s" % (type(e).__name__, e)})
            continue
        removed.append(it["name"])
        freed += it["bytes"]
    return removed, failed, freed


def backup_corrupt(path):
    """把损坏的数据文件改名为 <path>.corrupt 留证，返回备份路径（失败返回 ""）。

    为什么必须留现场：脏数据可以在读取时规范化修补（见 knowledge_base._normalize_entries），
    但修补前的原始文件是唯一的证据——不留就被下一次写入静默覆盖，损坏原因再无从追查。
    本版此前只在 knowledge_base.load_kb 里内联了这段逻辑（且只覆盖知识库），
    现集中到此处成为单一出口，并扩展到错误日志。
    """
    backup = path + ".corrupt"
    try:
        # os.replace 是**一步原子覆盖**（POSIX rename 语义；Windows 走 MoveFileEx +
        # MOVEFILE_REPLACE_EXISTING），目标已存在时直接覆盖，不需要先删。
        #
        # v1.10.5 修复：旧实现在 rename **之前**先 os.remove(backup)，是「先毁旧证、再存新证」
        # 的两步式。一旦 rename 失败（主文件正被另一进程独占打开——Windows 上极常见，
        # 或主文件已变成目录），函数返回 ""，而**上一份损坏证据已被删掉且无法恢复**：
        # 净损失，且恰好发生在最需要留证的场景里。
        # os.replace 要么整体成功、要么原文件原封不动，不存在「两头都没有」的中间态。
        os.replace(path, backup)
        return backup
    except OSError:
        return ""


def quarantine_corrupt_line(path, raw_line):
    """把逐行读取时无法解析的损坏行追加进 <path>.corrupt-lines 留证，不动主文件。

    为什么不能调用 backup_corrupt：后者会改名**整个**文件，而在「逐行读取、多数行完好」
    的场景下改名整个文件会连好数据一起丢弃。这里只隔离坏行——证据与可用数据两全。
    读取路径务必调用本函数而非 backup_corrupt；backup_corrupt 仅用于「整文件损坏/写前
    保全」这类整文件级场景。

    v1.0.0 修复（行级去重）：原实现无条件以 "a" 追加，而主文件里的坏行**不会被移除**，
    于是每一次读取都会把同一批坏行再追加一遍——2 条坏行读 5 次就得到 10 行。
    两个后果：① sidecar 体积随「读次数」线性膨胀（query/stats/hotspots 这类只读命令
    也走 _read_records，等于反复 stat 就能把 sidecar 撑大）；② 证据失真——sidecar 本是
    「留证」用的，同一行重复 N 遍会让后来者误判坏行条数。
    现改为写入前先读入已有行做集合比对，同一行只留一份证据（首次发现时的样子）。
    sidecar 通常很小，整读比对的代价可忽略；读取失败时退回「无条件追加」，
    保证「留证」这一本职不会因去重而丢失。
    """
    sidecar = path + ".corrupt-lines"
    line = raw_line or ""
    # ⚠️ 读与写**必须分成两个 try**（v1.9.2 修复）。
    # 旧实现把「读已有行去重」与「追加」包在同一个 try 里，于是读侧一旦失败
    # （sidecar 含非 UTF-8 字节 / 被占用）就整块跳过——**新的坏行被静默丢弃**，
    # 而本函数的唯一职责恰恰是「把坏行留证」。docstring 早已承诺
    # 「读取失败时退回『无条件追加』，保证『留证』这一本职不会因去重而丢失」，
    # 但代码里根本没有那条退路：**承诺与实现不符**（本轮实测复现：
    # 给 sidecar 写一个 GBK 字节，随后主日志的新坏行不再被记录）。
    try:
        existing = set()
        if os.path.exists(sidecar):
            # v1.10.8 修复（BOM 让去重失效 → 坏行无限重复追加）：
            # 必须用 FILE_TEXT_ENCODING（utf-8-sig，**能剥 BOM**）。裸 "utf-8" 不剥 BOM：
            # 用户用 Windows 记事本打开过 sidecar 并保存（默认「UTF-8 带 BOM」）→
            # 首行变成 "\ufeff{...}" → `line in existing` **永远不命中** → 每次 read_records
            # 都把同一批坏行再追加一份 → sidecar 随**读次数**线性膨胀（query/stats/hotspots
            # 这些只读命令都走 read_records），且证据条数失真。
            # 这正是 v1.0.0 那次修复要消灭的东西原样复现——本文件第 17-21 行立
            # FILE_TEXT_ENCODING 就是为消灭这一类，元守卫亦明文禁止再用裸 "utf-8"。
            with open(sidecar, "r", encoding=FILE_TEXT_ENCODING) as fh:
                existing = set(fh.read().splitlines())
        if line in existing:
            return  # 同一坏行已留证：不重复追加，避免 sidecar 随读次数无界增长
    except (OSError, UnicodeDecodeError):
        # 去重读失败 → 退回「无条件追加」（宁可重复留证，不可丢失证据）。
        # UnicodeDecodeError 必须显式列出（v1.7.4）：它继承自 **ValueError 而非 OSError**，
        # 而 sidecar 是**可被外部编辑**的留证文件，含非 UTF-8 字节时接不住就会抛栈——
        # 本函数在**读路径**上被调用，损坏的 sidecar 会击穿读取。
        pass
    try:
        with open(sidecar, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError as e:
        # 追加失败必须**点名**（v1.9.5；由下游分支第十七轮指出，我们只修了另一半）。
        # 缺陷背景：v1.9.2 修好了「读去重索引失败」那一半（拆成两个 try、退回无条件追加），
        # 但**追加本身失败**仍是 `except OSError: pass` —— sidecar 被改成目录、
        # 被别的进程独占、或所在卷只读时，坏行**一条都不留证且零提示**。
        # 而留证是损坏原因的唯一证据来源：静默丢弃等于让原因永久不可追查。
        # 走 stderr（与 `_release_lock_file` / `_dir_accepts_new_file` / `rotate_reports`
        # 的「尽力而为的操作失败」同一口径），stdout 的 JSON 契约不受影响。
        sys.stderr.write(
            "[aer] 坏行留证失败，该行**未被记录**（原文可能已丢失）：%s（%s: %s）\n"
            "      请检查该留证文件是否可写（例如被建成了目录、权限变更、被独占占用）。\n"
            % (sidecar, type(e).__name__, e))


# --- 分词：单一出口（v1.1.0 · 口径集中第 10 项）--------------------------------
# 此前 knowledge_base 与 error_logger 各持一份分词实现：正则相同，但**缓存只加在前者**，
# 且后者对 None 有 `(text or "")` 守卫、前者没有——两份实现已经出现实质差异。
# 这属本技能反复出现的缺陷类「同一语义在两处独立实现、然后各自漂移」
# （见 references/version_notes.md §9）。现收敛到此处，分词语义变更只需改这一处。
@functools.lru_cache(maxsize=2048)
def _tokenize_cached(text):
    """分词的缓存层。返回 frozenset——不可变，可被多个调用方安全共享。

    缓存的是 regex 结果而非最终 set：set 可变，共享可变对象迟早会被某处就地修改污染。
    maxsize 有界（2048）而非无界：避免长会话里把历史 message 全部驻留。
    """
    # v1.9.10：缓存层自身归一。`tokenize` / `tokenize_for_match` 都经 `_text_or_empty`
    # 后才会到达这里，但 `@lru_cache` 的入参哈希发生在**进入函数之前** ——
    # 保持这里自保，是为了让「分词族只此一个出口」这句话在**每一层**都成立。
    low = _text_or_empty(text).lower()
    words = re.findall(r"[a-z_][a-z0-9_\-]{2,}", low)
    chinese = re.findall(r"[\u4e00-\u9fff]{2,}", low)
    return frozenset(words) | frozenset(chinese)


def _text_or_empty(v):
    """「非字符串一律当空串」——**这一条语义只在这里定义一次**（v1.9.5）。

    为什么必须收成单出口：本语义此前**两处各写一遍**——`tokenize` 里一句
    `if not isinstance(text, str): return set()`，`tokenize_for_match` 里又抄了一遍。
    这正是本仓库复发过七次的缺陷类「同一语义两处实现、然后各自漂移」：
    下游分支第十七轮明确指出，修法应当是**委托**而不是再抄一遍守卫。
    现两个入口都委托本函数，`isinstance` 在分词族里**只此一处**
    （由结构闸 `50b` 看守：`tokenize` 与 `tokenize_for_match` 的函数体内不得再出现它）。

    返回空串而不是抛异常：调用方（相似度、指纹回退）要的是「保守地当没内容」，
    而不是让一条脏数据把整条写路径带崩。
    """
    return v if isinstance(v, str) else ""


def tokenize(text):
    """分词。返回 set（可变副本），语义与历史实现一致。

    **非字符串一律返回空集**（None / int / list / dict / bool / tuple / bytes …）。
    为什么必须挡在这一层（v1.9.2 修复）：本函数是**分词单一出口**，而 `lru_cache`
    要求参数**可哈希**——`tokenize(["a"])` 会在进入缓存函数之前就抛
    `TypeError: unhashable type: 'list'`；`tokenize(123)` 则抛
    `AttributeError: 'int' object has no attribute 'lower'`。
    两条都穿透到调用方：实测 `error_logger log`（**第一铁律「记录优先」的落点**）
    在 `_find_duplicate → _similarity → tokenize(rec["message"])` 上崩溃，
    7 种脏形态里 5 种击穿写路径（`123` / `12.5` / `true` / `["a"]` / `{"k":1}`）——
    与 v1.7.1 审计发现的「一行脏数据击穿 6 个命令」**同一缺陷类**。

    原 docstring 早已写明「对 None / 非字符串入参返回空集」，但代码只兜住了 None
    （靠 `(text or "")`），**承诺与实现不符**——本版把承诺兑现。
    返回空集是**保守**语义：相似度算 0、不误判重复，而不是抛栈让整条写路径失败。
    """
    # 非字符串的守卫**委托给单出口**（v1.9.5）：本函数不再自带 `isinstance`——
    # 「同一语义两处实现」是本仓库复发七次的缺陷类，结构闸 50b 会盯着这一点。
    return set(_tokenize_cached(_text_or_empty(text)))


# --- 同义词归一化（v1.2.0 · D3 召回增强）-------------------------------------
# 为什么需要：`ENOENT` / `No such file` / `找不到文件` 在 error_analyzer 里被归为**同一个
# category**，但 KB 检索完全不知道这层等价关系——三种写法是三种互不相交的 token，永不命中。
# 实测（评估脚本）：语义等价的 5 组样例中，当前实现有 4 组得分为 0（完全检索不到）。
#
# ⚠️ 刻意**不并入 tokenize**：tokenize 同时服务 `error_logger._fingerprint` 的**回退分支**
# （取排序后前 3 个 token）与重复检测。若把同义词合并进 tokenize，含同义词短语的历史指纹
# 会整体漂移（如「文件不存在」的指纹由 `code_error:文件不存在` 变成 `code_error:enoent`），
# 与脱敏的顺序契约是同一类风险。故单独提供 tokenize_for_match，**只作用于匹配路径**。
#
# 表结构：短语（小写）→ 规范 token。键按长度降序参与单次正则替换，避免级联替换
# （如 timeout→etimeout 之后又被 timeout 规则二次命中成 eetimeout）。
SYNONYMS = {
    "enoent": "enoent", "no such file": "enoent",
    "找不到文件": "enoent", "文件不存在": "enoent",
    "eacces": "eacces", "eperm": "eacces", "permission denied": "eacces",
    "权限不足": "eacces", "拒绝访问": "eacces", "没有权限": "eacces",
    "modulenotfounderror": "modulenotfound", "importerror": "modulenotfound",
    "no module named": "modulenotfound", "找不到模块": "modulenotfound",
    "etimedout": "etimeout", "timeout": "etimeout", "timed out": "etimeout", "超时": "etimeout",
    "econnrefused": "econnrefused", "connection refused": "econnrefused", "连接被拒绝": "econnrefused",
    "connectionreseterror": "econnreset", "连接被重置": "econnreset",
    "jsondecodeerror": "jsonparse", "无效的 json": "jsonparse",
    "unicodeencodeerror": "encoding", "unicodedecodeerror": "encoding", "编码错误": "encoding",
    "disk full": "diskfull", "no space left": "diskfull", "磁盘已满": "diskfull",
    "fileexistserror": "fileexists", "文件已存在": "fileexists",
}

_SYN_RX = re.compile("|".join(re.escape(k) for k in sorted(SYNONYMS, key=len, reverse=True)))


def _apply_synonyms(low_text):
    """单次正则替换完成同义词归一化（键按长度降序，避免级联替换）。"""
    return _SYN_RX.sub(lambda m: SYNONYMS[m.group(0)], low_text)


def tokenize_for_match(text):
    """**匹配用**分词：在 tokenize 之上叠加同义词归一化。

    与 tokenize 分开是刻意的（见上方 ⚠️）：指纹与重复检测必须继续用**原样** token，
    否则历史指纹会整体漂移。本函数只供相关性匹配（knowledge_base.score_match）使用。

    v1.9.5：**委托**给 `_text_or_empty` 单出口，本函数不再自带第二份守卫。
    v1.9.2 时这里抄了一遍 `isinstance`——虽然行为正确，但正是「同一语义两处实现」，
    下游分支第十七轮点名批评了这种修法（应为委托）。
    注意顺序：归一化（`lower` + 同义词）必须发生在**非字符串已被摊平成空串之后**，
    否则 `123.lower()` 会在到达 tokenize 之前就抛 `AttributeError`。
    """
    return tokenize(_apply_synonyms(_text_or_empty(text).lower()))


# --- 效果度量：单一出口（v1.5.0 · 口径集中第 11 项）---------------------------
# 为什么必须有：本技能的核心承诺是「不重复犯错」，但在 v1.1.0 之前，全部指标都是**计数类**
# （total / by_type / by_status / by_severity / by_project / …），无法回答
# 「复发率是否下降」「修复是否真的生效」。于是 improvement-plan 与 report
# 只能基于「出现了什么错误」，无法基于「改进是否有效」。
#
# 口径全部写死在本节（避免多处实现漂移）。
# 调用方：`error_logger metrics`（命令行）与 `self_review report`（报告里的度量段）——
# 两者共用同一份实现，杜绝「同一个指标、两个命令给出不同数字」。
METRIC_REGRESSION_WINDOW_DAYS = 7   # 修复后多久内同指纹再现 → 判为「假修复 / 复发」
METRIC_SEVERITY_WEIGHTS = {"critical": 4.0, "high": 2.0, "medium": 1.0, "low": 0.5}


def _metric_parse_ts(raw):
    """宽松解析时间戳：失败返回 None（不伪造成 0、也不假定为最早）。

    与 common.datetime_fromiso 的契约配合：后者只抛 ValueError；
    此处统一吞掉 ValueError/TypeError，使一条脏时间戳只影响「该条不计入指标」，
    而不会让整个 metrics 命令崩溃（脏数据不得崩）。
    """
    try:
        return datetime_fromiso(raw)
    except (ValueError, TypeError):
        return None


def _metric_median(values):
    """中位数；空集返回 None（**不返回 0**——0 会伪造成「瞬时修复」）。"""
    vals = sorted(values)
    n = len(vals)
    if n == 0:
        return None
    mid = n // 2
    return vals[mid] if n % 2 else (vals[mid - 1] + vals[mid]) / 2.0


def _metric_is_regression(rec, same_fp_records):
    """该已解决记录是否在修复窗口内被同指纹再现（假修复）。"""
    t_res = _metric_parse_ts(rec.get("resolved_at"))
    if t_res is None:
        return False
    for other in same_fp_records:
        if other is rec:
            continue
        t_other = _metric_parse_ts(other.get("timestamp"))
        if t_other is None:
            continue
        delta_days = (t_other - t_res).total_seconds() / 86400.0
        if 0 < delta_days <= METRIC_REGRESSION_WINDOW_DAYS:
            return True
    return False


def compute_metrics(records):
    """从记录集算出效果指标。**纯函数**（无 IO），便于直接断言。

    开头过滤非对象：本函数是公开入口，不该因为调用方传进一条脏值而崩
    （上架前审计发现 `self_review._report_data` 会把原始列表直接传进来，
    一行非对象记录即可让整份报告崩溃）。过滤后 `total` 也按有效记录计，
    避免把「非记录」算进分母。
    """
    records = [r for r in records if isinstance(r, dict)]
    total = len(records)
    by_fp = {}
    # 指纹一律经 `as_str` 归一（v1.7.2）：`{"fingerprint": 123}` 会让裸 `.strip()`
    # 抛 AttributeError，击穿 metrics / report / guardrails。同一归一出口见 `as_str`。
    for r in records:
        fp = as_str(r.get("fingerprint"), "").strip()
        if fp:
            by_fp.setdefault(fp, []).append(r)

    def _fp_of(rec):
        """取归一化指纹（与上面构造 by_fp 时**同一口径**，避免两处各写一份）。"""
        return as_str(rec.get("fingerprint"), "").strip()

    # ① 重复率：出现 ≥2 次的指纹占全部指纹的比例
    repeated = sum(1 for rs in by_fp.values() if len(rs) >= 2)
    repeat_rate = (repeated / len(by_fp)) if by_fp else None

    resolved = [r for r in records if r.get("status") == "resolved" and r.get("resolved_at")]

    # ② 复发率（假修复）
    regressed = sum(1 for r in resolved if _metric_is_regression(r, by_fp.get(_fp_of(r), [])))
    regression_rate = (regressed / len(resolved)) if resolved else None

    # ③ 中位修复耗时（小时）
    durations = []
    for r in resolved:
        t0, t1 = _metric_parse_ts(r.get("timestamp")), _metric_parse_ts(r.get("resolved_at"))
        if t0 is None or t1 is None:
            continue
        hours = (t1 - t0).total_seconds() / 3600.0
        if hours >= 0:
            durations.append(hours)
    mttr_hours = _metric_median(durations)

    # ④ 解决率
    resolution_rate = (len(resolved) / total) if total else None

    # ⑤ 知识库杠杆：命中 KB 的修复 vs 未命中，两者复发率之差（负值 = 命中组更少复发）
    def _split(flag):
        # v1.10.8 修复（结论反向）：旧写法用**裸真值**读 `kb_adopted`，
        # 而 errors.jsonl 是可手工编辑的明文——`"kb_adopted": "false"`（JSON 字符串）
        # 会让 `bool("false")` 求值为 **True**（非空字符串即真），该记录遂被归入
        # 「命中过知识库的修复」组。于是 kb_leverage.resolved_with_kb 多算、
        # regression_rate_with_kb 与 delta 整体偏移，improvement-plan 据此得出
        # **「知识库杠杆为正/为负」的反向结论**——一个会让 Agent 学反方向的建议。
        # 讽刺之处：本文件的 as_bool 其 docstring **逐字描述了这个场景**
        # （`"false"` 是 truthy → 回退方向反了、计数错位），同一文件里却没用它；
        # 而 compute_metrics 里的 severity 走 as_str、fingerprint 走 as_str，
        # 唯独这两个布尔字段走裸真值。
        def _hit(r):
            v = as_bool(r.get("kb_adopted"), None)
            if v is None:
                # 未给 kb_adopted 时回退到 kb_id 的存在性；
                # kb_id 必须是非空字符串才算命中（避免 {"kb_id": {"a":1}} 被当成命中）。
                v = bool(as_str(r.get("kb_id"), "").strip())
            return v is flag
        return [r for r in resolved if _hit(r)]

    def _regression_of(subset):
        if not subset:
            return None
        n = sum(1 for r in subset
                if _metric_is_regression(r, by_fp.get(_fp_of(r), [])))
        return n / len(subset)

    hit, miss = _split(True), _split(False)
    reg_hit, reg_miss = _regression_of(hit), _regression_of(miss)
    kb_leverage = {
        "resolved_with_kb": len(hit),
        "resolved_without_kb": len(miss),
        "regression_rate_with_kb": reg_hit,
        "regression_rate_without_kb": reg_miss,
        "delta": (reg_hit - reg_miss) if (reg_hit is not None and reg_miss is not None) else None,
        "note": "delta 为负表示「命中过知识库的修复」复发更少，即知识库确实有效。",
    }

    # ⑥ 未解决项的严重度加权和
    # severity 经 `as_str` 归一：裸 `dict.get(不可哈希值)` 会抛 TypeError: unhashable
    # （`{"severity": ["high"]}` 即可触发，v1.7.2 审计发现）。
    open_recs = [r for r in records if r.get("status") == "open"]
    severity_weighted_open = sum(
        METRIC_SEVERITY_WEIGHTS.get(as_str(r.get("severity"), "") or "medium", 1.0)
        for r in open_recs
    )

    return {
        "total": total,
        "distinct_fingerprints": len(by_fp),
        "repeat_rate": repeat_rate,
        "regression_rate": regression_rate,
        "mttr_hours": mttr_hours,
        "resolution_rate": resolution_rate,
        "kb_leverage": kb_leverage,
        "severity_weighted_open": severity_weighted_open,
        "open_count": len(open_recs),
        "resolved_count": len(resolved),
        "definitions": {
            "repeat_rate": "出现 ≥2 次的指纹占全部指纹的比例",
            "regression_rate": f"修复后 {METRIC_REGRESSION_WINDOW_DAYS} 天内同指纹再现的比例（假修复）",
            "mttr_hours": "open → resolved 的中位耗时（小时）",
            "resolution_rate": "已解决记录占全部记录的比例",
            "severity_weighted_open": "未解决记录按严重度加权（critical=4 / high=2 / medium=1 / low=0.5）之和",
        },
    }


# --- 敏感信息脱敏（v1.1.0）---------------------------------------------------
# 为什么必须有：报错文本被整条明文落盘到 errors.jsonl，而它高频包含 API 密钥、口令、
# 连接串口令段与内网主机名。放大风险的是——本技能自带 export / import 与 report 落盘，
# 缺失脱敏的数据会被**主动导出分享**，而不只是躺在本地。
#
# ⚠️ 顺序契约（不可更改）：**先算指纹、后脱敏**。
# fingerprint 由调用方基于**原始文本**算好再传入 make_record，脱敏在 make_record 内进行，
# 因此历史指纹不会因脱敏而漂移。若改成「先脱敏再算指纹」，既有 hotspots / repeat 统计
# 会整体断裂。该顺序配断言锁定。
#
# 掩码一律**等长**（用 * 填充至原长），以免改变文本长度影响其它基于长度的逻辑。
# 规则表结构：(规则名, 编译后正则, 要掩码的组号, 保留首字符数, 保留尾字符数)
_REDACT_RULES = (
    # 口令组用 `[^/\s?#]+`（**允许 @ 与 : 在内**）而非 `[^@/\s]+`：
    # 后者会在口令里的第一个 @ 处截断，于是 `u:p@ss@h/db` 只掩掉 `p`，
    # 口令尾段 `ss` 明文落盘——正是脱敏要防的事（审计发现的缺陷 A）。
    # 上界取「路径/查询/片段」三类分隔符，避免贪婪匹配跨出 URL 的 authority 段。
    ("conn_string", re.compile(r"(\w+://[^:@/\s?#]+:)([^/\s?#]+)(@)"), 2, 0, 0),
    ("bearer", re.compile(r"(?i)(Bearer\s+)(\S+)"), 2, 0, 0),
    # v1.10.6 修复（P1 · 凭据明文落盘）：旧写法 `Authorization:\s*(\S+)` 的 \S+ 只吃
    # **第一个非空白 token**，于是 `Authorization: Basic YWRtaW46cGFzc3dvcmQ=`
    # 只把 `Basic` 这个方案名掩掉，**base64 凭据原样保留**并随 errors.jsonl 落盘、
    # 被 export/report 主动导出——而 base64(user:pass) 是**可逆**的，「掩掉就安全」不成立。
    # `long_secret` 也接不住：该串只有 20 字符且含 `=`（不在其字符类里）。
    # 修法：把**方案名也纳入捕获组**再整体掩掉；方案名取「标识符 + 可选空格」的通用形状，
    # 未列出的方案（如 Token/ApiKey/Negotiate/Digest/NTLM）一并覆盖，
    # 无方案名时退化为掩掉那一个 token。
    # ⚠️ 规则顺序契约：`bearer` 必须排在本条之前（现状已满足）——
    #    否则 `Authorization: Bearer x` 会被本条先整段处理，掩码结果相同但 hits 名单会变，
    #    进而影响按规则名逐项点亮的既有断言。
    ("auth_header", re.compile(
        r"(?i)(Authorization\s*:\s*)((?:[A-Za-z][A-Za-z0-9_\-]*\s+)?\S+)"), 2, 0, 0),
    ("password_arg", re.compile(r"(?i)((?:password|passwd|pwd)\s*[=:]\s*)(\S+)"), 2, 0, 0),
    ("password_flag", re.compile(r"(?i)(--password\s+)(\S+)"), 2, 0, 0),
    ("api_key_sk", re.compile(r"\bsk-[A-Za-z0-9]{16,}"), 0, 4, 0),
    ("api_key_aws", re.compile(r"\bAKIA[0-9A-Z]{16}\b"), 0, 4, 0),
    ("api_key_gh", re.compile(r"\bghp_[A-Za-z0-9]{20,}\b"), 0, 4, 0),
    # long_secret 是「无标签长串」的兜底规则。两个负向前瞻把它从**可诊断标识符**上摘出去
    # （审计发现的缺陷 B）：UUID 与纯十六进制串（MD5 / SHA1 / SHA256 / git SHA）在报错文本里
    # 极常见，且**不是密钥**——把它们掩掉会让记录失去与日志关联的能力，
    # 而「脱敏让记录变没用」会促使使用者整体改用 --no-redact，反而**削弱**安全性。
    # 代价（诚实记录）：纯十六进制、无任何标签的长密钥会因此漏脱敏。
    # 该取舍的理由：带标签的密钥已被前述规则覆盖，而「无标签 + 纯十六进制」的组合极少见。
    ("long_secret", re.compile(
        r"\b(?![0-9a-fA-F]{32,}\b)"
        r"(?![0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b)"
        r"[A-Za-z0-9_\-]{32,}\b"), 0, 4, 4),
)

# 需要脱敏的记录文本字段（记录构造与 resolve 回写时都会经过 redact_record）
_REDACT_FIELDS = ("message", "context", "command", "evidence", "resolution", "reflection")


# --- 有损解码探雷器（v1.8.0 · 口径集中第 12 项）--------------------------------
#
# 为什么必须点名：「容错解码」（`errors="replace"`）把无法解码的字节落成 U+FFFD ——
# 读不崩，但内容**已永久丢字**。只做容错而不点名，等于把「崩溃」换成
# 「**静默数据损坏**」：崩溃至少可见，静默损坏不可见。
# 上游下游分支实测对照：同一条含 U+FFFD 的记录，其 `report` 点名、我们不点名。
#
# 三条纪律：
#   · **只数、不改** —— U+FFFD 是唯一的有损痕迹，抹掉它就抹掉了证据
#     （与侧车保留原文、读路径原样打印历史原文同一条）；
#   · **干净时一个键都不出** —— 否则「每次都有告警」等于没有告警（反向锁）；
#   · **判据不依赖字段名**（v1.9.6）—— 原本这条写的是「载体表必须与『谁会走到
#     分享产物上』一致」，但实测证明那条路径走不通，见下方详述。
REPLACEMENT_CHAR = "\ufffd"

# 记录侧与知识库条目侧的「有损痕迹」判据 —— **整条递归扫**（v1.9.6）。
#
# 为什么删掉载体表（由下游分支第十七轮指出，并在本仓库**实测复现**）：
# 原实现按 `RECORD_TEXT_CARRIERS`(11) / `KB_ENTRY_TEXT_CARRIERS`(6) **点名**若干字段，
# 只在这些字段上数 U+FFFD。缺陷实证：写 9 条记录、每条**恰好一处** U+FFFD
# （分别在 message / id / root_cause / resolved_at / duplicate_of / source /
# 嵌套 dict 值 / 嵌套 dict 键 / 嵌套 list），旧判据只报 **1** 条 —— 漏计 8 条，
# 而 `stats` 的账面会印出「1 条记录含 U+FFFD」，使用者据此**低估损坏面**。
#
# 根因**不是「表写漏了几个字段」**，而是**表在原理上不可能写全**：
#   · `make_record` 的 `rec.update(extra)` 明确允许调用方塞**任意键**
#     （既有实例：duplicate_of / source / kb_id / kb_adopted / success）；
#   · 嵌套结构是**任意深度**的（手工编辑 / 第三方导入的记录都可能带）。
# 四批「逐项点亮 + 元守卫」只保证「表与测试不漂移」，**不保证表本身完整** ——
# 断言 37e 的名字「EVERY text carrier is lit individually」说的其实是
# 「**表里的每一项**都被点亮」，而**不是**「任何位置的损失都被抓到」。两者差得很远。
#
# 新判据不依赖任何字段名：U+FFFD 出现在**任何位置**（含字典的**键**与嵌套列表）
# 都是真损失，**零误报**；计数语义本就是「按条」。
#
# ⚠️ 保留侧：脱敏判据 `_REDACT_FIELDS` **不随之去表**（v1.9.6 裁决）。
# 理由：脱敏是**写操作**，必须知道「往哪个字段写掩码」；改成「递归 + 豁免名单」
# 风险大于收益。故本文件里「去表」只适用于**只读计数**。

# 递归扫的深度上限：正常记录深度 ≤3，取 8 留足余量。
# 存在的意义是防**手工构造**的深层嵌套把递归撑爆（JSON 文本不会有环，
# 但本函数是公开的，可被直接传入构造的 dict）。
_MAX_TEXT_SCAN_DEPTH = 8


def count_replacement_chars(value):
    """数一个值里的 U+FFFD 个数；非字符串返回 0（脏数据不得崩）。"""
    return value.count(REPLACEMENT_CHAR) if isinstance(value, str) else 0


def scan_replacement_chars(value, _depth=0):
    """递归数一个 JSON 值里**任意位置**的 U+FFFD —— 含字典的**键**与嵌套列表。

    这是「有损痕迹」判据的**单一出口**（v1.9.6）：不再按字段名点名，
    故 `make_record(..., **extra)` 塞进来的任意键、以及任意深度的嵌套结构
    都会被数到。非文本类型（数字 / 布尔 / None）返回 0 —— 它们不可能含 U+FFFD。
    超过 `_MAX_TEXT_SCAN_DEPTH` 的层级返回 0（宁可少计也不让递归失控；
    正常记录的深度远低于该上限，配断言锁定）。
    """
    if _depth > _MAX_TEXT_SCAN_DEPTH:
        return 0
    if isinstance(value, str):
        return value.count(REPLACEMENT_CHAR)
    if isinstance(value, dict):
        total = 0
        for key, val in value.items():
            # **键名也算**：键被损坏时下游 `rec.get("message")` 会取不到值，
            # 语义丢失与值损坏同样严重（且键名同样会随导出产物出去）。
            total += scan_replacement_chars(key, _depth + 1)
            total += scan_replacement_chars(val, _depth + 1)
        return total
    if isinstance(value, (list, tuple)):
        return sum(scan_replacement_chars(x, _depth + 1) for x in value)
    return 0


def record_replacement_chars(rec):
    """该**记录**的有损痕迹字符数（0 = 干净）。**整条递归扫**，不依赖字段名。"""
    return scan_replacement_chars(rec)


def kb_entry_replacement_chars(entry):
    """该**知识库条目**的有损痕迹字符数（0 = 干净）。**整条递归扫**，不依赖字段名。"""
    return scan_replacement_chars(entry)


def success_rate(success, fail):
    """成功率单一出口；**零样本返回 `None`** —— 「没数据」不等于「0% 成功」（v1.9.8）。

    为什么必须收成一份：本语义此前在**三处**各写一遍 ——
      · `knowledge_base._success_rate`（`top --sort success_rate` 用）
      · `knowledge_base.cmd_stats` 的 `overall_success_rate`
      · `self_review._kb_summary` 的 `overall_success_rate`
    而前两处在 v1.9.7 之前**已经漂移过**：一处零样本给 `0.0`、另一处给 `None`
    （「同一语义两处实现、然后各自漂移」的第 9 次）。当时只统一了那两处，
    第三处**靠巧合**与它们一致 —— 靠巧合的一致不是一致。

    故本轮把三处全部改走本出口：新增第四处时也只能走这里。
    返回**未取整**的原始比率（各调用点按自己的精度 `round`），
    因为「取整到几位」是展示决定，不是语义的一部分。
    """
    # v1.10.8 修复（脏计数崩栈）：本函数是「单一出口」，却**不做任何归一**。
    # knowledge_base.json 是可手工编辑的：计数被写成字符串 "3" 时
    #   "3" + 1 → TypeError: unsupported operand type(s) for +: 'str' and 'int'
    # 直接崩在 stats / report 上；两个都是字符串时更阴险——"3" + "1" = "31"（truthy）
    # → "3"/"31" → 又抛 TypeError。
    # 这与本文件 stale_verdict 对 hit_count 的处理是**同一族缺陷**
    # （那里明写「hit_count 可能是脏值（"many" / None / [1] / {}）并逐类归一」），本函数一步没防。
    # 归一失败返回 None 而非伪造 0.0 —— 与「零样本返回 None」的既有纪律一致。
    try:
        _s = float(success or 0)
        _f = float(fail or 0)
    except (TypeError, ValueError):
        return None
    denom = _s + _f
    return (_s / denom) if denom else None


def count_lossy_records(records):
    """记录列表里**含**有损痕迹的**条数**（不是字符数）。"""
    return sum(1 for r in records if record_replacement_chars(r))


def count_lossy_kb_entries(entries):
    """知识库条目列表里含**有损痕迹**的**条数**。"""
    return sum(1 for r in entries if kb_entry_replacement_chars(r))


# 「有损痕迹」的告警文案 —— 单一出口，避免各处自拟导致口径漂移。
REPLACEMENT_HINT = ("含 U+FFFD（容错解码的不可逆替换符）：原文里有无法按 UTF-8 解码的字节，"
                    "内容**已永久丢失**。请核对原始来源；若要修正，需用正确编码重新写入。")


def lossy_records_note(n):
    """构造「有损记录」的告警字段；**n == 0 时返回空 dict**（干净时一个键都不出）。"""
    if not n:
        return {}
    return {"records_with_replacement_chars": n, "replacement_hint": REPLACEMENT_HINT}


def lossy_entries_note(n):
    """构造「有损知识库条目」的告警字段；**n == 0 时返回空 dict**。"""
    if not n:
        return {}
    return {"entries_with_replaced_chars": n, "replacement_hint": REPLACEMENT_HINT}


def lossy_import_note(n):
    """构造「导入源有损」的告警字段；**n == 0 时返回空 dict**。

    与上面两个的区别：这里 n 是**被替换的字符数**（导入源整体解码），
    不是「有多少条记录 / 条目受影响」。
    """
    if not n:
        return {}
    return {"replaced_chars": n, "replaced_hint": REPLACEMENT_HINT}


def sanitize_unencodable(text):
    """把**无法按 UTF-8 编码**的字符（孤立代理对）换成 U+FFFD，返回 `(安全文本, 替换数)`。

    为什么需要（v1.8.1）：JSON 转义 `\\ud800` 是**合法 JSON**，`json.loads` 会产出
    孤立代理对；而把它写进 UTF-8 文件时 Python 抛 `UnicodeEncodeError` ——
    它**继承自 ValueError 而非 OSError**，故写路径上 `except OSError` 接不住，
    `report` 的 md / json / html **三种格式一起崩**（实测复现）。

    与「容错解码」同一条口径：**能写的照写，写不了的部分必须点名** ——
    故返回替换数，由调用方并入 lossy 告警。**只换、不丢**：内容仍在，只是变成 U+FFFD。
    """
    if not isinstance(text, str):
        return text, 0
    try:
        text.encode("utf-8")
        return text, 0
    except UnicodeEncodeError:
        # v1.10.6 修复（P1）：不能依赖 str.encode(errors="replace")——它在**编码方向**
        # 用的替换字符是 "?"(U+003F)，**不是 U+FFFD**（只有解码方向才是 U+FFFD）。
        # 实测 "a\ud800b".encode("utf-8", errors="replace") → b'a?b'，解码后
        # count("\ufffd") 恒为 0，后果是三处同时出错：
        #   ① 计数恒 0 → 调用方并入 unencodable_note(0) → 「n==0 返回空 dict」
        #      → **告警永不触发**，而 docstring 承诺「写不了的部分必须点名」；
        #   ② 孤立代理对被换成语义歧义的 "?"，与原文里本就存在的 "?" 无法区分；
        #   ③ 本文件第 699-722 行的 U+FFFD 扫描器**检测不到**它（它不是 U+FFFD），
        #      于是这条「有损痕迹」彻底隐形。
        # 改为逐字符判定：替换字符显式指定，计数同时精确。
        _out = []
        _n = 0
        for _ch in text:
            try:
                _ch.encode("utf-8")
            except UnicodeEncodeError:
                _out.append(REPLACEMENT_CHAR)
                _n += 1
            else:
                _out.append(_ch)
        return "".join(_out), _n


def unencodable_note(n):
    """构造「写出时被替换」的告警字段；**n == 0 时返回空 dict**。"""
    if not n:
        return {}
    return {"unencodable_chars": n,
            "unencodable_hint": ("写出时有 %d 个字符无法按 UTF-8 编码（孤立代理对），"
                                 "已替换为 U+FFFD。**内容未丢失，但已变形**。" % n)}


def sanitize_nonfinite(obj, _depth=0, _state=None):
    """把结构里的非有限浮点（`NaN` / `±Infinity`）替换为 `None`，返回 `(安全对象, 替换数)`。

    为什么需要（v1.10.12）：Python 的 `json` **默认接受** `NaN` / `Infinity`，
    但 RFC 8259 **不允许**它们——`json.loads` 认它们是 Python 方言。
    本技能的产出物（`errors.jsonl` / `knowledge_base.json` / `export` / `report`）
    定位是「给 Agent 消费的结构化事实源」，一旦写出 `{"x": NaN}`，
    用 Go `encoding/json`、Rust `serde_json`、JS `JSON.parse` 的下游**直接解析失败**。
    实测：`atomic_write_json(p, {"x": nan})` 落盘为 `"x": NaN`，严格解析器报
    `non-standard NaN`。

    与「容错解码」同一条口径：**能写的照写，写不了的必须点名**。
    故替换成 `None`（合法的 JSON `null`，语义是「无值」，与 NaN「非数」最接近）
    并返回计数，由调用方并入告警——**不静默改、也不让它流出去**。

    深度上限 20：JSON 结构理论上无环，但脏数据/未来若传入自引用结构，
    递归会爆栈。超限即原样返回该子树（不做无限深入）。

    非有限值只可能是 float：`int` 无此问题，`decimal.Decimal('NaN')` 不是 float
    （会被原样留在结构里，由序列化器自行处理）。
    """
    if _state is None:
        _state = {"n": 0}
    if isinstance(obj, float):
        if obj != obj or obj == float("inf") or obj == float("-inf"):
            _state["n"] += 1
            return None, _state["n"]
        return obj, _state["n"]
    if _depth >= 20:
        return obj, _state["n"]
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            out[k], _ = sanitize_nonfinite(v, _depth + 1, _state)
        return out, _state["n"]
    if isinstance(obj, (list, tuple)):
        return [sanitize_nonfinite(v, _depth + 1, _state)[0] for v in obj], _state["n"]
    return obj, _state["n"]


def _mask(value, keep_head=0, keep_tail=0):
    """等长掩码：保留首尾各若干字符，其余替换为 *，**长度严格不变**。"""
    n = len(value)
    if n <= keep_head + keep_tail:
        return "*" * n
    tail = value[n - keep_tail:] if keep_tail else ""
    return value[:keep_head] + "*" * (n - keep_head - keep_tail) + tail


def redact_text(text):
    """对单段文本脱敏，返回 (脱敏后文本, 命中的规则名列表)。

    非字符串 / 空串原样返回（脏数据不崩）。掩码等长，故文本长度与偏移不变。
    """
    if not isinstance(text, str) or not text:
        return text, []
    out = text
    hits = []
    for name, rx, group, keep_head, keep_tail in _REDACT_RULES:
        def _repl(m, _g=group, _h=keep_head, _t=keep_tail):
            if _g == 0:                      # 整体匹配：直接掩码整个匹配串
                return _mask(m.group(0), _h, _t)
            whole = m.group(0)               # 仅掩码指定分组，保留前后缀
            start = m.start(_g) - m.start(0)
            end = m.end(_g) - m.start(0)
            return whole[:start] + _mask(m.group(_g)) + whole[end:]
        new = rx.sub(_repl, out)
        if new != out:
            hits.append(name)
            out = new
    return out, hits


def redact_record(rec):
    """就地脱敏记录中的文本字段（幂等），返回命中的规则名集合。

    幂等性：掩码产物只含 `*` 与首尾少量字符，不再匹配任何规则，故重复调用是空操作。
    这使 resolve 回写时可以安全地对整条记录再跑一次，无需区分「首次写入」与「更新」。
    """
    if not isinstance(rec, dict):
        return set()
    # 规范化既有 redact_rules：只收字符串元素。
    # 缺陷背景（审计发现 C）：原实现 `set(rec.get("redact_rules") or [])`，
    # 手工编辑过的 errors.jsonl 里若出现 `"redact_rules": [[1,2]]`，
    # `set([[1,2]])` 抛 TypeError: unhashable type —— 而本函数被 cmd_resolve 在
    # 「读库」路径上调用，于是「脏数据不得崩」这条硬纪律在此处被破。
    _raw_rules = rec.get("redact_rules")
    hits = {h for h in _raw_rules if isinstance(h, str)} if isinstance(_raw_rules, list) else set()
    for key in _REDACT_FIELDS:
        val = rec.get(key)
        if isinstance(val, str) and val:
            new, hit = redact_text(val)
            if hit:
                rec[key] = new
                hits.update(hit)
    if hits:
        rec["redacted"] = True
        rec["redact_rules"] = sorted(hits)
    return hits


def make_record(kind, etype="", message="", no_redact=False, **extra):
    """构建一条标准记录，公共字段统一填充——记录构造的单一出口。

    为什么必须集中：此前 error_logger.py 的 log / feedback / self-review 各写一份
    字段表，新增字段要改三处，漏一处就造成「同类记录字段不齐」。
    这类漏写真实发生过：feedback 记录长期没有 severity / project / fingerprint，
    导致最有价值的用户反馈信号在 stats.by_severity / by_project 里完全不可见
    （直到 v1.7.0 才发现并补上）。现在新增字段只需改这里一处。

    no_redact=True 时**跳过脱敏**并在记录上标 `redact_skipped`，供确需原文排查的场景
    （如调试脱敏规则本身、或原文本身就是排查对象）显式启用。
    默认 False——脱敏是默认行为，不是可选装饰；且跳过必须留痕，
    否则「为什么这条记录没脱敏」事后无从判断。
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
    # 敏感信息脱敏（v1.1.0）：此处执行**在指纹已由调用方算好并传入之后**，
    # 故历史指纹不受影响（顺序契约见 redact_record 上方注释，配断言锁定）。
    if no_redact:
        rec["redact_skipped"] = True   # 逃生阀留痕：跳过脱敏这件事本身必须可审计
    else:
        redact_record(rec)
    # v1.10.12：构造出口净化非有限浮点。
    # 放在**脱敏之后**：脱敏只处理字符串，与浮点无关，顺序不影响结果；
    # 但放在 return 之前是唯一能保证「任何调用方拿到的记录都干净」的位置。
    # 删除 records 经 `json.dumps` 成为 jsonl 行（不走 atomic_write_json），
    # 若这里不净化，NaN 会绕过落盘消毒直接进文件。
    _rec_clean, _nf = sanitize_nonfinite(rec)
    if _nf:
        # 留痕说明「这条记录里有几个值被降级成 null」，避免事后把 null 误读为「本来就没有」
        _rec_clean["nonfinite_replaced"] = _nf
    return _rec_clean


def as_str(v, default=""):
    """把记录字段安全地取为字符串——**字段级**的「脏数据不得崩」闸门（单一出口）。

    v1.7.2：本函数原在 `self_review` 内（名为 `_as_str`），只被 `_report_data` 使用。
    上架前审计第二轮发现：同一缺陷类（字段非字符串）在 **`compute_metrics` 与
    `_guardrail_drafts`** 两个入口仍然暴露——共 **50 条崩溃路径**，典型如
    `{"fingerprint": 123}` 让 `report`/`metrics`/`guardrails` 全部
    `AttributeError: 'int' object has no attribute 'strip'`，
    `{"severity": ["high"]}` 让 `METRIC_SEVERITY_WEIGHTS.get(...)` 抛
    `TypeError: unhashable type`。**只修一个入口 = 同一缺陷类复发**，故提到 common 共用。

    非字符串**转为 str 而非丢弃**：丢弃会让统计数字变小，把「脏」伪装成「没有」，
    与「不伪造数据」的取向相悖；转成 str 至少让该条仍被计入总数。
    """
    if isinstance(v, str):
        return v
    if v is None:
        return default
    return str(v)


def as_bool(v, default=None):
    """把记录字段安全地取为 bool / None——**脏布尔值**的归一出口（单一出口，v1.9.9）。

    为什么必须有：`kb_outcome` 由本工具写成**真 bool**，但记录是手工可编辑的明文 JSONL。
    消费方若直接把字段交给 `if v:`（`knowledge_base._adjust_outcome` 正是如此），
    **字符串 `"false"` 是 truthy** —— 于是「上次的结论是失败」被读成「成功」，
    回退方向反了、计数错位。

    实测（error_logger.resolve 翻转结论时）：
      KB `success_count=0 fail_count=1`（上次真实结论 = fail），记录 `kb_outcome="false"`，
      本次 resolve `--success true`。理想：先回退 fail（f→0）再记 success（s→1）→ `(1, 0)`。
        · 旧实现（裸真值）    → `(1, 1)` ❌ 旧的 fail 从未被回退
        · 一律视为 None       → `(1, 1)` ❌ 同样漏回退（且「上次为 success」时更糟）
        · 本出口（归一）      → `(1, 0)` ✅

    这与「显式 0 被当缺省」是**同一族**：让 Python 的真值语义替使用者做决定。
    区别在于那里是「0 被当成没给」，这里是「'false' 被当成 true」。

    归一规则（**只认无歧义的形式**，其余一律返回 default —— 宁可少回退，不猜方向）：
      · 真 bool → 原样
      · 字符串 → `true/1/yes/y` → True；`false/0/no/n/""` → False；其余 → default
      · int / float → `bool(v)`（注意 bool 已在首行处理，故此处是纯数值）
      · 其余类型（list/dict/None）→ default
    """
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        t = v.strip().lower()
        if t in ("true", "1", "yes", "y"):
            return True
        if t in ("false", "0", "no", "n", ""):
            return False
        return default
    if isinstance(v, (int, float)):
        return bool(v)
    return default


def read_records(path=None):
    """读取记录文件，返回**结构完整的 dict 列表**——记录读取的单一出口。

    为什么必须集中：此前 `error_logger._read_records` 与 `self_review.load_errors`
    各写一份读循环，**前者过滤「合法 JSON 但非对象」的行、后者不过滤**。
    后果（上架前审计发现）：一行 `"abc"` 就能让 `report` / `trend` / `review` /
    `improvement-plan` / `session-start` / `guardrails` 六个命令**全线崩溃**
    （`AttributeError: 'str' object has no attribute 'get'`），而 error_logger 侧
    因已有该过滤而安然无恙。两处实现必然漂移——收敛到一处，新增纪律只需改这里。

    三条纪律合一：
      · 坏行（JSON 解析失败）→ 隔离留证后跳过；
      · 合法 JSON 但非对象（`"abc"` / `42` / `[1,2]`）→ 同样隔离留证后跳过
        （下游一律 `rec.get(...)`，非对象会让整条读路径 AttributeError 崩）；
      · **非 UTF-8 行**（用户用 GBK 等编码编辑器保存过、或进程被杀留下半个多字节
        序列）→ 同样隔离留证后跳过；
      · 文件不存在 / 读失败 → 返回 `[]`，不抛。

    ⚠️ **读失败必须点名**（v1.9.3 修复）。`文件不存在` 与 `文件读不了` 是两件事，
    而旧实现在 `except OSError: pass` 里把后者也变成了「没有记录」——
    实测把 `errors.jsonl` 造成一个**目录**，`stats` / `query` / `report` / `trend` /
    `session-start` 五个命令全部回 `rc=0, ok:true, total:0`，**完全静默**：
    使用者看到的是「没有记录」，而事实是「日志路径根本读不了」。
    这与 `_release_lock_file` / `rotate_reports` 是同一口径——**静默失败必须点名**。

    为什么**不**改成抛异常（那会让 `ok:false` 更诚实）：`log`（第一铁律「记录优先」）
    在写之前会先 `_find_duplicate` → `read_records`。一旦读失败就抛，**连新错误都记不下来**，
    反而把「读不了旧日志」升级成「整个闭环停摆」。故取「返回空集 + stderr 点名」，
    并另设 `read_failure_note()` 供需要机器可读告警的出口取用（干净时不出键）。
    """
    global _READ_FAILURE
    p = path or error_log_path()
    if not os.path.exists(p):
        return []
    records = []
    # 以**二进制**逐行读取再逐行解码（v1.7.2）。
    # 文本模式下一旦出现非法字节，`UnicodeDecodeError` 会在迭代中抛出——而它继承自
    # `ValueError` 而非 `OSError`，原先的 `except OSError` 接不住，于是**一行坏字节
    # 击穿 6 个命令**（上架前审计第二轮发现；与「非对象行」属同一缺陷类，上轮只修了后者）。
    # 逐行解码让坏行与「JSON 解析失败」同等对待：隔离留证后跳过，好行照常读取。
    try:
        with open(p, "rb") as f:
            for raw in f:
                try:
                    line = raw.decode(FILE_TEXT_ENCODING).strip()
                except UnicodeDecodeError:
                    # quarantine 收 str，故用容错解码拿到可读形态留证
                    quarantine_corrupt_line(p, raw.decode(FILE_TEXT_ENCODING, errors="replace").strip())
                    continue
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    # 坏行隔离进 sidecar 留证（不动主文件，好数据照常读取）
                    quarantine_corrupt_line(p, line)
                    continue
                if not isinstance(obj, dict):
                    quarantine_corrupt_line(p, line)
                    continue
                # v1.10.12：读取出口也净化非有限浮点（`json.loads` 默认接受 NaN/Infinity）。
                # 否则「手改过的文件里有 NaN → 读入内存 → 任何写路径再序列化」这条链
                # 会把非标准 JSON 带到落盘产物上，而且**绕过** atomic_write_json 的消毒
                # （errors.jsonl 走 json.dumps 成行，不经过它）。
                # 这里不点名（读路径每行都说话会刷屏），只保证**内存里的记录是干净的**；
                # 真正写入时的计数由 atomic_write_json / make_record 那两个出口负责。
                obj, _ = sanitize_nonfinite(obj)
                records.append(obj)
    except OSError as e:
        # 粘性：一次进程内只记第一次（同一命令可能读多次，反复刷屏没有信息增益）
        if not _READ_FAILURE["path"]:
            _READ_FAILURE["path"] = p
            _READ_FAILURE["error"] = "%s: %s" % (type(e).__name__, e)
        sys.stderr.write(
            "[aer] 读取失败，返回的记录可能为空或不完整：%s（%s: %s）\n"
            "      请检查该路径是否可读（例如被建成了目录、权限变更、被独占占用）。\n"
            % (p, type(e).__name__, e))
    return records


# 记录读取失败的**粘性**诊断（v1.9.3）。
# 为什么粘性而非「最后一次读的结果」：同一命令会多次调用 read_records
# （如 `log` 先 `_find_duplicate` 读一次、`_read_records` 再读一次），
# 若每次覆盖，一次成功就会把前面的失败抹掉——而 CLI 每次调用都是**新进程**，
# 「本次运行中是否发生过读失败」正是我们想回答的问题。
_READ_FAILURE = {"path": "", "error": ""}


def read_failure_note():
    """构造「记录读不了」的告警字段；**没有失败时返回空 dict**（干净时不出键）。

    与 `lossy_records_note` / `unencodable_note` 同一形态：干净时一个键都不出，
    免得「每次都有的告警」等于没有告警。

    已接入 **13 处**出口（v1.9.5 的 P1-1：8 个只读巡检命令 + 报告三格式正文自证），
    以及 `report --output` 落盘的 md/html/json 正文（对方 F10 的修法）。
    （本 docstring 原写「尚未接到任何命令的 payload 上」——那是**接线之前**的状态，
    与实现矛盾，v1.10.1 · A-2 一并同步。）
    """
    if not _READ_FAILURE["path"]:
        return {}
    return {
        "records_unreadable": _READ_FAILURE["path"],
        "read_error": _READ_FAILURE["error"],
        "read_error_hint": ("错误日志读取失败，本次结果里的「0 条」**不代表没有记录**，"
                            "而是读不到。请检查该路径是否可读后重试。"),
    }


# ---------------------------------------------------------------------------
# 本地文件路径提取（**单一出口**，v1.9.4）
# ---------------------------------------------------------------------------
# 为什么必须收成一份：判据原本在 `error_logger._extract_file` 与
# `error_analyzer.extract_key_info` 里**各写一套**——后者用的是朴素正则
# `([A-Za-z]:[\\/][^\s:]+\.\w+|/[^\s:]+\.\w+)`，而前者有下面这套「引号优先 + URL 剥离 + 前缀回退」。
# 于是**同一条报错在两个命令里落到不同的文件名**（实测）：
#   `--message "FileNotFoundError: [Errno 2] No such file or directory: '/home/user/my project/main.py'"`
#     · `error_analyzer analyze` → `key_info.file = '/main.py'`   ← 在空格处截断，错
#     · `error_logger hotspots`  → `top_files[0].key = '/home/user/my project/main.py'` ← 对
# 两个命令对「哪个文件出错最多」各说一套，而它们读的是**同一份日志**。
# 这正是本仓库反复复发的缺陷类「同一语义两处实现、然后各自漂移」（**第七次**）——
# v1.0.0 的 P1-2 修复当时**只落在一家**。现判据本体只留这里一份，两家改薄委托。
#
# v1.0.0 修复的两处偏差（保留说明，供后来者理解正则为何长这样）：
#   ① 原第二分支 `/[^\s:]+` 会从 URL 的 `https://host/a/b.py` 中**从第二个斜杠起**匹配，
#      产出 `s://host/a/b.py` 这种既非 URL 也非路径的串，污染 `hotspots.top_files` 的聚合键；
#   ② `[^\s:]` 排除空白，导致 `C://Program Files\app\main.py` 这类**带空格的真实路径匹配不到**。
#   修法取「先剥离 URL 再匹配」的显式两步法（比在正则里堆后视更易读、更可验证）。
_FILE_RE = re.compile(r"([A-Za-z]:[\\/][^\s:]+\.\w+|/[^\s:]+\.\w+)")
_URL_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]*://\S+")
# 空格路径回退：真实报错的路径几乎总被引号包裹（`FileNotFoundError: [Errno 2] ...
# 'C://Program Files\app\main.py'`、`File "path"`），故**优先从引号内取**——
# 引号本身就是天然的起止边界，比「从某个前缀起吃到扩展名」可靠得多。
# v1.0.0 P1-2 修复：旧实现捕获组无起点约束，会从 "No such file or directory: "
# 之后一路吞到扩展名，把 `[Errno 2] ` 这类前缀吞进「路径」里 → 聚合键被整段消息污染。
_FILE_QUOTED_RE = re.compile(r"""["']([^"'\n\r]*[\\/][^"'\n\r]*\.\w+)["']""")
_FILE_FALLBACK_RE = re.compile(
    r"(?:FileNotFoundError\s*:|File\s+|can't open\s*|cannot open\s*|"
    r"No such file or directory\s*:\s*)"
    r"\s*(?:\[[^\]]*\]\s*:?\s*)?([^\n\r]+?\.\w+)", re.I)


def extract_file_path(message):
    """从错误信息里提取**本地文件路径**（用于热点分析与关键信息）。

    三级优先（顺序即优先级，v1.0.0 定的，v1.9.4 收成单一出口后语义不变）：
      ① 先剥离 URL —— URL 里的路径段不是本地文件，且会被主正则截出伪路径；
      ② **引号内优先** —— 真实报错把路径放在引号里，引号是最可靠的边界；
      ③ 无引号时才用「前缀 + 到扩展名」的回退（先剥掉 `[Errno 2]` 这类方括号前缀），
         带空格路径必须由此兜住；最后以主正则兜底普通路径。

    非字符串入参返回 ""（脏数据不得崩，与 `as_str` 同一纪律）。
    """
    msg = message if isinstance(message, str) else ""
    if not msg:
        return ""
    msg = _URL_RE.sub(" ", msg)                      # ①
    mq = _FILE_QUOTED_RE.search(msg)                 # ②
    if mq:
        return mq.group(1)
    m2 = _FILE_FALLBACK_RE.search(msg)               # ③
    if m2:
        cand = m2.group(1).strip().strip("\"'")
        if cand and re.search(r"\s", cand):
            return cand
    m = _FILE_RE.search(msg)
    if m:
        return m.group(1)
    if m2:                                           # ④ 有前缀但无空格的残片
        cand = m2.group(1).strip().strip("\"'")
        if cand:
            return cand
    return ""


def ensure_dir():
    """确保数据目录存在。"""
    os.makedirs(data_dir(), exist_ok=True)


def sibling_module(name):
    """导入**同目录**的兄弟脚本，并把脚本目录以**去重**方式加入 sys.path。

    收敛理由（2026-10-13）：这段「sys.path 去重插入 + 懒导入」此前在
    error_logger（3 处）与 self_review（4 处）各写一遍 —— 「去重插入」这条纪律
    只写在注释里，七份实现各自维护，新增第八处时极易退回裸 insert
    （长驻进程里 sys.path 无界膨胀）。收成一处后，纪律只在此处执行。

    为什么是**懒导入**（函数内 import）而非模块级 import：这些脚本互相引用
    （error_logger ↔ knowledge_base ↔ self_review ↔ error_analyzer），模块级
    互相导入会成环；懒导入把「谁依赖谁」推迟到真正需要的那一刻。

    本函数**不吞异常** —— 是否「导入失败即降级」由调用方决定（吞掉会把
    「知识库缺失」这类可诊断故障变成静默降级）。
    """
    import importlib
    import sys as _sys
    _guard_dir = os.path.dirname(os.path.abspath(__file__))
    if _guard_dir not in _sys.path:
        _sys.path.insert(0, _guard_dir)
    return importlib.import_module(name)


def now_iso():
    """当前时间的 ISO 格式字符串（东八区，秒精度）。"""
    from datetime import datetime
    return datetime.now(CST).isoformat(timespec="seconds")


def _tmp_name(path):
    """原子写的临时文件名：**按进程与纳秒唯一，且仍以 `.tmp` 结尾**。

    v1.10.8 修复（并发 · 固定 tmp 名会发布出损坏的目标文件）：
    旧实现对同一目标恒用 `path + ".tmp"`。`os.replace` 确实保证「读者永远看到完整快照」，
    但**不保证写者之间互斥**——两个进程若同时 `atomic_write_json("<data>/knowledge_base.json", ...)`
    且**都没先拿到 `file_lock`**（某条新写路径忘了加 `@locked`，或只用了读侧约定）：
      A 截断写入 → B 截断写入（同一路径、句柄各自独立偏移）→ 两者内容交错成乱序 JSON
      → A 的 os.replace 把这份**混合内容发布成正式文件**
      → B 的 os.replace 因源文件已消失抛 FileNotFoundError（被 except 吞掉重抛，但损坏已落盘）。
    改唯一名后并发写互不干扰，最终仍由 `os.replace` 收敛到唯一正式文件。

    ⚠️ **必须仍以 `.tmp` 结尾**：reclaim 的 tmp 匹配器是「同目录、不含分隔符、以 .tmp 结尾」
    （见 RECLAIM_RULES），若新名不以 `.tmp` 收尾，被强杀留下的半成品将**永远不被回收**——
    修一处漏一处，正是本项目反复吃过的「同一纪律只改了一半」。
    """
    return "%s.%d-%d.tmp" % (path, os.getpid(), _time.time_ns())


def _cleanup_tmp(tmp):
    """删除可能残留的 .tmp；清理失败不向上抛（清理只是「不留脏文件」，不是主流程）。"""
    try:
        if os.path.exists(tmp):
            os.remove(tmp)
    except OSError:
        pass


def atomic_write_json(path, obj):
    """原子写入 JSON 文件：先写临时文件再 os.replace。

    v1.0.0 补（M-4）：写入失败时清理 .tmp，与 cmd_export / cmd_report 的既有做法对齐。
    原子写只承诺「不会留下半截的目标文件」，不承诺「不会留下 .tmp」——而后者堆久了
    同样误导人：它和目标文件只差一个后缀，容易被当成数据文件读到半截内容。
    覆盖：不可序列化对象（TypeError）、目标不可写（OSError）、写入中断等。
    不覆盖：进程被 SIGKILL 强杀（此时没有机会执行任何清理，属不可控）。
    """
    import json
    ensure_dir()
    # v1.10.12：落盘前净化非有限浮点（理由见 sanitize_nonfinite）。
    # 这里**不抛错**而选择「替换 + 点名」——与全库「脏数据不得崩、但有损必须点名」
    # 的纪律一致；`allow_nan=False` 只作**兜底**：若它真的被触发，说明净化器漏了
    # 某种形态（那就是我们自己的 bug，此时宁可响亮失败也不要写出非标准 JSON）。
    obj, _nf = sanitize_nonfinite(obj)
    if _nf:
        try:
            sys.stderr.write("[write] 有 %d 个非有限浮点值（NaN/Infinity）已替换为 null，"
                             "否则会产出非标准 JSON：%s\n" % (_nf, path))
        except Exception:
            pass
    tmp = _tmp_name(path)
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2, allow_nan=False)
        os.replace(tmp, path)
    except Exception:
        _cleanup_tmp(tmp)
        raise


def atomic_write_lines(path, lines):
    """原子写入行列表（JSONL）：先写临时文件再 os.replace。

    失败时同样清理 .tmp（理由同 atomic_write_json，见其文档串）。
    """
    ensure_dir()
    tmp = _tmp_name(path)
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            for line in lines:
                f.write(line + "\n")
        os.replace(tmp, path)
    except Exception:
        _cleanup_tmp(tmp)
        raise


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


def age_exceeds(candidate, reference, days):
    """判定 candidate 是否早于「reference 往前 days 天」——天数比较的单一出口。

    为什么不能写 `(reference - candidate).days > days`：`.days` 会**向下取整**。
    实测：距今 7 天 22 小时的记录，(now - ts).days == 7，在 `> 7` 判据下仍被判为
    「近 7 天内」——于是「近 7 天」的窗口实际宽到 8 天，7~8 天之间的记录全部误入重复
    检测范围。同理 `<= half` 会把第 15 天整段划进错误的一侧。
    本技能已反复强调「边界要用真实时间比较」，故这里也统一到 timedelta 直比，
    与 datetime_fromiso（唯一时间解析出口）配套。

    参数接受 datetime 或 ISO 字符串；任一无法解析时返回 False（保守：不判定为超期）。
    """
    try:
        c = datetime_fromiso(candidate) if isinstance(candidate, str) else candidate
        r = datetime_fromiso(reference) if isinstance(reference, str) else reference
    except (ValueError, TypeError):
        return False
    if c is None or r is None:
        return False
    try:
        return (r - c) > timedelta(days=days)
    except (TypeError, OverflowError):
        return False


def age_in_days(candidate, reference):
    """candidate 到 reference 的年龄，以**天**为单位的浮点数（真实时间，不取整）。

    与 age_exceeds 是同一族出口：两者都走 datetime 相减，都不经过 `.days` 取整。
    本函数供**需要连续年龄**（如指数衰减）的场景使用；布尔阈值判断请用 age_exceeds。

    为什么必须新增：knowledge_base.decay_weight 曾直接写 `(now - created_dt).days`
    做半衰期指数——而 `.days` 向下取整，89 天 21.6 小时只算 89 天，权重被高估。
    这与 stale_verdict 修复的是**同一类缺陷**（见 age_exceeds 的说明）。

    参数接受 datetime 或 ISO 字符串；无法解析时返回 None（调用方据此走保守分支，
    而不是把 None 当 0 天——那会把脏时间戳伪造成「刚刚创建」）。
    """
    try:
        c = datetime_fromiso(candidate) if isinstance(candidate, str) else candidate
        r = datetime_fromiso(reference) if isinstance(reference, str) else reference
    except (ValueError, TypeError):
        return None
    if c is None or r is None:
        return None
    try:
        return (r - c).total_seconds() / 86400.0
    except (TypeError, OverflowError):
        return None


def stale_verdict(entry, now, min_hits=0):
    """过时判定的唯一出口：prune 与 stale-check 必须共用它。

    此前存在三份 90/180 天阈值副本（knowledge_base.prune / self_review.stale_check /
    旧 common.is_stale），其中 stale_check 还是硬编码字面量，改动一处必漏另一处。

    规则（顺序即优先级，与旧的 stale-check 文案保持一致）：
      1. 命中 <= min_hits 且年龄 > STALE_DAYS   → 长期未被有效复用，可能已过时
      2. 年龄 > STALE_MAX_DAYS                  → 不论命中多少，都需人工复核
    返回 (is_stale, reason)；无法解析创建时间时一律 False（宁可不标记，不误伤）。

    v1.0.0 修复（与全库同源的 `.days` 取整缺陷）：
    原实现 `age_days = (now - created_dt).days` 后比 `age_days > STALE_DAYS`，
    而 `.days` **向下取整**——「90 天 23 小时」算出 90，`90 > 90` 为假 → 不判过时，
    实际门槛被放宽到「满 91 天」；180 天复核分支同理。
    本文件早已有正确出口 age_exceeds（timedelta 直比、无取整），
    error_logger._find_duplicate 与 self_review.cmd_trend 都已改用它修掉同类问题，
    唯独此处仍留 `.days`。现改为统一走 age_exceeds，判定不再经过取整。
    注意：`age_days` 仅用于**展示文案中的天数**（保留 .days 的取整语义无妨），
    判定一律用 age_exceeds。

    同类修复的兄弟处（全库已 grep 确认，勿再宣称"最后一处"）：
    · knowledge_base.decay_weight（半衰期指数）→ 已改走 common.age_in_days
    · self_review.cmd_stale_check 的 age_days → 仅展示，取整无妨，保留
    """
    created = entry.get("created_at", "")
    if not created:
        return False, ""
    try:
        created_dt = datetime_fromiso(created)
    except (ValueError, TypeError):
        return False, ""
    # hit_count 是**手工可编辑**的库文件字段，可能是脏值（"many" / None / [1] / {}）。
    # 缺陷背景（v1.7.3 修复）：原实现直接 `hits = entry.get("hit_count", 0)` 后
    # `hits <= limit` —— 脏值抛 TypeError（实测 4 类），
    # 而 prune / stale-check 都走本函数，整个知识库维护随之崩溃。
    # 归一为 int；不可转换时按 0 处理（保守：当作「未被复用」，倾向于**标记过时**
    # 而非漏标 —— 漏标会让过时经验继续被检索到，代价更大）。
    try:
        hits = int(entry.get("hit_count", 0))
    except (TypeError, ValueError):
        hits = 0
    try:
        limit = max(int(min_hits or 0), 0)
    except (TypeError, ValueError):
        limit = 0
    # 判定走 age_exceeds（唯一的天数比较出口，timedelta 直比、无向下取整）。
    # 传入已解析的 datetime，避免二次解析；now 无法解析时 age_exceeds 保守返回 False。
    if hits <= limit and age_exceeds(created_dt, now, STALE_DAYS):
        return True, f"超过{STALE_DAYS}天且命中{hits}次，长期未被有效复用，可能已过时"
    if age_exceeds(created_dt, now, STALE_MAX_DAYS):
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


def nonneg_int(text):
    """argparse 的 `type=` 校验器：**非负整数**。负数 / 非数字 → 用法错误（rc=2）。

    为什么必须有这个出口（v1.9.3 修复）：`argparse` 的 `type=int` 只保证「是整数」，
    而各命令随后普遍写成 `n = args.top or 5` 这种「假值兜底」。`or` 把**显式 0**
    当成「没给」，于是：

      · `--top 0` / `--n 0` / `--days 0` → 被**静默替换成默认值**（实测 `--top 0`
        返回 3 条、`--days 0` 的报告里还印着 `days: 7`——**报告谎报了用的哪个窗口**）；
      · `--top -1` → `entries[:-1]`，语义是「**除最后一条以外的全部**」，与「最多 N 条」
        正好相反（实测 3 条库返回 2 条）。这是 v1.7.0 在 `session-start --top -1`
        上修过的同一处坑，其余入口仍留着。

    这与本文件 `_env_float` 的既有立场**直接冲突**——那里明写「`0` 是有意义的取值，
    写成 `v if v > 0 else default` 会让设为 0 的请求静默回落成默认值，而这类
    「配置被静默忽略」比直接报错更难排查」。同一条原则，环境变量侧守住了，
    命令行侧却漏了 9 处。

    `error_logger.cmd_query --limit` 早在 v1.0.0 就改成了 `is not None` 判据，
    并在注释里写明「负数已被挡住，零值仍会静默放大」——**判据是对的，只是没推广**。

    取「拒绝负数 + 放行 0」而非「一律拒绝 0」：0 的语义是明确的（空集 / 零天窗口 /
    无门槛），拒绝它会把一个合法请求变成错误；而负数在任何一处都没有合理语义
    （`[:-1]` 那类切片更是反向的）。校验放在 **argparse 边界**上，
    报错文案由 argparse 统一输出（rc=2），不必在 9 个命令里各写一遍。
    """
    try:
        v = int(text)
    except (TypeError, ValueError):
        raise ValueError("必须是整数，实际收到 %r" % (text,))
    if v < 0:
        raise ValueError("不得为负数（0 表示空集 / 零窗口 / 无门槛；省略该参数则用默认值）")
    return v


# 天数窗口的上限：100 年。
# 取「足够表达『要全部记录』」的值，同时远小于 datetime.timedelta 能表达的范围
# （实测 `timedelta(days=99999999999)` 抛 OverflowError: Python int too large to convert to C int）。
MAX_WINDOW_DAYS = 36500


def days_int(text):
    """argparse 的 `type=` 校验器：非负整数**且有上限**（时间窗口专用）。

    v1.10.6 新增（P1）。为什么不给 `nonneg_int` 直接加上限：
    那会把 `--top` / `--timeout` / `--min-hits` 等**语义完全不同**的参数一并限住，
    属于「一处加守卫、误伤全库」。故另立一个只服务时间窗口的校验器，与 `nonneg_int` 并列。

    缺陷背景：`nonneg_int` 只校验 `v < 0`，**对上限零约束**——于是
    `self_review.py trend --days 99999999999` 在 `load_errors` 里执行
    `datetime.now(CST) - timedelta(days=99999999999)` 时抛 OverflowError，
    5 个命令（report / review / improvement-plan / guardrails / trend）**同时裸栈**：
    rc≠0、stdout 0 字节，违反「stdout 恒为带 ok 的 JSON」契约。
    且负数侧与正数侧本该同属「非法取值」，只挡一半是典型的「同一判据只修一半」。

    上限取 100 年而非更小：调用方写 `--days 99999`（27 万年）时，
    拒绝它是合理的；而 `--days 36500` 仍可用，等价于「不要时间窗口」。
    """
    v = nonneg_int(text)
    if v > MAX_WINDOW_DAYS:
        raise ValueError("不得大于 %d 天（约 100 年）；省略该参数即用默认值，"
                         "或用 0 表示零窗口" % MAX_WINDOW_DAYS)
    return v


class JsonArgumentParser(argparse.ArgumentParser):
    """用法错误也守「stdout 恒为带 `ok` 的合法 JSON」契约的参数解析器（v1.9.4）。

    为什么必须有（v1.9.4 修复；由下游分支 v1.6.6 的实测指出，并在本仓库复现）：
    本技能对调用方的**唯一**契约是「stdout 恒为一个带 `ok` 字段的合法 JSON」——
    但 argparse 的 `error()` 只往 stderr 打 usage、然后 `exit(2)`，**stdout 是 0 字节**。
    实测（本仓库）：`query --limit abc` → rc=2 + **stdout 0 字节**；
    `--top -1`（v1.9.3 起改走 argparse 校验）同样 0 字节。
    而**同一类问题的既有先例**（`--limit` 负数）走的却是
    `{"ok": false, "error": "--limit 不能为负数", "hint": ...}` ——
    **同一类问题两种出口**，按「读 stdout 的 JSON 判 `ok`」写逻辑的上层代理会直接解析失败，
    而它更常遇到的恰恰是「给了**错的**参数」而不是「完全没给参数」。

    修法：覆写 `error()` —— 同样 rc=2，但 stdout 给一个带 `ok:false` 的 JSON，
    把 argparse 的原因原文放进 `error` 字段。

    **子解析器自动继承**：argparse 的 `add_subparsers()` 默认 `parser_class = type(self)`，
    故**一处覆写、全部子命令生效**，不必在九个命令里各写一遍——
    这正是本仓库反复吃过的「只修一个入口 = 同一缺陷类复发」的规避方式。

    `--help` 不在此列：它是人类可读出口，仍走 argparse 原样 + rc 0（配反向锁）。
    """

    def error(self, message):
        print(json.dumps({
            "ok": False,
            "error_type": "usage_error",
            "error": message,
            "script": os.path.basename(sys.argv[0] or ""),
            "hint": "参数用法见 --help；stdout 保持 JSON 形态，是为了调用方能无条件解析结果。",
        }, ensure_ascii=False, indent=2))
        raise SystemExit(2)


def bare_invocation(parser):
    """裸调用（只敲了脚本名、没给子命令）的统一出口：stdout 给 JSON，rc=2（v1.9.4）。

    为什么不再 `print_help()`：那是**同一个契约的第二个破口**。
    实测：`error_logger.py` / `knowledge_base.py` / `self_review.py` / `auto_fix.py`
    裸调用时把 693~840 字节的**帮助文本**打到 stdout 且 **rc=0** ——
    调用方按 `ok` 判成败时既解析不出 JSON、又被告知「成功」。

    帮助文本仍打给**人**（走 stderr），故「敲错命令时能看到有什么可用」这条体验不丢；
    stdout 只留机器可读的那一份。
    """
    try:
        parser.print_help(file=sys.stderr)
    except Exception:
        pass                      # 帮助打不出来不该盖住真正的结论
    print(json.dumps({
        "ok": False,
        "error_type": "usage_error",
        "error": "未指定子命令",
        "script": os.path.basename(sys.argv[0] or ""),
        "hint": "子命令一览见 stderr 的帮助文本，或 `--help`；stdout 保持 JSON 形态。",
    }, ensure_ascii=False, indent=2))
    raise SystemExit(2)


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
    # v1.9.10：上一行的 `isinstance` 已排除非字符串，此处不必再 `or ""` ——
    # 留着它会让读者以为「这里可能还不是 str」，也会让
    # 「库字段裸做字符串操作」的结构扫描产生误报。
    n = name.strip()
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


def _strip_nt_prefix(path):
    """剥掉 Windows NT 扩展长度路径前缀（`\\\\?\\`），使同一路径的两种写法可比。

    v1.10.6 新增。Windows 上 `os.symlink` / `os.readlink` 往返会把目标记成
    `\\\\?\\C:\\Users\\...`，而 `ntpath` 把该形式与 `C:\\Users\\...` 视作**不同 mount**：
    `os.path.commonpath` 因此抛 `ValueError: paths are on mount '\\\\?\\C:', start on mount 'C:'`，
    越界判定随之失效——合法软链被误拒（安全侧，但功能不可用）。

    同时处理 UNC 的 `\\\\?\\UNC\\server\\share` → `\\\\server\\share`。

    非 Windows / 无前缀时**原样返回**，不改变任何既有行为。
    """
    if not isinstance(path, str) or not path.startswith("\\\\?\\"):
        return path
    _rest = path[4:]
    if _rest.startswith("UNC\\"):
        return "\\\\" + _rest[4:]
    return _rest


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
    try:
        rel = os.path.relpath(target_abs, root_real)
    except ValueError:
        # v1.10.6 修复（P1 · 安全闸门自己变成崩溃点）：**跨盘符**时 relpath 抛
        # "path is on mount 'D:', start on mount 'C:'"（Windows 特有；POSIX 上返回 ../../.. 不抛）。
        # 这**不是软链问题**，交由调用方 safe_create_dir_target 的 commonpath 分支拒绝
        # ——那里本来就为该场景备好了 except ValueError 与「无法判定路径归属」文案。
        # 旧实现让异常一路穿出本函数，于是那条 except **永远执行不到**（异常发生在它的 try 之前），
        # 直接违反本文件第 1526 行自己立的规矩：「安全闸门本身绝不能成为崩溃点」。
        # 触发路径真实存在：报错文本里的 FileNotFoundError 常带绝对路径，
        # 如 base=C:\\proj、parent=D:\\data\\out —— os.path.join 遇绝对路径会**丢弃前缀**，
        # target_abs 遂变成 D 盘路径，正是这条守卫该处理的形态。
        return ""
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
            # v1.10.6 修复（Windows 特有 · 合法软链被误拒）：
            # `os.symlink` 在 Windows 上把目标存成 **NT 扩展长度路径** `\\?\C:\...`，
            # 而 `ntpath` 把 `\\?\C:\...` 与 `C:\...` 视作**不同 mount** → 下一行的
            # `commonpath([new_base, root_real])` 直接抛 ValueError → 落进 except 分支
            # 报「路径非法」。实测：root 内、指向 root 内子目录的**合法**软链被判非法
            # （套件 `allows benign in-root symlink` 一直红，v1.10.4 起未修）。
            # 方向是**误拒**（安全侧，不会漏放越界链），但它让「--root 内建目录」在
            # Windows 上对含软链的路径彻底不可用。
            # 修法：比较前把 NT 前缀归一掉——两者本就是同一个路径的两种写法。
            _nb_cmp = _strip_nt_prefix(new_base)
            key = os.path.realpath(_nb_cmp)
            if key in seen:
                return f"符号链接环 {cand}"
            seen.add(key)
            try:
                if os.path.normcase(os.path.commonpath([_nb_cmp, root_real])) \
                        != os.path.normcase(root_real):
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
    # v1.10.6：与软链判据统一口径——比较前 normcase（Windows 路径大小写不敏感），
    # 否则一个指向 base 内部的软链（target 记成小写盘符，mklink / symlink 常见）
    # 会因大小写不同被误判「越出允许范围」。方向仍是「宁可误拒」，但不该误拒。
    try:
        if os.path.normcase(os.path.commonpath([target, root])) != os.path.normcase(root):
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
# pid 存活判据的生效宽限期（秒）：新近创建的锁不采信 pid 判据。
# 理由见 file_lock._break_if_stale —— 刚创建的 pid 可能尚未被系统登记，
# 或刚被回收给别的进程，此时误判会破坏互斥。仅当锁已存在足够久
# （真实并发下不可能仍是「有人正持锁」的状态）才允许用 pid 加速抢占。
RECENT_LOCK_GRACE_SECONDS = 30.0


def _lock_grace():
    """pid 存活判据的生效宽限期（秒）。可经 AER_LOCK_GRACE_SECONDS 覆盖。

    为什么必须可覆盖：timeout / stale 两个阈值本就可经环境变量调整，唯独这个新增
    的宽限期若写死 30s，测试就只能在「等 30 秒」与「完全测不到」之间二选一——
    而它恰恰是最需要被验证的判据（它决定「活进程持锁会不会被误抢占」）。
    不可配置的常量会让关键护栏沦为不可测代码；此处与 timeout/stale 保持同一口径。
    """
    return _env_float("AER_LOCK_GRACE_SECONDS", RECENT_LOCK_GRACE_SECONDS)


def _lock_path():
    """锁文件路径（每次现算，跟随当前 AER_DATA_DIR）。"""
    return os.path.join(data_dir(), LOCK_FILENAME)


def _env_float(name, default):
    """读取数值型环境变量；缺失或非法一律回落默认值（配置不得拖垮主流程）。

    合法范围是 v >= 0，不是 v > 0：`0` 是若干阈值（尤其宽限期）**有意义的取值**，
    意味着「立即生效、不设保护」。写成 `v if v > 0 else default` 会让设为 0 的请求
    静默回落成默认值——使用者以为关掉了宽限期，实际仍是 30 秒，
    而这类「配置被静默忽略」比直接报错更难排查。负数才是非法值。
    本缺陷由 16aa 反向证明暴露：AER_LOCK_GRACE_SECONDS=0 时时序与默认值一致。
    """
    try:
        v = float(os.environ.get(name, ""))
    except (TypeError, ValueError):
        return default
    return v if v >= 0 else default


# 进程内可重入深度：error_logger.resolve 内部会调用 knowledge_base.increment_outcome，
# 若锁不可重入，自己会把自己锁死（等自己的锁等到超时）。
# 只是引用计数还不够：release() 必须记住「这次调用是否真的持锁」，否则
#   · acquire 在 _try_create 抛 LockTimeout（权限被拒）时，__enter__ 未返回却已进入
#     with 语句——Python 仍会调用 __exit__ → release()。此时 self.path 还是 None，
#     os.remove(None) 抛 TypeError，把原始的 LockTimeout 掩盖成 TypeError；
#     更糟的是计数已被自减，外层持锁者的计数被永久破坏，锁再也无法归零释放。
#   · 任意未 acquire 的实例在计数 >0 时调用 release() 都会踩到同一处。
# 故每个实例用 held 记录自身是否真的持锁，release() 以 held 为准而非全局计数。
#
# ⚠️ 作用域前提（v1.0.0 显式声明）：此计数是**进程级全局**，不是线程局部。
# 本技能的全部并发模型是「多进程 + 文件锁」，代码库中不存在 threading / multiprocessing
# 用法（已全库扫描确认），故进程级全局在**当前**是正确的——它要表达的正是
# 「同一进程内、同一调用栈的重入」。
# 但若将来在同一进程内引入线程并发，第二个线程 acquire() 会看到本计数 >0，
# 从而**误判为同调用栈的重入并跳过创建锁文件**，两个线程于是同时「持有」锁。
# 因此：**引入线程并发之前，必须先把这里改成 threading.local()**
# （读写改用 getattr(_LOCK_DEPTH, "n", 0)），否则锁会静默失效、表现为偶发的数据丢失。
_LOCK_DEPTH = {"n": 0}

# v1.10.10 新增：**当前进程实际持有的锁文件路径**，由 file_lock.acquire/release 维护。
#
# 为什么需要这个状态：`touch_lock()` 的心跳原先调 `_lock_path()` **现算**路径，
# 而 `_lock_path()` 的 docstring 明写「每次现算，跟随当前 AER_DATA_DIR」——
# 于是「持锁期间 AER_DATA_DIR 发生变化」（嵌套调用、测试夹具、宿主切换数据目录）
# 时，心跳会去 utime 一个**别处**的路径：该文件不存在 → OSError → 返回 False，
# 而**真正持有的那把锁的 mtime 一点没动**。
# 后果是心跳彻底失效：长任务（大库 import / 慢盘）一旦超过 stale（默认 120s），
# 另一个进程的 `_break_if_stale` 就会把这把**活锁**当崩溃残留删掉
# → 两个进程同时进入写路径 → 覆盖写 → 记录/命中**静默丢失**（第一铁律）。
# 与 `_LOCK_DEPTH` 同样取进程级：本锁的语义是「进程内重入 + 跨进程互斥」，
# 不是「每线程一把」，故粒度一致才正确（将来引入线程并发时两处需一起改）。
_HELD_LOCK_PATH = {"path": None}


class LockTimeout(RuntimeError):
    """获取写锁超时。写路径宁可失败也不静默丢数据。"""


class file_lock:
    """仅依赖标准库的跨进程互斥锁（O_EXCL 原子创建 + 陈旧锁抢占 + 进程内可重入）。"""

    def __init__(self, timeout=None, stale=None):
        # 超时与陈旧阈值支持环境变量覆盖：默认 10s/120s 面向交互式使用，
        # 而 CI / 沙箱 / 压测需要更短的等待，不必为此改代码。
        #
        # v1.10.10 修复（构造期静默接受脏类型）：旧实现直接赋值，传字符串 `"30"`
        # 构造阶段毫无反应，直到 `acquire()` 里 `_time.time() + self.timeout` 才抛
        # `TypeError: unsupported operand type(s) for +: 'float' and 'str'` ——
        # 错误点离成因很远（调用方以为参数没问题）。实测我自己的探针第一次就把
        # 路径当 timeout 传了进来，白排查一轮。
        # 改为在**构造点**归一为 float 并校验非负；`None` 仍走环境变量/默认值。
        def _num(v, default, name):
            if v is None:
                return default
            try:
                f = float(v)
            except (TypeError, ValueError):
                raise ValueError("%s 必须是数值，实际收到 %r" % (name, v))
            if f != f or f < 0:          # NaN 或负数
                raise ValueError("%s 必须是非负数，实际收到 %r" % (name, v))
            return f

        self.timeout = _num(timeout,
                            _env_float("AER_LOCK_TIMEOUT_SECONDS", LOCK_TIMEOUT_SECONDS),
                            "timeout")
        self.stale = _num(stale,
                          _env_float("AER_LOCK_STALE_SECONDS", LOCK_STALE_SECONDS),
                          "stale")
        self.path = None
        self.held = False     # 本实例是否真的持锁：release 的唯一依据

    def _try_create(self):
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            return False
        except PermissionError:
            return self._create_denied()
        except OSError:
            # 其余 OS 错误（如杀毒软件瞬时占用）可能是暂时的，保留重试直到超时
            return False
        # v1.10.8 修复（并发 · 孤儿锁导致全目录阻塞 120 秒）：
        # 缺陷背景：`os.open(O_CREAT|O_EXCL)` 成功即**已改变文件系统状态**（锁文件已建），
        # 随后 `os.write` 若抛 OSError（磁盘满 / 卷掉线 / 配额耗尽），异常一路穿出
        # `_try_create` → `acquire()` → `__enter__` → with 体 → `__exit__` → `release()`。
        # 而 `release()` 开头 `if not self.held: return` —— `self.held` 从未置 True
        # （只在成功路径设置），`_LOCK_DEPTH` 也还是 0。
        # 结果：**锁文件躺在盘上，没有任何进程负责它**。
        # 后果：后续每次写都在 acquire 的等待循环里空转满 timeout（默认 10s）抛 LockTimeout；
        # `_break_if_stale` 要等 age > 120s 才能抢。更糟的是此时锁文件**内容为空**，
        # `_read_lock_pid` 返回 None → pid 加速路径根本不走，只能死等满 120 秒。
        # 而用户在超时文案里看到的是「另一个进程正在写入」——那个进程早已不存在，
        # 正是本文件多处努力想消灭的那种体验。
        # 修法：写失败即**撤销创建**（谁创建谁负责回收），并把真实异常抛出去。
        try:
            os.write(fd, f"{os.getpid()} {_time.time()}\n".encode("utf-8"))
        except OSError:
            try:
                os.close(fd)
            except OSError:
                pass
            try:
                os.remove(self.path)  # 撤销：绝不能留下无人负责的锁
            except OSError:
                pass
            raise
        finally:
            # os.close 本身在极端情况也会抛；此处不得让它掩盖上面 os.write 的真实异常。
            try:
                os.close(fd)
            except OSError:
                pass
        return True

    def _create_denied(self):
        """把「创建锁被权限拒绝」分成**永久**与**瞬态**两类，只有永久性才立刻失败。

        缺陷背景（v1.9.1 修复；由下游分支 v1.6.8 的实测指出，并在本仓库复现）：
        旧实现把这一异常**无条件**判成致命 LockTimeout。而 Windows 上「独占创建被拒」
        并不等于「目录不可写」——锁名正被别的进程持有、或刚被删除处于删除过渡态时，
        报的同样是权限拒绝。此时正确的动作是**回等待循环重试**，不是判死刑。
        实测（探针 `_non_release/_probe_qoder_lock.py` 探针 3）：注入一次瞬态拒绝后
        旧实现 `elapsed=0.00s` 直接抛 LockTimeout —— **一次瞬态拒绝 = 丢一条记录**，
        与第一铁律「记录优先」正面冲突。下游分支的现场取证：16 并发 80 轮丢 3/1280，
        且撞到的权限拒绝 **3/3 全是瞬态**（报错那一瞬 `os.path.exists()` 反而是 False，
        即锁名正处于删除过渡态；2ms 后重试即得 FileExistsError——锁确实被别人持有）。

        两类**永久**形态仍须立刻失败，绝不退化成干等满超时：
          · 锁路径被一个**目录**占着——Windows 对目录做独占创建报的是权限拒绝，
            而不是 FileExistsError（与下游分支同一实测结论）；
          · 数据目录**真的**不可写——用一次真实探测判定，见 `_dir_accepts_new_file`。
        本方法不改动等待/陈旧/宽限三条判据，只是不再把「一次瞬态拒绝」判成死刑。
        """
        if os.path.isdir(self.path):
            raise LockTimeout(
                f"写锁路径被一个目录占用：{self.path}。"
                "该位置不是本技能留下的锁文件，请先确认它的来历再处理；"
                "也可用 AER_DATA_DIR 换一个数据目录。切勿绕过锁直接读写数据文件。"
            )
        if not _dir_accepts_new_file(os.path.dirname(self.path)):
            # 写不了就是写不了：再等满 10s 也不会变好，立刻失败并把原因说清楚
            # （首次实战即踩到——运行环境禁止写入数据目录时，旧实现只会干等到超时）
            raise LockTimeout(
                f"无法创建写锁文件（权限被拒）：{self.path}。"
                "请检查数据目录是否可写，或用 AER_DATA_DIR 指定一个有写权限的位置；"
                "不要绕过锁直接读写数据文件。"
            )
        return False    # 目录可写 ⇒ 这不是权限问题，回到等待循环重试

    def _break_if_stale(self):
        """清除崩溃进程遗留的锁文件；未超时的锁一律不动。

        两条判据取「或」，任一成立即可抢占：
          1. 年龄 > stale（默认 120s）：兜底判据，不依赖任何平台 API，永远有效。
          2. 持有者进程已不存在：**加速判据**（v1.9.18 新增）。
             缺陷背景：旧实现只看 mtime，于是崩溃进程遗留的锁会**阻塞全部写入整整 120 秒**。
             实测：审计过程中一次被中断的写入留下锁文件，随后每次写操作都要等满
             timeout(10s) 后抛 LockTimeout，连续 3 次重试全部失败——用户看到的是
             「技能突然不能用了」，而真实原因是一个早已不存在的进程。
             pid 早就写在锁文件里（原只用于报错文案），现在把它用起来。
             能立判死者立即放行，是「静默阻塞」与「可恢复」的分界。

        判据 2 的安全性（为什么不引入竞态）：
          · pid 是新近创建的（年龄 <= RECENT_LOCK_GRACE_SECONDS）时**不采信** pid 判据——
            此刻 pid 可能尚未被系统登记，或刚被回收给另一个进程，误判会破坏互斥。
          · 仅当「pid 查不到」与「年龄超过宽限期」同时成立才抢占，把误判窗口压到
            「锁文件已存在 30 秒以上、却查不到持有者」——这在真实并发下不可能出现。
          · 任何不确定性（读不到 pid、查询失败、pid 自指）一律回落到判据 1，
            即宁可不抢占也不误抢占：正确性优先于速度。

        注意 mtime 与 pid 的关系：本进程 pid 复用不会让活进程被误杀——
        若持有者真的还活着，其 pid 一定查得到（除非权限受限，此时保守返回「存活」）。
        """
        age = _lock_age(self.path)
        if age is None:
            return
        if age > self.stale:
            try:
                os.remove(self.path)
            except OSError:
                pass
            return
        # 加速路径：年龄已过宽限期，且持有者进程确实不存在 → 立即抢占
        if age <= _lock_grace():
            return
        pid = _read_lock_pid(self.path)
        if pid is None or pid == os.getpid():
            return
        if not _pid_alive(pid):
            try:
                os.remove(self.path)
            except OSError:
                pass

    def acquire(self):
        if _LOCK_DEPTH["n"] > 0:      # 进程内重入：计数即可，无需重新抢占
            _LOCK_DEPTH["n"] += 1
            self.held = True
            # 重入时本实例没有自己的 path，指向当前实际持有者，便于释放阶段比对
            self.path = self.path or _lock_path()
            # v1.10.10：重入**不得覆盖**已记录的实际持锁路径（外层才是真持锁者）
            if not _HELD_LOCK_PATH["path"]:
                _HELD_LOCK_PATH["path"] = self.path
            return True
        ensure_dir()
        self.path = _lock_path()
        deadline = _time.time() + self.timeout
        while True:
            if self._try_create():
                _LOCK_DEPTH["n"] = 1
                self.held = True
                _HELD_LOCK_PATH["path"] = self.path   # v1.10.10：记住真正持有的那把
                return True
            self._break_if_stale()
            if _time.time() >= deadline:
                raise LockTimeout(_timeout_message(self.path, self.timeout, self.stale))
            _time.sleep(0.02)

    def release(self):
        """释放本实例持有的锁。

        以 self.held 为准，而不是全局计数——计数只回答「有没有人持锁」，
        回答不了「这个实例是否有权释放」。未持锁的实例调用本方法一律安全空操作：
        · acquire 抛异常后 __exit__ 仍会调用本方法，此时绝不能因 self.path 为 None 而崩溃，
          也不能去自减别人的计数（那会让外层持锁者永远无法释放）。
        """
        if not self.held:
            return
        self.held = False
        _LOCK_DEPTH["n"] = max(_LOCK_DEPTH["n"] - 1, 0)
        if _LOCK_DEPTH["n"] == 0 and self.path:
            _release_lock_file(self.path)
            # v1.10.10：最后一把锁释放后才清空「实际持有路径」——
            # 顺序刻意如此：先释放文件，再清状态；反过来的话中途异常会让状态说
            # 「已无锁」而文件还在（虽不影响正确性，但会让 touch_lock 的判据失真）。
            _HELD_LOCK_PATH["path"] = None

    def touch(self):
        """刷新**本实例持有的那把锁**的 mtime（心跳）。未持锁时返回 False。"""
        if not self.held or not self.path:
            return False
        try:
            os.utime(self.path, None)
            return True
        except OSError:
            return False

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, exc_type, exc, tb):
        self.release()
        return False


def _release_lock_file(path, attempts=5, pause=0.02):
    """删除锁文件：先确认它确实是本进程那一份，删不掉时**短暂重试**（v1.9.1 修复）。

    缺陷背景（本仓库已复现，见 `_non_release/_probe_qoder_lock.py` 探针 1）：
    旧实现是一句 `except OSError: pass`，而 Windows 上只要**另一个进程正持有该文件的
    读句柄**，`os.remove` 就会因共享冲突失败（实测 `errno=13`）。那个句柄只活几微秒
    ——本技能的诊断路径 `_read_lock_pid` / `_read_lock_owner` 就会开它——于是
    **一次正常写入就能留下孤儿锁**：本进程已自认为放锁，锁文件却还在盘上，
    后续写入要一直等到宽限期（30s）/ 陈旧阈值（120s）才被抢占，表现为
    「技能突然不能用了」。探针实测：`AFTER_RELEASE exists=True`。

    两条各自独立、都经实测的理由：
      1) **删不掉要重试**。时间上界 `(attempts-1) × pause` = 80ms，且**只在删除失败时**
         才发生，正常释放（首次即成功）零额外开销。
      2) **只删自己那一份**。锁也可能在本进程持握期间被他人按判据抢占（例如本进程在
         一次超长写入后被当成死锁持有者），此时路径上已是**别人的新锁**，无条件删除
         等于把别人的互斥拆掉。故除非 pid 读不出来（保守照删，维持既有行为），
         只要 pid 不是本进程就不动它。

    **为什么预算取 80ms 而不是更小**：真实碰撞窗口是「他人 `with open(...)` 读锁文件的
    那几微秒」，80ms 已是约四个数量级的余量；而**放弃**的代价是孤儿锁——后续写入要等到
    30s 宽限期才恢复。两害相权，宁可让**极少数**释放多等几十毫秒，也不要留下一个
    让整个数据目录写不进去的孤儿。实测（`_non_release/_verify_lock_fix.py` 判据 A）：
    40ms 的持有窗口下，50ms 预算会失败、80ms 预算稳定成功。

    返回是否删除成功；失败时往 **stderr** 留一行提示——「静默丢锁」与「静默丢记录」
    同属最难查的一类失败，而 stdout 的 JSON 契约不受影响。
    """
    for i in range(max(1, attempts)):
        pid = _read_lock_pid(path)
        if pid is not None and pid != os.getpid():
            return False            # 已是别人的锁：绝不代删
        try:
            os.remove(path)
        except FileNotFoundError:
            return True
        except OSError:
            if i + 1 < attempts:
                _time.sleep(pause)
                continue
            sys.stderr.write("[aer] 写锁文件删除失败，将由宽限期/陈旧判据自动回收：%s\n" % path)
            return False
        return True
    return False


def _dir_accepts_new_file(dirname, attempts=3, pause=0.005):
    """用一次真实的独占创建，判断目录**此刻**到底能不能新建文件。

    为什么不能把「创建锁被拒」直接当成「目录不可写」：锁名正被别的进程持有或刚刚
    被删除时，Windows 的独占创建也会报权限拒绝（下游分支实测 16 并发 80 轮里
    3/3 次都是这种瞬态），那是**锁的竞态**，不是目录的权限问题。改用一个只有本进程
    会碰到的唯一文件名做探测，就排除了与别人锁的冲突；探测成功 ⇒ 目录可写
    ⇒ 那条 PermissionError 属于瞬态，交回等待循环重试，**记录不该因此丢掉**。

    探测自身要重试几次：它同样可能撞上同一类瞬态拒绝。整个探测压在毫秒级
    （默认 3 次 × 5ms），所以「目录真的不可写」仍然是**立刻**失败——该快速失败路径
    来自首次实战教训（运行环境禁止写数据目录时不该干等 10s），不能被「再加几层重试」
    稀释成等满超时。
    """
    for i in range(max(1, attempts)):
        probe = os.path.join(dirname, "%s.probe-%d-%d"
                             % (LOCK_FILENAME, os.getpid(), _time.time_ns() + i))
        try:
            fd = os.open(probe, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:      # 唯一名撞上了自己的上一轮，极不可能；当作可写
            return True
        except OSError:
            if i + 1 < attempts:
                _time.sleep(pause)
                continue
            return False
        else:
            os.close(fd)
            try:
                os.remove(probe)
            except OSError:
                # 删不掉时**点名**，不用 pass 假装收尾完成：旧写法会让数据目录里按次
                # 长出 `.aer.lock.probe-PID-NS` —— 它叫起来像锁残留，后来者会照着
                # 「锁没释放」去查，而真正的原因只是这一次删除撞上了占用。
                # 探测本身已经成功（目录可写 ⇒ 返回 True），故不改判定，只把孤儿报出来。
                sys.stderr.write(
                    "[aer] 写锁探测文件删除失败，已留下孤儿（可手工删除）：%s\n"
                    % os.path.basename(probe))
            return True
    return False


def _lock_age(path):
    """锁文件的存活秒数（以文件系统 mtime 为准）；读不到返回 None。"""
    try:
        return max(_time.time() - os.path.getmtime(path), 0.0)
    except OSError:
        return None


def _read_lock_pid(path):
    """读出锁文件中记录的持有者 pid；读不到或格式非法返回 None。

    锁文件格式为 "<pid> <创建时刻>\\n"（见 _try_create）。只取第一段并强转 int，
    任何异常都返回 None —— 调用方据此回落到「只看年龄」的保守路径。
    """
    try:
        # 与 `_read_lock_owner` 用**同一读法**（errors="replace"）。
        # 缺陷背景（v1.7.3 修复）：本函数原为 encoding="utf-8" 且只 `except OSError`，
        # 而 UnicodeDecodeError 继承自 **ValueError 而非 OSError**，会穿透逃逸 ——
        # 一个含非 UTF-8 字节的锁文件就能让 acquire() 抛栈，而不是走「读不到 pid →
        # 回落到只看年龄」的保守路径。同文件的 _read_lock_owner 早已用 errors="replace"，
        # 两处口径不一致（同一件事、两种写法）。
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            raw = f.read().strip()
    except OSError:
        return None
    if not raw:
        return None
    try:
        return int(raw.split()[0])
    except (ValueError, IndexError):
        return None


def _pid_alive(pid):
    """判定进程是否仍存活；无法判定时返回 True（保守假设存活，宁可不抢占）。

    为什么需要它（v1.9.18）：锁的陈旧判定此前只看 mtime，崩溃进程遗留的锁会阻塞
    全部写入整整 120 秒——审计过程中实测到「连续多次写操作全部 10s 超时」，
    而持有者进程早已不存在。pid 本就写在锁文件里，只是从未被用于存活判定。

    平台差异（实测得出，务必按此实现）：
      · POSIX：os.kill(pid, 0) 对不存在的进程抛 ProcessLookupError（ESRCH）；
        对存在但无权访问的进程抛 PermissionError（EACCES）→ 应判为**存活**。
      · Windows（本技能的主战场，实测 errno 如下）：
          不存在的 pid   → OSError EINVAL(22)   ← 不是 ProcessLookupError！
          受保护的系统 pid → OSError EACCES(13)  → 存活
          存在的普通进程  → 无异常
        因此**不能**只看 ProcessLookupError：在 Windows 上那样会把死进程判成活的，
        加速判据永远不生效（这正是本函数第一版的实际失效原因，已实测复现）。

    结论：把 EINVAL 与 ProcessLookupError 一并视为「不存在」，其余 OSError 视为「存活」。
    EINVAL 在 POSIX 语义下确实可能表示「信号非法」，但此处 signal 恒为 0（合法），
    故 EINVAL 只可能来自「pid 不存在」这一种平台解释。
    """
    if pid <= 0:
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError as e:
        # Windows：不存在的 pid 报 EINVAL；POSIX：不存在报 ESRCH(已由上面捕获)
        if getattr(e, "errno", None) == errno.EINVAL:
            return False
        # EACCES / EPERM：进程存在但无权限访问 → 存活（保守）
        return True
    except Exception:
        return True
    return True


def _read_lock_owner(path):
    """读出锁文件里的持有者 pid，返回 (pid, age_seconds)；读不到则为 None。

    年龄必须与 _break_if_stale 用同一把尺子（mtime），否则会出现
    「显示已存活 300 秒却判定未超时」的自相矛盾，让人以为机制坏了。

    v1.0.0 P2 修复：原为 `open(...).read()` 裸调用，句柄的关闭依赖 CPython 的
    引用计数即时回收。在 CPython 下实测无泄漏（500 次调用仅 3 个对象存活），
    但换 PyPy 等非引用计数实现、或 `read()` 抛异常时，句柄会真泄漏——
    而本函数的调用点正是**拿不到锁的超时路径**，反复超时可能反复泄漏句柄。
    改用 with 显式作用域，代价为零。
    """
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as _f:
            raw = _f.read().split()
    except OSError:
        raw = []
    pid = raw[0] if raw else None
    return pid, _lock_age(path)


def _timeout_message(path, timeout, stale):
    """超时文案必须能回答三个问题：谁拿着锁？还要等多久？我该做什么？

    首次实战的教训：只写「可能有另一个进程正在写入」，使用者无法区分
    「确实有活进程在写」与「上一次被中断留下的孤儿锁」，只能干等或盲目删锁。

    v1.9.18 补充：引入 pid 存活判据后，文案必须反映**两条**自愈路径，
    否则会出现「明明进程已死却说没有机制能救它」的误导：
      · 持有者已死但锁未过宽限期（RECENT_LOCK_GRACE_SECONDS）→ 说明还差几秒可自愈；
      · 持有者存活 → 说明只能等对方释放，不要删锁。
    """
    pid, age = _read_lock_owner(path)
    # ⚠️ age 可能是 None（`_lock_age` 在 getmtime 失败时返回 None），而 `f"{None:.0f}"`
    # 抛 **TypeError**（v1.9.2 修复）。这不是理论问题：本函数在**超时路径**上被调用，
    # 而 `_read_lock_owner` 先读文件、再 stat 文件——两者之间锁文件可能被另一个进程
    # 抢占删除，于是 pid 读到了、age 却是 None。实测复现。
    # 后果尤其恶劣：调用点是 `raise LockTimeout(_timeout_message(...))`，异常在**构造参数**
    # 里就被求值 → 抛出的**不是 LockTimeout 而是 TypeError** → 主入口的
    # `except LockTimeout` 接不住 → 结构化 JSON 降级成裸栈，
    # 「拿不到锁时显式报错」这条契约被打破。
    age_txt = ("%.0fs" % age) if age is not None else "未知"
    who = f"持有者 pid={pid}，已存活 {age_txt}" if pid else "无法读取持有者信息"
    try:
        holder_pid = int(pid) if pid else None
    except (TypeError, ValueError):
        holder_pid = None
    holder_dead = holder_pid is not None and not _pid_alive(holder_pid)

    if holder_dead:
        # 已确认持有者不存在：给出「还需等多久即可自动抢占」而不是「等 120 秒」
        grace = _lock_grace()
        remain = max(grace - (age or 0), 0)
        if remain > 0:
            hint = (f"持有者进程 {holder_pid} 已不存在，但锁文件创建不足 "
                    f"{grace:.0f}s（防 pid 复用），"
                    f"约 {remain:.0f}s 后会被自动抢占；无需手动删锁。")
        else:
            hint = "持有者进程已不存在，下次尝试会自动抢占；无需手动删锁。"
        return (f"获取写锁超时（>{timeout}s）：{path}（{who}）。{hint}"
                "切勿绕过锁直接读写数据文件。")

    wait = max(stale - (age or 0), 0)
    return (
        f"获取写锁超时（>{timeout}s）：{path}（{who}）。"
        f"未超过 {stale:.0f}s 陈旧阈值，不会自动抢占——"
        f"若持有者是仍在运行的进程请稍后重试；若是被中断的残留锁，约 {wait:.0f}s 后会自动失效。"
        "切勿绕过锁直接读写数据文件。"
    )


def touch_lock():
    """刷新**本进程当前持有**的写锁的 mtime（心跳），返回是否刷新成功。

    为什么需要（H-1）：`_break_if_stale` 的陈旧判据只看 mtime 年龄。若一次写入真的
    耗时超过 stale 阈值（大知识库的 load→modify→save、慢盘、重试循环叠加），
    另一个进程会把这把**活锁**当成「崩溃残留」删掉，于是两个进程同时进入写路径。
    互斥失效的后果正是本文件开头最忌讳的场景：覆盖写导致记录/命中静默丢失。
    持锁方在长任务中周期性调用本函数，即可让活锁的 mtime 始终年轻。

    为什么是模块级函数而不是 file_lock 的方法：调用点（consult / import）处在
    `@locked` 装饰器内部，拿不到 file_lock 实例；而「本进程是否持锁」这个事实本身就
    记录在 `_LOCK_DEPTH` 里，无需实例。

    为什么不用后台线程自动心跳：`_LOCK_DEPTH` 是**进程级全局**而非 thread-local
    （见其上方 ⚠️ 的说明），引入线程会让锁的互斥语义静默失效——为了修并发缺陷而引入
    新的并发缺陷，是最得不偿失的交换。显式调用虽然要求调用方配合，但语义是可读的。

    以 `_LOCK_DEPTH` 为准：未持锁时是安全的空操作，绝不创建文件、绝不刷新他人的锁
    （与 release 同一原则——不能凭「有人持锁」就动这把锁）。
    """
    if _LOCK_DEPTH["n"] <= 0:
        return False
    # v1.10.10 修复（心跳刷错对象 → 互斥静默失效）：
    # 必须刷**实际持有的那把锁**，不能 `_lock_path()` 现算。
    # 实测：持锁后把 AER_DATA_DIR 指向另一个目录，旧实现返回 False 且
    # **原锁 mtime 完全没动** —— 长任务一旦超过 stale 就会被别的进程当残留抢走。
    # 路径缺失时**不猜**：宁可返回 False 让调用方看见失败，
    # 也不要再刷一个「看起来像」的路径（这正是本 bug 的成因）。
    _p = _HELD_LOCK_PATH["path"]
    if not _p:
        return False
    try:
        os.utime(_p, None)
        return True
    except OSError:
        return False


def locked(fn):
    """命令级写锁装饰器：被包住的命令要么串行完成，要么显式超时报错。

    只读命令无需加（atomic_write_json 用 os.replace，读侧永远看到完整快照）。
    """
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with file_lock():
            return fn(*args, **kwargs)
    return wrapper
