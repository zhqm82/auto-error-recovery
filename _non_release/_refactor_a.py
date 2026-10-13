# -*- coding: utf-8 -*-
"""Batch A：机械型精简（零行为变更）。

1) common.py 新增 `sibling_module()`：收敛 error_logger(3) + self_review(4) 共 7 处
   「sys.path 去重插入 + 懒导入兄弟模块」样板。
2) error_logger.py 新增 `_records_since()`：收敛 query/stats/metrics 三处相同的
   「读全部 + --since 过滤」。
3) 移除 4 处未使用的导入（AST 实测「出现次数 ≤1」且全包无引用）。

全部改动为**等价重写**：不改变任何 CLI 行为、输出、退出码。
"""
import io
import os
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "auto-error-recovery")
S = os.path.join(ROOT, "scripts")


def read(p):
    with io.open(p, encoding="utf-8", newline="") as f:
        raw = f.read()
    assert "\r\n" not in raw, "%s 应为 LF" % p
    return raw


def write(p, s):
    with io.open(p, "w", encoding="utf-8", newline="") as f:
        f.write(s)


def sub(s, old, new, label, count=1):
    n = s.count(old)
    assert n == count, "[%s] 锚点命中 %d，期望 %d" % (label, n, count)
    return s.replace(old, new, count)


# --------------------------------------------------------------------------
# 1) common.py：新增 sibling_module
# --------------------------------------------------------------------------
P = os.path.join(S, "common.py")
s = read(P)
OLD = '''def ensure_dir():
    """确保数据目录存在。"""
    os.makedirs(data_dir(), exist_ok=True)


def now_iso():'''
NEW = '''def ensure_dir():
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


def now_iso():'''
s = sub(s, OLD, NEW, "common.sibling_module")
write(P, s)
print("✓ common.py：新增 sibling_module()")

# --------------------------------------------------------------------------
# 2) error_logger.py
# --------------------------------------------------------------------------
P = os.path.join(S, "error_logger.py")
s = read(P)

# 2a) 导入块：加 sibling_module；删未使用的 quarantine_corrupt_line
s = sub(s, """    ensure_dir,
    now_iso,""", """    ensure_dir,
    sibling_module,       # 同目录兄弟脚本的懒导入出口（七处 sys.path 守卫收敛）
    now_iso,""", "el: import sibling_module")
s = sub(s, """    archive_log_path,
    quarantine_corrupt_line,
    make_record,""", """    archive_log_path,
    make_record,""", "el: drop unused quarantine_corrupt_line")

# 2b) 新增 _records_since（放在 _ts_ok 之后、分词注释之前）
s = sub(s, """    return True


# 分词已收敛到 common.tokenize（v1.1.0 · 口径集中第 10 项）：""", '''    return True


def _records_since(since):
    """读取全部记录并按 `--since` 过滤 —— query / stats / metrics 共用的单一出口。

    收敛理由（2026-10-13）：这段「读 + since 过滤」此前在三个命令里各写一遍；
    再增一处带 `--since` 的命令时极易只改一处（本仓库的高频缺陷类）。
    """
    records = _read_records()
    if since:
        records = [r for r in records if _ts_ok(r.get("timestamp", ""), since=since)]
    return records


# 分词已收敛到 common.tokenize（v1.1.0 · 口径集中第 10 项）：''', "el: add _records_since")

# 2c) cmd_query 的 since 过滤改走单一出口
s = sub(s, """    records = _read_records()
    if args.type:
        records = [r for r in records if r.get("type") == args.type]""",
        """    records = _records_since(args.since)
    if args.type:
        records = [r for r in records if r.get("type") == args.type]""", "el: query read")
s = sub(s, """    if args.project:
        records = [r for r in records if r.get("project") == args.project]
    if args.since:
        records = [r for r in records if _ts_ok(r.get("timestamp", ""), since=args.since)]
    records.sort(key=_timestamp_sort_key, reverse=True)""",
        """    if args.project:
        records = [r for r in records if r.get("project") == args.project]
    records.sort(key=_timestamp_sort_key, reverse=True)""", "el: query since")

# 2d) cmd_stats
s = sub(s, """    records = _read_records()
    if args.since:
        records = [r for r in records if _ts_ok(r.get("timestamp", ""), since=args.since)]
    by_type = {}""",
        """    records = _records_since(args.since)
    by_type = {}""", "el: stats since")

# 2e) cmd_metrics
s = sub(s, """    records = _read_records()
    if args.since:
        records = [r for r in records if _ts_ok(r.get("timestamp", ""), since=args.since)]
    data = _compute_metrics(records)""",
        """    records = _records_since(args.since)
    data = _compute_metrics(records)""", "el: metrics since")

# 2f) _consult_kb：sys.path 守卫 -> sibling_module
s = sub(s, """    try:
        import sys as _sys
        _guard_dir = os.path.dirname(os.path.abspath(__file__))
        if _guard_dir not in _sys.path:
            _sys.path.insert(0, _guard_dir)  # 去重：避免重复插入让 sys.path 无界增长
        # 上方原本是一行裸 insert：每次调用都插一次，长驻进程里 sys.path 会不断膨胀。
        import knowledge_base
        return knowledge_base.consult(message, min_score=min_score, top=top)""",
        """    try:
        return sibling_module("knowledge_base").consult(
            message, min_score=min_score, top=top)""", "el: _consult_kb guard")

