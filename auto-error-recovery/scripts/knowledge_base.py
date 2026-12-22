#!/usr/bin/env python3
"""
修复经验知识库（auto-error-recovery 1.11.3 · knowledge_base 模块）- 支持去重、命中率排序、
过时标记和定期维护。

注：本文件 docstring 曾以 v0.3.0 标注，那是该模块最近一次功能变更的小版本；
包版本以本文件首行的 `auto-error-recovery <版本>` 标注为准，历史小版本演进见 CHANGELOG.md。

新增（v0.3.0，合并自豆包版）：
  - export / import：JSON/CSV 导出导入（merge 合并去重 / replace 替换）
  - top --sort success_rate：按修复成功率排序
  - increment_outcome：resolve 关联 kb 条目后更新成功/失败计数
用法:
  python knowledge_base.py add --pattern "<p>" --fix "<f>" --error-type <t> [--tags <tags>] [--force]
  python knowledge_base.py query --message "<msg>" [--top <n>] [--min-score <float>]
  python knowledge_base.py list [--error-type <t>] [--sort hits|date]
  python knowledge_base.py top [--n <N>] [--error-type <t>] [--sort hits|success_rate]
  python knowledge_base.py preflight [--n <N>] [--keywords <k>] [--task-type <t>] [--min-score <f>] [--no-record]  # 任务前预检
  python knowledge_base.py mark-stale --id <kb_id> --reason "<原因>"
  python knowledge_base.py prune [--min-hits <n>] [--dry-run]
  python knowledge_base.py stats
  python knowledge_base.py export --format json|csv --out <path>
  python knowledge_base.py import --file <path> --mode merge|replace
"""
import csv
import hashlib
import json
import os
import re
import sys
from datetime import datetime

from common import (
    JsonArgumentParser,   # 用法错误也守 JSON 契约（v1.9.4）
    bare_invocation,      # 裸调用的统一出口（v1.9.4）
    FILE_TEXT_ENCODING,   # 读数据文件的统一编码（v1.10.1 · A-2：剥 BOM）
    now_iso, CST, ts_sort_key, ERROR_TYPES, kb_path,
                    atomic_write_json, stale_verdict, locked, LockTimeout,
                    backup_corrupt, age_in_days, touch_lock, tokenize,
                    nonneg_int,   # argparse type= 校验器（v1.9.3）
                    success_rate,  # 成功率单一出口（v1.9.8：全库三处实现收敛）
                    tokenize_for_match,  # 匹配用（叠加同义词）；tokenize 供指纹/去重
                    _tokenize_cached,  # 分词单一出口；_tokenize_cached 供自检断言读 cache_info
                    # 有损解码点名（v1.8.0 · 口径集中第 12 项）
                    count_lossy_kb_entries, lossy_entries_note, lossy_import_note,
                    REPLACEMENT_CHAR,
                    sanitize_unencodable, unencodable_note)   # 写出消毒（v1.8.1）
# 知识库路径走 common.kb_path()（函数式，不固化）

# 过期判定阈值集中到 common.py（此处不再重复定义 90，避免第二真相）

# 软时间衰减半衰期（天）：与硬 stale 标记形成软硬两层。
# 经验随年龄按半衰期衰减，老但高频的条目不会永远霸榜（借鉴豆包 preflight 的 decay_weight）。
DECAY_HALF_LIFE_DAYS = 90


# save_kb 已改走 common.atomic_write_json（内含 ensure_dir），本地 ensure_dir 不再需要。


def _normalize_entries(entries):
    """补齐条目必需字段（内存规范化，不写回磁盘）。

    为什么必须存在：`import --mode replace` 会把外部 JSON **原样**写进 entries，
    而下游有 30 余处以 `e["id"]` / `entry["pattern"]` 这类硬下标取值。
    实测两种崩溃（且 import 自身返回 ok:true，属于「成功导入、随即不可用」）：
      导入缺 id 的条目    → query 抛 KeyError: 'id'      → 检索全线失效
      导入缺 pattern 的条目 → add 抛 KeyError: 'pattern'  → 知识库无法再写入
    在 load 的唯一出口一次性补齐，下游命令就不必各自写防御，也不会漏写某处。

    刻意只做内存规范化、**不写回磁盘**：load_kb 被只读路径高频调用，
    写回会产生预期外的副作用；真正的修复由写路径（cmd_import / add）落成正式值。
    """
    safe = []
    for raw in (entries or []):
        if not isinstance(raw, dict):
            continue  # 非对象条目无法参与任何匹配，丢弃而非让整个知识库崩溃
        e = dict(raw)
        eid = str(e.get("id") or "").strip()
        # v1.10.9 修复（id 随重排漂移 → resolve 回填指向**错误条目**）：
        # 旧实现 `f"kb_orphan_{n:04d}"` 的 n 是**列表位置**，于是同一份数据只要被重排
        # （手工编辑 / 跨机器合并 / 任何重新排序），AAA 与 BBB 的 id 就会互换。
        # 而 `resolve --kb-id` 与 `mark-stale` 都按 id 定位 → 命中的是**另一条经验**。
        # 改为**内容派生**：用 pattern+fix 的短哈希，id 与顺序无关。
        # 向后兼容（重要）：磁盘上已存在的 `kb_orphan_0001` 走的是上面的 `eid` 分支
        # （非空即原样保留），**不会被改名**；只有真正缺 id 的条目才用新方案。
        # 故这是**一次性**的编号变化，不会让任何历史 kb_id 引用失效。
        if not eid:
            _basis = ("%s\x00%s" % (e.get("pattern"), e.get("fix"))).encode("utf-8", "replace")
            e["id"] = "kb_orphan_%08x" % (int(hashlib.sha256(_basis).hexdigest()[:8], 16) & 0xFFFFFFFF)
        else:
            e["id"] = eid
        if not isinstance(e.get("pattern"), str):
            e["pattern"] = str(e.get("pattern") or "")
        if not isinstance(e.get("fix"), str):
            e["fix"] = str(e.get("fix") or "")
        tags = e.get("tags")
        # 元素一律摊平成字符串：score_match 会对每个 tag 调 tag.lower()，而 tags 来自
        # 人工编辑 / 第三方导入，写成 [1, 2] 或 [{"k": "v"}] 是可能的。
        # 那时崩溃点在 matcher 里，数据却在别处写入——典型的「错误处理时自己也崩」。
        # 与 import 的 _norm_entry 保持同一口径（那边同样是 str(t)）。
        e["tags"] = [str(t) for t in tags] if isinstance(tags, list) else []
        # error_type 只做「结构性兜底」，不改写语义值：
        # 缺失或非字符串时才落 other（防下游 e["error_type"] 硬下标 KeyError）；
        # 已有的一律原样保留——即便它不在受控枚举内。
        # 因为 preflight --task-type 正是按 error_type 做定向检索，用户自定义的
        # 分类（如 network）在这里被强制归成 other 会让分类信息静默丢失、过滤失效。
        # 新增条目的合法性由 add 的 choices=ERROR_TYPES 保证，无需在此二次收紧。
        et = e.get("error_type")
        e["error_type"] = et if isinstance(et, str) and et else "other"
        # 缺 status 的条目原本参与匹配（视为 active），规范化后保持同一语义
        if e.get("status") not in ("active", "stale"):
            e["status"] = "active"
        for k in ("hit_count", "success_count", "fail_count"):
            try:
                v = int(e.get(k) or 0)
            except (TypeError, ValueError):
                v = 0
            e[k] = max(v, 0)
        safe.append(e)
    return safe


def load_kb():
    if not os.path.exists(kb_path()):
        return {"entries": [], "version": 2, "last_maintained": ""}
    try:
        # 二进制读 + 容错解码（errors="replace"）：库文件可能被非 UTF-8 编辑器保存过
        # （中文 Windows 上 GBK 极常见），或写入被中断留下半个多字节序列。
        # 文本模式下一出现非法字节就抛 UnicodeDecodeError —— 它继承自 **ValueError
        # 而非 OSError**，会穿透下面的 `except (JSONDecodeError, OSError)`，于是
        # add / query / list / top / preflight / prune / stats / export / import
        # **全部命令**崩溃（实测：往 knowledge_base.json 追加一个 GBK 字节即可复现）。
        # 这与 common.read_records 对 errors.jsonl 的处理属**同一缺陷类**
        # （那一处 v1.7.2 已修，此处漏网）。
        # 容错解码保留可读内容；若 JSON 结构本身被破坏，仍会走下面的 backup_corrupt 分支。
        with open(kb_path(), "rb") as f:
            kb = json.loads(f.read().decode(FILE_TEXT_ENCODING, errors="replace"))
    except (json.JSONDecodeError, OSError):
        # 文件损坏时先留证再返回空库：不留就被下一次写入静默覆盖，
        # 损坏原因再无从追查。留证统一走 common.backup_corrupt 单一出口。
        backup_corrupt(kb_path())
        return {"entries": [], "version": 2, "last_maintained": ""}
    if not isinstance(kb, dict):
        # 顶层不是对象（第三方导出的**裸条目列表**、或标量 / 字符串）。
        # 旧实现接着就执行 `kb["version"] = 2`：列表报 TypeError、字符串报
        # TypeError("does not support item assignment")——崩在「读库」这一步，
        # 于是 add / query / stats / preflight 无一幸免，整个知识库瞬间不可用，
        # 而知识库不可用在闭环里等于「经验全部失忆」。与文件损坏同策略：留证 + 空库。
        # （注意：裸列表本身是 import 支持的形态，但那是**导入文件**格式，不是库文件格式。）
        backup_corrupt(kb_path())
        return {"entries": [], "version": 2, "last_maintained": ""}
    if "version" not in kb:
        kb["version"] = 2
    if "last_maintained" not in kb:
        kb["last_maintained"] = ""
    if "entries" not in kb:
        kb["entries"] = []
    # v1.10.6 修复（P1）：`entries` 必须是**列表**。此前只校验「键存在」，
    # 于是 `{"version":2,"entries":5}` 进 `_normalize_entries` 的 `for raw in (entries or [])`
    # ——`5 or []` 就是 5（truthy），对 int 迭代直接 TypeError:
    # 'int' object is not iterable。实测该形态下 stats/list/query/add **四个命令全崩**
    # （rc=1、stdout 0 字节），整个知识库不可用 —— 而闭环里「知识库不可用」等于经验全失忆。
    # 与「顶层不是 dict」「文件损坏」同策略：留证 + 空库，不崩、不静默改写。
    if not isinstance(kb["entries"], (list, tuple)):
        backup_corrupt(kb_path())
        return {"entries": [], "version": 2, "last_maintained": ""}
    kb["entries"] = _normalize_entries(kb["entries"])
    return kb


