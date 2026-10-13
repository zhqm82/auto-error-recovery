#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v1.9.7（knowledge_base.py 逐行精读）的反向证明：7 变异 × 全套件。

用法：python _non_release/_mut52.py --mut M48 | --restore | --list
"""
import argparse
import hashlib
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = os.path.join(REPO, "auto-error-recovery", "scripts")
KB = os.path.join(S, "knowledge_base.py")

# 缺陷 4 的 else 块全文（M53 把它整个换成 pass —— 外科式，不留未定义名）
_ELSE_BLOCK = (
    '    else:\n'
    '        # \u91cd\u8bd5\u8017\u5c3d\u4ecd\u672a\u8fbe\u76ee\u6807\uff08v1.9.7 \u4fee\u590d\uff09\uff1a**\u5fc5\u987b\u70b9\u540d**\uff0c\u4e0d\u5f97\u9759\u9ed8\u4e22\u4e00\u6b21\u547d\u4e2d\u3002\n'
    '        # \u4e0e v1.9.5 \u7684\u300c\u7559\u8bc1\u8ffd\u52a0\u5931\u8d25\u9010\u9879\u70b9\u540d\u300d\u540c\u4e00\u53e3\u5f84\u2014\u2014`_HIT_WRITE_ATTEMPTS` \u7684\u6ce8\u91ca\n'
    '        # \u5199\u7740\u300c\u9760\u91cd\u8bd5\u515c\u4f4f\uff0c\u800c\u4e0d\u662f\u9759\u9ed8\u4e22\u4e00\u6b21\u547d\u4e2d\u300d\uff0c\u4f46\u91cd\u8bd5**\u672c\u8eab\u4e5f\u53ef\u80fd\u5168\u90e8\u5931\u8d25**\uff0c\n'
    '        # \u90a3\u65f6\u65e7\u5b9e\u73b0\u76f4\u63a5 `return`\uff08\u8c03\u7528\u65b9\u62ff\u5230\u7684 tips \u4e0e\u547d\u4e2d\u672a\u843d\u76d8\u5b8c\u5168\u540c\u5f62\uff09\u3002\n'
    '        # \u547d\u4e2d\u8ba1\u6570\u662f prune \u5224\u300c\u957f\u671f\u96f6\u547d\u4e2d\u300d\u7684\u552f\u4e00\u4fe1\u53f7\uff0c\u9759\u9ed8\u4e22\u5931\u4f1a\u8ba9\u8be5\u4fe1\u53f7\u6c38\u4e0d\u5230\u8fbe\u3002\n'
    '        # \u8d70 stderr\uff08stdout \u7684 JSON \u5951\u7ea6\u4e0d\u53d7\u5f71\u54cd\uff09\uff0c\u5e76\u7ed9\u51fa\u53ef\u6267\u884c\u7684\u4e0b\u4e00\u6b65\u3002\n'
    '        sys.stderr.write(\n'
    '            "[aer] \u547d\u4e2d\u8ba1\u6570\u843d\u76d8\u672a\u786e\u8ba4\uff1a\u91cd\u8bd5 %d \u6b21\u540e\u4ecd\u672a\u8fbe\u76ee\u6807\u503c\uff0c\u672c\u6b21\u68c0\u7d22\u7684\u547d\u4e2d\u53ef\u80fd\u672a\u8ba1\u5165\u3002\\n"\n'
    '            "      \u76ee\u6807\u6761\u76ee\uff1a%s\\n"\n'
    '            "      \u5e76\u53d1\u5199\u5165\u8fc7\u5bc6\u65f6\u5c5e\u9884\u671f\uff1b\u82e5\u53cd\u590d\u51fa\u73b0\uff0c\u8bf7\u68c0\u67e5\u6570\u636e\u76ee\u5f55\u662f\u5426\u53ef\u5199\u3002\\n"\n'
    '            % (_HIT_WRITE_ATTEMPTS, ", ".join(sorted(target))))\n'
)

MUTATIONS = {
    # \u2500\u2500 52a\uff1aimport merge \u56de\u5230\u4e0d\u4f20 include_stale
    "M48": (KB, [(
        '            _dup, _dup_score = find_duplicate(kb, e.get("pattern", ""), e.get("fix", ""),\n'
        '                                              include_stale=True)',
        '            # MUTANT M48: \u56de\u5230\u4e0d\u4f20 include_stale\uff08\u4e0e stale \u6761\u76ee\u91cd\u590d\uff09\n'
        '            _dup, _dup_score = find_duplicate(kb, e.get("pattern", ""), e.get("fix", ""))',
    )], "52a", "import merge \u4e0d\u4f20 include_stale \u2192 52a \u5e94\u8f6c\u7ea2"),

    # \u2500\u2500 52c/52d\uff1a_success_rate \u96f6\u6837\u672c\u56de\u5230 0.0\uff08\u65e7\u884c\u4e3a\uff09
    "M49": (KB, [(
        '    denom = s + f\n'
        '    return (s / denom) if denom else None\n'
        '\n'
        '\n'
        'def _success_rate_sort_key(entry):',
        '    denom = s + f\n'
        '    return (s / denom) if denom else 0.0   # MUTANT M49: \u65e7\u884c\u4e3a\n'
        '\n'
        '\n'
        'def _success_rate_sort_key(entry):',
    )], "52c/52d", "_success_rate \u96f6\u6837\u672c\u56de 0.0 \u2192 52c/52d \u5e94\u8f6c\u7ea2"),

    # \u2500\u2500 52d\uff1a\u53e6\u4e00\u8fb9\uff08cmd_stats\uff09\u56de\u5230 0.0
    "M50": (KB, [(
        '    denom = total_success + total_fail\n'
        '    overall_rate = (total_success / denom) if denom else None',
        '    denom = total_success + total_fail\n'
        '    overall_rate = (total_success / denom) if denom else 0.0   # MUTANT M50',
    )], "52d", "cmd_stats \u96f6\u6837\u672c\u56de 0.0 \u2192 52d \u5e94\u8f6c\u7ea2\uff08\u4e24\u5904\u4e0d\u4e00\u81f4\uff09"),

    # \u2500\u2500 52e\uff1a\u4e00\u5f8b None\uff08\u8fc7\u5ea6\u6536\u7d27\uff09
    "M51": (KB, [(
        '    denom = s + f\n'
        '    return (s / denom) if denom else None\n'
        '\n'
        '\n'
        'def _success_rate_sort_key(entry):',
        '    denom = s + f\n'
        '    return None   # MUTANT M51: \u4e00\u5f8b None\n'
        '\n'
        '\n'
        'def _success_rate_sort_key(entry):',
    )], "52e", "_success_rate \u4e00\u5f8b None \u2192 52e \u5e94\u8f6c\u7ea2"),

    # \u2500\u2500 52f\uff1a--min-hits \u56de\u5230 type=int
    "M52": (KB, [(
        '    p_prune.add_argument("--min-hits", type=nonneg_int, default=0,',
        '    p_prune.add_argument("--min-hits", type=int, default=0,   # MUTANT M52',
    )], "52f", "--min-hits \u56de\u5230 type=int \u2192 52f \u5e94\u8f6c\u7ea2"),

    # \u2500\u2500 52g\uff1aconsult \u56de\u5230\u9759\u9ed8\uff08\u6574\u4e2a else \u4f53\u6362 pass\uff0c\u5916\u79d1\u5f0f\uff09
    "M53": (KB, [(
        _ELSE_BLOCK,
        '    else:\n'
        '        pass  # MUTANT M53: \u56de\u5230\u9759\u9ed8\uff08\u6574\u4e2a\u5904\u7406\u5668\u4f53\uff0c\u4e0d\u7559\u672a\u5b9a\u4e49\u540d\uff09\n',
    )], "52g", "consult \u56de\u5230\u9759\u9ed8 \u2192 52g \u5e94\u8f6c\u7ea2"),

    # \u2500\u2500 52h\uff1a\u65e0\u6761\u4ef6\u70b9\u540d
    "M54": (KB, [(
        '    for _attempt in range(_HIT_WRITE_ATTEMPTS):',
        '    sys.stderr.write("[aer] \u547d\u4e2d\u8ba1\u6570\u843d\u76d8\u672a\u786e\u8ba4\uff1aMUTANT M54\\n")\n'
        '    for _attempt in range(_HIT_WRITE_ATTEMPTS):',
    )], "52h", "\u65e0\u6761\u4ef6\u70b9\u540d \u2192 52h \u5e94\u8f6c\u7ea2"),
}


def md5_of(p):
    with open(p, "rb") as f:
        return hashlib.md5(f.read()).hexdigest()


def apply_mutation(mid):
    path, subs, expect, desc = MUTATIONS[mid]
    bak = path + ".bak52"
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
    bak = KB + ".bak52"
    if os.path.exists(bak):
        with open(bak, "rb") as f:
            data = f.read()
        with open(KB, "wb") as f:
            f.write(data)
        os.remove(bak)
        print("RESTORED %s md5=%s" % (os.path.relpath(KB, REPO), md5_of(KB)))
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
