# -*- coding: utf-8 -*-
"""修「套件在交付包内创建 sub/x/」的泄漏 + 补上对应的判据盲区。

两个改动，都在 `test/run_all.py`（不入市场包，故无需升版；断言总数不变仍 577）：
  1. `61r` 的 auto_fix 用例补 `--root`（与同组 6d 的 missing_file 用例同一纪律）；
  2. `#23` 从「只查 .pyc」扩展为「顶层条目白名单」—— 原判据对这类残留完全无感。
"""
import io
import os

T = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                 "auto-error-recovery", "test", "run_all.py")

with io.open(T, "rb") as f:
    raw = f.read()
c, l = raw.count(b"\r\n"), raw.count(b"\n")
assert c > 0 and c == l, "run_all.py 应为纯 CRLF（CRLF=%d LF=%d）" % (c, l - c)
s = raw.decode("utf-8").replace("\r\n", "\n")


def sub(s, old, new, label, count=1):
    n = s.count(old)
    assert n == count, "[%s] 锚点命中 %d，期望 %d" % (label, n, count)
    return s.replace(old, new, count)


# ---- 1) 61r：补 --root，并顺带验证「确实落在 root 内」 ----
OLD1 = '''        r53r = run("auto_fix.py", "fix", "--analyze-json",
                   '{"category":"missing_file","key_info":{"file":"sub/x/y.txt"}}')
        check("61r 反向锁：正常 file 值仍走 create_parent_dir 修复路径",
              r53r.returncode == 0
              and _json(r53r).get("fix_result", {}).get("action") == "create_parent_dir",
              "out=%r" % r53r.stdout[:110])'''
NEW1 = '''        # ⚠️ 必须给 `--root`（2026-10-13 修）：`auto_fix` 未指定 root 时以**当前工作目录**
        # 为根，而套件的 cwd 就是技能目录 —— 于是这条「反向锁」会在**交付包内真的创建**
        # `sub/x/`（已定向复现：root 打印为技能目录、`sub/x` 被建出）。
        # 与同组 6d 的 missing_file 用例同一纪律：**凡会落盘的动作，都要限定在 TMP 内**。
        _root61r = os.path.join(TMP, "af61r")
        r53r = run("auto_fix.py", "fix", "--analyze-json",
                   '{"category":"missing_file","key_info":{"file":"sub/x/y.txt"}}',
                   "--root", _root61r)
        check("61r 反向锁：正常 file 值仍走 create_parent_dir 修复路径（且落在 --root 内）",
              r53r.returncode == 0
              and _json(r53r).get("fix_result", {}).get("action") == "create_parent_dir"
              and os.path.isdir(os.path.join(_root61r, "sub", "x")),
              "out=%r root=%r" % (r53r.stdout[:110], _root61r))'''
s = sub(s, OLD1, NEW1, "61r add --root")

# ---- 2) #23：扩展为顶层条目白名单 ----
OLD2 = '''        _pkg_pyc23 = [os.path.join(dp, f) for dp, _dd, fs in os.walk(SKILL_DIR)
                      for f in fs if f.endswith(".pyc")]
        check("23 the suite leaves no .pyc inside the delivery package",
              not _pkg_pyc23, f"residue={_pkg_pyc23[:3]}")'''
NEW2 = '''        _pkg_pyc23 = [os.path.join(dp, f) for dp, _dd, fs in os.walk(SKILL_DIR)
                      for f in fs if f.endswith(".pyc")]
        # v1.10.10 扩展（2026-10-13）：原判据**只查 .pyc** —— 于是「测试在交付包内建目录」
        # 这类残留完全不被覆盖。实测：`61r` 的 auto_fix 用例未给 `--root`，每次跑套件都会
        # 在技能目录里真的建出 `sub/x/`，而 #23 与 `_verify_zip.py`（查的是 zip）都无感。
        # 现一并校验**顶层条目白名单**：交付包（源目录）顶层只允许这 8 项。
        _allowed23 = {"CHANGELOG.md", "LICENSE.txt", "RELEASE.md", "SKILL.md",
                      "references", "scripts", "templates", "test"}
        _extra23 = sorted(set(os.listdir(SKILL_DIR)) - _allowed23)
        check("23 the suite leaves no residue in the delivery package (.pyc or stray entries)",
              not _pkg_pyc23 and not _extra23,
              f"pyc={_pkg_pyc23[:3]} extra={_extra23}")'''
s = sub(s, OLD2, NEW2, "#23 broaden")

with io.open(T, "wb") as f:
    f.write(s.replace("\n", "\r\n").encode("utf-8"))
b = open(T, "rb").read()
import ast
ast.parse(b.decode("utf-8"))
print("✓ test/run_all.py 已修（61r 补 --root；#23 扩展白名单）")
print("  CRLF=%d LFonly=%d 语法 OK" % (b.count(b"\r\n"), b.count(b"\n") - b.count(b"\r\n")))
