# -*- coding: utf-8 -*-
"""A-2 反向证明：4 具变异（3 行为面 + 1 元守卫面）。

用法：
    python _non_release/_mut57.py --list
    python _non_release/_mut57.py --mut M88
    python _non_release/_mut57.py --restore
"""
import argparse
import hashlib
import io
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SK = os.path.join(ROOT, "auto-error-recovery")

CM = "scripts/common.py"
KB = "scripts/knowledge_base.py"
SR = "scripts/self_review.py"
EA = "scripts/error_analyzer.py"

MUTATIONS = {
    # ① read_records 回到裸 utf-8 → BOM 的 errors.jsonl 首行又被隔离（57b），且 57d 转红
    "M88": (CM, [
        ('line = raw.decode(FILE_TEXT_ENCODING).strip()',
         'line = raw.decode("utf-8").strip()'),
    ], "57b+57d"),
    # ② load_kb 回到裸 utf-8 → BOM 库又整库不可见（57a），且 57d 转红
    "M89": (KB, [
        ('kb = json.loads(f.read().decode(FILE_TEXT_ENCODING, errors="replace"))',
         'kb = json.loads(f.read().decode("utf-8", errors="replace"))'),
    ], "57a+57d"),
    # ③ md 渲染把「本地自拟句」拼回去 → 点名句印两遍（57c）
    "M90": (SR, [
        ('f"{d.get(\'read_error_hint\', \'\')}")',
         'f"本报告里的「0 条」**不代表没有记录**，而是读不到。{d.get(\'read_error_hint\', \'\')}")'),
    ], "57c"),
    # ④ 元守卫面：在未被 57a/57b 行为覆盖的文件里塞一处裸 utf-8 decode → **只有** 57d 转红
    "M91": (EA, [
        ("\ndef extract_key_info(message):",
         "\n\ndef _m91():\n    return b\"\".decode(\"utf-8\")\n\n\ndef extract_key_info(message):"),
    ], "57d（仅）"),
}


def path_of(rel):
    return os.path.join(SK, rel)


def md5(p):
    return hashlib.md5(open(p, "rb").read()).hexdigest()


def apply_mut(name):
    rel, pairs, _exp = MUTATIONS[name]
    p = path_of(rel)
    bak = p + ".bak57"
    if not os.path.exists(bak):
        shutil.copy2(p, bak)
    with io.open(p, "rb") as f:
        raw = f.read()
    crlf = raw.count(b"\r\n") > 0 and (raw.count(b"\n") - raw.count(b"\r\n")) == 0
    s = raw.decode("utf-8").replace("\r\n", "\n")
    for old, new in pairs:
        n = s.count(old)
        assert n == 1, "[%s] 锚点命中 %d（应 1）：%r" % (name, n, old[:50])
        s = s.replace(old, new, 1)
    out = s.replace("\n", "\r\n") if crlf else s
    assert out.encode("utf-8") != raw, "[%s] 变异未生效" % name
    with open(p, "wb") as f:
        f.write(out.encode("utf-8"))
    print("MUTATED %s :: %s" % (name, rel))
    print("  file=%s" % p)
    print("  before=%s" % hashlib.md5(raw).hexdigest())
    print("  after =%s" % md5(p))
    print("  expect red: %s" % _exp)
    return rel


def restore():
    for rel in {v[0] for v in MUTATIONS.values()}:
        p = path_of(rel)
        bak = p + ".bak57"
        if os.path.exists(bak):
            shutil.move(bak, p)
            print("RESTORED %s md5=%s" % (rel, md5(p)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--mut", default="")
    ap.add_argument("--restore", action="store_true")
    a = ap.parse_args()
    if a.list:
        for k, v in MUTATIONS.items():
            print("  %-5s %-24s 期望红: %s" % (k, v[0], v[2]))
        return 0
    if a.restore:
        restore(); return 0
    if a.mut:
        assert a.mut in MUTATIONS, "未知变异 %s" % a.mut
        apply_mut(a.mut); return 0
    ap.print_help(); return 2


if __name__ == "__main__":
    sys.exit(main())
