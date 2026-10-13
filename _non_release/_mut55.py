#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v1.9.10（写侧脏记录类级普查）的反向证明：8 变异 × 全套件。

用法：python _non_release/_mut55.py --mut M71 | --restore | --list
"""
import argparse
import hashlib
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = os.path.join(REPO, "auto-error-recovery", "scripts")
EL = os.path.join(S, "error_logger.py")
SR = os.path.join(S, "self_review.py")
CM = os.path.join(S, "common.py")
RA = os.path.join(REPO, "auto-error-recovery", "test", "run_all.py")

MUTATIONS = {
    # ── 55d：`_ts_ok` 回 `(ts or "").strip()` → 55d 应转红
    "M71": (EL, [
        ('    raw = as_str(ts, "").strip()', '    raw = (ts or "").strip()'),
    ], "55d", "_ts_ok 回裸取 → 55d 应转红（5 个命令裸栈）"),

    # ── 55e：`_accept_guardrail` 的 fingerprint 回裸取 → 55e 应转红
    "M72": (SR, [
        ('if _as_str(r.get("fingerprint"), "").strip() == accept_fp]',
         'if (r.get("fingerprint") or "").strip() == accept_fp]'),
    ], "55e", "guardrails --accept 的 fingerprint 回裸取 → 55e 应转红"),

    # ── 55f 规则 A：`reflection_quality` 回裸取（普通 Name 形态）
    "M73": (CM, [
        ('    t = _text_or_empty(text).strip()', '    t = (text or "").strip()'),
    ], "55f", "reflection_quality 回裸取 → 55f 应转红（规则 A）"),

    # ── 55f 规则 A：`_tokenize_cached` 回裸取
    "M74": (CM, [
        ('    low = _text_or_empty(text).lower()', '    low = (text or "").lower()'),
    ], "55f", "_tokenize_cached 回裸取 → 55f 应转红（规则 A）"),

    # ── 55f 规则 A：`safe_package_name` 回 `(name or "").strip()`
    "M75": (CM, [
        ('    n = name.strip()', '    n = (name or "").strip()'),
    ], "55f", "safe_package_name 回 (name or \"\") → 55f 应转红（规则 A）"),

    # ── 55f 规则 A：`reverse_lock` 回裸取
    "M76": (SR, [
        ('    reverse_lock = _as_str(reverse_lock, "").strip()',
         '    reverse_lock = (reverse_lock or "").strip()'),
    ], "55f", "reverse_lock 回裸取 → 55f 应转红（规则 A）"),

    # ── 55a：`_find_duplicate` 里对 `message` 的**裸下标**取用 → 55a 应转红
    #     ⚠️ 初版用「去掉 `read_records` 的非对象行过滤」（M77）。实测那是**过宽**的变异：
    #     它破坏的是**单一读出口**，爆炸半径无界 —— 不仅 5 个命令崩，
    #     **套件自身的夹具机制**（38 块直接读日志文件）也跟着崩，
    #     于是套件两次在断言中途抛异常、**整个中断**（连汇总行都不打印），读数完全不可用。
    #     **变异必须只破坏它那一点** —— 换成下面这条外科式的：
    #     `_find_duplicate` 只在 `log` 里被调用，而 `missing-fields` 现场恰好没有 `message`。
    #     （顺带：那次中断暴露了套件自身 2 处「对读出口元素裸调 .get()」的弱点，已一并修掉。）
    "M79": (EL, [
        ('        score = _similarity(message, rec.get("message", ""))',
         '        score = _similarity(message, rec["message"])   # MUTANT M79'),
    ], "55a", "_find_duplicate 对 message 用裸下标 → 55a 应转红（missing-fields 现场）"),

    # ── 55c：**测试侧**变异 —— 把全字段脏现场的 id 改成非目标值
    #     （元守卫的主题就是「夹具自己」，故只能从夹具侧变异 ——
    #      与 v1.9.5 的 M23「从 SKILL.md 删掉载体声明」同类。）
    "M78": (RA, [
        ('            _DIRTY55 = {"kind": ["error"], "id": _TARGET55, "type": 3.14,',
         '            _DIRTY55 = {"kind": ["error"], "id": "not_e55", "type": 3.14,'),
    ], "55c", "全字段脏现场的 id 改成非目标值 → 55c 应转红"),
}

BAK = ".bak55"


def md5_of(p):
    with open(p, "rb") as f:
        return hashlib.md5(f.read()).hexdigest()


def apply_mutation(mid):
    path, subs, expect, desc = MUTATIONS[mid]
    bak = path + BAK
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
    any_done = False
    for path in (EL, SR, CM, RA):
        bak = path + BAK
        if os.path.exists(bak):
            with open(bak, "rb") as f:
                data = f.read()
            with open(path, "wb") as f:
                f.write(data)
            os.remove(bak)
            print("RESTORED %s md5=%s" % (os.path.relpath(path, REPO), md5_of(path)))
            any_done = True
    if not any_done:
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
