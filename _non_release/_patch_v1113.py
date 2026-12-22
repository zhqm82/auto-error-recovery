# -*- coding: utf-8 -*-
"""v1.11.3：修 5 个脚本「注」段的版本漂移（1.9.10）+ 扩展 58a 覆盖该形态。

借鉴下游 qoder 断言 218 的正则：`auto-error-recovery\\s+(X)|包版本为\\s+(X)`。
"""
import io
import os

SK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "auto-error-recovery")


def read(p, must_lf=None):
    with io.open(p, "rb") as f:
        raw = f.read()
    c, l = raw.count(b"\r\n"), raw.count(b"\n")
    crlf = (c == l and c > 0)
    assert c == 0 or crlf, "%s 行尾混合" % p
    if must_lf is not None:
        assert crlf != must_lf, "%s 行尾不符预期" % p
    return raw.decode("utf-8").replace("\r\n", "\n"), crlf


def write(p, s, crlf):
    out = s.replace("\n", "\r\n") if crlf else s
    with io.open(p, "wb") as f:
        f.write(out.encode("utf-8"))


def sub(s, old, new, label, count=1):
    n = s.count(old)
    assert n == count, "[%s] 锚点命中 %d，期望 %d" % (label, n, count)
    return s.replace(old, new, count)


# ---------------- 1) 5 个脚本的「注」段：去掉硬编码版本 ----------------
FIX = [
    ("auto_fix.py",
     "注：本文件 docstring 曾以 v1.4.0 标注，那是该模块最近一次功能变更的小版本；\n"
     "包版本为 1.9.10，历史小版本演进见 CHANGELOG.md。",
     "注：本文件 docstring 曾以 v1.4.0 标注，那是该模块最近一次功能变更的小版本；\n"
     "包版本以本文件首行的 `auto-error-recovery <版本>` 标注为准，历史小版本演进见 CHANGELOG.md。"),
    ("error_analyzer.py",
     "注：本文件 docstring 曾以 v0.2.0 标注，那是该模块最近一次功能变更的小版本；\n"
     "包版本为 1.9.10，历史小版本演进见 CHANGELOG.md。",
     "注：本文件 docstring 曾以 v0.2.0 标注，那是该模块最近一次功能变更的小版本；\n"
     "包版本以本文件首行的 `auto-error-recovery <版本>` 标注为准，历史小版本演进见 CHANGELOG.md。"),
    ("knowledge_base.py",
     "注：本文件 docstring 曾以 v0.3.0 标注，那是该模块最近一次功能变更的小版本；\n"
     "包版本为 1.9.10，历史小版本演进见 CHANGELOG.md。",
     "注：本文件 docstring 曾以 v0.3.0 标注，那是该模块最近一次功能变更的小版本；\n"
     "包版本以本文件首行的 `auto-error-recovery <版本>` 标注为准，历史小版本演进见 CHANGELOG.md。"),
    ("self_review.py",
     "注：本文件 docstring 曾以 v0.3.0 标注，那是该模块最近一次功能变更的小版本；\n"
     "包版本为 1.9.10，历史小版本演进见 CHANGELOG.md。",
     "注：本文件 docstring 曾以 v0.3.0 标注，那是该模块最近一次功能变更的小版本；\n"
     "包版本以本文件首行的 `auto-error-recovery <版本>` 标注为准，历史小版本演进见 CHANGELOG.md。"),
    ("error_logger.py",
     "注：本文件 docstring 中的版本号曾停留在各功能引入时的小版本（如 v0.6.0），\n"
     "与包版本 1.9.10 不对应，易误导阅读者；现统一以包版本为准，历史小版本演进见 CHANGELOG.md。",
     "注：本文件 docstring 中的版本号曾停留在各功能引入时的小版本（如 v0.6.0），\n"
     "易误导阅读者；现统一以本文件首行的包版本为准，历史小版本演进见 CHANGELOG.md。"),
]
for fn, old, new in FIX:
    p = os.path.join(SK, "scripts", fn)
    s, crlf = read(p, must_lf=True)
    s = sub(s, old, new, fn)
    write(p, s, crlf)
    print("✓ %s：注段改为版本无关" % fn)