def save_kb(kb):
    kb["last_maintained"] = now_iso()
    # 走 common.atomic_write_json（先写 .tmp 再 os.replace），与 error_logger 的写入策略一致
    atomic_write_json(kb_path(), kb)


def next_id(kb):
    """生成下一个不冲突的条目 id。

    不能再用 `kb_{len(entries)+1}`：一旦 ids 出现空洞（import merge 导入过 kb_0003/kb_0004
    而实际只有 3 条时就会发生），len+1 会撞上已存在的 id，产生两条同名条目——
    之后 mark-stale / prune / resolve --kb-id 只会命中遍历到的第一条，静默改错对象。
    """
    max_n = 0
    for e in kb.get("entries", []):
        m = re.match(r"kb_(\d+)$", str(e.get("id", "")))
        if m:
            max_n = max(max_n, int(m.group(1)))
    return f"kb_{max(max_n, len(kb.get('entries', []))) + 1:04d}"


# 分词已收敛到 common.tokenize（v1.1.0 · 口径集中第 10 项）。
# 此前本文件与 error_logger 各持一份实现，且已出现实质差异（缓存只加在本处、
# None 守卫只加在 error_logger），属「同一语义两处独立实现、然后各自漂移」的缺陷类。
# 现统一引用单一出口；本文件不再定义分词逻辑。
# `_tokenize_cached` 由 common 重新导出，供自检断言读取 cache_info（见 test/run_all.py 20i）。


def score_match(error_msg, pattern, tags=None):
    """错误信息与经验 pattern 的相关性打分（0~1）。

    ⚠️ 口径声明（v1.0.0 补）：分母取的是 **pattern 侧 token 数**（`len(pat_tokens)`），
    语义是「这条 pattern 被当前错误信息覆盖了多少」。因此——
      · pattern 写得越详尽（含越多同义描述），同一命中算出的分数**越低**
        （实测 `EACCES permission denied` 对短 pattern 得 1.0、对含 5 个同义词的长 pattern 得 0.5）；
      · 这是**刻意选择**，不是缺陷，但它意味着「把 pattern 写长」会抬高 0.3 门槛。
    若需对称化（消除该偏置），可改为 Dice 系数 `2*|∩|/(|pat|+|msg|)`——
    但会改动既有断言的期望值，须同步回归。在改动之前，本注释即口径的唯一说明处。
    另注：tokenizer 粒度中西不对称——拉丁词要求总长 ≥3（`[a-z_][a-z0-9_\\-]{2,}`），
    中文按连续字整体切（`读文件` 是**一个** token），故中文匹配粒度粗于英文。
    """
    msg_tokens = tokenize_for_match(error_msg)
    pat_tokens = tokenize_for_match(pattern)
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


def find_duplicate(kb, pattern, fix, threshold=0.7, include_stale=False):
    """查找与新模式高度相似的已有条目，返回最相似的条目。

    include_stale=False（默认）跳过 status=="stale" 的条目 —— 过时条目**不应阻止**
    一条真正的新经验入库（它已被判定为不再适用）。

    ⚠️ 但 `cmd_add --force` 必须传 include_stale=True（v1.7.3 修复）。
    缺陷背景：`cmd_query` 明确指引「若已恢复请 add --force 更新」，而本函数**一律**
    跳过 stale —— 于是用户照做时**根本找不到**那条过时条目，程序走新增分支，
    产生**重复条目**；用户看到的只是「经验库莫名多了一条」，无从归因。
    连带：`cmd_add` 里 `dup["status"] = "active"` 那段复活逻辑对 stale 是**死代码**。
    """
    best = None
    best_score = 0.0
    for entry in kb["entries"]:
        if not include_stale and entry.get("status") == "stale":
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


def decay_weight(entry, now):
    """软时间衰减权重：经验随年龄按半衰期衰减，与硬 stale 标记形成软硬两层。

    借鉴豆包 preflight 的 decay_weight 思路：老但高频的条目不应永远霸榜，
    超过半衰期后有效权重减半（90天→0.5，180天→0.25）。无 created_at 时返回 1.0（不衰减）。
    这是对 `mark-stale` 硬过时的补充——硬过时彻底退出匹配，软衰减只是排序降级。

    v1.0.0 修复（P1-1）：原实现用 `(now - created_dt).days` 取整后做指数——
    `.days` 向下取整，89 天 21.6 小时只算 89 天，权重被高估约 0.0035。
    与 stale_verdict 是**同一类缺陷**（判定走了取整值而非真实时间）。
    现改走 common.age_in_days（秒差/86400，连续不取整），与 age_exceeds 同族出口。
    age_in_days 返回 None（时间无法解析）时保守返回 1.0（不衰减），语义同旧实现。
    """
    created = entry.get("created_at", "")
    if not created:
        return 1.0
    age_days = age_in_days(created, now)
    if age_days is None or age_days <= 0:
        return 1.0
    return 0.5 ** (age_days / DECAY_HALF_LIFE_DAYS)


def bump_hits(entries):
    """给一组条目累加命中计数并打时间戳，返回累加条数。

    hit_count 的含义被严格限定为「针对具体情境检索到它的次数」——
    只有走相关性匹配的检索（query / consult / preflight 带过滤）才调用本函数。
    """
    stamp = now_iso()
    for e in entries:
        e["hit_count"] = e.get("hit_count", 0) + 1
        e["last_hit_at"] = stamp
    return len(entries)


def bump_hits_to(entries, targets):
    """把命中计数**抬到** targets 指定的目标值，返回被抬起的条数（幂等）。

    与 bump_hits 的分工（两者写同一组字段，语义不同，勿混用）：
      · bump_hits(entries)         —— 无条件 +1。用于无重试的单次写入路径
                                      （cmd_query 的定向检索 / cmd_preflight 的定向过滤）。
      · bump_hits_to(entries, t)   —— 幂等抬升到目标值 t。用于「写后回读校验 + 重试」的路径
                                      （consult），重试只是把同一目标再 apply 一次，绝不叠加。
    分两个函数而不是给 bump_hits 加参数，是因为「增量」与「目标值」是两种语义，
    合成一个带开关的函数会让调用方看不出自己在用哪一种——而把命中数写错正是最难查的失败。

    为什么必须幂等（H-2）：consult 的校验条件是「回读到的值 == 期望值」。并发下若本次写入
    其实已落盘、却被另一进程的写入改成了别的值（对方也 +1），校验会判失败并重试；
    增量式重试会再 +1，一次检索净增 2~3 —— hit_count 注水，与本文件反复声明的
    「注水比恒为 0 更糟」直接冲突，且会让 prune 的「长期零命中」信号永远等不到。
    """
    stamp = now_iso()
    touched = 0
    for e in entries:
        t = targets.get(e.get("id"))
        if t is None:
            continue
        cur = e.get("hit_count", 0)
        if cur < t:
            e["hit_count"] = t
            touched += 1
        e["last_hit_at"] = stamp
    return touched


# 命中写后的回读校验次数：锁失效时靠重试兜住，而不是静默丢一次命中
_HIT_WRITE_ATTEMPTS = 3


def _rank_entries(kb, message, min_score, top):
    """按相关性给活跃条目打分，返回 [(score, id), ...]（只回 id，避免持有过期对象引用）。"""
    scored = []
    for e in kb.get("entries", []):
        if e.get("status") == "stale":
            continue
        s = score_match(message, e.get("pattern", ""), e.get("tags", []))
        if s >= min_score:
            scored.append((s, e["id"]))
    scored.sort(key=lambda x: x[0], reverse=True)
    return scored[:top]


