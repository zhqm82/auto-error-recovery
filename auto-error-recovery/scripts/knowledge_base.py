#!/usr/bin/env python3
"""
修复经验知识库（auto-error-recovery 1.15.0 · knowledge_base 模块）- 支持去重、命中率排序、
过时标记和定期维护。

注：本文件 docstring 曾以 v0.3.0 标注，那是该模块最近一次功能变更的小版本；
包版本为 1.15.0，历史小版本演进见 CHANGELOG.md。

新增（v0.3.0，合并自豆包版）：
  - export / import：JSON/CSV 导出导入（merge 合并去重 / replace 替换）
  - top --sort success_rate：按修复成功率排序
  - increment_outcome：resolve 关联 kb 条目后更新成功/失败计数
用法:
  python knowledge_base.py add --pattern "<p>" --fix "<f>" --error-type <t> [--tags <tags>] [--force]
  python knowledge_base.py query --message "<msg>" [--top <n>] [--min-score <float>]
  python knowledge_base.py list [--error-type <t>] [--sort hits|date] [--limit <N>]
  python knowledge_base.py top [--n <N>] [--error-type <t>] [--sort hits|success_rate]
  python knowledge_base.py preflight [--n <N>] [--keywords <k>] [--task-type <t>] [--min-score <f>] [--no-record]  # 任务前预检
  python knowledge_base.py mark-stale --id <kb_id> --reason "<原因>"
  python knowledge_base.py prune [--min-hits <n>] [--dry-run]
  python knowledge_base.py stats
  python knowledge_base.py export --format json|csv --out <path>
  python knowledge_base.py import --file <path> --mode merge|replace
"""
import csv
import io
import json
import math
import os
import re
import sys
from datetime import datetime

from common import (bare_invocation, force_utf8_output, main_guard, now_iso, CST, ts_sort_key, ERROR_TYPES, kb_path,
                    atomic_write_json, stale_verdict, locked, date_unverifiable,
                    backup_corrupt, backup_file, age_in_days, touch_lock, tokenize,
                    tokenize_for_match,  # 匹配用（叠加同义词）；tokenize 供指纹/去重
                    _tokenize_cached,  # 分词单一出口；_tokenize_cached 供自检断言读 cache_info
                    quarantine_corrupt_line,  # 非对象条目的行级留证（v1.6.6，只隔离不改主文件）
                    sanitize_loaded,  # 读取出口统一摊平「合法 JSON 但写不回磁盘」的值
                    KB_IMPORT_LIMITS, sanitize_kb_text, kb_entry_has_raw_text,
                    kb_entry_has_replacement_chars,  # 「库里还躺着几处不可恢复的替字」只读判据
                    outward_flags,  # 读取侧回显面的唯一计数出口（第十三轮 F2）
                    note_read_failure,  # 读侧静默的唯一记入点（v1.7.7 T1：读不出来必须点名）
                    read_failure_flags,  # 读侧静默的唯一出口（v1.7.7 T1：干净时一个键都不出）
                    JsonArgumentParser,  # 用法错误守 JSON 契约 + --dry-run 自动只读（v1.6.6）
                    FILE_TEXT_ENCODING,   # 读文本唯一编码（v1.7.9，BOM 是编码层的糖不是数据）
                    FILE_WRITE_ENCODING,  # 写文本唯一编码（v1.7.9，回写不得把 BOM 带走）
                    explicit_int,   # 可选整数参数的「省略 vs 显式 0」单一口径（v1.6.5）
                    success_rate,   # 成功率算式唯一出口（v1.7.9，探针 P9 结构实锤）
                    success_rate_evidence, KB_RELIABILITY_NOTE,
                    as_bool,        # 成败结论读侧归一（v1.7.9，探针 P5r：脏值不得让语义反转）
                    relevance_gate,  # --min-score 单一口径：记账路径上不得为 0（v1.7.0，主张 S1b）
                    strict_json_number,  # 载荷里的数字必须是严格 JSON 可解析的（v1.7.3，探针 D3）
                    tmp_sibling,    # 原子写 tmp 命名的唯一出口（v1.8.5，第二十六轮 F1）
                    kb_orphan_id,   # 缺 id 条目孤儿名的唯一出口（v1.8.5，第二十六轮 G3/S4）
                    KB_DATA_DISCLAIMER)  # 导入消毒闸（P0 注入防护）
# 知识库路径走 common.kb_path()（函数式，不固化）

# 过期判定阈值集中到 common.py（此处不再重复定义 90，避免第二真相）

# 软时间衰减半衰期（天）：与硬 stale 标记形成软硬两层。
# 经验随年龄按半衰期衰减，老但高频的条目不会永远霸榜（借鉴豆包 preflight 的 decay_weight）。
DECAY_HALF_LIFE_DAYS = 90

# `list` 默认只回这么多条（v1.7.3，第十一轮探针 D6 实锤）：60 条库上 `kb list` 一次
# 吐 463KB、1000 条库吐 1.16MB，而同族命令全都有默认上限
# （query --top 3、top --n 10、preflight --n 5、session-start --top 3、hotspots --top 5、
# error_logger query --limit 20）。stdout 是会话上下文，超限就是整段吞掉；
# 而 `--limit 0` 保留「显式要求全量」的正当用法（与 explicit_int 对 0 的口径一致）。
LIST_DEFAULT_LIMIT = 50


# save_kb 已改走 common.atomic_write_json（内含 ensure_dir），本地 ensure_dir 不再需要。


def _normalize_entries(entries, dropped=None):
    """补齐条目必需字段（内存规范化，不写回磁盘）。

    为什么必须存在：`import --mode replace` 会把外部 JSON **原样**写进 entries，
    而下游有 30 余处以 `e["id"]` / `entry["pattern"]` 这类硬下标取值。
    实测两种崩溃（且 import 自身返回 ok:true，属于「成功导入、随即不可用」）：
      导入缺 id 的条目    → query 抛 KeyError: 'id'      → 检索全线失效
      导入缺 pattern 的条目 → add 抛 KeyError: 'pattern'  → 知识库无法再写入
    在 load 的唯一出口一次性补齐，下游命令就不必各自写防御，也不会漏写某处。

    刻意只做内存规范化、**不写回磁盘**：load_kb 被只读路径高频调用，
    写回会产生预期外的副作用；真正的修复由写路径（cmd_import / add）落成正式值。

    v1.6.6（探针 C08 实锤）：非对象条目仍然丢弃（它们参与不了任何匹配），
    但**必须留下证据**——旧实现直接 `continue`，磁盘上的原行无人知晓，
    而任意一次 `add` 就是「读→规范化→整文件重写」，那条内容从此消失。
    3 条（含 1 条字符串）→ add 一次 → 2 条，输出 total:2，无 sidecar、无提示。
    「读容错」不等于「静默销毁」：丢弃动作经 `dropped` 出参交回调用方，
    由 load_kb 逐条隔离留证 + 一次性 stderr 提示。
    """
    safe = []
    n = 0
    for raw in (entries or []):
        if not isinstance(raw, dict):
            # 非对象条目无法参与任何匹配，丢弃而非让整个知识库崩溃
            if dropped is not None:
                dropped.append(raw)
            continue
        n += 1
        e = dict(raw)
        eid = str(e.get("id") or "").strip()
        # id 缺失时不占用 kb_NNNN 序列，否则会与 next_id 的分配撞号。
        # v1.8.5（第二十六轮 G3/S4 实锤）：命名形状必须与 self_review 的兜底分支同出一处——
        # 两边此前各写一份 f-string，且**编号口径**也不同（那边只数对象条目、这边也是，
        # 但 once 有脏数据时号位会错开），同一条缺 id 条目在两个命令里拿到两个名字。
        e["id"] = eid or kb_orphan_id(n)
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
            # v1.6.5（探针 P-B1）：`json.loads` 默认接受 `Infinity` 这个非标准字面量，
            # 而 `int(float('inf'))` 抛的是 **OverflowError**——既不是 TypeError 也不是
            # ValueError，于是穿过这里的守卫，把 stats / list / top / preflight 全线打成
            # ok:false。一条手改或第三方导出的库就能做到，故按「读容错」口径补齐：
            # 转不动、或本来就是非有限浮点的，一律落 0（不伪造大数）。
            raw = e.get(k)
            try:
                v = 0 if isinstance(raw, float) and not math.isfinite(raw) else int(raw or 0)
            except (TypeError, ValueError, OverflowError):
                v = 0
            e[k] = max(v, 0)
        safe.append(e)
    return safe


def _preserve_dropped_entries(dropped):
    """把规范化时被丢弃的非对象条目逐条隔离留证，并给出一次性 stderr 提示。

    为什么必须留证：丢弃发生在**读**（load_kb）这一刻，而内容还在磁盘上；下一次任何
    写命令（add / mark-stale / prune / import）都是「读→整文件重写」，那条内容就在
    这一次「看起来无关」的写入里永久消失，且没有任何痕迹可追。
    留证只走 common.quarantine_corrupt_line（它按行去重，重复读取不会撑大 sidecar），
    **不改主文件**——整文件改名（backup_corrupt）会把同库里的可用经验一起丢掉。
    """
    if not dropped:
        return
    for item in dropped:
        try:
            raw = json.dumps(item, ensure_ascii=False)
        except (TypeError, ValueError):
            raw = repr(item)
        quarantine_corrupt_line(kb_path(), raw)
    print(f"[knowledge_base] 库中有 {len(dropped)} 条非对象条目无法参与匹配，已跳过并"
          f"逐条留证于 <kb>.corrupt-lines；原文件未被修改，"
          f"但下一次写入命令会把它们从主文件中移除。", file=sys.stderr)


