"""v1.9.10 补丁（续）：`_accept_guardrail` 的 `reverse_lock` 归一。"""
import os

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
SR = os.path.join(ROOT, "auto-error-recovery", "scripts", "self_review.py")

raw = open(SR, "rb").read().decode("utf-8")
crlf = raw.count("\r\n") > 0
s = raw.replace("\r\n", "\n")

OLD = '''    reverse_lock = (reverse_lock or "").strip()'''
NEW = '''    # v1.9.10：`reverse_lock` 经 `_as_str` 归一。它是 `_accept_guardrail` 的**入参**
    # （CLI 侧来自 `args.reverse_lock`，但本函数也被断言 30 **进程内直接调用**）——
    # 非字符串会一路走到 `_validate_guardrail` 的 `rx.search(reverse_lock)` 上抛
    # `TypeError: expected string or bytes-like object`。出口自保，不靠调用方守规矩。
    reverse_lock = _as_str(reverse_lock, "").strip()'''
assert s.count(OLD) == 1, "anchor = %d" % s.count(OLD)
s = s.replace(OLD, NEW, 1)
open(SR, "wb").write((s.replace("\n", "\r\n") if crlf else s).encode("utf-8"))
print("已归一 reverse_lock（crlf=%s）" % crlf)