def _tips_by_ids(kb, scored_ids):
    """按 [(score, id)] 组装输出；从给定 kb 快照取值，保证对外报的就是刚落盘的值。"""
    by_id = {e["id"]: e for e in kb.get("entries", [])}
    tips = []
    for s, eid in scored_ids:
        e = by_id.get(eid)
        if not e:
            continue
        tips.append({
            "id": e["id"], "pattern": e["pattern"], "fix": e["fix"],
            "error_type": e.get("error_type", ""), "score": round(s, 3),
            "hits": e.get("hit_count", 0),
        })
    return tips


@locked
def consult(message, min_score=0.3, top=2, record=True):
    """按消息相关性检索活跃经验，命中则累加 hit_count 并落盘。

    这是闭环的写入端，供 error_logger.log 复用——把「出错的那一刻」
    变成「检索已知教训的时机」，无需使用者额外记得跑 query。

    min_score 这道相关性门禁不能去掉：若为纯浏览（榜单式）也计命中，每次任务开场
    例行跑一次 preflight 就会让排在最前的条目无限自增，hit_count 从「相关性强弱信号」
    退化成「脚本运行次数」——那是比恒为 0 更糟的状态。

    record=False 时只检索不记账，供「同一条错误已由 log 计过一次命中」的下游调用方
    使用（如 auto_fix 复用同一条建议），避免一次事故记两次、把绝对计数注水。

    工程约定：任何对共享状态的自增都必须「写完回读校验」，见下方实现——
    这是本技能从自身缺陷里学到的：静默丢失是最坏的一类失败。
    （v1.0.0 补充：校验失败后的重试**必须是幂等的**，否则「宁可重试」会退化成
    「重复注水」——把一次检索记成 2~3 次命中，反而制造出更隐蔽的错误数据。）
    """
    kb = load_kb()
    picked = _rank_entries(kb, message, min_score, top)
    if not picked:
        return []
    if not record:
        return _tips_by_ids(kb, picked)
    # 命中计数是共享状态上的 read-modify-write。文件锁并非在所有环境都可靠
    # （网络盘 / 杀毒软件 / 时钟回拨都可能让互斥失效），因此做「写后回读校验 + 重试」：
    # 若本次自增被并发写覆盖（等于丢失一次命中），重读再试，而不是静默吞掉。
    #
    # v1.0.0 修复（H-2 数据正确性 + M-3 的 consult 部分），两处同源，都落在这个循环上：
    #   · 重复累加：目标值原先**每轮重算**（`before` 取自当轮快照），于是校验一失败就再 +1。
    #     并发下「本轮其实已落盘、却被他人写入改成别的值」会被误判为丢失 → 净增 2~3。
    #     现改为目标值只算一次（before+1），重试走幂等的 bump_hits_to，净增**恒为 1**。
    #   · 无条件回读：旧实现每轮开头与每轮校验后都 load_kb，即便首次即成功也要解析全库
    #     多次。现只在「校验失败」时才为重试重读，成功路径的校验读直接复用为返回快照。
    def _live(snapshot):
        by_id = {e["id"]: e for e in snapshot["entries"]}
        return [by_id[i] for _, i in picked if i in by_id]

    ents = _live(kb)
    if not ents:
        return []
    # 目标值只算一次：此后无论重试几轮，天花板都是它，绝不会叠加
    target = {e["id"]: e.get("hit_count", 0) + 1 for e in ents}
    for _attempt in range(_HIT_WRITE_ATTEMPTS):
        bump_hits_to(ents, target)
        # 心跳（H-1）：本循环可能跑满 3 轮，每轮都是「全库读 + 全库写」；慢盘或大库下
        # 累计耗时可能越过锁的陈旧阈值（默认 120s）。落盘前刷新一次活锁的 mtime，
        # 防止「仍在运行的写入者」被另一进程当成崩溃残留而抢占——那会让互斥失效。
        touch_lock()
        save_kb(kb)
        kb = load_kb()  # 校验读；成功路径下这一份同时用于返回，不再多读一次
        after = {e["id"]: e.get("hit_count", 0) for e in kb["entries"]}
        # 判据用 >= 而非 ==：并发下他人的合法写入会把值推得更高，那不是「我的命中丢失」，
        # 继续重试只会把别人的计数也算成我的。已达目标即认定本方贡献已落盘。
        if all((after.get(i) or 0) >= v for i, v in target.items()):
            break
        ents = _live(kb)  # 确被并发覆盖：换最新快照再抬一次（仍是同一个目标值）
        if not ents:
            return []
    else:
        # 重试耗尽仍未达目标（v1.9.7 修复）：**必须点名**，不得静默丢一次命中。
        # 与 v1.9.5 的「留证追加失败逐项点名」同一口径——`_HIT_WRITE_ATTEMPTS` 的注释
        # 写着「靠重试兜住，而不是静默丢一次命中」，但重试**本身也可能全部失败**，
        # 那时旧实现直接 `return`（调用方拿到的 tips 与命中未落盘完全同形）。
        # 命中计数是 prune 判「长期零命中」的唯一信号，静默丢失会让该信号永不到达。
        # 走 stderr（stdout 的 JSON 契约不受影响），并给出可执行的下一步。
        sys.stderr.write(
            "[aer] 命中计数落盘未确认：重试 %d 次后仍未达目标值，本次检索的命中可能未计入。\n"
            "      目标条目：%s\n"
            "      并发写入过密时属预期；若反复出现，请检查数据目录是否可写。\n"
            % (_HIT_WRITE_ATTEMPTS, ", ".join(sorted(target))))
    return _tips_by_ids(kb, picked)


def _adjust_outcome(entry, success, delta):
    """对单条经验的成功/失败计数做 ±delta 调整；首见字段自动初始化，计数不为负。"""
    if "success_count" not in entry:
        entry["success_count"] = 0
    if "fail_count" not in entry:
        entry["fail_count"] = 0
    if success:
        entry["success_count"] = max(0, entry["success_count"] + delta)
    else:
        entry["fail_count"] = max(0, entry["fail_count"] + delta)


@locked
def increment_outcome(kb_id, success, prev_kb_id=None, prev_success=None):
    """更新指定知识库条目的成功/失败计数。返回是否找到条目。

    prev_kb_id / prev_success 用于「纠正已记录的归因或成败结论」：同一错误记录对
    KB 修复成功率的净贡献应恒为 1。若本次 resolve 的归属或成败与上次不同，先回退旧
    贡献再记新贡献，避免翻转结果时旧计数残留导致成功率虚高（实测场景：先记 success
    后改记 fail，若不回退 success_count 仍停在 1，成功率从真实 0% 失真成 100%）。
    """
    kb = load_kb()
    # 仅当确实存在「上一次记账」且本次与之不同（归属或成败任一变了）才回退旧贡献
    has_prev = bool(prev_kb_id) and prev_success is not None
    if has_prev:
        for entry in kb["entries"]:
            if entry["id"] == prev_kb_id:
                _adjust_outcome(entry, prev_success, -1)  # 抵消上次的 +1
                break
    for entry in kb["entries"]:
        if entry["id"] == kb_id:
            _adjust_outcome(entry, success, +1)
            save_kb(kb)
            return True
    # 目标条目不存在：旧贡献可能已被回退，确保一致性后保存
    if has_prev:
        save_kb(kb)
    return False


def entry_exists(kb_id):
    """知识库是否含该 id。供 resolve 在记贡献前校验显式 --kb-id，避免绑定幽灵条目。"""
    if not kb_id:
        return False
    kb = load_kb()
    return any(e.get("id") == kb_id for e in kb.get("entries", []))


@locked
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
    if args.force:
        # --force 时**连过时条目一起找**（v1.7.3 修复）。
        # 缺陷背景：上面那次查找默认跳过 stale，而 cmd_query 明确指引
        # 「若已恢复请 add --force 更新」——照做的结果是走新增分支、产生重复条目，
        # 下面 `dup["status"] = "active"` 的复活逻辑对 stale 成了死代码。
        # 顺序刻意如此：先用「排除 stale」的结果判定是否**阻止**（过时条目不该挡新经验），
        # 再用「包含 stale」的结果决定**更新/复活**哪一条。
        _dup_any, _score_any = find_duplicate(kb, args.pattern, args.fix, include_stale=True)
        if _dup_any is not None:
            dup, score = _dup_any, _score_any
    if dup and args.force:
        # 更新现有条目而非新增
        dup["pattern"] = args.pattern
        dup["fix"] = args.fix
        dup["error_type"] = args.error_type
        # --force 的语义是「按所给字段更新」，未给的字段不该被清空。
        # 旧实现无条件赋 `[]`：回头补一条已有经验的 fix 时，其 tags 被静默抹掉——
        # 而 tags 参与 score_match 的 +0.1 加成，抹掉等于让这条经验在检索里悄悄降级，
        # 用户看到的只是「最近好像没再命中它」，无从归因。
        if args.tags:
            # v1.10.7 修复（功能性缺陷 · 污染排序）：旧写法
            # `[t.strip() for t in args.tags.split(",")]` **不过滤空串** ——
            # `--tags "disk,"` 产出 `['disk', '']`，而 score_match 对空标签执行
            # `"" in error_msg.lower()` → **恒为 True** → 每条带空标签的条目在任何查询中
            # 无条件 +0.1。实测同一条 pattern：无标签 0.25、带空标签 0.35。
            # 影响不止排序：`find_duplicate` 的 0.7 去重阈值也随之漂移。
            # 与导入路径 `_norm_entry` 的 `if t` 过滤口径对齐（导入已过滤，add 漏了）。
            dup["tags"] = [t.strip() for t in args.tags.split(",") if t.strip()]
        if "success_count" not in dup:
            dup["success_count"] = 0
        if "fail_count" not in dup:
            dup["fail_count"] = 0
        dup["updated_at"] = now_iso()
        dup["status"] = "active"
        save_kb(kb)
        print(json.dumps({"ok": True, "action": "updated", "id": dup["id"], "total": len(kb["entries"])}, ensure_ascii=False))
        return
    entry = {
        "id": next_id(kb),
        "pattern": args.pattern,
        "fix": args.fix,
        "error_type": args.error_type,
        # v1.10.7：与上面 --force 更新路径同一修法（空标签会让 score_match 无条件 +0.1）。
        "tags": [t.strip() for t in args.tags.split(",") if t.strip()] if args.tags else [],
        "created_at": now_iso(),
        "updated_at": "",
        "hit_count": 0,
        "success_count": 0,
        "fail_count": 0,
        "status": "active",  # active | stale
        "stale_reason": "",
    }
    kb["entries"].append(entry)
    save_kb(kb)
    print(json.dumps({"ok": True, "action": "added", "id": entry["id"], "total": len(kb["entries"])}, ensure_ascii=False))


