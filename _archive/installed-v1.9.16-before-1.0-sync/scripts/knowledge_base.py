#!/usr/bin/env python3
"""
修复经验知识库 v0.3.0 - 支持去重、命中率排序、过时标记和定期维护。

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
import argparse
import csv
import json
import os
import re
from datetime import datetime, timezone, timedelta

from common import (now_iso, CST, datetime_fromiso, ts_sort_key, ERROR_TYPES, kb_path,
                    atomic_write_json, stale_verdict, locked, LockTimeout,
                    backup_corrupt)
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
    n = 0
    for raw in (entries or []):
        if not isinstance(raw, dict):
            continue  # 非对象条目无法参与任何匹配，丢弃而非让整个知识库崩溃
        n += 1
        e = dict(raw)
        eid = str(e.get("id") or "").strip()
        # id 缺失时不占用 kb_NNNN 序列，否则会与 next_id 的分配撞号
        e["id"] = eid or f"kb_orphan_{n:04d}"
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
        with open(kb_path(), "r", encoding="utf-8") as f:
            kb = json.load(f)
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


def tokenize(text):
    text = text.lower()
    words = re.findall(r"[a-z_][a-z0-9_\-]{2,}", text)
    chinese = re.findall(r"[\u4e00-\u9fff]{2,}", text)
    return set(words) | set(chinese)


def score_match(error_msg, pattern, tags=None):
    msg_tokens = tokenize(error_msg)
    pat_tokens = tokenize(pattern)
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


def find_duplicate(kb, pattern, fix, threshold=0.7):
    """查找与新模式高度相似的已有条目，返回最相似的条目。"""
    best = None
    best_score = 0.0
    for entry in kb["entries"]:
        if entry.get("status") == "stale":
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
    """
    created = entry.get("created_at", "")
    if not created:
        return 1.0
    try:
        created_dt = datetime_fromiso(created)
    except (ValueError, TypeError):
        return 1.0
    age_days = (now - created_dt).days
    if age_days <= 0:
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
    for _attempt in range(_HIT_WRITE_ATTEMPTS):
        kb = load_kb()
        by_id = {e["id"]: e for e in kb["entries"]}
        targets = [by_id[i] for _, i in picked if i in by_id]
        if not targets:
            return []
        before = {e["id"]: e.get("hit_count", 0) for e in targets}
        bump_hits(targets)
        save_kb(kb)
        after = {e["id"]: e.get("hit_count", 0) for e in load_kb()["entries"]}
        if all(after.get(i) == v + 1 for i, v in before.items()):
            break
    return _tips_by_ids(load_kb(), picked)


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
            dup["tags"] = [t.strip() for t in args.tags.split(",")]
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
        "tags": [t.strip() for t in args.tags.split(",")] if args.tags else [],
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
    top = args.top or 3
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
    s = entry.get("success_count", 0)
    f = entry.get("fail_count", 0)
    denom = s + f
    return (s / denom) if denom else 0.0


def cmd_top(args):
    """按命中率或修复成功率排序展示高频经验。"""
    kb = load_kb()
    entries = [e for e in kb["entries"] if e.get("status") != "stale"]
    if args.error_type:
        entries = [e for e in entries if e.get("error_type") == args.error_type]
    if args.sort == "success_rate":
        entries.sort(key=_success_rate, reverse=True)
        key_fn = lambda e: {"id": e["id"], "success_rate": round(_success_rate(e), 3),
                            "success_count": e.get("success_count", 0), "fail_count": e.get("fail_count", 0),
                            "hits": e.get("hit_count", 0), "pattern": e["pattern"], "fix": e["fix"]}
    else:
        entries.sort(key=lambda e: e.get("hit_count", 0), reverse=True)
        key_fn = lambda e: {"id": e["id"], "hits": e.get("hit_count", 0), "pattern": e["pattern"], "fix": e["fix"]}
    n = args.n or 10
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
    denom = total_success + total_fail
    overall_rate = (total_success / denom) if denom else None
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


