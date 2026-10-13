#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v1.9.3 第二轮修复的反向证明：读侧静默 + 账面完整性。

用法：python _non_release/_mut46.py --mut M21 | --restore | --list
"""
import argparse
import hashlib
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = os.path.join(REPO, "auto-error-recovery", "scripts")
COMMON = os.path.join(S, "common.py")
SKILL = os.path.join(REPO, "auto-error-recovery", "SKILL.md")

MUTATIONS = {
    "M21": (COMMON, [(
        '    except OSError as e:\n'
        '        # 粘性：一次进程内只记第一次（同一命令可能读多次，反复刷屏没有信息增益）\n'
        '        if not _READ_FAILURE["path"]:\n'
        '            _READ_FAILURE["path"] = p\n'
        '            _READ_FAILURE["error"] = "%s: %s" % (type(e).__name__, e)\n'
        '        sys.stderr.write(\n'
        '            "[aer] 读取失败，返回的记录可能为空或不完整：%s（%s: %s）\\n"\n'
        '            "      请检查该路径是否可读（例如被建成了目录、权限变更、被独占占用）。\\n"\n'
        '            % (p, type(e).__name__, e))\n',
        '    except OSError:\n'
        '        pass  # MUTANT M21: 回到静默吞掉\n',
    )], "46a", "read_records 回到静默吞掉 → 46a 应转红"),

    "M22": (COMMON, [(
        '    if not _READ_FAILURE["path"]:\n        return {}\n',
        '    # MUTANT M22: 无条件返回（干净时也出键）\n',
    )], "46b", "read_failure_note 无条件出键 → 46b 应转红"),

    "M23": (SKILL, [(
        "- `.aer.lock` — 跨进程写锁（正常释放后消失）\n",
        "",
    )], "46c", "从 SKILL.md 删掉 .aer.lock 声明 → 46c 应转红"),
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
    bak = path + ".bak46"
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
    for path in (COMMON, SKILL):
        bak = path + ".bak46"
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
            print("%-4s → %-6s %s" % (k, v[2], v[3]))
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