@locked
def cmd_query(args):
    kb = load_kb()
    min_score = args.min_score
    scored = []
    for entry in kb["entries"]:
        if entry.get("status") == "stale":
            continue
        s = score_match(args.message, entry["pattern"], entry.get("tags", []))
        if s >= min_score:
            scored.append((s, entry))
    scored.sort(key=lambda x: x[0], reverse=True)
    # 显式 0 = 空集（v1.9.3）：旧写法 `args.top or 3` 把 0 静默换成 3；
    # 负数由 argparse 的 `type=nonneg_int` 挡住（`scored[:-1]` 会反向放大）。
    top = args.top
    # 命中计数语义：hit_count 必须表示「这条经验被一次相关性检索命中」。
    # 旧实现只要 score>=min_score 就 bump_hits，而 min_score 默认 0.0 —— 任意 query
    # （哪怕一条毫不相关的「foobar」）都会把 score 降序的 top-N 条目各 +1，等于用一次
    # 无相关性的浏览把命中注水。这直接冲突于 consult / preflight 的铁律
    # （纯榜单浏览不计命中），还会让 prune 的「长期零命中」信号失真（被灌了水的条目
    # 不会被判过时、迟迟不退出匹配）。修复：仅当用户显式设了相关性门槛
    # （min_score>0，即真的在做定向检索）时才计命中；min_score=0 的「全量浏览」不算命中、不落盘。
    counted = bool(min_score) and min_score > 0
    if counted:
        # 复用 bump_hits 这一命中累加的唯一出口（此前的第二份实现已在此统一）。
        bump_hits([e for _s, e in scored[:top]])
    results = [
        {"score": round(s, 3), "id": e["id"], "pattern": e["pattern"], "fix": e["fix"],
         "error_type": e["error_type"], "tags": e.get("tags", []), "hit_count": e.get("hit_count", 0)}
        for s, e in scored[:top]
    ]
    # 再验证反馈环：stale 条目若仍高度匹配，提示复核而非静默跳过
    stale_suggestions = []
    for entry in kb["entries"]:
        if entry.get("status") != "stale":
            continue
        s = score_match(args.message, entry["pattern"], entry.get("tags", []))
        if s >= max(min_score, 0.5):
            stale_suggestions.append({"id": entry["id"], "pattern": entry["pattern"], "score": round(s, 3), "fix": entry.get("fix", "")})
    stale_suggestions.sort(key=lambda x: x["score"], reverse=True)
    if counted:
        save_kb(kb)
    out = {"ok": True, "matches": results, "min_score": min_score,
           "total_kb": len(kb["entries"]),
           "stale_count": sum(1 for e in kb["entries"] if e.get("status") == "stale")}
    if stale_suggestions:
        out["stale_suggestions"] = stale_suggestions
        out["stale_note"] = "以下曾被标记为过时的条目仍高度匹配，请复核其是否仍适用（若已恢复请 add --force 更新）。"
    print(json.dumps(out, ensure_ascii=False, indent=2))


def cmd_list(args):
    kb = load_kb()
    entries = kb["entries"]
    if args.error_type:
        entries = [e for e in entries if e.get("error_type") == args.error_type]
    if args.sort == "hits":
        entries.sort(key=lambda e: e.get("hit_count", 0), reverse=True)
    else:
        # 按创建时间排序必须走 common.ts_sort_key，与 error_logger.query 同一出口：
        # created_at 可能来自**另一台机器导出的条目**（Z 后缀 vs +08:00），那时裸字符串
        # 字典序与真实先后不一致，list 会把新经验排在后面——而 list --sort date 的用途
        # 正是「看最新沉淀了什么」。解析不了的时间戳一律排最后，不假定为最新。
        entries.sort(key=lambda e: ts_sort_key(e.get("created_at", "")), reverse=True)
    print(json.dumps({"ok": True, "count": len(entries), "entries": entries}, ensure_ascii=False, indent=2))


def _success_rate(entry):
    """修复成功率；**零样本返回 `None`** —— 「没数据」不等于「0% 成功」。

    v1.9.7 修复：此前零样本返回 0.0，而 `cmd_stats` 对**同一情形**返回 None
    （`overall_rate = (total_success / denom) if denom else None`）——
    **同一语义两处实现、给出两个答案**（本仓库该类缺陷的**第 9 次**）。

    后果是使用者分不清两种截然不同的状态：`top --sort success_rate` 把
    「**从未被验证过**」的条目（0/0）与「**验证过、三次全失败**」的条目（0/3）
    都印成 `0.0`，而后者恰恰是最该被怀疑的。现统一为 None，并另给 `sample_size`
    让调用方能区分「样本不足」与「确实不行」。
    """
    # v1.9.8：改走 common.success_rate 单一出口（本语义全库三处实现之一）。
    return success_rate(entry.get("success_count", 0), entry.get("fail_count", 0))


def _success_rate_sort_key(entry):
    """**排序专用**键：零样本排在所有有样本的条目**之后**（未知 ≠ 好）。

    展示口径与排序口径必须分开：展示给 `None`（诚实），而 `None` 不能参与
    `list.sort`（会 TypeError）。取 -1.0 而非 0.0 —— 0.0 是「真实 0%」的合法取值，
    用它当零样本的哨兵会把「未知」与「最差」混在同一个名次上。
    """
    r = _success_rate(entry)
    return -1.0 if r is None else r


def cmd_top(args):
    """按命中率或修复成功率排序展示高频经验。"""
    kb = load_kb()
    entries = [e for e in kb["entries"] if e.get("status") != "stale"]
    if args.error_type:
        entries = [e for e in entries if e.get("error_type") == args.error_type]
    if args.sort == "success_rate":
        # 排序与展示分开（v1.9.7）：零样本排最后，展示为 None —— 见 _success_rate_sort_key。
        entries.sort(key=_success_rate_sort_key, reverse=True)

        def key_fn(e):
            _r = _success_rate(e)
            return {"id": e["id"],
                    "success_rate": round(_r, 3) if _r is not None else None,
                    "sample_size": e.get("success_count", 0) + e.get("fail_count", 0),
                    "success_count": e.get("success_count", 0),
                    "fail_count": e.get("fail_count", 0),
                    "hits": e.get("hit_count", 0),
                    "pattern": e["pattern"], "fix": e["fix"]}
    else:
        entries.sort(key=lambda e: e.get("hit_count", 0), reverse=True)

        def key_fn(e):
            return {"id": e["id"], "hits": e.get("hit_count", 0),
                    "pattern": e["pattern"], "fix": e["fix"]}
    n = args.n  # 显式 0 = 空集（v1.9.3；负数已由 nonneg_int 挡住）
    top_entries = entries[:n]
    print(json.dumps({
        "ok": True,
        "sort": args.sort,
        "top": [key_fn(e) for e in top_entries],
        "total_active": len(entries),
    }, ensure_ascii=False, indent=2))


@locked
def cmd_mark_stale(args):
    kb = load_kb()
    for entry in kb["entries"]:
        if entry["id"] == args.id:
            entry["status"] = "stale"
            entry["stale_reason"] = args.reason
            entry["stale_at"] = now_iso()
            save_kb(kb)
            print(json.dumps({"ok": True, "id": args.id, "status": "stale"}, ensure_ascii=False))
            return
    print(json.dumps({"ok": False, "error": f"id {args.id} not found"}, ensure_ascii=False))