def cmd_export(args):
    """导出知识库为 JSON 或 CSV。"""
    kb = load_kb()
    out = args.out
    if args.format == "csv":
        with open(out, "w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["id", "pattern", "fix", "error_type", "tags", "hit_count",
                             "success_count", "fail_count", "status", "created_at", "updated_at",
                             "last_hit_at", "stale_reason", "stale_at"])
            for e in kb["entries"]:
                writer.writerow([e.get("id", ""), e.get("pattern", ""), e.get("fix", ""),
                                 e.get("error_type", ""), "|".join(e.get("tags", [])),
                                 e.get("hit_count", 0), e.get("success_count", 0), e.get("fail_count", 0),
                                 e.get("status", ""), e.get("created_at", ""), e.get("updated_at", ""),
                                 e.get("last_hit_at", ""), e.get("stale_reason", ""), e.get("stale_at", "")])
    else:
        with open(out, "w", encoding="utf-8") as f:
            json.dump(kb, f, ensure_ascii=False, indent=2)
    print(json.dumps({"ok": True, "format": args.format, "out": out, "count": len(kb["entries"])}, ensure_ascii=False))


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


def _norm_entry(src):
    """导入条目字段规范化的单一出口（CSV / JSON 两个分支共用同一字段集）。

    为什么必须集中：JSON 是第三方导出/手工编辑的，缺 id、缺 pattern、tags 写成列表、
    计数字段写成字符串都可能发生。此前 JSON 分支直接 append 原 dict，而 CSV 分支
    逐字段取值——同一份数据从两个入口进来结构不同，缺 pattern 的条目直到下游
    score_match(tokenize(None)) 才崩，离真正的数据源很远，极难定位。
    现在两个分支共用同一出口补齐同一字段集，坏数据在最靠近入口处就被摊平。
    """
    def raw(key, default=None):
        try:
            return src.get(key, default)
        except AttributeError:  # 条目根本不是 dict（如列表 / 标量）
            return default

    def txt(key, default=""):
        v = raw(key)
        if v is None:
            return default
        return v if isinstance(v, str) else str(v)

    _tags = raw("tags")
    if isinstance(_tags, list):
        tags = [str(t) for t in _tags if t]
    elif isinstance(_tags, str):
        tags = [t for t in _tags.split("|") if t]
    else:
        tags = []
    return {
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
    }


