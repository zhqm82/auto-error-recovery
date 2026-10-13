#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P1-2：quarantine_corrupt_line 的**追加失败**必须逐项点名。

⚠️ 为什么写成文件而不是 heredoc：实测 heredoc 里的 `\\n` 有时被破坏成字面 `/n`
（`self_review.py` 的 `else:/n` 就是这么来的），**语法检查还过得去**（它成了合法标识符片段），
排查成本很高。凡替换文本里含转义换行的补丁，一律写成文件再执行。
"""
import os

P = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                 "auto-error-recovery", "scripts", "common.py")

OLD = (
    '    try:\n'
    '        with open(sidecar, "a", encoding="utf-8") as fh:\n'
    '            fh.write(line + "\\n")\n'
    '    except OSError:\n'
    '        pass'
)
NEW = (
    '    try:\n'
    '        with open(sidecar, "a", encoding="utf-8") as fh:\n'
    '            fh.write(line + "\\n")\n'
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
    '            % (sidecar, type(e).__name__, e))'
)

raw = open(P, "rb").read().decode("utf-8")
crlf = raw.count("\r\n") > 0
s = raw.replace("\r\n", "\n")
n = s.count(OLD)
assert n == 1, "锚点命中数应为 1，实为 %d" % n
s = s.replace(OLD, NEW, 1)
open(P, "wb").write((s.replace("\n", "\r\n") if crlf else s).encode("utf-8"))
print("P1-2 已落盘：%s" % os.path.basename(P))