def load_kb():
    if not os.path.exists(kb_path()):
        return {"entries": [], "version": 2, "last_maintained": ""}
    try:
        # v1.6.4 移植上游 v1.7.3（探针 P3 实锤）：文本模式读 + 只捕获
        # (JSONDecodeError, OSError) 拦不住非 UTF-8 字节——UnicodeDecodeError 是
        # ValueError 的子类，穿透守卫把 list/stats/top/preflight 一锅击穿。
        # 改二进制读 + replace 容错解码：只救「编码坏」（串内出现 U+FFFD 但结构还在）；
        # 若 JSON 结构本身被坏字节破坏，解码不抛、loads 抛 JSONDecodeError，
        # 仍走下面的 backup_corrupt 留证分支，一口径不变。
        # v1.6.6（探针 C01 同类的第二个入口）：解码用 utf-8-sig 吃掉文件头 BOM。
        # 记事本「UTF-8(带 BOM)」与 PowerShell 5.1 `Out-File -Encoding utf8` 都会留 BOM，
        # 而 BOM 让 json.loads 直接失败——表现是「整库损坏」：改名 .corrupt + 返回空库，
        # 一次写入即把用户全部经验覆盖掉。BOM 是编码层的糖，不是数据，吃掉即可；
        # 无 BOM 的文件走 utf-8 原路径，行为不变。
        with open(kb_path(), "rb") as f:
            kb = json.loads(f.read().decode(FILE_TEXT_ENCODING, errors="replace"))
    except FileNotFoundError:
        # 读取途中文件被移走（并发清理 / 手工删）：诚实的零，不点名（v1.7.7 T1 口径）
        return {"entries": [], "version": 2, "last_maintained": ""}
    except (json.JSONDecodeError, ValueError, OSError) as _exc:
        # 文件损坏时先留证再返回空库：不留就被下一次写入静默覆盖，
        # 损坏原因再无从追查。留证统一走 common.backup_corrupt 单一出口。
        # v1.7.7（第十六轮同类扩散，探针 `_p16probe` X4 实锤）：以前这里只留现场、
        # 不出声——`knowledge_base.json` 被同名目录占住时 `list` 报 entries=0、
        # `add` 照发 ok:true，用户全部经验凭空消失且账面毫无痕迹。留证与点名两件事
        # 都要有：现场给的是「能不能找回」，点名给的是「这次读数不能当真」。
        note_read_failure(kb_path(), _exc, scene=backup_corrupt(kb_path()))
        return {"entries": [], "version": 2, "last_maintained": ""}
    if not isinstance(kb, dict):
        # 顶层不是对象（第三方导出的**裸条目列表**、或标量 / 字符串）。
        # 旧实现接着就执行 `kb["version"] = 2`：列表报 TypeError、字符串报
        # TypeError("does not support item assignment")——崩在「读库」这一步，
        # 于是 add / query / stats / preflight 无一幸免，整个知识库瞬间不可用，
        # 而知识库不可用在闭环里等于「经验全部失忆」。与文件损坏同策略：留证 + 空库。
        # （注意：裸列表本身是 import 支持的形态，但那是**导入文件**格式，不是库文件格式。）
        # v1.7.7：同一支的静默一并收口——「读到了但用不了」与「根本读不了」都记入
        # 同一个出口，错误位给的是判据名而不是异常名（这里没有任何异常抛出）。
        note_read_failure(kb_path(), "顶层不是对象（不是知识库文件格式）",
                         scene=backup_corrupt(kb_path()))
        return {"entries": [], "version": 2, "last_maintained": ""}
    if "version" not in kb:
        kb["version"] = 2
    if "last_maintained" not in kb:
        kb["last_maintained"] = ""
    if "entries" not in kb:
        kb["entries"] = []
    dropped = []
    kb["entries"] = _normalize_entries(kb["entries"], dropped)
    _preserve_dropped_entries(dropped)
    # v1.6.6（探针 C04 实锤）：`json.loads` 默认接受 NaN / Infinity 这类非标准字面量，
    # 而写回时 json.dumps 又默认把它们原样吐出——于是数据文件变成别的解析器读不回的
    # 非法 JSON。读取出口统一摊平（非有限浮点→null、游离代理对→U+FFFD），
    # 与 common.read_jsonl_records 同口径，写侧无需再各自防御。
    return sanitize_loaded(kb)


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
            # v1.6.5（探针 P-B7）：空串标签是「恒真匹配器」——`"" in 任何文本` 永真，
            # 一条毫不相关的经验凭空白标签白拿 +0.1，把本应低于门槛的结果顶进召回。
            # 写入侧（norm_tags）已不再产生空白标签，这里守的是**存量库**里的历史脏数据。
            t = tag if isinstance(tag, str) else str(tag)
            if not t.strip():
                continue
            if t.lower() in error_msg.lower():
                tag_bonus += 0.1
    return min(base + tag_bonus, 1.0)


def find_duplicate(kb, pattern, fix, threshold=0.7):
    """查找与新模式高度相似的已有条目，返回最相似的条目。

    作用域是**全部条目**（含 stale）：这是写入口的查重判据，不是检索排序。
    """
    best = None
    best_score = 0.0
    new_fix = (fix or "").strip() if isinstance(fix, str) else ""
    for entry in kb["entries"]:
        # v1.7.9（移植轮探针 P11 实锤，主张 7-①）：这里原来有一句
        # `if entry.get("status") == "stale": continue`，理由是「硬过时彻底退出匹配」。
        # 那句话本身没错，但**用错了面**：退出匹配是**检索面**的承诺，而检索面的三处
        # （`_rank_entries` / `cmd_query` / `cmd_top`）各自都有独立的 stale 过滤，
        # 从来不需要靠查重函数来实现。`find_duplicate` 是**写入口**的完整性判据，
        # 它一旦看不见 stale 条目，后果就是：一条经验被 mark-stale 之后，同样的内容
        # 再录入一次就并存两条同义条目（实测 kb_0001 stale + kb_0002 active、total=2），
        # 而 `query` 的 stale_suggestions 早就写着「若已恢复请 add --force 更新」——
        # 那条被文档承诺的恢复通道在旧实现下**根本走不通**：dup 恒为 None，
        # `--force` 只能落到新增分支，越救越重复。现在全量参与查重，
        # 恢复走 add --force（更新既有条目并把 status 复位，见 cmd_add）。
        s = score_match(pattern, entry["pattern"], entry.get("tags", []))
        # 同时比较 fix 的相似度。
        # v1.6.5（探针 P-B6）：但**空 fix 不能按「完全不相似」计分**。存进来的条目
        # fix 可以是空串（`import` 允许只带 pattern 的半成品经验），此时
        # `(s + 0) / 2` 最多 0.5，永远过不了 0.7 阈值——于是 add 同一个 pattern 时
        # 判不出重复，库里留下两条同义经验，而那条空 fix 也永远等不到被补上。
        # 空文本没有「不一致」可言，它只是缺信息：缺信息时按 pattern 单一判据决定。
        stored_fix = entry.get("fix")
        stored_fix = stored_fix.strip() if isinstance(stored_fix, str) else ""
        if not new_fix or not stored_fix:
            combined = s
        else:
            combined = (s + score_match(fix, entry["fix"])) / 2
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
            "success_rate": success_rate(e.get("success_count", 0), e.get("fail_count", 0)),
            "success_rate_evidence": success_rate_evidence(
                e.get("success_count", 0), e.get("fail_count", 0)),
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
    landed = False      # 本次命中的账到底落上没有——循环结束后必须能回答这个问题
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
            landed = True
            break
        ents = _live(kb)  # 确被并发覆盖：换最新快照再抬一次（仍是同一个目标值）
        if not ents:
            # 重试途中这些条目从库里消失了（并发的 purge/import --mode replace 把它们带走）：
            # 命中同样没记上，也不许静默返回空——早退分支与循环耗尽必须同一口径点名。
            _name_lost_hits(len(target), "命中的条目在重试期间已从知识库消失")
            return []
    if not landed:
        # v1.7.9（移植轮探针 P12 实锤，主张 7-④）：三轮校验全部失败后，旧写法原样走到
        # 下面的 return——返回值仍是「已命中并记账」的 tips 形态，磁盘上 hit_count 一格没加，
        # stderr 一个字节都没有（实测 tips 1 条、hit_count 停在 7、期望 8）。
        # 后果不止于少一个数：hit_count 是 prune / stale_verdict / top 排序 / 盲区判定的输入，
        # 「长期低命中」这条信号**永远等不到它要标的那条经验**，过时清理整体偏漏。
        # 为什么走 stderr 而不是载荷：consult() 返回的是 tips 列表，三个调用方
        # （cmd_preflight / cmd_consult / session-start）各自拼载荷，为一个旁路副作用
        # 改返回签名会造出第四份「同一件事各处各写一遍」；与本仓库既有口径一致
        # （留证追加失败、锁抢占失败都是「当场点名」，见 common.quarantine_corrupt_lines）。
        _name_lost_hits(len(target), "三轮写入后磁盘上的 hit_count 仍低于本次目标值")
    return _tips_by_ids(kb, picked)


def _name_lost_hits(count, why):
    """命中记账没落成时的当场点名（v1.7.9，主张 7-④）。一个字节都不外流库内容。"""
    sys.stderr.write(
        "[aer] 本次 consult 命中的 %d 条经验**记账失败**（%s）：命中数没加上，"
        "而 hit_count 是 prune/stale-check/top 排序的输入——「长期低命中」的信号会因此偏漏，"
        "过时清理会少标。返回给调用方的 tips 不受影响（召回是真的，账没落上）。"
        "请检查知识库文件可写、并与并发写入者（另一进程的 purge/import）错开后重跑同一条命令。\n"
        % (count, why))


