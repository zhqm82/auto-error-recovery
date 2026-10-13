"""v1.9.9 补丁：error_logger.py 逐行精读（P2-3 第三份文件）的修复。

8 项修复，按主题分四组：
  A 组（非法数值参数的出口统一）① --limit ② --timeout ③ aer_wrap --timeout
  B 组（同一事实两个答案）    ④ archive 的 archived_total
  C 组（脏字段不得崩）        ⑤ verify 的 cwd ⑥ resolve 的 suggested_kb_ids
  D 组（脏值语义）            ⑦ resolve 的 kb_outcome 被 truthiness 决定
  E 组（指纹大杂烩桶）        ⑧ _FP_PHRASE_RE 的裸 denied
"""
import os

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
EL = os.path.join(ROOT, "auto-error-recovery", "scripts", "error_logger.py")
AW = os.path.join(ROOT, "auto-error-recovery", "scripts", "aer_wrap.py")


def patch(path, subs):
    raw = open(path, "rb").read().decode("utf-8")
    crlf = raw.count("\r\n") > 0
    s = raw.replace("\r\n", "\n")
    for i, (old, new) in enumerate(subs):
        n = s.count(old)
        assert n == 1, "%s sub#%d want 1 got %d :: %r" % (os.path.basename(path), i, n, old[:70])
        s = s.replace(old, new, 1)
    open(path, "wb").write((s.replace("\n", "\r\n") if crlf else s).encode("utf-8"))
    print("  ok %s (crlf=%s, %d 处)" % (os.path.basename(path), crlf, len(subs)))


# ============================================================ error_logger.py
EL_SUBS = []

# ---- ① --limit 改 nonneg_int，并删掉手写负数检查 ----
EL_SUBS.append((
    '''    p_query.add_argument("--limit", type=int, default=20)''',
    '''    # v1.9.9：改 `nonneg_int`。旧写法 `type=int` 放行负数，再由 `cmd_query` 手写一段
    # 检查兜住——于是**同一个参数**的两种非法取值给出**两种出口**：
    #   `--limit abc` → argparse（rc=2 + error_type=usage_error）
    #   `--limit -1`  → 手写检查（rc=0 + **无 error_type**）
    # 按 rc 判成败的调用方会把「参数被拒」读成「成功」。这正是 v1.9.4 收敛
    # 「stdout 恒为带 ok 的 JSON」时**没做完的另一半**（只统一了 stdout 形态，没统一 rc）。
    # `nonneg_int` 的 docstring 本就以 `--limit` 为「判据对但没推广」的先例，
    # 本轮把它推广到这里——负数在解析期即被挡住，手写检查随之删除。
    p_query.add_argument("--limit", type=nonneg_int, default=20)'''))

EL_SUBS.append((
    '''def cmd_query(args):
    # 负数 --limit 必须显式报错：records[:-1] 是合法切片，会静默返回「除最后一条以外的
    # 全部记录」——调用方拿到 count=19 以为自己要的是最多 1 条。静默给错数据是
    # 比崩溃更坏的失败，故一进「过滤前」就挡住。
    if args.limit is not None and args.limit < 0:
        print(json.dumps({"ok": False, "error": "--limit 不能为负数",
                          "limit": args.limit, "hint": "不限制条数请省略 --limit"},
                         ensure_ascii=False, indent=2))
        return
    records = _read_records()''',
    '''def cmd_query(args):
    # 负数 --limit 已由 argparse 的 `type=nonneg_int` 在**解析期**挡住（v1.9.9）：
    # rc=2 + `error_type=usage_error`，与 `--top` / `--days` / `--n` 等全部数值参数同口径。
    # 此处原先有一份手写检查，理由是「`records[:-1]` 是合法切片，会静默返回除最后一条以外
    # 的全部记录」。判据本身是对的，但**它与 argparse 是同一语义的两处实现**，于是产生了
    # 「同一参数两种非法取值、两种 rc」的分裂（见 main() 里 `--limit` 处的注释）。
    # 收敛到 argparse 一处后，这里不再需要第二份判据。
    records = _read_records()'''))

# ---- ② verify --timeout 改 nonneg_int ----
EL_SUBS.append((
    '''    p_verify.add_argument("--timeout", type=int, default=120, help="重跑超时秒数（默认 120）")''',
    '''    # v1.9.9：改 `nonneg_int`。旧写法放行 `--timeout -1`，而它会被原样交给
    # `subprocess.run(timeout=-1)` —— 实测立刻超时并报「重跑超时（-1s）」。
    # 报错本身是诚实的（不是静默失败），但**非法输入被静默接受**违反了
    # 「显式给的值必须被尊重；非法值必须显式拒绝」这一本技能对参数的总口径。
    p_verify.add_argument("--timeout", type=nonneg_int, default=120, help="重跑超时秒数（默认 120）")'''))

# ---- ④ archive 的 archived_total 走单一出口 ----
EL_SUBS.append((
    '''    print(json.dumps({
        "ok": True, "moved_count": len(moved_ids), "remaining": len(keep_lines),
        "archive_path": archive_log_path(), "archived_total": len(existing) + len(moved_lines),
        "message": "记录已移入归档且未删除；如需彻底清理请另行 purge。",
    }, ensure_ascii=False, indent=2))''',
    '''    print(json.dumps({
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
    }, ensure_ascii=False, indent=2))'''))

