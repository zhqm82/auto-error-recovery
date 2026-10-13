# -*- coding: utf-8 -*-
"""加固 58a：要求「至少 5 个脚本确实带着版本号」（借用下游 218 v1.6.5 的做法）。

原因：58a 的脚本载体是**可选**加入的（`if _v58 is not None`）—— 若全部脚本丢掉版本号，
`_car58` 里就一个 scripts/ 项都没有，`_bad58` 照样为空 → 本条**仍然绿** = 半装饰性断言。
"""
import io

T = "auto-error-recovery/test/run_all.py"
with io.open(T, "rb") as f:
    raw = f.read()
assert raw.count(b"\r\n") > 0 and (raw.count(b"\n") - raw.count(b"\r\n")) == 0
s = raw.decode("utf-8").replace("\r\n", "\n")
before = len(s)

OLD = ('        _bad58 = {k: v for k, v in _car58.items() if v != _ssot58}\n'
       '        check("58a every current-version carrier equals the SSOT (SKILL.md frontmatter)",\n'
       '              bool(_ssot58) and not _bad58,\n'
       '              f"ssot={_ssot58} mismatch={_bad58}")\n')
NEW = ('        _bad58 = {k: v for k, v in _car58.items() if v != _ssot58}\n'
       '        # ⚠️ 防止本条退化成「**半装饰性断言**」（下游 218 在 v1.6.5 升级过同一处）：\n'
       '        # 脚本 docstring 若**全部**丢掉版本号，`_car58` 里就一个 scripts/ 项都没有，\n'
       '        # `_bad58` 照样为空 → 本条**仍然绿**。故显式要求「至少 5 个脚本确实带着版本号」。\n'
       '        _nscript58 = sum(1 for _k58 in _car58 if _k58.startswith("scripts/"))\n'
       '        check("58a every current-version carrier equals the SSOT (SKILL.md frontmatter)",\n'
       '              bool(_ssot58) and not _bad58 and _nscript58 >= 5,\n'
       '              f"ssot={_ssot58} mismatch={_bad58} script_carriers={_nscript58}")\n')

n = s.count(OLD)
assert n == 1, "锚点命中 %d（应 1）" % n
s = s.replace(OLD, NEW, 1)

after = len(s)
delta = after - before
assert 0 < delta < 1200, "净变化越界：%d" % delta
with io.open(T, "wb") as f:
    f.write(s.replace("\n", "\r\n").encode("utf-8"))
b = open(T, "rb").read()
import ast
ast.parse(b.decode("utf-8"))
print("run_all.py: %d -> %d (%+d)  CRLF=%d LFonly=%d 语法 OK"
      % (before, after, delta, b.count(b"\r\n"), b.count(b"\n") - b.count(b"\r\n")))
