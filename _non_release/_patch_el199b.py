"""v1.9.9 补丁（续）：新增 common.as_bool 单一出口，并修正 error_logger 的 kb_outcome 归一。

为什么需要第二次补丁：初版把 `kb_outcome` 的脏值一律视为 None（「不回退」）。
对照实验证明那**不比旧实现好**——在「上次为 success、脏值是真值」时，
不回退会让 success_count 停在原地 = **成功率虚高**，正是 docstring 要防的那件事。
正确做法是**归一**：把 JSON 里常见的脏布尔形态映射回它显然的含义
（`"false"` 显然意为 False），而不是交给 Python 的真值语义。
"""
import os

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
COMMON = os.path.join(ROOT, "auto-error-recovery", "scripts", "common.py")
EL = os.path.join(ROOT, "auto-error-recovery", "scripts", "error_logger.py")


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


# ---------------------------------------------------------------- common.py
AS_BOOL = '''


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
'''

patch(COMMON, [(
    '''    if isinstance(v, str):
        return v
    if v is None:
        return default
    return str(v)
''',
    '''    if isinstance(v, str):
        return v
    if v is None:
        return default
    return str(v)
''' + AS_BOOL,
)])

# ---------------------------------------------------------------- error_logger.py
patch(EL, [
    ('''    read_failure_note,    # 「记录读不了」的机器可读告警（v1.9.5：接入只读巡检出口）''',
     '''    read_failure_note,    # 「记录读不了」的机器可读告警（v1.9.5：接入只读巡检出口）
    as_bool,              # 脏布尔值归一单一出口（v1.9.9：kb_outcome 不得交给真值语义）'''),
    ('''            # 非 bool 的脏值**语义未知**，故视为「无上次记账」（None）——宁可少回退，
            # 也不按猜出来的方向改计数。
            _prev_raw = rec.get("kb_outcome")
            prev_outcome = _prev_raw if isinstance(_prev_raw, bool) else None''',
     '''            # 归一（而非「一律当 None」）：`as_bool` 把 JSON 里无歧义的脏形态
            # （`"true"` / `"false"` / `"0"` / `"1"`）映射回其显然的含义，
            # 其余才回落 None。
            # ⚠️ 为什么不能简单视为 None：对照实验显示那**不比旧实现好** ——
            # 「上次为 success、脏值是真值」时不回退会让 success_count 停在原地，
            # 同样是成功率虚高。只有归一能给出正确结果（见 common.as_bool 的实测表）。
            prev_outcome = as_bool(rec.get("kb_outcome"))'''),
])
print("补丁（续）完成")