@locked
def cmd_prune(args):
    """清理低命中或过时的经验。"""
    kb = load_kb()
    now = datetime.now(CST)
    min_hits = args.min_hits if args.min_hits is not None else 0
    to_stale = []
    for entry in kb["entries"]:
        # v1.10.5 修复：**已经是 stale 的条目必须跳过**，否则人工复核痕迹会被自动文案顶掉。
        # 旧实现没有这道守卫，而 stale_verdict 只看 created_at/hit_count、不看 status，
        # 于是每次 prune 都会对已 stale 的条目重复执行下面三行赋值：
        #   mark-stale --reason "人工复核：仍适用但保留"  →  prune  →  stale_reason 变成
        #   "自动维护：超过 90 天且命中 0 次…"，原始标记时间 stale_at 一并被覆盖。
        # 人工判断依据正是「不重复犯错」的依据，被自动维护顶掉后无从追查。
        # 语义上也应如此：过时标记只需打一次，再次标记不产生新信息。
        if entry.get("status") == "stale":
            continue
        # 过时判定唯一出口在 common.stale_verdict（prune 与 stale-check 共用同一口径）：
        # 此前这里自用一份 `hits <= min_hits and age > STALE_DAYS`，既不覆盖 180 天复核规则，
        # 也在 created 不可解析时被 except 静默吞掉，导致该标记过时的永远不标。
        flagged, reason = stale_verdict(entry, now, min_hits=min_hits)
        if flagged:
            to_stale.append(entry["id"])
            entry["status"] = "stale"
            entry["stale_reason"] = f"自动维护：{reason}"
            entry["stale_at"] = now_iso()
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
    total_success = 0
    total_fail = 0
    active = 0
    stale = 0
    for e in kb["entries"]:
        t = e.get("error_type", "unknown")
        by_type[t] = by_type.get(t, 0) + 1
        total_hits += e.get("hit_count", 0)
        total_success += e.get("success_count", 0)
        total_fail += e.get("fail_count", 0)
        if e.get("status") == "stale":
            stale += 1
        else:
            active += 1
    # v1.9.8：改走 common.success_rate 单一出口（与 _success_rate / _kb_summary 同源）。
    overall_rate = success_rate(total_success, total_fail)
    print(json.dumps({
        "ok": True,
        "total_entries": len(kb["entries"]),
        "active": active,
        "stale": stale,
        "total_hits": total_hits,
        "total_success": total_success,
        "total_fail": total_fail,
        "overall_success_rate": round(overall_rate, 3) if overall_rate is not None else None,
        "by_type": by_type,
        "last_maintained": kb.get("last_maintained", ""),
        "kb_path": kb_path(),
    }, ensure_ascii=False, indent=2))


@locked
def cmd_export(args):
    """导出知识库为 JSON 或 CSV。

    v1.0.0 修复：原实现直接 `open(out, "w")` 裸写，中途崩溃（磁盘满 / 被 kill / Ctrl-C）
    会在目标路径留下**半截 JSON 或半截 CSV**——用户若把它当完整备份，等于拿到一份
    静默损坏的备份，与本技能「静默丢失是最坏的失败」的铁律冲突。
    现统一为「先写目标同目录的 .tmp，再 os.replace 原子替换」——
    注意不能直接用 common.atomic_write_json：它固定写到 `path + ".tmp"` 并调 ensure_dir()，
    而这里的 out 是**用户指定的任意路径**（可能在数据目录之外），必须在其所在目录建 tmp，
    否则跨卷 replace 会失败。加 @locked 亦使导出的快照与并发写互斥，口径更严。

    （P2 补充：修复 M-3 时此处曾写「库内其余写路径一律 .tmp + os.replace，唯此例外」，
    该断言当时就已被 self_review.cmd_report 推翻——它同样是裸写。cmd_report 现已一并
    改为 .tmp + os.replace，故"唯此例外"的说法既已过时、也不再需要。）
    """
    kb = load_kb()
    out = args.out
    tmp = out + ".tmp"
    try:
        if args.format == "csv":
            # CSV 先在内存生成全文，再一次性原子落盘（避免 csv.writer 边写边中断留半截）
            import io as _io
            _buf = _io.StringIO()
            writer = csv.writer(_buf)
            writer.writerow(["id", "pattern", "fix", "error_type", "tags", "hit_count",
                             "success_count", "fail_count", "status", "created_at", "updated_at",
                             "last_hit_at", "stale_reason", "stale_at"])
            for e in kb["entries"]:
                writer.writerow([e.get("id", ""), e.get("pattern", ""), e.get("fix", ""),
                                 e.get("error_type", ""),
                                 # v1.10.9：标签内的 `\` 与 `|` 须转义，否则导入无法还原
                                 # （导出不是单射 → 往返后标签被悄悄改写）。
                                 "|".join(str(x).replace("\\", "\\\\").replace("|", "\\|")
                                          for x in (e.get("tags") or [])),
                                 e.get("hit_count", 0), e.get("success_count", 0), e.get("fail_count", 0),
                                 e.get("status", ""), e.get("created_at", ""), e.get("updated_at", ""),
                                 e.get("last_hit_at", ""), e.get("stale_reason", ""), e.get("stale_at", "")])
            # 写出消毒（v1.8.1）：条目里可能有孤立代理对（JSON 转义 \ud800 是合法 JSON），
            # 写 UTF-8 时抛 UnicodeEncodeError —— 继承自 ValueError，except OSError 接不住。
            _txt, _unc = sanitize_unencodable(_buf.getvalue())
            with open(tmp, "w", encoding="utf-8", newline="") as f:
                f.write(_txt)
        else:
            _txt, _unc = sanitize_unencodable(json.dumps(kb, ensure_ascii=False, indent=2))
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(_txt)
        os.replace(tmp, out)  # 原子替换：要么是完整旧文件、要么是完整新文件，绝不半截
    except OSError as e:
        # 清理可能残留的 .tmp，避免脏文件堆积；失败不得留下误导性的半截导出物
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        print(json.dumps({"ok": False, "error": f"导出失败：{e}", "out": out},
                         ensure_ascii=False))
        return
    # 有损解码点名（v1.8.0）：导出的库里若有条目含 U+FFFD（容错读入的不可逆替换符），
    # 必须点名 —— 否则「导出成功」会被当成「数据完好」。
    # **干净时该方法返回空 dict，键根本不出现。**
    _exp = {"ok": True, "format": args.format, "out": out, "count": len(kb["entries"])}
    _exp.update(lossy_entries_note(count_lossy_kb_entries(kb["entries"])))
    _exp.update(unencodable_note(_unc))
    print(json.dumps(_exp, ensure_ascii=False))


def _safe_int(v, default=0):
    """把外部导入的计数字段安全转成非负 int。

    CSV 是人工可编辑的，把 hit_count 填成 'abc'、'3.7' 或留空成 '-' 都会让
    int() 抛 ValueError，直接崩掉整个导入；而崩溃点出现在「读文件」这一步，
    会让人误判成文件损坏而非数据问题。非数字一律回落默认值并继续。
    """
    try:
        return max(int(v or 0), 0)
    except (TypeError, ValueError):
        return default


# 导入条目中「缺省即空」的字段：缺失时留空、不得凭空写入默认值。
# 为什么必须区分：merge 用 `_k in e` 判断「导入方是否提供了该字段」来决定要不要覆盖，
# 而 _norm_entry 若给所有字段都填上默认值，这个判断就**永远为真**——
# 一份不含 status 的旧快照回导后，库里的 active/stale 状态被静默重置为 active、
# stale_reason / stale_at 被清空。实测：库中 kb_0002 已标记过时，导入一份
# 不含 status 的条目覆盖 kb_0001 后，过时信息即被抹掉。
# 语义上是「规范化」不该改变「提供与否」这一事实：结构字段必须齐备（防下游 KeyError），
# 但取值必须诚实——没给就是空，而不是伪装成给了一个默认值。
# 导入条目的完整字段集（_norm_entry 的产出键，不含内部凭据 _provided）。
# 单列成常量是为了让「提供了哪些字段」的判定与「规范化了哪些字段」不会各写一份而漂移。
_IMPORT_FIELD_NAMES = ("id", "pattern", "fix", "error_type", "tags",
                       "hit_count", "success_count", "fail_count", "status",
                       "created_at", "updated_at", "last_hit_at",
                       "stale_reason", "stale_at")


def _split_tag_cell(cell):
    """解析 tags 单元格：按**未被转义**的 `|` 拆分，并把 `\\|` 还原为 `|`。

    v1.10.9（导出不是单射 · CSV 往返不可逆）：旧实现 `cell.split("|")` 无法区分
    「分隔符」与「值里本来就有的 |」——实测 `add --tags "a|b"` 导出该列写 `a|b`，
    回导后 tags 变成 `['a','b']`：**一个标签变两个**，且 score_match 的 tag 加成语义已改变。
    对称修复放在**导出侧**转义（标签内的 `\\` → `\\\\`、`|` → `\\|`），此处负责还原。

    向后兼容：历史导出文件里不存在 `\\|`，按「未转义 `|`」拆分的结果与旧实现**完全一致**，
    故老文件照样能正确导入——这是选择「导出侧转义」而不是「改分隔符」的原因
    （改分隔符会让全部历史文件失效）。

    反向锁：末尾悬空的 `\\` 按字面 `\\` 保留，不吞掉。
    """
    out, cur, esc = [], "", False
    for ch in cell:
        if esc:
            cur += ch
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == "|":
            if cur.strip():
                out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if esc:
        cur += "\\"
    if cur.strip():
        out.append(cur.strip())
    return out


