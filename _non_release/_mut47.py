#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v1.9.4 修复的反向证明：契约破口 / 账面说谎 / 同一语义两处实现。

用法：python _non_release/_mut47.py --mut M24 | --restore | --list
"""
import argparse
import hashlib
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = os.path.join(REPO, "auto-error-recovery", "scripts")
COMMON = os.path.join(S, "common.py")
EL = os.path.join(S, "error_logger.py")
EA = os.path.join(S, "error_analyzer.py")
SR = os.path.join(S, "self_review.py")

MUTATIONS = {
    "M24": (EL, [(
        "parser = JsonArgumentParser(description=",
        "parser = argparse.ArgumentParser(description=",
    )], "47a", "error_logger 回到原生 ArgumentParser → 47a 应转红"),

    "M25": (COMMON, [(
        "    def error(self, message):\n        print(json.dumps({",
        "    def print_help(self, file=None):   # MUTANT M25: 连 --help 也改成 JSON\n"
        "        print(json.dumps({\"ok\": False, \"error_type\": \"usage_error\"}, ensure_ascii=False))\n\n"
        "    def error(self, message):\n        print(json.dumps({",
    )], "47b", "把 --help 也改成 JSON → 47b 应转红"),

    "M26": (EL, [(
        "        bare_invocation(parser)",
        "        parser.print_help()   # MUTANT M26: 回到帮助文本 + rc0",
    )], "47c", "裸调用回到 print_help → 47c 应转红"),

    "M27": (EL, [(
        '        payload = {"ok": False, "rolled_back": not rollback_error}',
        '        payload = {"ok": False, "rolled_back": True}   # MUTANT M27: 无条件报已回滚',
    )], "47d", "回滚失败仍报 rolled_back=true → 47d 应转红"),

    "M28": (EL, [(
        '        else:\n            payload["error"] = f"收缩主日志失败，已回滚归档到原状：{e}"',
        '        else:\n            payload["error"] = f"收缩主日志失败，已回滚归档到原状：{e}"\n'
        '            payload["rollback_error"] = "MUTANT M28: 成功分支也带错误"',
    )], "47e", "成功分支也带 rollback_error → 47e 应转红"),

    "M29": (SR, [(
        "    entries.sort(key=lambda _t: _t[0], reverse=True)\n"
        "    files = [_n for _m, _n in entries]",
        "    files.sort(key=lambda _f: os.path.getmtime(os.path.join(reports_dir(), _f)), reverse=True)  # MUTANT M29",
    )], "47f", "回到 getmtime 直接当排序键 → 47f 应转红"),

    "M30": (EA, [(
        "    _fpath = extract_file_path(message)\n    if _fpath:\n        info[\"file\"] = _fpath",
        "    _fm = re.search(r\"([A-Za-z]:[\\\\/][^\\s:]+\\.\\w+|/[^\\s:]+\\.\\w+)\", message)  # MUTANT M30\n"
        "    if _fm:\n        info[\"file\"] = _fm.group(1)",
    )], "47g/47h", "error_analyzer 回到自带朴素正则 → 47g 与 47h 应转红"),

    "M31": (EL, [(
        "# 路径提取判据**已收进 common.extract_file_path 一份**（v1.9.4）。",
        "# MUTANT M31: 再抄一份判据回本文件\n"
        "_M31_RE = re.compile(r\"([A-Za-z]:[\\\\/][^\\s:]+\\.\\w+|/[^\\s:]+\\.\\w+)\")\n"
        "# 路径提取判据**已收进 common.extract_file_path 一份**（v1.9.4）。",
    )], "47h", "在 error_logger 再抄一份路径正则 → 47h 应转红"),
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
    bak = path + ".bak47"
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
    for path in (COMMON, EL, EA, SR):
        bak = path + ".bak47"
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
