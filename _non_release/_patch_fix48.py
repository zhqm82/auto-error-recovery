#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""修两处装置缺陷（均由 v1.9.5 的 9 变异反向证明暴露）：

① `48b` 的判据比它声称的弱：契约是「干净时**键不得出现**」，而初版写的是
   `_j48b.get("records_unreadable")`（**真值**判断）。M33（把 read_failure_note
   改成无条件出键）产生的值是**空串** —— falsy，于是 48b 照样绿，
   只有用「键存在」判断的 48d 抓到。→ 改为 `"records_unreadable" in _j48b`。

② `_mut48.py` 的 M36 变异不干净：只在 except 体首插一行 `pass`，
   而原体里的 `sys.stderr.write(... % (sidecar, type(e).__name__, e))` 仍在，
   `e` 已随 `as e` 被删 → **NameError 崩溃**。49a 确实红了，但红的原因是「崩了」
   而不是「静默了」——「它红了」≠「这把锁红了」。→ 改为把**整个 except 体**换成 pass。

⚠️ 本脚本写成文件而不是 heredoc：实测 heredoc 会把 `\\n` 破坏成字面 `/n`
（本轮已两次踩中，且**语法检查未必拦得住**）。
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNALL = os.path.join(ROOT, "auto-error-recovery", "test", "run_all.py")
MUT = os.path.join(ROOT, "_non_release", "_mut48.py")


def edit(path, subs):
    raw = open(path, "rb").read().decode("utf-8")
    crlf = raw.count("\r\n") > 0
    s = raw.replace("\r\n", "\n")
    for name, old, new in subs:
        n = s.count(old)
        assert n == 1, "%s / %s: 锚点命中数应为 1，实为 %d" % (
            os.path.basename(path), name, n)
        s = s.replace(old, new, 1)
    open(path, "wb").write((s.replace("\n", "\r\n") if crlf else s).encode("utf-8"))
    print("  已改 %s（%d 处）" % (os.path.basename(path), len(subs)))


# ---- ① 先修复 heredoc 破坏的那一行 ----
BROKEN = ('            if "records_unreadable" in _j48b:/n'
          '                _bad48b.append("%s %s -> 干净时仍出键" % (_sc48b, _ar48b[0]))')
FIXED = ('            if "records_unreadable" in _j48b:\n'
         '                _bad48b.append("%s %s -> 干净时仍出键" % (_sc48b, _ar48b[0]))')

# ---- ② 再加说明注释（判据为何必须是「键存在」）----
NOTE_OLD = ('            if "records_unreadable" in _j48b:\n'
            '                _bad48b.append("%s %s -> 干净时仍出键" % (_sc48b, _ar48b[0]))')
NOTE_NEW = ('            # ⚠️ 判据必须是**键存在**而不是**真值**（v1.9.5 反向证明 M33 实锤）：\n'
            '            # 初版写的是 `_j48b.get("records_unreadable")`，而 M33（把\n'
            '            # `read_failure_note` 改成无条件出键）产生的值是**空串**——falsy，\n'
            '            # 于是 48b 照样绿，只有用「键存在」判断的 48d 抓到。\n'
            '            # **绿着的断言可能比它声称的弱**——这条正是反向证明的价值。\n'
            '            if "records_unreadable" in _j48b:\n'
            '                _bad48b.append("%s %s -> 干净时仍出键" % (_sc48b, _ar48b[0]))')

edit(RUNALL, [("修复 heredoc 破坏行", BROKEN, FIXED),
              ("加判据说明", NOTE_OLD, NOTE_NEW)])

# ---- ③ 修 M36 变异为外科式 ----
M36_OLD = ('''    "M36": (COMMON, [(
        '    except OSError as e:\\n'
        '        # 追加失败必须**点名**（v1.9.5；由下游分支第十七轮指出，我们只修了另一半）。',
        '    except OSError:\\n'
        '        pass  # MUTANT M36: 回到静默\\n'
        '        # 追加失败必须**点名**（v1.9.5；由下游分支第十七轮指出，我们只修了另一半）。',
    )], "49a", "留证追加回到静默 → 49a 应转红"),''')

M36_NEW = ('''    # ⚠️ 变异必须**只破坏它那一点**（v1.9.5 反向证明自纠）：初版只在 except 体首插
    # 一行 `pass`，而原体里的 `sys.stderr.write(... % (sidecar, type(e).__name__, e))`
    # 仍在，`e` 已随 `as e` 一起被删 → **NameError 崩溃**。那样 49a 也会红，
    # 但红的原因是「崩了」而不是「静默了」——**「它红了」≠「这把锁红了」**。
    # 故改为把**整个 except 体**换成 pass（外科式，不留 NameError）。
    "M36": (COMMON, [(
        '    except OSError as e:\\n'
        '        # 追加失败必须**点名**（v1.9.5；由下游分支第十七轮指出，我们只修了另一半）。\\n'
        '        # 缺陷背景：v1.9.2 修好了「读去重索引失败」那一半（拆成两个 try、退回无条件追加），\\n'
        '        # 但**追加本身失败**仍是 `except OSError: pass` —— sidecar 被改成目录、\\n'
        '        # 被别的进程独占、或所在卷只读时，坏行**一条都不留证且零提示**。\\n'
        '        # 而留证是损坏原因的唯一证据来源：静默丢弃等于让原因永久不可追查。\\n'
        '        # 走 stderr（与 `_release_lock_file` / `_dir_accepts_new_file` / `rotate_reports`\\n'
        '        # 的「尽力而为的操作失败」同一口径），stdout 的 JSON 契约不受影响。\\n'
        '        sys.stderr.write(\\n'
        '            "[aer] 坏行留证失败，该行**未被记录**（原文可能已丢失）：%s（%s: %s）\\\\n"\\n'
        '            "      请检查该留证文件是否可写（例如被建成了目录、权限变更、被独占占用）。\\\\n"\\n'
        '            % (sidecar, type(e).__name__, e))',
        '    except OSError:\\n'
        '        pass  # MUTANT M36: 整个处理器体回到静默（外科式，不留 NameError）',
    )], "49a", "留证追加回到静默 → 49a 应转红"),''')

edit(MUT, [("M36 外科化", M36_OLD, M36_NEW)])
