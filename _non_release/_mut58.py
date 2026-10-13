# -*- coding: utf-8 -*-
"""M92 反向证明：把 5 个脚本 docstring 的版本号全删掉 → 58a 必须转红（脚本载体 < 5）。

用法： python _non_release/_mut58.py --mut M92 | --restore
"""
import argparse
import hashlib
import io
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SK = os.path.join(ROOT, "auto-error-recovery")
SCRIPTS = ["auto_fix.py", "error_analyzer.py", "error_logger.py",
           "knowledge_base.py", "self_review.py"]
PHRASE = "auto-error-recovery 1.10.2 · "


def md5(p):
    return hashlib.md5(open(p, "rb").read()).hexdigest()


def apply():
    print("MUTATED M92 :: 删掉 5 个脚本 docstring 里的版本号")
    for fn in SCRIPTS:
        p = os.path.join(SK, "scripts", fn)
        bak = p + ".bak58"
        if not os.path.exists(bak):
            shutil.copy2(p, bak)
        raw = open(p, "rb").read()
        crlf = raw.count(b"\r\n") > 0 and (raw.count(b"\n") - raw.count(b"\r\n")) == 0
        s = raw.decode("utf-8").replace("\r\n", "\n")
        assert s.count(PHRASE) == 1, "%s 锚点命中 %d" % (fn, s.count(PHRASE))
        s = s.replace(PHRASE, "auto-error-recovery · ", 1)
        out = s.replace("\n", "\r\n") if crlf else s
        open(p, "wb").write(out.encode("utf-8"))
        print("  %-22s before=%s after=%s" % (fn, hashlib.md5(raw).hexdigest()[:8], md5(p)[:8]))
    print("  expect red: 58a（script_carriers < 5）")


def restore():
    for fn in SCRIPTS:
        p = os.path.join(SK, "scripts", fn)
        bak = p + ".bak58"
        if os.path.exists(bak):
            shutil.move(bak, p)
    print("RESTORED；md5：")
    for fn in SCRIPTS:
        print("  %-22s %s" % (fn, md5(os.path.join(SK, "scripts", fn))))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mut", default="")
    ap.add_argument("--restore", action="store_true")
    a = ap.parse_args()
    if a.restore:
        restore(); return 0
    if a.mut:
        assert a.mut == "M92", "只支持 M92"
        apply(); return 0
    ap.print_help(); return 2


if __name__ == "__main__":
    sys.exit(main())