@locked
def cmd_import(args):
    """导入知识库 JSON/CSV：merge 合并去重 / replace 整体替换。"""
    if not os.path.exists(args.file):
        print(json.dumps({"ok": False, "error": f"文件不存在: {args.file}"}, ensure_ascii=False))
        return
    if args.file.lower().endswith(".csv"):
        imported = []
        with open(args.file, "r", encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                imported.append(_norm_entry(row))
    else:
        # JSON 多为第三方导出/手工编辑，三类畸形都必须在入口处给出可判断的
        # ok:false 而不是抛一张栈——输出契约要求调用方一律以 ok 字段判断成败。
        # 此前 `json.load(f).get("entries", [])` 对这三种情况全是 AttributeError /
        # JSONDecodeError 崩溃，且崩溃点表现为「读文件失败」而非数据问题，误导排查。
        try:
            with open(args.file, "r", encoding="utf-8") as f:
                doc = json.load(f)
        except ValueError as e:  # json.JSONDecodeError 是 ValueError 子类
            print(json.dumps({"ok": False, "error": f"不是合法 JSON 文件：{e}"},
                             ensure_ascii=False))
            return
        if isinstance(doc, list):
            raw_entries = doc  # 顶层列表（第三方导出常见形态）也照单收下
        elif isinstance(doc, dict):
            raw_entries = doc.get("entries", [])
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
    if args.mode == "replace":
        kb = {"entries": imported, "version": 2, "last_maintained": now_iso()}
        save_kb(kb)
        print(json.dumps({"ok": True, "mode": "replace", "count": len(imported)}, ensure_ascii=False))
        return
    # merge：同 id 更新，新 id 重新分配并追加
    kb = load_kb()
    existing = {e["id"]: e for e in kb["entries"]}
    added = 0
    updated = 0
    for e in imported:
        eid = e.get("id", "")
        if eid and eid in existing:
            cur = existing[eid]
            # 覆盖式 update 会把 imported 的 hit_count/success_count/fail_count 直接压过 live 累计值，
            # 一份较早的导出快照回导就会静默「倒扣」统计（实证：live 1 -> 合并 hit_count=2 快照后丢到 1）。
            # merge 的语义是「把导入数据并入当前库」，统计字段应取 max（内容字段以导入为准）。
            for _k in ("pattern", "fix", "error_type", "tags", "status", "last_hit_at", "stale_reason", "stale_at"):
                if _k in e:
                    cur[_k] = e[_k]
            for _k in ("hit_count", "success_count", "fail_count"):
                cur[_k] = max(cur.get(_k, 0), _safe_int(e.get(_k)))
            cur["updated_at"] = e.get("updated_at") or cur.get("updated_at", "")
            cur["id"] = eid
            updated += 1
        else:
            # 同样走 next_id，避免导入后 id 出现空洞时追加条目撞号
            e["id"] = next_id(kb)
            kb["entries"].append(e)
            added += 1
    save_kb(kb)
    print(json.dumps({"ok": True, "mode": "merge", "added": added, "updated": updated, "total": len(kb["entries"])}, ensure_ascii=False))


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
    n = args.n or 5
    recorded = 0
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
        if not args.no_record:
            recorded = bump_hits(candidates)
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
    print(json.dumps(out, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(description="修复经验知识库（含去重与维护）")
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
    p_query.add_argument("--top", type=int, default=3)
    p_query.add_argument("--min-score", type=float, default=0.0, help="最小匹配分数，低于此值的结果不返回（默认0，建议0.3）")

    p_list = sub.add_parser("list", help="列出所有经验")
    p_list.add_argument("--error-type", default="")
    p_list.add_argument("--sort", default="date", choices=["date", "hits"])

    p_top = sub.add_parser("top", help="按命中率或修复成功率排序的高频经验")
    p_top.add_argument("--n", type=int, default=10)
    p_top.add_argument("--error-type", default="")
    p_top.add_argument("--sort", default="hits", choices=["hits", "success_rate"], help="排序维度：命中数或修复成功率")

    p_preflight = sub.add_parser("preflight", help="任务开始前预检：返回最值得注意的经验（命中数×时间衰减排序）")
    p_preflight.add_argument("--n", type=int, default=5)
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
    p_prune.add_argument("--min-hits", type=int, default=0, help="命中数低于此值且超期则标记过时")
    p_prune.add_argument("--dry-run", action="store_true")

    sub.add_parser("stats", help="知识库统计")

    p_export = sub.add_parser("export", help="导出知识库为 JSON/CSV")
    p_export.add_argument("--format", default="json", choices=["json", "csv"])
    p_export.add_argument("--out", required=True, help="输出文件路径")

    p_import = sub.add_parser("import", help="从 JSON/CSV 导入知识库")
    p_import.add_argument("--file", required=True, help="导入文件路径")
    p_import.add_argument("--mode", default="merge", choices=["merge", "replace"], help="merge 合并去重 / replace 整体替换")

    args = parser.parse_args()
    if args.action == "add":
        cmd_add(args)
    elif args.action == "query":
        cmd_query(args)
    elif args.action == "list":
        cmd_list(args)
    elif args.action == "top":
        cmd_top(args)
    elif args.action == "preflight":
        cmd_preflight(args)
    elif args.action == "mark-stale":
        cmd_mark_stale(args)
    elif args.action == "prune":
        cmd_prune(args)
    elif args.action == "stats":
        cmd_stats(args)
    elif args.action == "export":
        cmd_export(args)
    elif args.action == "import":
        cmd_import(args)
    else:
        parser.print_help()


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
