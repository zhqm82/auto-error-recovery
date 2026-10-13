#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v1.9.2 审计修复的反向证明：精确字节级变异（锚点命中数预检 + md5 变化校验）。

用法：python _non_release/_mut44.py --mut M9 | --restore | --list
"""
import argparse
import hashlib
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COMMON = os.path.join(REPO, "auto-error-recovery", "scripts", "common.py")
EL = os.path.join(REPO, "auto-error-recovery", "scripts", "error_logger.py")

MUTATIONS = {
    "M9": (COMMON, [(
        "    if not isinstance(text, str):\n        return set()\n    return set(_tokenize_cached(text))",
        "    return set(_tokenize_cached(text))  # MUTANT M9: 去掉非字符串守卫",
    )], "44a/44c", "去掉 tokenize 的非字符串守卫 → 44a 与 44c 应转红"),

    "M10": (COMMON, [(
        "    if not isinstance(text, str):\n        return set()\n    return set(_tokenize_cached(text))",
        "    return set()  # MUTANT M10: 一律返回空集（过度收紧）",
    )], "44b", "tokenize 一律返回空集 → 44b 应转红"),

    "M11": (EL, [(
        '    cmd = as_str(rec.get("command"), "").strip()',
        '    cmd = (rec.get("command") or "").strip()  # MUTANT M11: 回到裸取值',
    )], "44d/44h", "verify 回到裸取值 → 44d 与 44h 应转红"),

    "M12": (COMMON, [(
        '    age_txt = ("%.0fs" % age) if age is not None else "未知"\n'
        '    who = f"持有者 pid={pid}，已存活 {age_txt}" if pid else "无法读取持有者信息"',
        '    who = f"持有者 pid={pid}，已存活 {age:.0f}s" if pid else "无法读取持有者信息"  # MUTANT M12',
    )], "44e", "回到 {age:.0f} → 44e 应转红"),

    "M13": (COMMON, [(
        "    except (OSError, UnicodeDecodeError):\n"
        "        # 去重读失败 → 退回「无条件追加」（宁可重复留证，不可丢失证据）。\n",
        "    except (OSError, UnicodeDecodeError):\n"
        "        return  # MUTANT M13: 读失败就整块跳过（回到旧行为）\n",
    )], "44f", "sidecar 读失败时整块跳过 → 44f 应转红"),

    "M14": (COMMON, [(
        "        if line in existing:\n"
        "            return  # 同一坏行已留证：不重复追加，避免 sidecar 随读次数无界增长",
        "        pass  # MUTANT M14: 去掉去重（每次都追加）",
    )], "44g", "去掉 sidecar 去重 → 44g 应转红"),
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
        print("NO-OP: content unchanged")
        return 3
    bak = path + ".bak44"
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
    for path in (COMMON, EL):
        bak = path + ".bak44"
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