def _norm_entry(src, csv_mode=False):
    """导入条目字段规范化的单一出口（CSV / JSON 两个分支共用同一字段集）。

    为什么必须集中：JSON 是第三方导出/手工编辑的，缺 id、缺 pattern、tags 写成列表、
    计数字段写成字符串都可能发生。此前 JSON 分支直接 append 原 dict，而 CSV 分支
    逐字段取值——同一份数据从两个入口进来结构不同，缺 pattern 的条目直到下游
    score_match(tokenize(None)) 才崩，离真正的数据源很远，极难定位。
    现在两个分支共用同一出口补齐同一字段集，坏数据在最靠近入口处就被摊平。

    同时把 `provided` 作为独立键返回：它是「导入方真实提供了哪些字段」的**唯一凭据**，
    供 merge 决定覆盖范围（见 _IMPORT_FIELD_NAMES 的字段集）。它以下划线开头，
    下游落盘/写库时必须剔除，不进入正式条目。
    """
    def raw(key, default=None):
        try:
            return src.get(key, default)
        except AttributeError:  # 条目根本不是 dict（如列表 / 标量）
            return default

    def has(key):
        try:
            return key in src
        except TypeError:  # src 不可用 in 判断（如标量）
            return False

    def txt(key, default=""):
        v = raw(key)
        if v is None:
            return default
        return v if isinstance(v, str) else str(v)

    _tags = raw("tags")
    if isinstance(_tags, list):
        tags = [str(t) for t in _tags if t]
    elif isinstance(_tags, str):
        # v1.10.9：解析交给单一出口（导出侧对值内的 `|` 做转义，见 _split_tag_cell）
        tags = _split_tag_cell(_tags)
    else:
        tags = []
    # 真实提供了哪些字段（CSV 的 DictReader 对缺列会给 None，故 None 不算「提供」）。
    # 必须在构造 entry 之前算好——在 dict 字面量内部用推导式引用 entry 会 UnboundLocalError。
    #
    # v1.10.5 修复（P0 数据丢失·条目复活）：**CSV 的空单元格也不算「提供」**。
    # 旧判据 `raw(k) is not None` 只覆盖「缺列」，漏了「留空」——而留空恰恰是 CSV 人工编辑
    # 最常见的形态（用 Excel/记事本改一格 fix，顺手清空别的格子）。DictReader 对
    # 「列存在但单元格为空」给的是 ""，不是 None，于是 "" 通过了 is not None：
    #   库中 kb_0001 已被人工标记 stale → 导出 CSV → 人为清空 status/stale_reason 两格
    #   → merge 回导 → status 被覆盖成 "" → load_kb 规范化把 "" 视为 active
    #   → **条目被复活**，人工复核痕迹一并清空（实测 query 由 0 匹配变 1 匹配）。
    #
    # ⚠️ 但**只在 CSV 模式**下这么判。JSON 导入方的 `""` 是**显式声明「把这个字段清空」**，
    # 与「没提到这个字段」语义相反：run_all.py 用例 16w 锁住的正是这条——
    # 导入 {status:"active", stale_reason:"", stale_at:""} 必须能把 stale 清掉。
    # 两种来源对空串的含义不同，故不能一刀切（曾在此一刀切，导致 16w 转红）。
    # 取值用 `not in (None, "")` 而非统一 falsy 判定：计数字段的 0 / "0" 是合法取值，
    # 不能被当成「没提供」而跳过 max() 合并。
    if csv_mode:
        provided = {k for k in _IMPORT_FIELD_NAMES if has(k) and raw(k) not in (None, "")}
    else:
        provided = {k for k in _IMPORT_FIELD_NAMES if has(k) and raw(k) is not None}
    entry = {
        "id": txt("id"),
        "pattern": txt("pattern"),
        "fix": txt("fix"),
        "error_type": txt("error_type"),
        "tags": tags,
        "hit_count": _safe_int(raw("hit_count")),
        "success_count": _safe_int(raw("success_count")),
        "fail_count": _safe_int(raw("fail_count")),
        "status": txt("status", "active"),
        "created_at": txt("created_at"),
        "updated_at": txt("updated_at"),
        "last_hit_at": txt("last_hit_at"),
        "stale_reason": txt("stale_reason"),
        "stale_at": txt("stale_at"),
        "_provided": provided,
    }
    return entry


def _decode_import_bytes(path):
    """二进制读 + **容错解码**，返回 `(文本, U+FFFD 个数)`。

    **为什么不用文本模式**（v1.8.0 口径修订）：文本模式一遇非法字节就抛
    `UnicodeDecodeError`（继承自 **ValueError 而非 OSError**）。而「读不动就拒绝」
    会把**中文 Windows 用户**的导入路径整体关掉 —— 记事本 / Excel 另存的 CSV
    默认就是 GBK，而错误消息给不出可操作的下一步。

    故口径定为「**读容错、写保守**」：能救的部分照收，**救不回的部分必须点名**。
    U+FFFD 是唯一的有损痕迹，故这里**只数、不改** —— 抹掉它就抹掉了证据。

    `utf-8-sig` 顺带剥掉 BOM：否则 BOM 会成为第一个字段名的一部分（静默丢一列）。

    ⚠️ 本函数是 CSV / JSON **两个分支共用的唯一读取出口**。此前两分支各写一份
    「读文件 + 容错解码」，是同一语义的两套实现 —— 也正是漂过的那一对
    （CSV 分支漏了异常处理、JSON 分支有）。收成一处后，新增判据只需改这里。
    """
    with open(path, "rb") as f:
        text = f.read().decode(FILE_TEXT_ENCODING, errors="replace")
    return text, text.count(REPLACEMENT_CHAR)


