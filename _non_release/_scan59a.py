# -*- coding: utf-8 -*-
"""`59a` 原型：**函数内裸 `sys.path.insert` 元守卫**（建议纳入 `test/run_all.py`）。

规则（AST 判定，不扫文本 —— 注释里的历史说明不该被判违规）：
  · **模块级** `sys.path.insert` → 放行。
    理由：脚本顶部那段守卫**必须**在 `import common` **之前**执行
    （`common` 还不一定在 `sys.path` 上），鸡生蛋问题，无法用 `sibling_module` 替代。
  · **函数内** `sys.path.insert` → 只允许 `common.py` 的 `sibling_module`。
    理由：这正是 v1.10.3 收敛掉的 7 处样板；它靠注释维持纪律，无代码承载，
    是本仓库头号缺陷类「同一语义两处实现」（已复发 9 次）的形态来源。

用法：python _non_release/_scan59a.py    # rc=0 干净；rc=1 有违规
"""
import ast
import os
import sys

SCRIPTS = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                       "..", "auto-error-recovery", "scripts"))
ALLOWED = ("common.py", "sibling_module")


def find_violations(scripts_dir=SCRIPTS):
    bad = []
    for fn in sorted(os.listdir(scripts_dir)):
        if not fn.endswith(".py"):
            continue
        with open(os.path.join(scripts_dir, fn), encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), filename=fn)
        owner = {}
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for ch in ast.walk(node):
                    owner.setdefault(id(ch), node.name)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            f = node.func
            if not (isinstance(f, ast.Attribute) and f.attr == "insert"
                    and isinstance(f.value, ast.Attribute) and f.value.attr == "path"):
                continue
            func = owner.get(id(node))
            if func is not None and (fn, func) != ALLOWED:
                bad.append("%s:%d 函数 %s() 内" % (fn, node.lineno, func))
    return bad


if __name__ == "__main__":
    v = find_violations()
    if v:
        print("FAIL 59a 函数内裸 sys.path.insert 回归（须走 common.sibling_module）：")
        for x in v:
            print("  -", x)
        sys.exit(1)
    print("PASS 59a 全库函数内 sys.path.insert 仅存在于 common.sibling_module")
    sys.exit(0)
