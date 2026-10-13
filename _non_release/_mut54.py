#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v1.9.9（error_logger.py 逐行精读）的反向证明：9 变异 × 全套件。

用法：python _non_release/_mut54.py --mut M62 | --restore | --list
支持多文件（common / error_logger / aer_wrap），restore 会逐个还原。
"""
import argparse
import hashlib
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = os.path.join(REPO, "auto-error-recovery", "scripts")
EL = os.path.join(S, "error_logger.py")
AW = os.path.join(S, "aer_wrap.py")
CM = os.path.join(S, "common.py")

MUTATIONS = {
    # ── M62：`--limit` 回到 `type=int` + 恢复手写检查（rc=0）→ 54c 应转红
    "M62": (EL, [
        ('    p_query.add_argument("--limit", type=nonneg_int, default=20)',
         '    p_query.add_argument("--limit", type=int, default=20)'),
        ('    # 收敛到 argparse 一处后，这里不再需要第二份判据。\n'
         '    records = _read_records()\n'
         '    if args.type:',
         '    if args.limit is not None and args.limit < 0:\n'
         '        print(json.dumps({"ok": False, "error": "--limit 不能为负数",\n'
         '                          "limit": args.limit}, ensure_ascii=False))\n'
         '        return\n'
         '    records = _read_records()\n'
         '    if args.type:'),
    ], "54c", "`--limit` 回两种出口（rc=0 vs rc=2）→ 54c 应转红"),

    # ── M63：error_logger 的 `--timeout` 回 `type=int` → 54e 应转红
    "M63": (EL, [
        ('    p_verify.add_argument("--timeout", type=nonneg_int, default=120, '
         'help="重跑超时秒数（默认 120）")',
         '    p_verify.add_argument("--timeout", type=int, default=120, '
         'help="重跑超时秒数（默认 120）")'),
    ], "54e", "error_logger 的 --timeout 回 type=int → 54e 应转红"),

    # ── M64：aer_wrap 的 `--timeout` 回 `type=int` → 54e 应转红
    "M64": (AW, [
        ('    parser.add_argument("--timeout", type=nonneg_int, default=DEFAULT_TIMEOUT,',
         '    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT,'),
    ], "54e", "aer_wrap 的 --timeout 回 type=int → 54e 应转红"),

    # ── M65：archive 的 archived_total 回原始行数 → 54f 应转红
    "M65": (EL, [
        ('        # 故此处改为复用同一出口（写完后重读，代价 O(文件) 可接受）。\n'
         '        "archived_total": _archived_count(),',
         '        "archived_total": len(existing) + len(moved_lines),'),
    ], "54f", "archive 的 archived_total 回原始行数 → 54f 应转红"),

    # ── M66：verify 的 cwd 回裸取 → 54a 应转红
    "M66": (EL, [
        ('    cwd = as_str(rec.get("cwd"), "") or None',
         '    cwd = rec.get("cwd") or None'),
    ], "54a", "verify 的 cwd 回裸取 → 54a 应转红（裸栈）"),

    # ── M67：resolve 的 suggested_kb_ids 回裸取 → 54a 应转红
    "M67": (EL, [
        ('            _raw_sug = rec.get("suggested_kb_ids")\n'
         '            if not isinstance(_raw_sug, (list, tuple)):\n'
         '                _raw_sug = []\n'
         '            suggested = [i for i in _raw_sug if i]',
         '            suggested = [i for i in (rec.get("suggested_kb_ids") or []) if i]'),
    ], "54a", "resolve 的 suggested_kb_ids 回裸取 → 54a 应转红（裸栈）"),

    # ── M68：kb_outcome 回真值语义 → 54g 应转红
    "M68": (EL, [
        ('            prev_outcome = as_bool(rec.get("kb_outcome"))',
         '            prev_outcome = rec.get("kb_outcome")'),
    ], "54g", "kb_outcome 回真值语义 → 54g 应转红"),

    # ── M69：指纹短语表回裸 denied → 54h 应转红
    "M69": (EL, [
        ('    r"\\b(No such file|No module named|Permission denied|access (?:is )?denied"\n'
         '    r"|timed? ?out|connection refused)\\b",',
         '    r"\\b(No such file|No module named|Permission denied|timed? ?out|'
         'connection refused|denied)\\b",'),
    ], "54h", "指纹短语表回裸 denied → 54h 应转红"),

    # ── M70：make_record 去掉 fingerprint 固定键 → 54b 应转红（+ 链带红 8b）
    "M70": (CM, [
        ('        "fingerprint": extra.pop("fingerprint", "") or "",\n',
         ''),
    ], "54b", "make_record 去掉固定键 → 54b 应转红（+8b 链带红）"),
}

BAK = ".bak54"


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
    for path in (EL, AW, CM):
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