# ---------------- 2) 扩展 58a：脚本侧也扫「包版本为 X」 ----------------
T = os.path.join(SK, "test", "run_all.py")
s, crlf = read(T, must_lf=False)
assert crlf, "run_all.py 应为 CRLF"

OLD = '''        for _fn58 in sorted(os.listdir(SCRIPTS)):
            if _fn58.endswith(".py"):
                _v58 = _ver58(os.path.join(SCRIPTS, _fn58),
                              r"auto-error-recovery ([0-9.]+) · ")
                if _v58 is not None:
                    _car58["scripts/" + _fn58] = _v58
        _bad58 = {k: v for k, v in _car58.items() if v != _ssot58}'''
NEW = '''        # v1.11.3 借鉴下游 qoder 的断言 218：脚本 docstring 里除首行的
        # `auto-error-recovery X · ` 之外，还出现过「包版本为 X」这类**现状表述**
        # （5 个脚本的「注」段曾写死 `1.9.10`，而包版本早已 1.11.x）。
        # 该漂移长期未被本条捕获 —— 原判据只取**首个**匹配（首行），覆盖不到第二处；
        # 且 `_bump.py` 的对应规则只在「文本已等于当前版本」时才命中 → 一旦落后即自我锁定。
        # 现把两种形态一并纳入载体集合：任一与 SSOT 不符即转红。
        # （正则形态取自 qoder 218：`auto-error-recovery\\s+(X)|包版本为\\s+(X)`。）
        _pkgver58 = re.compile(r"包版本为\\s*([0-9.]+)|与包版本\\s*([0-9.]+)\\s*不对应")
        for _fn58 in sorted(os.listdir(SCRIPTS)):
            if _fn58.endswith(".py"):
                _src58 = _rd58(os.path.join(SCRIPTS, _fn58))
                _v58 = re.search(r"auto-error-recovery ([0-9.]+) · ", _src58)
                if _v58 is not None:
                    _car58["scripts/" + _fn58] = _v58.group(1)
                for _i58, _m58 in enumerate(_pkgver58.finditer(_src58)):
                    _pv58 = _m58.group(1) or _m58.group(2)
                    _car58["scripts/%s 注段#%d" % (_fn58, _i58 + 1)] = _pv58
        _bad58 = {k: v for k, v in _car58.items() if v != _ssot58}'''
s = sub(s, OLD, NEW, "58a extension")
write(T, s, crlf)
print("✓ test/run_all.py：58a 扩展（覆盖「包版本为 X」形态）")

# ---------------- 3) _bump.py：删掉已失效的两条「包版本」规则 ----------------
B = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_bump.py")
s, crlf = read(B, must_lf=True)
OLD_B = '''    for s in SCRIPTS:
        # 有的写「包版本为 X，」有的写「与包版本 X 不对应，」
        rules.append(("scripts/" + s, "包版本为 %s，" % fv, "包版本为 %s，" % tv, None))
        rules.append(("scripts/" + s, "与包版本 %s 不对应" % fv,
                      "与包版本 %s 不对应" % tv, None))
'''
NEW_B = '''    # v1.11.3：原先这里还有两条「包版本为 X，」/「与包版本 X 不对应」的规则 —— 已删除。
    # 它们**只在文本已等于当前版本时才命中**（且 expect=None 静默跳过），一旦某次升版漏改
    # 就自我锁定、永远追不上（实测：5 个脚本的「注」段写死 1.9.10 长达 10 个版本无人发现）。
    # 现「注」段已改为**版本无关**表述，且 `58a` 会扫描任何「包版本为 X」形态并比对 SSOT。
'''
s = sub(s, OLD_B, NEW_B, "_bump.py dead rules")
write(B, s, crlf)
print("✓ _non_release/_bump.py：删除已失效的「包版本」规则")
print("\nv1.11.3 补丁完成。")
