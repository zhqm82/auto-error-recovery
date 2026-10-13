#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v1.9.3 修复的反向证明：「显式 0 被当缺省」缺陷族。

用法：python _non_release/_mut45.py --mut M15 | --restore | --list
"""
import argparse
import hashlib
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = os.path.join(REPO, "auto-error-recovery", "scripts")
COMMON = os.path.join(S, "common.py")
EL = os.path.join(S, "error_logger.py")
KB = os.path.join(S, "knowledge_base.py")
SR = os.path.join(S, "self_review.py")

MUTATIONS = {
    "M15": (EL, [(
        "    n = args.top",
        "    n = args.top or 5  # MUTANT M15: 恢复假值兜底",
    )], "45a/45e", "hotspots 恢复 `or 5` → 45a 与 45e 应转红"),

    "M16": (KB, [(
        "    top = args.top",
        "    top = args.top or 3  # MUTANT M16: 恢复假值兜底",
    )], "45a/45e", "kb query 恢复 `or 3` → 45a 与 45e 应转红"),

    "M17": (SR, [(
        "    if since_days is None:\n        return records",
        "    if not since_days:  # MUTANT M17: 0 跳过整个过滤\n        return records",
    )], "45b", "load_errors 的 `0` 跳过过滤 → 45b 应转红"),

    "M18": (COMMON, [(
        '    if v < 0:\n'
        '        raise ValueError("不得为负数（0 表示空集 / 零窗口 / 无门槛；省略该参数则用默认值）")\n',
        '    # MUTANT M18: 去掉负数校验\n',
    )], "45c", "去掉负数校验 → 45c 应转红"),

    "M19": (KB, [(
        'p_top.add_argument("--n", type=nonneg_int, default=10)',
        'p_top.add_argument("--n", type=nonneg_int, default=0)  # MUTANT M19',
    )], "45d", "kb top 默认改成 0 → 45d 应转红"),

    "M20": (SR, [(
        'def cmd_trend(args):\n    """复发趋势：每日错误数时间序列 + 近期 vs 前期根因对比（自进化证明）。"""\n'
        '    from collections import defaultdict\n    days = args.days',
        'def cmd_trend(args):\n    """复发趋势：每日错误数时间序列 + 近期 vs 前期根因对比（自进化证明）。"""\n'
        '    from collections import defaultdict\n    days = args.days or 30  # MUTANT M20',
    )], "45e", "重新引入 `or 30` → 45e 应转红"),
}


def md5_of(p):
    return hashlib.md5(open(p, "rb").read()).hexdigest()


def apply_mutation(mid):
    path, subs, expect, desc = MUTATIONS[mid]
    raw = open(path, "rb").read()
    crlf = raw.count(b"\r\n") > 0
    text = raw.decode("utf-8").replace("\r\n", "\n")
    before = hashlib.md5(raw).hexdigest()
    for old, new in subs:
        got = text.count(old)
        if got != 1:
            print("ANCHOR MISS: want 1 got %d\n  %r" % (got, old[:90]))
            return 3
        text = text.replace(old, new, 1)
    out = (text.replace("\n", "\r\n") if crlf else text).encode("utf-8")
    if hashlib.md5(out).hexdigest() == before:
        print("NO-OP")
        return 3
    bak = path + ".bak45"
    if not os.path.exists(bak):
        with open(bak, "wb") as f:
            f.write(raw)
    with open(path, "wb") as f:
        f.write(out)
    print("MUTATED %s :: %s\n  file=%s\n  before=%s\n  after =%s\n  expect red: %s"
          % (mid, desc, os.path.relpath(path, REPO), before, md5_of(path), expect))
    return 0


def restore():
    n = 0
    for path in (COMMON, EL, KB, SR):
        bak = path + ".bak45"
        if os.path.exists(bak):
            with open(bak, "rb") as f:
                data = f.read()
            with open(path, "wb") as f:
                f.write(data)
            os.remove(bak)
            print("RESTORED %s md5=%s" % (os.path.relpath(path, REPO), md5_of(path)))
            n += 1
    if not n:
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
            print("%-4s → %-8s %s" % (k, v[2], v[3]))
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
