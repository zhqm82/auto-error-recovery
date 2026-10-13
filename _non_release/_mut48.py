#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v1.9.5 修复的反向证明：read_failure 接线 / 留证追加点名 / 分词族单一出口。

用法：python _non_release/_mut48.py --mut M32 | --restore | --list
"""
import argparse
import hashlib
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = os.path.join(REPO, "auto-error-recovery", "scripts")
COMMON = os.path.join(S, "common.py")
EL = os.path.join(S, "error_logger.py")
SR = os.path.join(S, "self_review.py")

MUTATIONS = {
    "M32": (EL, [(
        '    payload.update(lossy_records_note(count_lossy_records(records)))\n'
        '    payload.update(read_failure_note())',
        '    payload.update(lossy_records_note(count_lossy_records(records)))\n'
        '    # MUTANT M32: 摘掉 stats 的接线',
    )], "48a", "stats 摘掉 read_failure 接线 → 48a 应转红"),

    "M33": (COMMON, [(
        '    if not _READ_FAILURE["path"]:\n        return {}\n',
        '    # MUTANT M33: 无条件出键（干净时也盖章）\n',
    )], "48b", "read_failure_note 无条件出键 → 48b 应转红"),

    "M34": (SR, [(
        '        **read_failure_note(),\n    }\n\n\ndef _render_report_md(d):',
        '        # MUTANT M34: 正文不再自证\n    }\n\n\ndef _render_report_md(d):',
    )], "48c", "正文摘掉 read_failure → 48c 应转红"),

    "M35": (SR, [(
        '    if d.get("records_unreadable"):\n'
        '        L.append(f"- 🛑 **记录读不了**：{d[\'records_unreadable\']}（{d.get(\'read_error\', \'\')}）。"',
        '    if True:   # MUTANT M35: 干净时也盖章\n'
        '        L.append(f"- 🛑 **记录读不了**：{d.get(\'records_unreadable\', \'\')}（{d.get(\'read_error\', \'\')}）。"',
    )], "48d", "md 正文无条件盖章 → 48d 应转红"),

    # ⚠️ 变异必须**只破坏它那一点**（v1.9.5 反向证明自纠）：初版只在 except 体首插
    # 一行 `pass`，而原体里的 `sys.stderr.write(... % (sidecar, type(e).__name__, e))`
    # 仍在，`e` 已随 `as e` 一起被删 → **NameError 崩溃**。那样 49a 也会红，
    # 但红的原因是「崩了」而不是「静默了」——**「它红了」≠「这把锁红了」**。
    # 故改为把**整个 except 体**换成 pass（外科式，不留 NameError）。
    "M36": (COMMON, [(
        '    except OSError as e:\n'
        '        # 追加失败必须**点名**（v1.9.5；由下游分支第十七轮指出，我们只修了另一半）。\n'
        '        # 缺陷背景：v1.9.2 修好了「读去重索引失败」那一半（拆成两个 try、退回无条件追加），\n'
        '        # 但**追加本身失败**仍是 `except OSError: pass` —— sidecar 被改成目录、\n'
        '        # 被别的进程独占、或所在卷只读时，坏行**一条都不留证且零提示**。\n'
        '        # 而留证是损坏原因的唯一证据来源：静默丢弃等于让原因永久不可追查。\n'
        '        # 走 stderr（与 `_release_lock_file` / `_dir_accepts_new_file` / `rotate_reports`\n'
        '        # 的「尽力而为的操作失败」同一口径），stdout 的 JSON 契约不受影响。\n'
        '        sys.stderr.write(\n'
        '            "[aer] 坏行留证失败，该行**未被记录**（原文可能已丢失）：%s（%s: %s）\\n"\n'
        '            "      请检查该留证文件是否可写（例如被建成了目录、权限变更、被独占占用）。\\n"\n'
        '            % (sidecar, type(e).__name__, e))',
        '    except OSError:\n'
        '        pass  # MUTANT M36: 整个处理器体回到静默（外科式，不留 NameError）',
    )], "49a", "留证追加回到静默 → 49a 应转红"),

    "M37": (COMMON, [(
        '    try:\n        with open(sidecar, "a", encoding="utf-8") as fh:\n            fh.write(line + "\\n")',
        '    sys.stderr.write("[aer] 坏行留证失败 MUTANT M37\\n")\n'
        '    try:\n        with open(sidecar, "a", encoding="utf-8") as fh:\n            fh.write(line + "\\n")',
    )], "49b", "无条件报留证失败 → 49b 应转红"),

    "M38": (COMMON, [(
        '    return set(_tokenize_cached(_text_or_empty(text)))',
        '    return set(_tokenize_cached(text))  # MUTANT M38: 摘掉委托（非字符串会崩）',
    )], "50a", "tokenize 摘掉委托 → 50a 应转红"),

    "M39": (COMMON, [(
        '    return tokenize(_apply_synonyms(_text_or_empty(text).lower()))',
        '    if not isinstance(text, str):   # MUTANT M39: 再抄一遍守卫\n        return set()\n'
        '    return tokenize(_apply_synonyms(text.lower()))',
    )], "50b", "tokenize_for_match 再抄一份守卫 → 50b 应转红"),

    "M40": (COMMON, [(
        '    return set(_tokenize_cached(_text_or_empty(text)))',
        '    return set()  # MUTANT M40: 一律返回空集（过度收紧）',
    )], "50c", "tokenize 一律返回空集 → 50c 应转红"),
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
    bak = path + ".bak48"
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
    for path in (COMMON, EL, SR):
        bak = path + ".bak48"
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