@locked
def cmd_import(args):
    """导入知识库 JSON/CSV：merge 合并去重 / replace 整体替换。"""
    if not os.path.exists(args.file):
        print(json.dumps({"ok": False, "error": f"文件不存在: {args.file}"}, ensure_ascii=False))
        return
    replaced = 0
    if args.file.lower().endswith(".csv"):
        # CSV 分支（v1.8.0 口径修订）：改为「容错解码 + 点名」。
        # 历史：v1.7.4 曾改为「读不动即拒绝」，但那把 GBK CSV 的导入路径整体关掉了
        # （中文 Windows 上记事本另存的默认编码），且错误消息给不出下一步。
        # 现改为与 JSON 分支共用 _decode_import_bytes —— 两分支不再各写一份读取逻辑。
        try:
            text, replaced = _decode_import_bytes(args.file)
            # v1.10.9 修复（CSV 往返丢数据 · 真实不可逆）：
            # 旧写法 `csv.DictReader(text.splitlines())` 先把文本**按行切开**再交给解析器，
            # 于是「字段内部的换行」被提前腰斩：一条 pattern = "step one\nstep two"
            # 导出时正确写成带引号的多行字段，回导后变成 **"step onestep two"**（换行消失）。
            # 更危险的是 `str.splitlines()` 还会在 \x0b / \x0c / \u2028 / \x85 处断行——
            # 含换页符的字段被静默拆成两行，后半行被当成**新记录**，
            # 于是导入凭空多出条目。实测对照：`csv.DictReader(io.StringIO(text))` 两者都正确。
            # 修法：让解析器自己处理引号内换行——CSV 模块本就支持带引号的多行字段，
            # 是我们提前切片才让它失效的。
            # ⚠️ `io` 在本模块只有 cmd_export 内的**局部**导入（`import io as _io`），
            #    模块作用域并不可用，故此处同样局部导入——别以为上面 import 过就能直接用。
            import io as _io
            imported = [_norm_entry(row, csv_mode=True)
                        for row in csv.DictReader(_io.StringIO(text))]
        except (OSError, csv.Error) as e:
            # 解码异常已被容错吸收；此处只剩「文件读不了」与「CSV 结构畸形」
            print(json.dumps({"ok": False, "error": f"CSV 读取失败：{e}"},
                             ensure_ascii=False))
            return
    else:
        # JSON 多为第三方导出/手工编辑，畸形必须在入口处给出可判断的
        # ok:false 而不是抛一张栈——输出契约要求调用方一律以 ok 字段判断成败。
        try:
            text, replaced = _decode_import_bytes(args.file)
            doc = json.loads(text)
        except (OSError, ValueError) as e:  # json.JSONDecodeError 是 ValueError 子类
            print(json.dumps({"ok": False, "error": f"不是合法 JSON 文件：{e}"},
                             ensure_ascii=False))
            return
        if isinstance(doc, list):
            raw_entries = doc  # 顶层列表（第三方导出常见形态）也照单收下
        elif isinstance(doc, dict):
            # v1.10.5 修复（P0 数据丢失）：必须区分「entries 键**不存在**」与「entries 是空列表」。
            # 旧写法 doc.get("entries", []) 把两者都压成 []，后果是：
            #   库里已有 N 条经验 → 导入一个**别的 schema** 的 JSON（顶层只有
            #   {"kb_version":2,"note":"..."}，无 entries）→ raw_entries 静默为 []
            #   → replace 模式把整库替换成空 → 返回 {"ok":true,"count":0}、rc=0、
            #     无 stderr 告警、无 .corrupt 备份 → **整个经验库不可逆丢失**。
            # 实证：本技能自己导出的是 {"entries":[...]}；{"entries":[]} 是合法的空库快照，
            # 而「键缺失」是**另一回事**——它通常意味着文件根本不是本技能的导出物
            # （如第三方工具的基线文件），此时执行 replace 几乎必然是误操作。
            # 故此处显式拒绝并点名顶层键，不替使用者猜。
            if "entries" not in doc:
                _keys = sorted(str(k) for k in doc)[:20]
                print(json.dumps({
                    "ok": False,
                    "error": "导入文件顶层缺少 entries 字段，无法按本技能的知识库格式导入。"
                              "请确认这是本技能导出的 JSON（含 entries 数组）。",
                    "top_level_keys": _keys,
                    "hint": "若确为合法的空库快照，请显式写成 {\"entries\": []} 再导入；"
                            "本技能不会把「字段缺失」当作「空库」执行 replace。",
                }, ensure_ascii=False))
                return
            raw_entries = doc["entries"]
        else:
            print(json.dumps({"ok": False, "error": "JSON 顶层须为对象或条目列表",
                              "actual": type(doc).__name__}, ensure_ascii=False))
            return
        if not isinstance(raw_entries, list):
            print(json.dumps({"ok": False, "error": "entries 字段须为列表",
                              "actual": type(raw_entries).__name__}, ensure_ascii=False))
            return
        # 与 CSV 分支共用同一字段集：缺字段在此补齐，不把脏数据留给下游溶解
        imported = [_norm_entry(e) for e in raw_entries]
    # 有损解码点名（v1.8.0）：导入源含无法按 UTF-8 解码的字节时，内容**已永久丢字**。
    # 只报「导入成功 n 条」会让使用者以为数据完好 —— 故两个出口都点名。
    # **干净时该方法返回空 dict，键根本不出现。**
    _lossy = lossy_import_note(replaced)
    if args.mode == "replace":
        # replace 也要剔除 _provided：它是导入期的内部凭据，不得落进正式库
        clean = [{k: v for k, v in e.items() if k != "_provided"} for e in imported]
        # v1.10.5 修复（P0 数据丢失·第二道闸）：即便 entries 键**存在**，空导入
        # 也不得清空一个非空库，除非显式 --force。
        # 覆盖的场景：CSV 只有表头（DictReader 产出零行 → imported=[]）、
        # 或 JSON 写的是 {"entries": []}。这些形态在 replace 下同样是「静默清空整库」。
        # 单靠 ok:false 无法表达，因为导入本身「成功」了——成功地把库清空。
        if not clean and not getattr(args, "force", False):
            _cur = load_kb()
            if _cur["entries"]:
                print(json.dumps({
                    "ok": False,
                    "error": "导入内容为 0 条，拒绝用空导入 replace 掉现有 %d 条经验"
                              "（该操作不可逆）。" % len(_cur["entries"]),
                    "current_entries": len(_cur["entries"]),
                    "imported_entries": 0,
                    "hint": "确认要清空请加 --force；或改用 --mode merge 只并入不删除。",
                }, ensure_ascii=False))
                return
        kb = {"entries": clean, "version": 2, "last_maintained": now_iso()}
        save_kb(kb)
        _r = {"ok": True, "mode": "replace", "count": len(clean)}
        _r.update(_lossy)
        print(json.dumps(_r, ensure_ascii=False))
        return
    # merge：同 id 更新，新 id 重新分配并追加
    kb = load_kb()
    existing = {e["id"]: e for e in kb["entries"]}
    added = 0
    updated = 0
    merged_dup = 0  # 内容重复而并入已有条目的数量（与 add 的 find_duplicate 同一判据）
    for e in imported:
        # 心跳（H-1）：本循环对每条导入项都跑一次全库 find_duplicate（O(n·m)），
        # 大批量导入是最容易越过锁陈旧阈值（默认 120s）的路径。每条刷新一次活锁，
        # 成本可忽略，收益是「导入到一半不会被别人抢锁」。
        touch_lock()
        eid = e.get("id", "")
        provided = e.get("_provided") or set()
        if eid and eid in existing:
            cur = existing[eid]
            # 覆盖式 update 会把 imported 的 hit_count/success_count/fail_count 直接压过 live 累计值，
            # 一份较早的导出快照回导就会静默「倒扣」统计（实证：live 1 -> 合并 hit_count=2 快照后丢到 1）。
            # merge 的语义是「把导入数据并入当前库」，统计字段应取 max（内容字段以导入为准）。
            #
            # 覆盖判据必须是 provided（导入方**真实提供了**该字段），而不是 `_k in e`：
            # _norm_entry 为保证下游不 KeyError 给所有字段填了默认值，故 `_k in e` 恒为真，
            # 一份不含 status 的旧快照回导即可把库中 stale 条目静默重置为 active、
            # 清空 stale_reason / stale_at（过时标记是「不重复犯错」的依据，被抹掉即失去复核机会）。
            # 结构字段仍一律齐备（_norm_entry 已补齐），只是「未提供」不再伪装成「提供了默认值」。
            for _k in ("pattern", "fix", "error_type", "tags", "status",
                       "last_hit_at", "stale_reason", "stale_at"):
                if _k in provided:
                    cur[_k] = e[_k]
            for _k in ("hit_count", "success_count", "fail_count"):
                cur[_k] = max(cur.get(_k, 0), _safe_int(e.get(_k)))
            # updated_at 是「导入方是否声明更新过」的信号：提供了才覆盖，
            # 否则保留库中值——旧实现用 `or`，把「导入方给了空串」也当作覆盖（清空时间戳）。
            if "updated_at" in provided and e.get("updated_at"):
                cur["updated_at"] = e["updated_at"]
            cur["id"] = eid
            updated += 1
        else:
            # 未提供 id 的条目在 _norm_entry 里已被规范成空串，这里补一个不撞号的正式 id
            #
            # 内容去重（v1.9.18）：仅按 id 判重不足以防重复。两条真实的重复路径：
            #   1) 第三方导出的条目**无 id**（_norm_entry 规范成空串）→ `eid in existing`
            #      恒为假 → 同一份导出快照重复导入会逐条翻倍（实测 A-aleph 出现两条）；
            #   2) 条目 id 不同但内容相同（跨机器导出/重编 id）→ 内容重复但判不出。
            # add 一直有 find_duplicate 内容去重，merge 却只按 id 判——两条写入口径不一致。
            # 这里补上：内容高度相似时**并入**已有条目（走与上面相同的 provided 语义），
            # 而不是新增一条。相似度阈值与 add 一致（0.7），保证两处口径不漂移。
            #
            # ⚠️ include_stale=True（v1.9.7 修复；这是 v1.7.3 那一次修复的**残留**）。
            # 缺陷实证：库中 kb_0001 已标记 stale，导入一份**内容完全相同**但无 id 的条目
            # （merge）→ added=1、merged_duplicates=0，库中变成**两条**
            # （kb_0001 stale + kb_0002 active，pattern 一字不差）。
            # 而 cmd_add --force 早在 v1.7.3 就修好了同一件事（传 include_stale=True，
            # 走 updated 分支、total 仍为 1）——**只修了一个入口**，正是本仓库反复复发的
            # 「只修一个入口 = 同一缺陷类复发」。后果与 next_id 的 docstring 所警告的一致：
            # 两条同内容条目会让 mark-stale / prune / resolve --kb-id 只命中遍历到的第一条。
            # 注意 status 的处置**不因此改变**：仍按 `provided` 语义——
            # 导入方没声明 status，就不动库里的 status（诚实：没给就是没给）。
            _dup, _dup_score = find_duplicate(kb, e.get("pattern", ""), e.get("fix", ""),
                                              include_stale=True)
            if _dup is not None:
                for _k in ("pattern", "fix", "error_type", "tags", "status",
                           "last_hit_at", "stale_reason", "stale_at"):
                    if _k in provided:
                        _dup[_k] = e[_k]
                for _k in ("hit_count", "success_count", "fail_count"):
                    _dup[_k] = max(_dup.get(_k, 0), _safe_int(e.get(_k)))
                if "updated_at" in provided and e.get("updated_at"):
                    _dup["updated_at"] = e["updated_at"]
                merged_dup += 1
                continue
            if not eid:
                e["id"] = next_id(kb)
            else:
                e["id"] = eid
            e.pop("_provided", None)
            kb["entries"].append(e)
            added += 1
    save_kb(kb)
    _m = {"ok": True, "mode": "merge", "added": added, "updated": updated,
          "merged_duplicates": merged_dup, "total": len(kb["entries"])}
    _m.update(_lossy)   # 有损点名（v1.8.0）：与 replace 出口同一口径
    print(json.dumps(_m, ensure_ascii=False))