# 2g) cmd_log 的 auto-cause 块
s = sub(s, """        try:
            import sys as _sys
            _guard_dir = os.path.dirname(os.path.abspath(__file__))
            if _guard_dir not in _sys.path:
                _sys.path.insert(0, _guard_dir)  # 去重：避免重复插入让 sys.path 无界增长
            # 上方原本是一行裸 insert：每次调用都插一次，长驻进程里 sys.path 会不断膨胀。
            import error_analyzer
            _pats = error_analyzer.classify_error(args.message)
            if _pats:
                _ki = error_analyzer.extract_key_info(args.message)
                _rc = error_analyzer.infer_root_cause(_pats[0]["category"], _ki, args.message)""",
        """        try:
            _ea = sibling_module("error_analyzer")
            _pats = _ea.classify_error(args.message)
            if _pats:
                _ki = _ea.extract_key_info(args.message)
                _rc = _ea.infer_root_cause(_pats[0]["category"], _ki, args.message)""",
        "el: auto-cause guard")

# 2h) cmd_resolve 的 KB 懒导入
s = sub(s, """    # v1.9.3：提前导入 KB，在记贡献前校验显式 --kb-id 是否真实存在，避免绑定幽灵条目
    import sys as _sys
    _guard_dir = os.path.dirname(os.path.abspath(__file__))
    if _guard_dir not in _sys.path:
        _sys.path.insert(0, _guard_dir)  # 去重：避免重复插入让 sys.path 无界增长
    # 上方原本是一行裸 insert：每次调用都插一次，长驻进程里 sys.path 会不断膨胀。
    import knowledge_base as _kb
    found = False""",
        """    # v1.9.3：提前导入 KB，在记贡献前校验显式 --kb-id 是否真实存在，避免绑定幽灵条目
    _kb = sibling_module("knowledge_base")
    found = False""", "el: resolve guard")

write(P, s)
print("✓ error_logger.py：3 处守卫收敛 + since 单一出口 + 死导入移除")

# --------------------------------------------------------------------------
# 3) self_review.py
# --------------------------------------------------------------------------
P = os.path.join(S, "self_review.py")
s = read(P)
s = sub(s, """    ensure_dir,
    datetime_fromiso,""", """    ensure_dir,
    sibling_module,       # 同目录兄弟脚本的懒导入出口（七处 sys.path 守卫收敛）
    datetime_fromiso,""", "sr: import sibling_module")

s = sub(s, """    try:
        import sys as _sys
        _guard_dir = os.path.dirname(os.path.abspath(__file__))
        if _guard_dir not in _sys.path:
            _sys.path.insert(0, _guard_dir)  # 去重：避免重复插入让 sys.path 无界增长
        # 上方原本是一行裸 insert：每次调用都插一次，长驻进程里 sys.path 会不断膨胀。
        import knowledge_base
        return knowledge_base.load_kb().get("entries", [])""",
        """    try:
        return sibling_module("knowledge_base").load_kb().get("entries", [])""",
        "sr: _load_kb_entries guard")

s = sub(s, '''def _custom_rules_module():
    """动态取得 error_analyzer（沿用本文件既有的 sys.path 去重插入纪律）。"""
    import sys as _sys
    _guard_dir = os.path.dirname(os.path.abspath(__file__))
    if _guard_dir not in _sys.path:
        _sys.path.insert(0, _guard_dir)
    import error_analyzer as _ea
    return _ea''',
        '''def _custom_rules_module():
    """动态取得 error_analyzer（懒导入避免模块级成环；sys.path 守卫见 common.sibling_module）。"""
    return sibling_module("error_analyzer")''', "sr: _custom_rules_module guard")

s = sub(s, """    try:
        import sys as _sys
        _guard_dir = os.path.dirname(os.path.abspath(__file__))
        if _guard_dir not in _sys.path:
            _sys.path.insert(0, _guard_dir)  # 去重：避免重复插入让 sys.path 无界增长
        # 上方原本是一行裸 insert：每次调用都插一次，长驻进程里 sys.path 会不断膨胀。
        import error_analyzer
    except Exception:
        error_analyzer = None""",
        """    try:
        error_analyzer = sibling_module("error_analyzer")
    except Exception:
        error_analyzer = None""", "sr: _blind_spots_data guard")

s = sub(s, """    try:
        import sys as _sys
        _guard_dir = os.path.dirname(os.path.abspath(__file__))
        if _guard_dir not in _sys.path:
            _sys.path.insert(0, _guard_dir)
        import knowledge_base as _kb
        query = (args.keywords or "").strip() or task_type""",
        """    try:
        _kb = sibling_module("knowledge_base")
        query = (args.keywords or "").strip() or task_type""",
        "sr: session_start guard")

write(P, s)
print("✓ self_review.py：4 处守卫收敛")

# --------------------------------------------------------------------------
# 4) knowledge_base.py：删未使用的 datetime_fromiso
# --------------------------------------------------------------------------
P = os.path.join(S, "knowledge_base.py")
s = read(P)
s = sub(s, """    now_iso, CST, datetime_fromiso, ts_sort_key, ERROR_TYPES, kb_path,""",
        """    now_iso, CST, ts_sort_key, ERROR_TYPES, kb_path,""",
        "kb: drop unused datetime_fromiso")
write(P, s)
print("✓ knowledge_base.py：死导入移除")

# --------------------------------------------------------------------------
# 5) error_analyzer.py / auto_fix.py：删未使用的 argparse
# --------------------------------------------------------------------------
for f in ("error_analyzer.py", "auto_fix.py"):
    P = os.path.join(S, f)
    s = read(P)
    s = sub(s, "import argparse\nimport json\n", "import json\n", f + ": drop unused argparse")
    write(P, s)
    print("✓ %s：死导入移除" % f)

print("\nBatch A 完成。")