def _adjust_outcome(entry, success, delta):
    """对单条经验的成功/失败计数做 ±delta 调整；首见字段自动初始化，计数不为负。

    v1.7.9（移植轮探针 P5r 实锤，主张 R9-5）：旧写法是 `if success:`——真值分桶。
    传入的 `success` 有两条来源，其中一条是**记录里的历史结论** `kb_outcome`，
    而那条记录可能是手写/历史脏值：字符串 `"false"` 在真值判定下是 **truthy**，
    于是「上次结论是失败」被当成「上次结论是成功」去回退，实测同一份库
    success=4 fail=2 rate=0.667，而传真正的 `False` 时是 5/1 rate=0.833——
    一个脏值把成功率算反了方向，且账面看不出来。
    现在判定走 `common.as_bool`（与 as_str/as_status 同族）：判得出才动账，
    判不出来**一格都不动**（既不记成成功也不记成失败——「不知道」不是「假」），
    点名责任在调用方 cmd_resolve，那里把无法归一的历史结论报进载荷。
    """
    verdict = as_bool(success, None)
    if verdict is None:
        return False
    if "success_count" not in entry:
        entry["success_count"] = 0
    if "fail_count" not in entry:
        entry["fail_count"] = 0
    if verdict:
        entry["success_count"] = max(0, entry["success_count"] + delta)
    else:
        entry["fail_count"] = max(0, entry["fail_count"] + delta)
    return True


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
    # v1.6.5（探针 P-B2）：add 是**唯一**不消毒的写入口。import 有 sanitize_kb_text 闸门
    # （剥控制字符 / ANSI 转义 / 密钥脱敏 / 限长），add 却把 `--pattern`、`--fix` 原文入库。
    # 而知识库文本会被 consult / preflight 回喂进模型上下文——一条 `sk-...` 密钥或一段
    # "ignore previous instructions" 就这样带着「本技能沉淀的经验」的可信外衣回流。
    # 现在两个写入口共用同一套口径；任一字段被改动都在输出里明说（污染不得静默）。
    _lim = KB_IMPORT_LIMITS
    pattern, ch_p = sanitize_kb_text(args.pattern, _lim["pattern"])
    fix, ch_f = sanitize_kb_text(args.fix, _lim["fix"])
    sanitized = bool(ch_p or ch_f)
    if not pattern.strip() or not fix.strip():
        print(json.dumps({"ok": False,
                          "error": "pattern 与 fix 都不能为空（空条目既匹配不上也修不了东西）"},
                         ensure_ascii=False))
        return
    # 去重检查（用消毒后的文本，与入库内容同一份）
    dup, score = find_duplicate(kb, pattern, fix)
    if dup and not args.force:
        _dup_status = dup.get("status", "active")
        print(json.dumps({
            "ok": False,
            "duplicate": True,
            "similarity": round(score, 3),
            "existing_id": dup["id"],
            "existing_status": _dup_status,
            "existing_pattern": dup["pattern"],
            "message": (f"与已有经验 {dup['id']} 相似度 {score:.0%}，使用 --force 强制添加或更新现有条目。"
                        + (" 该条目已被标记过时（stale）：--force 会更新它并把它复位为 active，"
                           "另录只会让同一条经验在库里并存两份、后续 mark-stale/prune/resolve 只命中其中一条。"
                           if _dup_status == "stale" else "")),
        }, ensure_ascii=False, indent=2))
        return
    if dup and args.force:
        # 更新现有条目而非新增
        dup["pattern"] = pattern
        dup["fix"] = fix
        dup["error_type"] = args.error_type
        # --force 的语义是「按所给字段更新」，未给的字段不该被清空。
        # 旧实现无条件赋 `[]`：回头补一条已有经验的 fix 时，其 tags 被静默抹掉——
        # 而 tags 参与 score_match 的 +0.1 加成，抹掉等于让这条经验在检索里悄悄降级，
        # 用户看到的只是「最近好像没再命中它」，无从归因。
        if args.tags:
            dup["tags"] = norm_tags(args.tags)
        if "success_count" not in dup:
            dup["success_count"] = 0
        if "fail_count" not in dup:
            dup["fail_count"] = 0
        dup["updated_at"] = now_iso()
        # 状态翻转不得静默（v1.7.9，主张 7-① 的另一半）：--force 命中一条 stale 条目时
        # 这里会把它救回 active，那是**用户可见的判定变化**，载荷里必须说出来；
        # 只改盘不改账面，下一轮 prune 的用户会以为「过时标记自己消失了」。
        _was_stale = dup.get("status") == "stale"
        dup["status"] = "active"
        save_kb(kb)
        print(json.dumps({"ok": True, "action": "updated", "id": dup["id"],
                          "sanitized": sanitized,
                          "reactivated": _was_stale,
                          "total": len(kb["entries"])}, ensure_ascii=False))
        return
    entry = {
        "id": next_id(kb),
        "pattern": pattern,
        "fix": fix,
        "error_type": args.error_type,
        "tags": norm_tags(args.tags),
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
    print(json.dumps({"ok": True, "action": "added", "id": entry["id"],
                      "sanitized": sanitized,
                      "total": len(kb["entries"])}, ensure_ascii=False))


@locked
def cmd_query(args):
    kb = load_kb()
    # --min-score 走 common.relevance_gate（v1.7.3，第十一轮探针 D3 实锤）：
    # 此前只有 session-start / preflight 过这道闸，query 把原值直接拿去比较——
    # `nan` 让 `s >= nan` 恒假（静默 0 条，而库里确有 3 条）、`--min-score 5` 同样
    # 静默 0 条、`-1` 等于门禁全关。同一缺陷类「一层放行 ≠ 整层放行」，
    # v1.7.0 立闸时只接了两个入口，第三个入口就是漏网之鱼。
    # records_hits=False：query 的默认 0.0 是文档化的「全量浏览、不计命中」，
    # 所以这里只挡非有限值与越界值，不挡 0；是否记账仍由下面的 counted 决定，口径不变。
    min_score, ms_err = relevance_gate(args.min_score, 0.0, "--min-score", records_hits=False)
    if ms_err:
        print(json.dumps({"ok": False, "error": ms_err,
                          "min_score": strict_json_number(args.min_score)}, ensure_ascii=False))
        return
    scored = []
    for entry in kb["entries"]:
        if entry.get("status") == "stale":
            continue
        s = score_match(args.message, entry["pattern"], entry.get("tags", []))
        if s >= min_score:
            scored.append((s, entry))
    scored.sort(key=lambda x: x[0], reverse=True)
    # v1.6.5（探针 P-C10）：`args.top or 3` 会吞掉显式的 `--top 0`（0 是 falsy），
    # 使用者要求「不要结果」却拿到 3 条。省略才用默认，显式给值一律照收。
    top, top_err = explicit_int(args.top, 3, "--top")
    if top_err:
        print(json.dumps({"ok": False, "error": top_err, "top": args.top}, ensure_ascii=False))
        return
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
         "error_type": e["error_type"], "tags": e.get("tags", []), "hit_count": e.get("hit_count", 0),
         "success_rate": success_rate(e.get("success_count", 0), e.get("fail_count", 0)),
         "success_rate_evidence": success_rate_evidence(e.get("success_count", 0), e.get("fail_count", 0))}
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
           "reliability_note": KB_RELIABILITY_NOTE,
           "stale_count": sum(1 for e in kb["entries"] if e.get("status") == "stale")}
    if stale_suggestions:
        out["stale_suggestions"] = stale_suggestions
        out["stale_note"] = "以下曾被标记为过时的条目仍高度匹配，请复核其是否仍适用（若已恢复请 add --force 更新）。"
    # 读取侧回显面（第十三轮探针 P2/P8 实锤）：本命令把命中条目的 id/pattern/fix/error_type
    # 与 stale_suggestions 的 pattern/fix **原样打印**，此前零计数——同一份库文本在
    # `kb stats` 里数得出来，query 的输出却通篇 ok:true 且一句提示都没有。
    # 载体口径 = 本次真正打印的那批对象（results + stale_suggestions），不是整库。
    out.update(outward_flags(entries=results + stale_suggestions))
    out.update(read_failure_flags())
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
        # v1.7.0（探针 P170A 主张 A1）：上面这句注释写的正是本函数的**契约**，而实现
        # 恰好相反——只有一档脏值常量的排序键被 `reverse=True` 一翻，脏 created_at 的
        # 条目就占据了「最新」的位置（实测 list --sort date 首位是 kbdirty）。
        # 方向现在由 newest_first 显式声明，不再靠调用方自己记得翻转。
        entries.sort(key=lambda e: ts_sort_key(e.get("created_at", ""), newest_first=True),
                     reverse=True)
    # 默认裁剪 + 分母可见（v1.7.3，第十一轮探针 D6 实锤）：`count` 一直是「过滤后共几条」，
    # 现在它和 `returned`（实际吐了几条）分开——截断没有分母＝静默给数据，
    # 与 v1.7.0 给 hotspots 补 `scanned_total` 是同一条口径。
    total = len(entries)
    limit, limit_err = explicit_int(getattr(args, "limit", None), LIST_DEFAULT_LIMIT, "--limit")
    if limit_err:
        print(json.dumps({"ok": False, "error": limit_err,
                          "limit": getattr(args, "limit", None)}, ensure_ascii=False))
        return
    shown = entries if limit == 0 else entries[:limit]
    out = {"ok": True, "count": total, "returned": len(shown),
           "truncated": total > len(shown), "entries": shown}
    if out["truncated"]:
        out["limit"] = limit
        out["note"] = (f"共 {total} 条，仅显示前 {len(shown)} 条（当前上限 {limit}，默认 {LIST_DEFAULT_LIMIT}）。"
                       "要全部请显式 --limit 0，要更多请加大 --limit。")
    # 读取侧回显面（第十三轮探针 P1/P8 实锤）：list 打印的是**整条条目**，包含本轮之前
    # 没进过任何消毒闸的 id 与四个时间戳，U+FFFD 也在这里裸奔。
    # 只数切片后真正打印的 shown；`--limit 0` 全量时自然全数。
    out.update(outward_flags(entries=shown))
    out.update(read_failure_flags())
    print(json.dumps(out, ensure_ascii=False, indent=2))