# ---- ⑤ verify 的 cwd 归一 ----
EL_SUBS.append((
    '''    cwd = rec.get("cwd") or None
    if cwd and not os.path.isdir(cwd):''',
    '''    # v1.9.9：`cwd` 是手工可编辑字段，必须经 as_str 归一。
    # 缺陷背景：v1.9.2 修好了同一函数里的 `command` 字段（`as_str(...).strip()`），
    # 却**漏掉了紧邻的兄弟字段 `cwd`** —— `os.path.isdir` 只捕获
    # `(OSError, ValueError)`，**不捕获 TypeError**，于是 `cwd: ["a"]` / `cwd: {"k":1}`
    # 直接抛 `TypeError: _path_isdir: path should be string, bytes, os.PathLike or integer`
    # → rc=1 + 裸栈，违反「stdout 恒为带 ok 的 JSON」契约。
    # **又一次「只修一个入口」**：同一个读路径、同一类脏数据，修了一个字段忘了另一个。
    # 字段完整性由断言 54a（逐字段点亮）盯着，其字段表**从 make_record 源码推导**，
    # 不再手抄——手抄的那张表曾漏掉 9 个字段，正是本条与下一条得以存活的原因。
    cwd = as_str(rec.get("cwd"), "") or None
    if cwd and not os.path.isdir(cwd):'''))

# ---- ⑥ resolve 的 suggested_kb_ids 归一 ----
EL_SUBS.append((
    '''            suggested = [i for i in (rec.get("suggested_kb_ids") or []) if i]''',
    '''            # v1.9.9：`suggested_kb_ids` 是手工可编辑字段，非列表时不可迭代。
            # 缺陷背景：旧写法 `(rec.get("suggested_kb_ids") or [])` —— `123 or []` 得到 `123`，
            # 于是 `for i in 123` 抛 `TypeError: 'int' object is not iterable`。
            # 实测 `resolve`（**写路径**）在 `suggested_kb_ids: 123` 上 rc=1 + 裸栈：
            # 记录改了一半、KB 计数也没记，而调用方只看到一堆栈。
            # 与 v1.9.2 修 `tokenize` 是同一缺陷类（脏数据击穿写路径），
            # 只是入口不同——故这里按「不可迭代即视为没有建议」处理，不猜测其语义。
            _raw_sug = rec.get("suggested_kb_ids")
            if not isinstance(_raw_sug, (list, tuple)):
                _raw_sug = []
            suggested = [i for i in _raw_sug if i]'''))

# ---- ⑦ kb_outcome 归一为 bool / None ----
EL_SUBS.append((
    '''            prev_outcome = rec.get("kb_outcome")  # True / False / None''',
    '''            # v1.9.9：`kb_outcome` 必须**严格**是 bool 或 None，不得交给 truthiness。
            # 缺陷背景：它由本工具写成 `rec["kb_outcome"] = success`（真 bool），但字段
            # 手工可编辑。`_adjust_outcome` 用 `if success:` 判方向，于是脏值按真值走：
            # 实测把 `kb_outcome` 改成 `0`（假值）后，旧贡献**不回退** ——
            # 库中 success_count 停在 1 而真实应为 0 → **成功率虚高**，
            # 正是 `increment_outcome` docstring 明确要防的那件事
            # （「翻转结果时旧计数残留导致成功率虚高」）。
            # 非 bool 的脏值**语义未知**，故视为「无上次记账」（None）——宁可少回退，
            # 也不按猜出来的方向改计数。
            _prev_raw = rec.get("kb_outcome")
            prev_outcome = _prev_raw if isinstance(_prev_raw, bool) else None'''))

# ---- ⑧ 指纹：裸 denied 收紧 ----
EL_SUBS.append((
    '''_FP_PHRASE_RE = re.compile(
    r"\\b(No such file|No module named|Permission denied|timed? ?out|connection refused|denied)\\b",
    re.I)''',
    '''# v1.9.9：把末位的裸 `denied` 收紧为 `access (?:is )?denied`。
# 缺陷背景：裸 `denied` 是**普通英文词**，与 v1.7.3 修掉的 `error`/`echo`/`exit`
# 属同一缺陷类——实测 4 条互不相关的消息全部塌缩进同一个指纹：
#   "user denied the permission request" / "access denied for user alice" /
#   "the server denied our request to upload" / "print denied"  →  code_error:denied
# 后果同 v1.7.3：hotspots.top_fingerprints 与 repeat_rate / regression_rate
# **失去区分力**。而真正需要兜住的两条英文短语是 `Permission denied`（已在列）
# 与 `Access denied` / `Access is denied`（Windows 常见），后者正是当初加裸 `denied`
# 的动机——故收紧为带 `access` 前缀的形式，兼顾两者。
_FP_PHRASE_RE = re.compile(
    r"\\b(No such file|No module named|Permission denied|access (?:is )?denied"
    r"|timed? ?out|connection refused)\\b",
    re.I)'''))

patch(EL, EL_SUBS)

# ============================================================ aer_wrap.py
AW_SUBS = [
    ('''from common import ERROR_TYPES, SEVERITIES, JsonArgumentParser  # noqa: E402  v1.9.4''',
     '''from common import (ERROR_TYPES, SEVERITIES, JsonArgumentParser,  # noqa: E402  v1.9.4
                    nonneg_int)   # argparse type= 校验器（v1.9.9：与全库数值参数同口径）'''),
    ('''    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT,''',
     '''    # v1.9.9：改 `nonneg_int`。旧写法放行 `--timeout -1`，它会被原样交给
    # `subprocess.run(timeout=-1)` → 立刻超时并报「命令执行超时（-1 秒）」。
    # 与 error_logger 的 `--timeout` 同批收敛，使**全库不再有裸 `type=int`**（元守卫 54d）。
    parser.add_argument("--timeout", type=nonneg_int, default=DEFAULT_TIMEOUT,'''),
]
patch(AW, AW_SUBS)
print("补丁完成")
