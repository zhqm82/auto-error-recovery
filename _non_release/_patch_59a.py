# -*- coding: utf-8 -*-
"""P1 + P5：给套件加 `59a` 结构锁；修 3 处 E303（3 连空行）。

⚠️ 写成文件执行 —— 直接 heredoc 会把替换文本里的 `\\n` 破坏成字面 `/n`
   （本轮已实测踩中，产出文件直接 SyntaxError）。
"""
import io
import os

SK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "auto-error-recovery")
T = os.path.join(SK, "test", "run_all.py")


def read(p, must_lf=None):
    with io.open(p, "rb") as f:
        raw = f.read()
    c, l = raw.count(b"\r\n"), raw.count(b"\n")
    crlf = (c == l and c > 0)
    assert c == 0 or crlf, "%s 行尾混合（CRLF %d / LF %d）" % (p, c, l - c)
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


# ==========================================================================
# P1：在 58a 之后插入 59a
# ==========================================================================
s, crlf = read(T, must_lf=False)
assert crlf, "run_all.py 应为 CRLF"

ANCHOR = '''        check("58a every current-version carrier equals the SSOT (SKILL.md frontmatter)",
              bool(_ssot58) and not _bad58 and _nscript58 >= 5,
              f"ssot={_ssot58} mismatch={_bad58} script_carriers={_nscript58}")
'''

BLOCK = '''
        # 59a【元守卫】全库**函数内**不得再有裸 `sys.path.insert`（须走 common.sibling_module）。
        #
        # 来源（v1.10.4）：v1.10.3 把 **7 处**「sys.path 去重插入 + 懒导入兄弟模块」收敛为
        # `common.sibling_module` —— 但这条纪律此前**只写在注释里**（7 份实现各自维护），
        # 新增第 8 处时极易退回裸 insert（长驻进程里 sys.path 无界膨胀）。
        # 本仓库「同一语义两处实现」已复发 **9 次**，故给新出口**配锁**，而不是再写一段注释。
        #
        # 规则（AST 判定所属函数，**不扫文本** —— 注释里的历史说明不该被判违规）：
        #   · **模块级** → 放行。脚本顶部那段守卫**必须**在 `import common` **之前**执行
        #     （`common` 还不一定在 sys.path 上），鸡生蛋，无法用 sibling_module 替代。
        #   · **函数内** → 只允许 `common.py` 的 `sibling_module`。
        #
        # ⚠️ 防「半装饰性断言」：若 AST 匹配式写错（例如恒不命中），`_bad59a` 恒为空、
        #    本条恒绿。故同时要求**正向命中恰好 1 处**（就是 sibling_module 那一处）——
        #    匹配式一旦失效，这条会转红。
        _bad59a = []
        _allow59a = []
        for _fn59a in sorted(os.listdir(SCRIPTS)):
            if not _fn59a.endswith(".py"):
                continue
            with open(os.path.join(SCRIPTS, _fn59a), encoding="utf-8") as _fh59a:
                _t59a = ast.parse(_fh59a.read(), filename=_fn59a)
            _own59a = {}
            for _n59a in ast.walk(_t59a):
                if isinstance(_n59a, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    for _c59a in ast.walk(_n59a):
                        _own59a.setdefault(id(_c59a), _n59a.name)
            for _n59a in ast.walk(_t59a):
                if not isinstance(_n59a, ast.Call):
                    continue
                _f59a = _n59a.func
                if not (isinstance(_f59a, ast.Attribute) and _f59a.attr == "insert"
                        and isinstance(_f59a.value, ast.Attribute)
                        and _f59a.value.attr == "path"):
                    continue
                _fnname59a = _own59a.get(id(_n59a))
                if _fnname59a is None:
                    continue                      # 模块级：放行
                if _fn59a == "common.py" and _fnname59a == "sibling_module":
                    _allow59a.append("%s:%d" % (_fn59a, _n59a.lineno))
                else:
                    _bad59a.append("%s:%d in %s()" % (_fn59a, _n59a.lineno, _fnname59a))
        check("59a no bare sys.path.insert inside a function (must use common.sibling_module)",
              not _bad59a and len(_allow59a) == 1,
              f"violations={_bad59a} allowed={_allow59a}")
'''
s = sub(s, ANCHOR, ANCHOR + BLOCK, "run_all.py: insert 59a")
write(T, s, crlf)
print("✓ test/run_all.py：新增 59a（CRLF 保持）")

# ==========================================================================
# P5：修 3 处 E303（3 连空行 → 2 空行）
# ==========================================================================
for fn, anchor, label in (
        ("common.py", "\n\n\n\ndef as_bool(v, default=None):", "common:as_bool"),
        ("common.py", "\n\n\n\ndef age_in_days(candidate, reference):", "common:age_in_days"),
        ("error_logger.py",
         "\n\n\n\n# 异常名 / 错误码（用于 fingerprint 稳定聚合）", "el:fingerprint-re")):
    P = os.path.join(SK, "scripts", fn)
    s, crlf = read(P, must_lf=True)
    s = sub(s, anchor, anchor[1:], label)          # 去掉一个换行 = 少一个空行
    write(P, s, crlf)
    print("✓ scripts/%s：%s 的 3 连空行已修" % (fn, label))

print("\nP1 + P5 完成。")
