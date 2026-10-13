#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v1.9.8（self_review.py 逐行精读）的反向证明：7 变异 × 全套件。

用法：python _non_release/_mut53.py --mut M55 | --restore | --list
"""
import argparse
import hashlib
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = os.path.join(REPO, "auto-error-recovery", "scripts")
SR = os.path.join(S, "self_review.py")

MUTATIONS = {
    # \u2500\u2500 53b\uff1a\u53bb\u6389 LockTimeout \u515c\u5e95\uff08\u4e24\u5904\u66ff\u6362\uff1a\u6362\u6389\u5f02\u5e38\u7c7b + \u5b9a\u4e49\u5b83\uff09
    "M55": (SR, [
        ('    except LockTimeout as _e:',
         '    except _NeverRaised55 as _e:   # MUTANT M55'),
        ('if __name__ == "__main__":',
         '_NeverRaised55 = type("_NeverRaised55", (Exception,), {})\n'
         '\n'
         '\n'
         'if __name__ == "__main__":'),
    ], "53b", "\u53bb\u6389 LockTimeout \u515c\u5e95 \u2192 53b \u5e94\u8f6c\u7ea2\uff08\u88f8\u6808\uff09"),

    # \u2500\u2500 53c\uff1a\u65e0\u6761\u4ef6\u62a5 lock_timeout
    # ── 53c：报 lock_timeout —— **外科式**：只影响 `guardrails`
    # ⚠️ 初版无条件 `raise LockTimeout(...)`，使**所有** self_review 子进程都失败
    # → 套件在某处 `json.loads(stdout)` 上抛异常**整个崩掉**（输出里既无 `[FAIL]` 也无 `====`）——
    # 那样得到的不是证据而是一场中断。与 v1.9.5 的 M36 同一类：**变异必须只破坏它那一点**。
    "M56": (SR, [(
        '    try:\n'
        '        main()\n'
        '    except LockTimeout as _e:',
        '    if "guardrails" in __import__("sys").argv:   # MUTANT M56\n'
        '        print(json.dumps({"ok": False, "error_type": "lock_timeout"}))\n'
        '        raise SystemExit(2)\n'
        '    try:\n'
        '        main()\n'
        '    except LockTimeout as _e:',
    )], "53c", "无条件报 lock_timeout → 53c 应转红"),

    # \u2500\u2500 53a + 45e\uff1a\u6062\u590d `or 30`
    "M57": (SR, [(
        '    days = getattr(args, "days", 30)\n'
        '    # \u663e\u5f0f 0 = \u65e0\u95e8\u69db',
        '    days = getattr(args, "days", 30) or 30   # MUTANT M57\n'
        '    # \u663e\u5f0f 0 = \u65e0\u95e8\u69db',
    )], "53a/45e", "\u6062\u590d `getattr(...) or 30` \u2192 53a + 45e \u5e94\u8f6c\u7ea2"),

    # \u2500\u2500 53d\uff1a`kept` \u56de\u5230\u4e0d\u542b unreadable \u7684\u65e7\u7b97\u5f0f
    "M58": (SR, [(
        '    _on_disk = len(files) + len(unreadable)',
        '    _on_disk = len(files)   # MUTANT M58: \u6f0f\u7b97 unreadable',
    )], "53d", "`kept` \u6f0f\u7b97 unreadable \u2192 53d \u5e94\u8f6c\u7ea2"),

    # \u2500\u2500 53e\uff1a`kept` \u5fd8\u8bb0\u51cf\u53bb\u5df2\u5220\uff08\u8fc7\u5ea6\u4fee\u6b63\u7684\u53cd\u9762\uff09
    "M59": (SR, [(
        '    return removed, _on_disk - len(removed), failed, unreadable',
        '    return removed, _on_disk, failed, unreadable   # MUTANT M59',
    )], "53e", "`kept` \u4e0d\u51cf\u5df2\u5220 \u2192 53e \u5e94\u8f6c\u7ea2"),

    # \u2500\u2500 53f\uff1a`--keep` \u56de\u5230 type=int
    "M60": (SR, [(
        '    p_rep.add_argument("--keep", type=nonneg_int, default=0,',
        '    p_rep.add_argument("--keep", type=int, default=0,   # MUTANT M60',
    )], "53f", "`--keep` \u56de\u5230 type=int \u2192 53f \u5e94\u8f6c\u7ea2"),

    # \u2500\u2500 53g\uff1a_kb_summary \u56de\u5230\u81ea\u5df1\u7684\u7b97\u5f0f\uff08\u96f6\u6837\u672c\u7ed9 0.0\uff09
    "M61": (SR, [(
        '    _rate = success_rate(ts, tf)\n'
        '    rate = round(_rate, 3) if _rate is not None else None',
        '    rate = round(ts / (ts + tf), 3) if (ts + tf) else 0.0   # MUTANT M61',
    )], "53g", "_kb_summary \u96f6\u6837\u672c\u56de 0.0 \u2192 53g \u5e94\u8f6c\u7ea2"),
}


def md5_of(p):
    with open(p, "rb") as f:
        return hashlib.md5(f.read()).hexdigest()


def apply_mutation(mid):
    path, subs, expect, desc = MUTATIONS[mid]
    bak = path + ".bak53"
    if not os.path.exists(bak):
        with open(path, "rb") as f:
            data = f.read()
        with open(bak, "wb") as f:
            f.write(data)
    raw = open(path, "rb").read().decode("utf-8")
    crlf = raw.count("\r\n") > 0
    s = raw.replace("\r\n", "\n")
    before = md5_of(path)
    for old, new in subs:
        n = s.count(old)
        assert n == 1, "MUTANT %s: anchor want 1 got %d :: %r" % (mid, n, old[:70])
        s = s.replace(old, new, 1)
    open(path, "wb").write((s.replace("\n", "\r\n") if crlf else s).encode("utf-8"))
    print("MUTATED %s :: %s\n  file=%s\n  before=%s\n  after =%s\n  expect red: %s"
          % (mid, desc, os.path.relpath(path, REPO), before, md5_of(path), expect))
    return 0


def restore():
    bak = SR + ".bak53"
    if os.path.exists(bak):
        with open(bak, "rb") as f:
            data = f.read()
        with open(SR, "wb") as f:
            f.write(data)
        os.remove(bak)
        print("RESTORED %s md5=%s" % (os.path.relpath(SR, REPO), md5_of(SR)))
        return 0
    print("nothing to restore")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mut")
    ap.add_argument("--restore", action="store_true")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    if a.list:
        for k, v in MUTATIONS.items():
            print("%-4s \u2192 %-8s %s" % (k, v[2], v[3]))
        return 0
    if a.restore:
        return restore()
    if a.mut:
        if a.mut not in MUTATIONS:
            print("unknown %r" % a.mut)
            return 2
        return apply_mutation(a.mut)
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
