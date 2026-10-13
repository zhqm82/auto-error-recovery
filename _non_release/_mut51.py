#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v1.9.6（P2-1 有损检测侧）的反向证明：7 变异 × 全套件。

用法：python _non_release/_mut51.py --mut M41 | --restore | --list
"""
import argparse
import hashlib
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = os.path.join(REPO, "auto-error-recovery", "scripts")
COMMON = os.path.join(S, "common.py")

# 旧载体表形态（M41 / M46 用它模拟「退回按字段名点名」）
_OLD_TABLE = (
    '    _T = ("message", "context", "command", "evidence", "resolution",\n'
    '          "reflection", "tool", "project", "task", "fingerprint", "type")\n'
    '    if not isinstance(rec, dict):\n'
    '        return 0\n'
    '    _tot = 0\n'
    '    for _k in _T:\n'
    '        _v = rec.get(_k)\n'
    '        if isinstance(_v, (list, tuple)):\n'
    '            _tot += sum(count_replacement_chars(x) for x in _v)\n'
    '        else:\n'
    '            _tot += count_replacement_chars(_v)\n'
    '    return _tot\n'
)

MUTATIONS = {
    # ── 记录侧退回「按字段名点名」：应同时点亮 51a（表外位置）与 39b（结构锁），
    #    并经 count_lossy_records → stats 点亮 51f（端到端可达性）。
    "M41": (COMMON, [(
        'def record_replacement_chars(rec):\n'
        '    """\u8be5**\u8bb0\u5f55**\u7684\u6709\u635f\u75d5\u8ff9\u5b57\u7b26\u6570\uff080 = \u5e72\u51c0\uff09\u3002**\u6574\u6761\u9012\u5f52\u626b**\uff0c\u4e0d\u4f9d\u8d56\u5b57\u6bb5\u540d\u3002"""\n'
        '    return scan_replacement_chars(rec)',
        'RECORD_TEXT_CARRIERS = ("message", "context", "command", "evidence", "resolution",\n'
        '                        "reflection", "tool", "project", "task", "fingerprint", "type")\n\n\n'
        'def _carrier_replacement_chars(rec, carriers):\n'
        '    # MUTANT M41: \u9000\u56de\u6309\u5b57\u6bb5\u540d\u70b9\u540d\uff08\u65e7\u8f7d\u4f53\u8868\u5f62\u6001\uff09\n'
        + _OLD_TABLE +
        '\n\ndef record_replacement_chars(rec):\n'
        '    return _carrier_replacement_chars(rec, RECORD_TEXT_CARRIERS)',
    )], "51a/39b/51f", "\u8bb0\u5f55\u4fa7\u9000\u56de\u6309\u8868\u67e5 \u2192 51a+39b+51f \u5e94\u8f6c\u7ea2"),

    # ── 不扫字典**键**：51a 的「nested dict KEY」位置应漏计。
    "M42": (COMMON, [(
        '            total += scan_replacement_chars(key, _depth + 1)\n'
        '            total += scan_replacement_chars(val, _depth + 1)',
        '            # MUTANT M42: \u4e0d\u626b\u5b57\u5178\u7684**\u952e**\n'
        '            total += scan_replacement_chars(val, _depth + 1)',
    )], "51a", "\u4e0d\u626b\u5b57\u5178\u952e \u2192 51a \u5e94\u8f6c\u7ea2"),

    # ── 不处理 list / tuple：51a 的「nested list」位置应漏计。
    "M43": (COMMON, [(
        '    if isinstance(value, (list, tuple)):\n'
        '        return sum(scan_replacement_chars(x, _depth + 1) for x in value)\n'
        '    return 0',
        '    # MUTANT M43: \u4e0d\u5904\u7406 list / tuple\n'
        '    return 0',
    )], "51a", "\u4e0d\u5904\u7406\u5217\u8868 \u2192 51a \u5e94\u8f6c\u7ea2"),

    # ── 一律返回 1（过度收紧）：干净记录也会被计 → 51b 应转红。
    "M44": (COMMON, [(
        '    if _depth > _MAX_TEXT_SCAN_DEPTH:\n'
        '        return 0\n'
        '    if isinstance(value, str):',
        '    return 1   # MUTANT M44: \u4e00\u5f8b\u8fd4\u56de 1\uff08\u8fc7\u5ea6\u6536\u7d27\uff09\n'
        '    if _depth > _MAX_TEXT_SCAN_DEPTH:\n'
        '        return 0\n'
        '    if isinstance(value, str):',
    )], "51b", "\u4e00\u5f8b\u8fd4\u56de 1 \u2192 51b \u5e94\u8f6c\u7ea2"),

    # ── 深度上限设 0：正常深度也扫不到 → 51d 应转红。
    "M45": (COMMON, [(
        '_MAX_TEXT_SCAN_DEPTH = 8',
        '_MAX_TEXT_SCAN_DEPTH = 0   # MUTANT M45',
    )], "51d", "\u6df1\u5ea6\u4e0a\u9650\u8bbe 0 \u2192 51d \u5e94\u8f6c\u7ea2"),

    # ── KB 侧退回「按字段名点名」：应点亮 51c（表外位置）与 39c（结构锁）。
    "M46": (COMMON, [(
        'def kb_entry_replacement_chars(entry):\n'
        '    """\u8be5**\u77e5\u8bc6\u5e93\u6761\u76ee**\u7684\u6709\u635f\u75d5\u8ff9\u5b57\u7b26\u6570\uff080 = \u5e72\u51c0\uff09\u3002**\u6574\u6761\u9012\u5f52\u626b**\uff0c\u4e0d\u4f9d\u8d56\u5b57\u6bb5\u540d\u3002"""\n'
        '    return scan_replacement_chars(entry)',
        'KB_ENTRY_TEXT_CARRIERS = ("id", "pattern", "fix", "error_type", "stale_reason", "tags")\n\n\n'
        'def kb_entry_replacement_chars(entry):\n'
        '    # MUTANT M46: \u9000\u56de\u6309\u5b57\u6bb5\u540d\u70b9\u540d\n'
        '    if not isinstance(entry, dict):\n'
        '        return 0\n'
        '    _tot = 0\n'
        '    for _k in KB_ENTRY_TEXT_CARRIERS:\n'
        '        _v = entry.get(_k)\n'
        '        if isinstance(_v, (list, tuple)):\n'
        '            _tot += sum(count_replacement_chars(x) for x in _v)\n'
        '        else:\n'
        '            _tot += count_replacement_chars(_v)\n'
        '    return _tot',
    )], "51c/39c", "KB \u4fa7\u9000\u56de\u6309\u8868\u67e5 \u2192 51c+39c \u5e94\u8f6c\u7ea2"),

    # ── 脱敏表被缩短（<4 项）：51e 应转红。
    "M47": (COMMON, [(
        '_REDACT_FIELDS = ("message", "context", "command", "evidence", "resolution", "reflection")',
        '_REDACT_FIELDS = ("message", "command")   # MUTANT M47',
    )], "51e", "\u8131\u654f\u8868\u88ab\u622a\u77ed \u2192 51e \u5e94\u8f6c\u7ea2"),
}


def md5_of(p):
    with open(p, "rb") as f:
        return hashlib.md5(f.read()).hexdigest()


def apply_mutation(mid):
    path, subs, expect, desc = MUTATIONS[mid]
    bak = path + ".bak51"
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
        # ⚠️ 命中数预检：不为 1 就是「锚点没命中 / 命中多处」，
        # 那时「断言转红」是**无效证据**（可能改错了地方）。
        assert n == 1, "MUTANT %s: anchor want 1 got %d :: %r" % (mid, n, old[:70])
        s = s.replace(old, new, 1)
    open(path, "wb").write((s.replace("\n", "\r\n") if crlf else s).encode("utf-8"))
    print("MUTATED %s :: %s\n  file=%s\n  before=%s\n  after =%s\n  expect red: %s"
          % (mid, desc, os.path.relpath(path, REPO), before, md5_of(path), expect))
    return 0


def restore():
    n = 0
    bak = COMMON + ".bak51"
    if os.path.exists(bak):
        with open(bak, "rb") as f:
            data = f.read()
        with open(COMMON, "wb") as f:
            f.write(data)
        os.remove(bak)
        print("RESTORED %s md5=%s" % (os.path.relpath(COMMON, REPO), md5_of(COMMON)))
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
            print("%-4s \u2192 %-10s %s" % (k, v[2], v[3]))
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