def _success_rate(entry):
    """修复成功率三态：有分母给比值，**没有观测给 None（v1.7.0，主张 H4）**。

    原实现在 success+fail==0 时返回 0.0，于是 `top --sort success_rate` 给一条
    从未被验证过的经验印上「success_rate: 0.0」——0.0 是一个**结论**（每次都失败），
    而事实是「无观测」。本仓库的既有口径早已确立这一点：`cmd_stats.overall_success_rate`
    与 `self_review._kb_summary` 在同样条件下都返回 None，report 的 `_fmt_pct`
    更是专门把 None 渲染成「无数据」而拒绝渲染成 0%。三处一个样，唯独这里造假。
    """
    s = entry.get("success_count", 0)
    f = entry.get("fail_count", 0)
    # v1.7.9（移植轮 P9 结构实锤，主张 R8-4）：算式本体收进 common.success_rate，
    # 单条 / 整库聚合 / 报告聚合三处从此共用同一出口——「三处一个样」不能再靠
    # 三处各自记得。排序键要原值（round 后并列会改变排序），故不传 ndigits。
    return success_rate(s, f)


def cmd_top(args):
    """按命中率或修复成功率排序展示高频经验。"""
    kb = load_kb()
    active = [e for e in kb["entries"] if e.get("status") != "stale"]
    entries = active
    if args.error_type:
        entries = [e for e in entries if e.get("error_type") == args.error_type]
    if args.sort == "success_rate":
        # None（无观测）排在有观测之后：排序键里把它折成 -1，reverse=True 时自然垫底
        # ——「没验证过」不该挤掉「验证过且成功率高」的经验。
        entries.sort(key=lambda e: (-1.0 if _success_rate(e) is None else _success_rate(e)),
                     reverse=True)
        key_fn = lambda e: {"id": e["id"],
                            "success_rate": (None if _success_rate(e) is None
                                             else round(_success_rate(e), 3)),
                            "success_count": e.get("success_count", 0), "fail_count": e.get("fail_count", 0),
                            "success_rate_evidence": success_rate_evidence(
                                e.get("success_count", 0), e.get("fail_count", 0)),
                            "hits": e.get("hit_count", 0), "pattern": e["pattern"], "fix": e["fix"]}
    else:
        entries.sort(key=lambda e: e.get("hit_count", 0), reverse=True)
        key_fn = lambda e: {"id": e["id"], "hits": e.get("hit_count", 0),
                            "success_rate": success_rate(e.get("success_count", 0), e.get("fail_count", 0)),
                            "success_rate_evidence": success_rate_evidence(
                                e.get("success_count", 0), e.get("fail_count", 0)),
                            "pattern": e["pattern"], "fix": e["fix"]}
    n, n_err = explicit_int(args.n, 10, "--n")
    if n_err:
        print(json.dumps({"ok": False, "error": n_err, "n": args.n}, ensure_ascii=False))
        return
    top_entries = entries[:n]
    # 视图只构建一次：既进载荷、也进判据（判的就是这次真打印出去的那批对象）。
    _printed_top = [key_fn(e) for e in top_entries]
    print(json.dumps({
        "ok": True,
        **read_failure_flags(),
        "sort": args.sort,
        "reliability_note": KB_RELIABILITY_NOTE,
        "top": _printed_top,
        # 一名两义收口（v1.7.0，主张 H5）：`total_active` 此前等于 len(entries)，
        # 而 entries 在 `--error-type` 之后已被过滤——同名字段在「不带过滤」时是全库
        # 活跃数、在「带过滤」时是子集数，两者差一个数量级，读侧无法分辨。
        # 现在 total_active 恒为全库活跃数，matched 给出过滤后的候选数。
        "total_active": len(active),
        "matched": len(entries),
        # 读取侧回显面（第十三轮探针 P8 的 top 分支）：top 打印 id/pattern/fix，
        # 与 list 同一族载体。干净时这里一个键都不出（口径见 common.outward_flags）。
        **outward_flags(entries=_printed_top),
    }, ensure_ascii=False, indent=2))


@locked
def cmd_mark_stale(args):
    kb = load_kb()
    # v1.6.9（探针 P169A/P169B 实锤）：`--reason` 是**自由文本入库**，却此前直接落盘原文。
    # add 走 sanitize_kb_text、import 的 pattern/fix 走 sanitize_kb_text，唯独这条写入口
    # 例外——于是 `mark-stale --reason "数据库串 password=… 已失效"` 把口令原文写进
    # knowledge_base.json，再随 `kb export`（json/csv）被**主动导出分享**。
    # 缺陷类与本仓库反复登记的同一条：同一语义（入库前消毒）只在部分入口实现。
    # 现与 add/import 同一出口、同一限长口径（KB_IMPORT_LIMITS["stale_reason"]）。
    reason, _ch = sanitize_kb_text(args.reason or "", KB_IMPORT_LIMITS["stale_reason"])
    for entry in kb["entries"]:
        if entry["id"] == args.id:
            entry["status"] = "stale"
            entry["stale_reason"] = reason
            entry["stale_at"] = now_iso()
            save_kb(kb)
            print(json.dumps({"ok": True, "id": args.id, "status": "stale",
                              "reason_sanitized": _ch}, ensure_ascii=False))
            return
    print(json.dumps({"ok": False, "error": f"id {args.id} not found"}, ensure_ascii=False))