@locked
def cmd_preflight(args):
    """任务开始前的预检：返回当前最值得注意的经验教训（按 命中数 × 时间衰减 排序）。

    借鉴豆包 preflight 的主动式思路：会话/任务开始时先跑它，把高频且仍新鲜的
    经验教训摆在面前，主动避开重复犯错。--keywords 按 score_match 过滤，
    --task-type 按 error_type 过滤。排序用软衰减（decay_weight）对硬 stale 形成补充。
    """
    kb = load_kb()
    now = datetime.now(CST)
    entries = [e for e in kb["entries"] if e.get("status") != "stale"]
    if not entries:
        # 与有数据分支保持同一 key（preflight），避免消费方读到 None
        print(json.dumps({"ok": True, "preflight": [], "total_active": 0, "recorded_hits": 0,
                          "message": "知识库为空，暂无经验教训。"}, ensure_ascii=False, indent=2))
        return
    n = args.n  # 显式 0 = 空集（v1.9.3；负数已由 nonneg_int 挡住）
    recorded = 0
    _pf_note = ""  # 仅在「看似定向检索、实则未计命中」时给出说明（v1.10.7）
    if args.keywords:
        # 相关性门槛只作用于原始匹配度 score_match，不作用于衰减后的乘积：
        # 年龄只应影响排序，不应让一条「确实相关但很老」的经验被静默剔除。
        # （旧实现按乘积 >0 过滤，半衰期足够久后相关经验会因衰减趋零而消失。）
        kws = [k.strip() for k in args.keywords.split(",") if k.strip()]
        msg = " ".join(kws)
        scored = []
        for e in entries:
            raw = score_match(msg, e["pattern"], e.get("tags", []))
            if raw >= args.min_score:
                scored.append((raw * decay_weight(e, now), raw, e))
        scored.sort(key=lambda x: x[0], reverse=True)
        picked = scored[:n]
        candidates = [e for _, _, e in picked]
        raws = {e["id"]: raw for _, raw, e in picked}
        # --keywords 是针对当前任务的具体检索：命中要计数，闭环才闭合
        #
        # v1.10.7 修复（功能性缺陷 · 绕过「浏览不计命中」铁律）：
        # 旧写法只要 `not args.no_record` 就无条件 bump_hits。而 `--min-score` 默认为 0.2，
        # 但**允许显式传 0 或负数** —— 此时上面 `raw >= args.min_score` 对**零相关性**条目
        # 也成立，于是「无过滤浏览」被当成了「定向检索」：零相关的条目照样 hit_count +1。
        # 实测 `preflight --keywords "zzzz qqqq" --min-score 0` → 三条完全不相关的经验
        # score 全为 0.0 却全部入选，hit_count 由 [0,0,0] 变 [1,1,1]、recorded_hits: 3。
        # 后果是双重的：① 命中信号被注水；② prune 用 hit_count 判「低命中过时」，
        # 被浏览顶上去的条目就再也过不了过时判定。
        # 修法与 cmd_query 收在**同一口径**：`counted = min_score > 0`（同一铁律两处实现，
        # 此前只有 query 侧守住了，preflight 漏网）。
        _counted = bool(args.min_score) and args.min_score > 0
        if not args.no_record and _counted:
            recorded = bump_hits(candidates)
        elif not args.no_record:
            # 未构成定向检索：如实说明「本轮未计入命中」，而不是静默计了/静默没计。
            _pf_note = ("本次 min-score=%s 未构成定向检索，**未计入命中**"
                        "（浏览不计命中）" % args.min_score)
    elif args.task_type:
        candidates = [e for e in entries if e.get("error_type") == args.task_type]
        candidates.sort(key=lambda e: e.get("hit_count", 0) * decay_weight(e, now), reverse=True)
        candidates = candidates[:n]
        raws = {}
        # 按任务类型检索同样是针对具体情境的定向检索，计命中
        if not args.no_record:
            recorded = bump_hits(candidates)
    else:
        # 无过滤 = 纯历史排行榜浏览，与 top/list 同性质，不计命中。
        # 若在此计数，例行 preflight 会让头部条目无限自增，污染 prune 与排序信号。
        entries.sort(key=lambda e: e.get("hit_count", 0) * decay_weight(e, now), reverse=True)
        candidates = entries[:n]
        raws = {}
    if recorded:
        save_kb(kb)
    tips = [{
        "id": e["id"],
        "pattern": e["pattern"],
        "fix": e["fix"],
        "error_type": e.get("error_type", ""),
        "hits": e.get("hit_count", 0),
        "decay_weight": round(decay_weight(e, now), 3),
    } for e in candidates]
    for t in tips:
        if t["id"] in raws:
            t["score"] = round(raws[t["id"]], 3)
    out = {"ok": True, "preflight": tips, "total_active": len(entries), "recorded_hits": recorded}
    if not (args.keywords or args.task_type):
        out["note"] = ("未指定 --keywords/--task-type：这是历史排行榜浏览，"
                       "不计入 hit_count；要记录检索请用 --keywords 或 --task-type 精确定向。")
    elif _pf_note:
        # v1.10.7：min-score 未构成定向检索时，把「本轮未计命中」**说出来**。
        # 与上面那条 note 同为「静默改口径」的解药——不给提示，使用者会以为
        # 自己做了定向检索、命中数理应增长，从此对 hit_count 完全失去信任。
        out["note"] = _pf_note
    print(json.dumps(out, ensure_ascii=False, indent=2))


def main():
    parser = JsonArgumentParser(description="修复经验知识库（含去重与维护）")
    sub = parser.add_subparsers(dest="action")

    p_add = sub.add_parser("add", help="添加修复经验")
    p_add.add_argument("--pattern", required=True)
    p_add.add_argument("--fix", required=True)
    p_add.add_argument("--error-type", required=True, choices=ERROR_TYPES,
                       help="tool_error|code_error|logic_error|validation_error|other（受控枚举，见 common.ERROR_TYPES）")
    p_add.add_argument("--tags", default="")
    p_add.add_argument("--force", action="store_true", help="强制添加或更新重复条目")

    p_query = sub.add_parser("query", help="查询匹配经验")
    p_query.add_argument("--message", required=True)
    p_query.add_argument("--top", type=nonneg_int, default=3)
    p_query.add_argument("--min-score", type=float, default=0.0, help="最小匹配分数，低于此值的结果不返回（默认0，建议0.3）")

    p_list = sub.add_parser("list", help="列出所有经验")
    p_list.add_argument("--error-type", default="")
    p_list.add_argument("--sort", default="date", choices=["date", "hits"])

    p_top = sub.add_parser("top", help="按命中率或修复成功率排序的高频经验")
    p_top.add_argument("--n", type=nonneg_int, default=10)
    p_top.add_argument("--error-type", default="")
    p_top.add_argument("--sort", default="hits", choices=["hits", "success_rate"], help="排序维度：命中数或修复成功率")

    p_preflight = sub.add_parser("preflight", help="任务开始前预检：返回最值得注意的经验（命中数×时间衰减排序）")
    p_preflight.add_argument("--n", type=nonneg_int, default=5)
    p_preflight.add_argument("--keywords", default="", help="关键词，按 score_match 过滤")
    p_preflight.add_argument("--task-type", default="", help="按 error_type 过滤")
    p_preflight.add_argument("--min-score", type=float, default=0.2,
                             help="--keywords 的相关性门槛（只作用于原始匹配度，不影响老化衰减排序；默认0.2）")
    p_preflight.add_argument("--no-record", action="store_true",
                             help="只查看不记账：命中不累加 hit_count（纯预览时避免污染用例统计）")

    p_stale = sub.add_parser("mark-stale", help="标记经验为过时")
    p_stale.add_argument("--id", required=True)
    p_stale.add_argument("--reason", required=True)

    p_prune = sub.add_parser("prune", help="自动维护：清理低命中过时经验")
    # v1.9.7：改 nonneg_int。旧写法 type=int 放行负数，而负数在任何一处都没有合理语义
    # （`hits <= -5` 恒为假 = 静默变成「不因低命中判过时」，与 0 的行为**不同**却看不出来）。
    # 与 --top / --n / --days / --limit 等数值参数统一口径。
    p_prune.add_argument("--min-hits", type=nonneg_int, default=0,
                         help="命中数低于此值且超期则标记过时（默认 0；负数非法）")
    p_prune.add_argument("--dry-run", action="store_true")

    sub.add_parser("stats", help="知识库统计")

    p_export = sub.add_parser("export", help="导出知识库为 JSON/CSV")
    p_export.add_argument("--format", default="json", choices=["json", "csv"])
    p_export.add_argument("--out", required=True, help="输出文件路径")

    p_import = sub.add_parser("import", help="从 JSON/CSV 导入知识库")
    p_import.add_argument("--file", required=True, help="导入文件路径")
    p_import.add_argument("--mode", default="merge", choices=["merge", "replace"], help="merge 合并去重 / replace 整体替换")
    # v1.10.5 新增：replace 模式清空非空库时的显式确认开关（不可逆操作的唯一放行口）。
    p_import.add_argument("--force", action="store_true",
                          help="replace 模式下，确认用空导入清空现有知识库（不可逆）")

    args = parser.parse_args()
    # 子命令分派表（2026-10-13 重构）：新增命令只在此登记一处。
    # 此前是 13/10/9 条 if/elif 链 —— 同一形态重复数十行，漏写一条只会静默落到
    # `bare_invocation`，而登记表让「有哪些命令」在一处可见。
    _handlers = {
        "add": cmd_add, "query": cmd_query, "list": cmd_list, "top": cmd_top,
        "preflight": cmd_preflight, "mark-stale": cmd_mark_stale,
        "prune": cmd_prune, "stats": cmd_stats, "export": cmd_export,
        "import": cmd_import,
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
        # 写锁拿不到时不能抛栈了事：调用方（人或 Agent）需要的是可执行的下一步，
        # 而 traceback 会把信息埋在几百字节噪音里。
        print(json.dumps({
            "ok": False, "error": str(_e), "error_type": "lock_timeout",
            "action": "等待锁自动失效后重试；勿删除数据文件、勿绕过锁直接写入。",
        }, ensure_ascii=False, indent=2))
        raise SystemExit(2)