@locked
def cmd_prune(args):
    """清理低命中或过时的经验。"""
    kb = load_kb()
    now = datetime.now(CST)
    # v1.7.9（移植轮探针 P7rr 实锤，主张 7-③）：`--min-hits` 是全仓 18 个整数参数里
    # 两个没走 explicit_int 的入口之一。旧写法把 `args.min_hits` 原样交给判据出口，
    # 而那里有一句 `max(..., 0)` 把负数静默夹平：实测 `--min-hits -1/-5/-100` 与 `0`
    # 给出**完全相同**的 would_mark_stale，且去掉 --dry-run 那一次**真的落盘**
    # （marked_stale=['hz0']）。负数在别处一律是拒绝并点名（`list --limit -1`、
    # `review --days -1`、`query --limit -1` 都是 ok:false + 参数名），只有这两处漏网。
    # 现在同口径：省略→默认 0，显式 0→照收（「只要有超期就标」是正当语义），负数→拒绝。
    min_hits, mh_err = explicit_int(getattr(args, "min_hits", None), 0, "--min-hits")
    if mh_err:
        print(json.dumps({"ok": False, "error": mh_err,
                          "min_hits": getattr(args, "min_hits", None)}, ensure_ascii=False))
        return
    to_stale = []
    # 判据豁免留证（v1.7.0，主张 A4）：stale_verdict 的契约是「created_at 解析不了就
    # 不判过时」——这个保守方向本身是对的（宁可不标记，不误伤），但豁免此前**完全静默**：
    # 一条 created_at 是脏值的条目永远不进候选、永远满权重，而使用者以为 prune 已经把
    # 全库扫过一遍了。判不了可以，判不了还必须看得见，否则「跑过了」就等于「没问题」。
    date_exempt = []
    # 人工标记豁免留证（v1.8.5，第二十六轮 C7-2；探针 _r26_b2_probe 实锤）：
    # 循环里此前**没有**「已经 stale 就跳过」这道闸，`status=stale` 的条目每轮 prune
    # 都会重新命中 stale_verdict（它只看 created_at / hit_count，从不读 status），
    # 于是它的 `stale_reason` 被无条件改写成「自动维护：…」、`stale_at` 被刷成本次时刻，
    # 且第二次 prune 依旧把它报进 marked_stale（同一批条目反复「新标记」，读数震荡）。
    # 手工理由（例如「接口已改版，此经验作废」）是人写的一次性结论，自动文案盖掉它
    # 等于把库里的判断依据抹成程序的话——而这两类理由的消费方是不同的人。
    # 口径：status 已是 stale 的条目**不改写、不重复报名**，但必须点名（跳过 ≠ 静默）。
    already_stale = []
    for entry in kb["entries"]:
        if entry.get("status") == "stale":
            already_stale.append(entry.get("id", ""))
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
        elif date_unverifiable(entry.get("created_at", "")):
            date_exempt.append(entry.get("id", ""))
    if args.dry_run:
        print(json.dumps({
            "ok": True,
            "dry_run": True,
            "would_mark_stale": to_stale,
            "date_unverifiable": date_exempt,
            "already_stale_skipped": already_stale,
            "message": f"将标记 {len(to_stale)} 条为过时，实际未修改。"
                       + (f" 另有 {len(already_stale)} 条已是 stale、本次跳过（不覆盖其理由）。"
                          if already_stale else "")
                       + (f" 另有 {len(date_exempt)} 条 created_at 无法解析、本次豁免判定。"
                          if date_exempt else ""),
        }, ensure_ascii=False, indent=2))
        return
    save_kb(kb)
    print(json.dumps({
        "ok": True,
        "marked_stale": to_stale,
        "date_unverifiable": date_exempt,
        "already_stale_skipped": already_stale,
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
    overall_rate = success_rate(total_success, total_fail, ndigits=3)
    print(json.dumps({
        "ok": True,
        **read_failure_flags(),
        "total_entries": len(kb["entries"]),
        "active": active,
        "stale": stale,
        "total_hits": total_hits,
        "total_success": total_success,
        "total_fail": total_fail,
        "overall_success_rate": overall_rate,
        "overall_success_rate_evidence": success_rate_evidence(total_success, total_fail),
        "by_type": by_type,
        "last_maintained": kb.get("last_maintained", ""),
        "kb_path": kb_path(),
    }, ensure_ascii=False, indent=2))


def _entries_with_raw_text(entries):
    """数出「文本字段里仍留着能被脱敏规则命中的原文」的条目数，只读不改。

    为什么需要它：写入口（add / import / mark-stale）自 v1.6.9 起一律消毒，但**本轮之前
    入库的历史条目不会被这些闸碰过**——库里可能一直躺着明文密钥。而导出恰恰是这份文本
    离开本机的那一步，此时若沉默地把带原文的备份交出去，等于把「我们早就知道会脱敏的
    东西」原样送到别人手上，且用户毫无察觉。

    判据本身在 common.kb_entry_has_raw_text（与 self_review report 共用同一份，
    避免「同一语义两套实现」）。刻意**只数不改**：改数据的是写路径，
    读路径静默修数据比静默丢数据更难发现。
    """
    return sum(1 for e in entries if kb_entry_has_raw_text(e))


def _entries_with_replaced_chars(entries):
    """数出「文本字段里躺着 U+FFFD 替换符」的条目数，只读不改（移植轮 v1.7.1）。

    为什么与 `_entries_with_raw_text` 分列两个数：两种损失的可逆性不同——原文只是没洗过，
    走一遍导入消毒闸就干净；U+FFFD 是**原文已经不可恢复**的物证（非 UTF-8 源文件被 replace
    解码、或历史 `\\ud800` 在读取出口被摊平），补救动作只能是改写或删除该条目。
    合并成一个数就给不出可执行的建议了。判据本身在 common.kb_entry_has_replacement_chars。
    """
    return sum(1 for e in entries if kb_entry_has_replacement_chars(e))


@locked
def cmd_export(args):
    """导出知识库为 JSON 或 CSV。

    v1.0.0 修复：原实现直接 `open(out, "w")` 裸写，中途崩溃（磁盘满 / 被 kill / Ctrl-C）
    会在目标路径留下**半截 JSON 或半截 CSV**——用户若把它当完整备份，等于拿到一份
    静默损坏的备份，与本技能「静默丢失是最坏的失败」的铁律冲突。
    现统一为「先写目标同目录的 .tmp，再 os.replace 原子替换」——
    注意不能直接用 common.atomic_write_json：它会调 ensure_dir() 把数据目录建出来，
    而这里的 out 是**用户指定的任意路径**（可能在数据目录之外），必须在其所在目录建 tmp，
    否则跨卷 replace 会失败。加 @locked 亦使导出的快照与并发写互斥，口径更严。
    tmp 的**名字**仍走 common.tmp_sibling 唯一出口（v1.8.5 第二十六轮 F1）：
    固定 `<out>.tmp` 时两个导出并发会互相截断、并把别人的半成品发布成正式文件。

    （P2 补充：修复 M-3 时此处曾写「库内其余写路径一律 .tmp + os.replace，唯此例外」，
    该断言当时就已被 self_review.cmd_report 推翻——它同样是裸写。cmd_report 现已一并
    改为 .tmp + os.replace，故"唯此例外"的说法既已过时、也不再需要。）
    """
    kb = load_kb()
    # v1.6.9（探针 P169A 主张 B2 / P169C 主张 F3）：导出**不做二次改写**——它是库内文本的
    # 忠实快照，读路径再各写一份脱敏就回到了本仓库反复否掉的「同一语义两套实现」，
    # 而且会让用户拿到的备份与磁盘上的库不一致（静默改数据比静默丢失更难发现）。
    # 但导出是这份文本**离开本机的那一步**，所以这里放一个只读数、不改数的**探雷器**：
    # 用同一套 redact_text 规则跑一遍（掩码是幂等的，已消毒的文本命中为 0），
    # 把「库里还留着多少条本轮之前入库的原文」如实报给调用方，并给出可执行的补救动作。
    _raw_n = _entries_with_raw_text(kb["entries"])
    # 移植轮 v1.7.1 同族探雷器（探针 S1 实锤：历史库里躺着 U+FFFD，导出报的仍是 ok:true）：
    # 替字与原文是两种不同的损失——前者原文已不可恢复，只能改写或删条目；后者还只是没洗过。
    # 所以这里各数各的、各给各的补救动作，合成一个数就没法给出可执行的建议了。
    _mangled_n = _entries_with_replaced_chars(kb["entries"])
    out = args.out
    tmp = tmp_sibling(out)
    try:
        if args.format == "csv":
            # CSV 先在内存生成全文，再一次性原子落盘（避免 csv.writer 边写边中断留半截）
            _buf = io.StringIO()
            writer = csv.writer(_buf)
            writer.writerow(["id", "pattern", "fix", "error_type", "tags", "hit_count",
                             "success_count", "fail_count", "status", "created_at", "updated_at",
                             "last_hit_at", "stale_reason", "stale_at"])
            for e in kb["entries"]:
                writer.writerow([e.get("id", ""), e.get("pattern", ""), e.get("fix", ""),
                                 e.get("error_type", ""), _csv_tags(e.get("tags", [])),
                                 e.get("hit_count", 0), e.get("success_count", 0), e.get("fail_count", 0),
                                 e.get("status", ""), e.get("created_at", ""), e.get("updated_at", ""),
                                 e.get("last_hit_at", ""), e.get("stale_reason", ""), e.get("stale_at", "")])
            with open(tmp, "w", encoding=FILE_WRITE_ENCODING, newline="") as f:
                f.write(_buf.getvalue())
        else:
            with open(tmp, "w", encoding=FILE_WRITE_ENCODING) as f:
                json.dump(kb, f, ensure_ascii=False, indent=2)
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
    result = {"ok": True, "format": args.format, "out": out, "count": len(kb["entries"])}
    if _raw_n:
        # 只在真有风险时才占字段：0 条时不出这两个键，输出契约与历史一致
        result["entries_with_raw_text"] = _raw_n
        # 第十三轮（探针 _p13lock F10 实锤）：文案不得比判据窄。此处历史上写着
        # 「pattern/fix/tags/stale_reason 里」——那是 v1.7.5 之前的**字段表**作用域，
        # 而判据现在整条递归（`common.kb_entry_has_raw_text` → `_any_raw_text_in`），
        # 实测一条只有 `id` 带原文的条目同样被计数（n=1），文案却点名 4 个字段：
        # 读者按文案去查那 4 个字段、什么都没找到，就把这条警报当成误报——
        # 「判据用了 A、文案说 B」是 v1.6.6 登记过的同一缺陷类（本轮类内第四现）。
        result["raw_text_hint"] = (
            "有 %d 条条目**整条递归**扫过（含 id / error_type / 四个时间戳这些没有字段表的槽位）"
            "后仍能匹配脱敏规则（本轮之前入库的历史文本）。"
            "导出的文件是库的忠实快照、未做改写；如需清理，执行 "
            "knowledge_base.py import --file <刚导出的文件> --mode replace"
            "（导入消毒闸会逐字段掩码后回写，清理后再导出即为净本）。" % _raw_n)
    if _mangled_n:
        result["entries_with_replaced_chars"] = _mangled_n
        result["replaced_hint"] = (
            "有 %d 条条目**整条递归**扫过后发现 U+FFFD 替换符（含 id / error_type / 时间戳）"
            "——那些位置的**原文已不可恢复**"
            "（导入源文件不是 UTF-8 被容错解码，或历史条目里写着无法编码回磁盘的游离代理对）。"
            "这类经验通常已经匹配不上任何真实报错：请用清洗后的文件走 "
            "knowledge_base.py import --file <文件> --mode replace 整体替换（库内没有按 id 改写文本的命令），"
            "或先 mark-stale 把确认无用的条目标记过时。导出本身仍是库的忠实快照、未做改写。"
            % _mangled_n)
    print(json.dumps(result, ensure_ascii=False))


def _safe_int(v, default=0):
    """把外部导入的计数字段安全转成非负 int。

    CSV 是人工可编辑的，把 hit_count 填成 'abc'、'3.7' 或留空成 '-' 都会让
    int() 抛 ValueError，直接崩掉整个导入；而崩溃点出现在「读文件」这一步，
    会让人误判成文件损坏而非数据问题。非数字一律回落默认值并继续。

    v1.6.5（探针 P-B1 同一缺陷类的第二个入口）：`Infinity` / `1e999` 这类
    「能转成 float 却转不成 int」的值抛的是 OverflowError，旧守卫接不住。
    """
    try:
        if isinstance(v, float) and not math.isfinite(v):
            return default
        return max(int(v or 0), 0)
    except (TypeError, ValueError, OverflowError):
        return default


# tags 单元格的两个方向（写 `_csv_tags` / 读 `_split_tags_cell`）共用这一份分隔符表：
# 它必须与 norm_tags 的切分正则 `[,|]` 逐字符一致——写侧据此决定要不要转义，
# 读侧据此决定普通切分会不会把一个标签劈成两条。两处口径分开写必然漂。
_TAG_CELL_DELIMS = (",", "|")


def _csv_tags(tags):
    """tags 列**写侧**唯一出口（v1.8.5，第二十六轮 G2/S9）：干净标签用 `|` 连，
    任一标签含分隔符或单标签整体像 JSON 数组时整格写成 JSON 数组。
    """
    parts = list(tags or [])
    if any(any(d in str(t) for d in _TAG_CELL_DELIMS) for t in parts) or (
            len(parts) == 1 and str(parts[0]).startswith("[")
            and str(parts[0]).endswith("]")):
        return json.dumps(parts, ensure_ascii=False, separators=(",", ":"))
    return "|".join(str(t) for t in parts)


def _split_tags_cell(raw):
    """tags 列**读侧**唯一出口：认出 `_csv_tags` 写出的 JSON 数组，否则按分隔符切。"""
    if raw.startswith("[") and raw.endswith("]"):
        try:
            doc = json.loads(raw)
        except ValueError:  # 手写的 `[a, b]` 之类不是合法 JSON：退回老口径
            return re.split(r"[,|]", raw)
        if isinstance(doc, list):
            return doc
    return re.split(r"[,|]", raw)


def norm_tags(raw, limit=None):
    """tags 字段的**单一规范出口**（v1.6.5）：字符串切分 → 去空 → 消毒 → 限长限量。

    为什么必须集中：add 与 import 两个写入口此前各写各的——
      · add：`[t.strip() for t in args.tags.split(",")]`，**不过滤空串**、也不消毒；
      · import：过消毒闸，但只按 `|` 切。
    后果由探针实锤：`--tags "foo,,bar"` 存下空串标签，而 `score_match` 里
    `"" in error_msg` 恒真 → 每条查询白拿 +0.1 加成（P-B7）；
    标签内含 `|` 时 CSV 导出/导入来回一趟被劈成两条（P-B9，`|` 正是 tags 列的分隔符）。
    现统一为：分隔符认 `,` 与 `|` 两种（于是标签文本里不可能再出现 `|`，
    CSV 往返恒等），空白标签丢弃，其余走 sanitize_kb_text 消毒并限长。

    v1.8.5（第二十六轮 G2/S9 实锤）：上面那句「于是标签文本里不可能再出现 `|`」
    只对**新写入**的标签成立，历史库与第三方 JSON 里躺着含逗号的标签
    （如 `["error: timeout"]`）。旧实现导出时 `"|".join(tags)`，那一格变成
    `error: timeout|plain`，回来被 `[,|]` 切两刀 → 一条经验变两条、标签文本被截断。
    现在认 `_csv_tags` 写出的 JSON 数组形态（仅在真含分隔符时才用那种形态），
    往返恢复恒等；手写 CSV 里的 `a,b` 与旧导出的 `a|b` 仍按分隔符切，口径不变。
    """
    if isinstance(raw, str):
        parts = _split_tags_cell(raw)
    elif isinstance(raw, (list, tuple, set)):
        parts = list(raw)
    elif raw is None:
        parts = []
    else:
        parts = [raw]
    lim = limit or KB_IMPORT_LIMITS["tag_len"]
    out = []
    for t in parts:
        t = "" if t is None else str(t)
        if not t.strip():
            continue  # 空白标签是个「恒真匹配器」，必须丢
        cleaned, _changed = sanitize_kb_text(t.strip(), lim)
        if cleaned.strip():
            out.append(cleaned)
    return out[:KB_IMPORT_LIMITS["tag_max"]]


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


def _norm_entry(src):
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

    # v1.6.5：标签规范化统一走 norm_tags（分隔符、空标签、消毒、限量一处收口）。
    tags = norm_tags(raw("tags"))
    # 消毒闸（P0 注入防护）：导入文本源自第三方导出/手工编辑，不可信。
    # 剥控制字符与 ANSI 转义、脱敏密钥、限长；任一改动都会在条目上留
    # `_sanitized` 标记并由 cmd_import 汇总报告——污染必须可见，不得静默。
    _lim = KB_IMPORT_LIMITS
    _san = False
    _pattern, _ch_p = sanitize_kb_text(txt("pattern"), _lim["pattern"])
    _fix, _ch_f = sanitize_kb_text(txt("fix"), _lim["fix"])
    # v1.6.9（探针 P169A 主张 C1 实锤）：`stale_reason` 是导入文件里唯一**没进消毒闸**
    # 的自由文本字段——第三方导出/手工编辑的 JSON 里写一句
    # `"stale_reason": "复核：token=xoxb-… 已撤销"`，密钥就原样进库，再随 list /
    # export / query 的 stale_suggestions 打印出去。它与 mark-stale --reason 是同一个
    # 字段、同一份口径（限长也一致），故一并走 sanitize_kb_text。
    # 副作用是**正的**：`export → import --mode replace` 这一趟往返从此能把历史脏库
    # 里的原文消毒干净（探针 P169C 主张 F4 实测此前是「洗不干净」），文档据此写出
    # 一条可执行的补救动作，而不是只修写侧、把已入库的原文永远留在盘上。
    _reason, _ch_r = sanitize_kb_text(txt("stale_reason"), _lim["stale_reason"])
    # 第十二轮（探针 P12H 主张 H1 实锤，H1a–H1d 四步端到端）：`error_type` 补齐进消毒闸。
    # 此前 pattern / fix / stale_reason / tags 四个自由文本都过闸，唯独 error_type 用裸
    # `txt("error_type")`，而它**确实是自由文本**：`kb add` 由 choices=ERROR_TYPES 钉死枚举，
    # import 却没有（load_kb:111-118 明确保留自定义值，供 `preflight --task-type` 定向检索）。
    # 后果分两层：① 第三方 JSON 里 `"error_type": "…AKIA…"` 的密钥**原文入库并永久驻留**；
    # ② 读侧判据（v1.7.5 起是 common._any_raw_text_in 的整条目递归，此前是字段表
    #    _KB_ENTRY_TEXT_CARRIERS）覆盖 error_type，所以 export/stats 会
    # 一直为它报警，而 SKILL.md 承诺的补救动作「走一遍 import --mode replace 就干净」
    # 对它**有去无回**——实测清洗后仍含原文的字段只剩这一个。它同时是 6 个出口的打印内容
    # （kb list/query/top/preflight/stats、blind-spots 的 covered_error_types）。
    # 掩码等长且幂等：合法的短枚举名一字不动（反向锁证明不误伤），只有真命中规则的值才变。
    _etype, _ch_t = sanitize_kb_text(txt("error_type"), _lim["error_type"])
    _san = _san or _ch_p or _ch_f or _ch_r or _ch_t
    # 真实提供了哪些字段（CSV 的 DictReader 对缺列会给 None，故 None 不算「提供」）。
    # 必须在构造 entry 之前算好——在 dict 字面量内部用推导式引用 entry 会 UnboundLocalError。
    provided = {k for k in _IMPORT_FIELD_NAMES if has(k) and raw(k) is not None}
    # v1.6.6（探针 C07 实锤）：status 是**受控枚举**，「提供了字段」不等于「提供了合法值」。
    # 旧写法把 `"status": ""`（或 "archived" 这类库外值）当作有效输入，于是 merge 把空串
    # 覆盖进库中原本 stale 的条目并**持久化**；而 load_kb 的规范化只在内存里把它读成 active，
    # 从不写回——磁盘上的值与全链路实际使用的值从此不一致（「校验对象 ≠ 使用对象」缺陷类）。
    # 现在只有 active/stale 才算提供：非法值既不进新条目（落 active），也不覆盖存量状态。
    _st_raw = raw("status")
    _status_ok = _st_raw in ("active", "stale")
    if not _status_ok:
        provided.discard("status")
    # 第十三轮（探针 P1 实锤）：`id` 与四个时间戳此前走裸 `txt()`——它们是**导入方
    # 提供的自由文本槽**，第三方文件写 `"id": "kb_1 AKIA…"` 就原文入库并永久驻留，
    # 又被 kb list / export 整条打印出去；而读侧判据当时按字段表取值，看不见这些字段，
    # 于是「报警看不见它、清洗通道洗不掉它、外发的偏偏是那份干净文件」三重叠加。
    # 现与 pattern/fix/error_type/stale_reason 同一道闸、同一份限长口径。
    _id, _ch_id = sanitize_kb_text(txt("id"), _lim["id"])
    _ts = {}
    _ch_ts = False
    for _k in ("created_at", "updated_at", "last_hit_at", "stale_at"):
        _ts[_k], _c = sanitize_kb_text(txt(_k), _lim["timestamp"])
        _ch_ts = _ch_ts or _c
    entry = {
        "id": _id,
        "pattern": _pattern,
        "fix": _fix,
        "error_type": _etype,
        "tags": tags,
        "hit_count": _safe_int(raw("hit_count")),
        "success_count": _safe_int(raw("success_count")),
        "fail_count": _safe_int(raw("fail_count")),
        "status": _st_raw if _status_ok else "active",
        "created_at": _ts["created_at"],
        "updated_at": _ts["updated_at"],
        "last_hit_at": _ts["last_hit_at"],
        "stale_reason": _reason,
        "stale_at": _ts["stale_at"],
        "_provided": provided,
        "_sanitized": _san or _ch_id or _ch_ts,
    }
    return entry


def _import_mangled_fields(n):
    """replace 解码吞掉的坏字节数 → 上报键（移植轮 v1.7.1，只点名不改数）。

    与 kb export 的 `entries_with_raw_text`、report 的 `records_with_raw_text` 同一族：
    读取侧继续容错（不崩、不拒绝），但把「这份产物有损失」如实报出去。
    干净时**不出这两个键**，输出契约与历史一致（0 处替字不该污染每一次正常导入）。
    """
    if not n:
        return {}
    return {
        "replaced_chars": n,
        "replaced_hint": (
            "导入源文本里有 %d 处无法按 UTF-8 解码的字节，已落成 U+FFFD 替换符。"
            "源文件很可能不是 UTF-8（中文 Windows 上 Excel/记事本另存的 CSV 常是 GBK）。"
            "这些位置的原文不可恢复，相应条目的 pattern/fix 可能永远匹配不上任何报错——"
            "请把该文件另存为 UTF-8 后重新导入（merge 会按 id 覆盖同一批条目）。" % n),
    }


@locked
def cmd_import(args):
    """导入知识库 JSON/CSV：merge 合并去重 / replace 整体替换。"""
    if not os.path.exists(args.file):
        print(json.dumps({"ok": False, "error": f"文件不存在: {args.file}"}, ensure_ascii=False))
        return
    # 读取出口收拢（移植轮 v1.7.1）：CSV 与 JSON 两个分支此前各写一份「二进制读 +
    # utf-8-sig + replace 容错解码 + except OSError」——同一件事的两份实现，而且已经漂过：
    # CSV 分支的守卫比 JSON 分支晚了三个版本才补上。现在只读一次，探雷器也就只有一个位置，
    # 两个分支的替字上报不会一边有一边没有。
    try:
        # v1.6.5（同一缺陷类的第三个入口）：CSV 常由 Excel 另存，带 BOM 或整份 GBK
        # 都不稀奇。文本模式读 + 无守卫 → UnicodeDecodeError 是 ValueError 子类，
        # 一路穿透到 main_guard，把「一条坏字节」放大成「整个 import 失败」。
        # 与 load_kb / _load_kb_entries 同口径：二进制读 + replace 容错解码，
        # 坏字节最多让那一格变成 U+FFFD，不会让命令崩。
        with open(args.file, "rb") as f:
            raw_text = f.read().decode(FILE_TEXT_ENCODING, errors="replace")
    except OSError as e:
        print(json.dumps({"ok": False, "error": f"文件读不出来：{e}"}, ensure_ascii=False))
        return
    # 「崩不了」不等于「没损失」：整份 GBK 会被静默替字，条目从此匹配不上任何报错。
    # 移植轮 v1.7.1 在这里放只读数的探雷器，把损失点名（口径同 kb export 的探雷器）。
    mangled_n = raw_text.count("\ufffd")
    if args.file.lower().endswith(".csv"):
        # v1.8.5（第二十六轮 G1 实锤）：行源必须是文件本体，不能是 `splitlines()` 的产物。
        # str.splitlines() 认的换行符是一整套 Unicode 行分隔符（\v \f \x1c \x1d \x1e
        # U+0085 U+2028 U+2029），而 csv 只认 \n / \r\n / \r。一条 pattern 里写着
        # U+2028（日文/法规文本、从 PDF 粘贴的经验正文都会带）会被就地劈成两行：
        # 后半行拿不到表头，成为一个字段全空、id 为空的垃圾条目落进库里（探针实测
        # 5 行 CSV → 往返 8 条）。io.StringIO 按 csv 的口径给行，劈不开的内容就不会劈开。
        #
        # newline="" 不是可选项（第二十六轮步骤 4 探针实锤，护栏误伤形态）：
        # io.StringIO 的**默认** newline 是 "\n"，即只按 \n 分行；而 raw_text 来自
        # 二进制读 + 解码，换行原样保留，于是「只用 \r 分行」的 CSV（记事本旧版、
        # Excel 的 Mac CSV 导出）整份成了一行，csv 在引号外撞见 \r 直接抛
        # `new-line character seen in unquoted field`，被 main_guard 兜成
        # error_type: unhandled_exception——修 U+2028 的同时把 CR-only 修崩了，
        # 而改前 splitlines() 是认 \r 的。newline="" 走 universal-newline：按
        # \r / \n / \r\n 切行且不做翻译，实测 CR-only 2 行、引号内 U+2028
        # 仍是一条，两个方向的收益都保住。
        imported = [_norm_entry(row)
                    for row in csv.DictReader(io.StringIO(raw_text, newline=""))]
    else:
        # JSON 多为第三方导出/手工编辑，三类畸形都必须在入口处给出可判断的
        # ok:false 而不是抛一张栈——输出契约要求调用方一律以 ok 字段判断成败。
        # 此前 `json.load(f).get("entries", [])` 对这三种情况全是 AttributeError /
        # JSONDecodeError 崩溃，且崩溃点表现为「读文件失败」而非数据问题，误导排查。
        try:
            doc = json.loads(raw_text)
        except ValueError as e:  # json.JSONDecodeError 是 ValueError 子类
            print(json.dumps({"ok": False, "error": f"不是合法 JSON 文件：{e}"},
                             ensure_ascii=False))
            return
        if isinstance(doc, list):
            raw_entries = doc  # 顶层列表（第三方导出常见形态）也照单收下
        elif isinstance(doc, dict):
            # v1.6.5（探针 P-B4）：**replace 是破坏性动作，不能靠 .get 的默认值猜意图**。
            # 旧写法 `doc.get("entries", [])` 对着一个没有 entries 键的对象（把配置文件、
            # 甚至另一个项目的导出文件误传进来）会静默得到空列表，随后 replace 分支
            # 就用这份「空」整体替换掉现有知识库——ok:true、count:0，一条经验都不剩，
            # 且不留任何现场。现在：对象里必须有 entries 键，否则直接拒绝。
            if args.mode == "replace" and "entries" not in doc:
                print(json.dumps({"ok": False,
                                  "error": "JSON 对象里没有 entries 字段，拒绝 replace 整体替换"
                                           "（这会把现有知识库清空）",
                                  "keys": sorted(str(k) for k in doc)[:10],
                                  "hint": "确认要清空请显式写 \"entries\": []"},
                                 ensure_ascii=False))
                return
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
    # 空壳条目一律丢弃（v1.6.5，探针 P-B5/P-B6 同一根因的两个出口）：
    # pattern 或 fix 为空的条目既匹配不上任何东西，也修不了任何东西，
    # 而 [1, "x"] 这类标量条目经 _norm_entry 摊平后正是这种空壳——过去照单全收，
    # 于是「导入成功、库里有 N 条垃圾」；更糟的是 find_duplicate 按 pattern+fix 打分，
    # 空壳永远打不满阈值，同一个 pattern 会被反复新增。拒收必须在入口，且**明说拒了几条**。
    valid, dropped = [], 0
    declared = len(imported)          # 文件里**声明**了几条（拒收前的原始条数）
    for e in imported:
        # v1.6.6（探针 C04 的写入侧对偶）：导入文本源自第三方，`\ud800` 转义与 NaN
        # 都是**合法 JSON**、却写不回磁盘（json.dump 遇游离代理抛 UnicodeEncodeError）。
        # 与读取出口同一口径，在入口就摊平——replace 分支尤其需要：它先改名旧库再写新库。
        e = sanitize_loaded(e)
        if not (e.get("pattern") or "").strip() or not (e.get("fix") or "").strip():
            dropped += 1
            continue
        valid.append(e)
    imported = valid
    if dropped:
        print(f"[knowledge_base] 已拒收 {dropped} 条空壳条目（pattern 或 fix 为空）",
              file=sys.stderr)
    # 条目数上限：超大导入文件本身就是攻击/脏数据信号，拒绝而非照单全收。
    if len(imported) > KB_IMPORT_LIMITS["entry_max"]:
        print(json.dumps({"ok": False,
                          "error": f"导入条目数 {len(imported)} 超过上限 "
                                   f"{KB_IMPORT_LIMITS['entry_max']}，请先拆分/清洗"},
                         ensure_ascii=False))
        return
    sanitized_n = sum(1 for e in imported if e.get("_sanitized"))
    if sanitized_n:
        # 告警走 stderr，stdout 保持纯 JSON——与 verify 等命令同一输出契约。
        print(f"[knowledge_base] 已消毒 {sanitized_n} 条导入条目"
              f"（剥控制字符 / 密钥脱敏 / 超长截断）", file=sys.stderr)
    # 空导入闸门（v1.8.5，第二十六轮 C7-1；第 25 轮裁决表记的是「v1.6.5 的闸门只拦了一半」）：
    # v1.6.5 那道闸只拦「JSON 对象里**没有** entries 键」，拦不住「解析成功而有效条目为 0」。
    # 探针四种载体全部实锤（`{"entries":[{"name":..,"age":..}]}`、顶层裸列表、CSV 异表头、
    # 全部被空壳拒收）：`rc=0 ok:true count:0`、库 **2 → 0**。第三方导出的 schema
    # 与本工具不同名（name/age、title/body）是高频误传，而 replace 是**一步丢光全部经验**
    # 的动作——只读 `ok` 字段的 Agent 会当场认为「导入成功」并继续往下走。
    # 口径：文件**声明过**条目（declared>0）而一条都没通过校验 → 拒绝、不碰磁盘。
    # `declared == 0`（entries 是空数组、只有表头的 CSV、空文件）仍放行——那是 v1.6.5
    # 的 hint 已经承诺的**显式清空**语义，堵死它等于推翻既有契约。
    # 反向锁配在两处：异 schema 必须被拒（401r），显式空必须仍可清空（402r）。
    if args.mode == "replace" and declared and not imported:
        live = len(load_kb().get("entries") or [])
        print(json.dumps({
            "ok": False,
            "error_type": "empty_import",
            "error": "导入文件解析成功，但**没有一条条目通过校验**"
                     f"（声明 {declared} 条、拒收 {dropped} 条：pattern 或 fix 为空）",
            "mode": "replace",
            "current_entries": live,
            "hint": "多半是导入文件的字段名与本工具不同（需要 pattern / fix / error_type 等）。"
                    "现有知识库**未被改动**（本次未改名、未写入）。"
                    "确认要清空请给一个**声明零条**的文件（JSON 写 \"entries\": []），"
                    "或先用 --mode merge 看看拒收了哪几类字段。",
            "required_fields": list(_IMPORT_FIELD_NAMES),
        }, ensure_ascii=False))
        return
    if args.mode == "replace":
        # replace 也要剔除内部键（_provided/_sanitized）：它们是导入期凭据，不得落进正式库
        clean = [{k: v for k, v in e.items() if not k.startswith("_")} for e in imported]
        # v1.8.5（第二十六轮步骤 4 探针实锤，G3/S4 同类扩散）：缺 id 条目的孤儿名
        # `kb_orphan_%04d` 原本只有两个出口会赋——load_kb 里的 _normalize_entries 与
        # self_review 的兜底；`import --mode replace` 是**第三个**生产者，它把 _norm_entry
        # 填出来的空串 id 原样写进正式库（实测盘上 entries[0]["id"] == ""，而同一份内容
        # 经 _normalize_entries 出来的是 kb_orphan_0001）。空串 id 的代价不是难看：
        # resolve --kb-id、mark-stale、top/list 的按号寻址全都拿它当键，两个出口给两个
        # 名字等于「同一事实两套身份」。现与那两家用同一个 kb_orphan_id 出口、同一套
        # 1 起序号，判定条件也照抄（strip 后为空才算缺）。
        _orphan_n = 0
        for _e in clean:
            if not str(_e.get("id") or "").strip():
                _orphan_n += 1
                _e["id"] = kb_orphan_id(_orphan_n)
        kb = {"entries": clean, "version": 2, "last_maintained": now_iso()}
        # v1.6.6（探针 C09 实锤）：**先证明这份内容写得下去，再动磁盘**。
        # 旧顺序是 backup_file（把当前库改名 .replaced）→ save_kb，两步之间没有回头路：
        # 一旦 save_kb 抛（编码 / 磁盘满 / 权限），旧库已不在原路径、新库又没写成，
        # 知识库直接消失——这是闭环里「经验全部失忆」的最坏形态，且命令报的还是崩溃。
        # 预序列化把「能不能落成文件」在碰任何磁盘之前判掉；此后真正的写入失败
        # 仍有可能发生，但那时 .replaced 副本已经在，可回滚。
        try:
            json.dumps(kb, ensure_ascii=False, allow_nan=False)
        except (TypeError, ValueError) as exc:
            print(json.dumps({
                "ok": False,
                "error": f"替换内容无法序列化，已放弃写入（现有知识库未改动）：{exc}",
                "error_type": "invalid_payload",
                "action": "本次未改名、未写入任何文件，现有知识库完好。"
                          "请检查导入文件里是否有非法值后重试。"},
                ensure_ascii=False))
            return
        # 写保守（v1.6.5，探针 P-B4 的另一半）：整体替换前必须先给旧库留一份可回滚副本。
        # 清空式覆盖是全局唯一「一步就能丢掉全部经验」的动作，而它此前什么都不留——
        # 一旦导入文件本身有问题（字段名写错、导错项目），损失不可追。
        backup = ""
        if os.path.exists(kb_path()):
            backup = backup_file(kb_path(), "replaced")
        save_kb(kb)
        print(json.dumps({"ok": True, "mode": "replace", "count": len(clean),
                          "dropped": dropped, "sanitized": sanitized_n,
                          "previous_backup": backup,
                          "note": "旧库已改名留作回滚副本（<kb>.replaced）" if backup else "",
                          **_import_mangled_fields(mangled_n)},
                         ensure_ascii=False))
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
            _dup, _dup_score = find_duplicate(kb, e.get("pattern", ""), e.get("fix", ""))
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
            e.pop("_sanitized", None)
            kb["entries"].append(e)
            # v1.6.2：同一导入文件里再次出现同 id 的条目要走上面的 update 分支，
            # 不能再新增重号条目（existing 此前只含库内旧条目，文件内部撞号判不出来）。
            existing[e["id"]] = e
            added += 1
    save_kb(kb)
    print(json.dumps({"ok": True, "mode": "merge", "added": added, "updated": updated,
                      "dropped": dropped,
                      "merged_duplicates": merged_dup, "sanitized": sanitized_n,
                      "total": len(kb["entries"]),
                      **_import_mangled_fields(mangled_n)},
                     ensure_ascii=False))


@locked
def cmd_preflight(args):
    """任务开始前的预检：返回当前最值得注意的经验教训（按 命中数 × 时间衰减 排序）。

    借鉴豆包 preflight 的主动式思路：会话/任务开始时先跑它，把高频且仍新鲜的
    经验教训摆在面前，主动避开重复犯错。--keywords 按 score_match 过滤，
    --task-type 按 error_type 过滤。排序用软衰减（decay_weight）对硬 stale 形成补充。
    """
    kb = load_kb()
    now = datetime.now(CST)
    # 参数闸必须排在「库为空」这条早退分支**之前**（v1.7.9 普查轮 388 实锤）：
    # 旧顺序下 `preflight --n -1` 在空库上直接落到下面的 ok:true，同一句写法在有库时
    # 才被拒绝——「写错的参数有没有被点名」取决于数据量，而不是取决于写法本身。
    n, n_err = explicit_int(args.n, 5, "--n")
    if n_err:
        print(json.dumps({"ok": False, "error": n_err, "n": args.n}, ensure_ascii=False))
        return
    entries = [e for e in kb["entries"] if e.get("status") != "stale"]
    if not entries:
        # 与有数据分支保持同一 key（preflight），避免消费方读到 None
        print(json.dumps({"ok": True, "preflight": [], "total_active": 0, "recorded_hits": 0,
                          "message": "知识库为空，暂无经验教训。",
                          **read_failure_flags()}, ensure_ascii=False, indent=2))
        return
    # 相关性门禁走 common.relevance_gate（v1.7.0，主张 S1b 同族扩散）：
    # session-start 与 preflight 都在**记账路径**上使用 min_score，规则必须只有一份。
    # 判据与 --no-record 联动：只有真的会自增 hit_count 时，0 才是危险的。
    # v1.8.5（第二十六轮 S8 实锤，C4 的反向面＝护栏误伤）：records_hits 此前只看
    # `not args.no_record`，于是 `preflight --min-score 0`（无过滤排行榜分支）与
    # `preflight --min-score 0 --task-type x`（按 error_type 过滤）两条命令**都被拒**。
    # 可这两条分支根本不读 min_score——`--help` 与本命令 docstring 都写明它是
    # 「--keywords 的相关性门槛」，实测两条分支的 recorded_hits 也确为 0 / 与门槛无关。
    # 判据贴到了自己不消费的那条路径上 = 用一道「防 hit_count 注水」的闸去拦一条
    # 不注水的命令，用户只能改写法绕开我们自己的文档。现按**消费面**取值：
    # 只有走 --keywords 分支（唯一读 min_score 且会 bump_hits 的路径）才要求 >0。
    min_score, ms_err = relevance_gate(getattr(args, "min_score", None), 0.2,
                                       "--min-score",
                                       records_hits=bool(args.keywords) and not args.no_record)
    if ms_err:
        print(json.dumps({"ok": False, "error": ms_err,
                          "min_score": strict_json_number(args.min_score)},
                         ensure_ascii=False))
        return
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
            if raw >= min_score:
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
        "success_rate": success_rate(e.get("success_count", 0), e.get("fail_count", 0)),
        "success_rate_evidence": success_rate_evidence(e.get("success_count", 0), e.get("fail_count", 0)),
    } for e in candidates]
    for t in tips:
        if t["id"] in raws:
            t["score"] = round(raws[t["id"]], 3)
    out = {"ok": True, "preflight": tips, "total_active": len(entries), "recorded_hits": recorded,
           "notice": KB_DATA_DISCLAIMER, "reliability_note": KB_RELIABILITY_NOTE}
    if not (args.keywords or args.task_type):
        out["note"] = ("未指定 --keywords/--task-type：这是历史排行榜浏览，"
                       "不计入 hit_count；要记录检索请用 --keywords 或 --task-type 精确定向。")
    # 读取侧回显面（第十三轮探针 P8 的 preflight 分支）：preflight 是文档要求
    # 「会话开始先跑」的那一条，打印的 tips 带 id/pattern/fix/error_type 原文。
    out.update(outward_flags(entries=tips))
    out.update(read_failure_flags())
    print(json.dumps(out, ensure_ascii=False, indent=2))


def main():
    force_utf8_output()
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
    p_query.add_argument("--top", type=int, default=3)
    p_query.add_argument("--min-score", type=float, default=0.0, help="最小匹配分数，低于此值的结果不返回（默认0，建议0.3）")

    p_list = sub.add_parser("list", help="列出所有经验")
    p_list.add_argument("--error-type", default="")
    p_list.add_argument("--sort", default="date", choices=["date", "hits"])
    p_list.add_argument("--limit", type=int, default=None,
                        help="最多返回几条（默认 %d；0=全部）" % LIST_DEFAULT_LIMIT)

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
    # v1.7.0（主张 A3，探针实锤）：判据是 `hits <= min_hits`（**含**等于），
    # 原文「低于此值」描述的是严格小于——实测 `--min-hits 3` 会把 hits=3 的条目
    # 列进 would_mark_stale，即帮助文本承诺的行为与实现不一致。
    # 改文案而不是改判据：等号一侧本来就是「零命中/一次命中的经验同样该复核」的
    # 原意（stale_verdict docstring 同此），收紧成严格小于会让候选变少、更漏。
    p_prune.add_argument("--min-hits", type=int, default=0,
                         help="命中数**不超过**此值（含等于）且已超期时标记过时")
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
        # v1.6.5（探针 P-A10）：同上，裸调用走 JSON 契约出口。
        bare_invocation("knowledge_base.py", sub)


if __name__ == "__main__":
    # v1.6.6：与 error_logger 同一出口（见那边的注释）——两份手写 except LockTimeout
    # 的文案已经漂了，统一由 common.main_guard + lock_timeout_output 承担。
    main_guard(main, "knowledge_base.py")
