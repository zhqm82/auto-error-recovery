"""全库扫：库字段未归一就做字符串操作（v1.9.10 的同类缺陷普查 —— 最终规则）。

**两条规则**（都要求整段源码里出现 `as_str` / `_as_str`，否则违规）：

  规则 A（裸变量形态）：`(X or "")` 后直接调字符串方法，X 是**普通 Name**
      —— 命中 `_ts_ok` 的 `(ts or "").strip()` 这一类。
      ⚠️ 只认「最后一个值是空串字面量」的 BoolOp：`(err or out or "…%d" % code)` 这种
      子进程输出（必然是 str）不算违规。

  规则 B（字段形态）：`X.get("...")` 后直接调字符串方法，X 是**记录类变量名**
      —— 命中 `self_review` 的 `(r.get("fingerprint") or "").strip()` 这一类。
"""
import ast
import os
import sys

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "auto-error-recovery", "scripts")
RECV = {"rec", "r", "e", "entry", "record", "rs", "obj", "row", "it"}   # 记录类变量名（硬写）
STR_METHODS = {"strip", "lower", "upper", "replace", "split", "lstrip", "rstrip"}


def _empty_str_const(node):
    return (isinstance(node, ast.Constant) and isinstance(node.value, str)
            and node.value == "")


def scan(src, fn):
    out = []
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr in STR_METHODS):
            continue
        inner = node.func.value
        hit = False
        # ---- 规则 A ----
        # ⚠️ 必须 `isinstance(inner.op, ast.Or)`，**不能**写 `inner.op is ast.Or` ——
        # 后者比较的是「实例 is 类」，恒为假 → 规则 A **永远不触发**（零覆盖判据）。
        # 本扫描器初版正是这么写的，被「注入旧写法 → 应转红」的反向证明当场抓出。
        if isinstance(inner, ast.BoolOp) and isinstance(inner.op, ast.Or):
            if inner.values and _empty_str_const(inner.values[-1]) \
               and isinstance(inner.values[0], ast.Name):
                hit = True
        # ---- 规则 B ----
        root = inner.values[0] if (isinstance(inner, ast.BoolOp) and inner.values) else inner
        if isinstance(root, ast.Call) and isinstance(root.func, ast.Attribute) \
           and root.func.attr == "get" and isinstance(root.func.value, ast.Name) \
           and root.func.value.id in RECV:
            hit = True
        if not hit:
            continue
        seg = ast.get_source_segment(src, node) or ""
        if "as_str" in seg:
            continue
        out.append((fn, node.lineno, ast.unparse(node)[:78]))
    return out


violations = []
n = 0
for fn in sorted(os.listdir(SCRIPTS)):
    if not fn.endswith(".py"):
        continue
    n += 1
    violations += scan(open(os.path.join(SCRIPTS, fn), encoding="utf-8").read(), fn)

print("扫描 %d 个脚本；违规 %d 处" % (n, len(violations)))
for v in violations:
    print("  %-22s :%-5d %s" % v)
if not violations:
    print("  （无）")
sys.exit(1 if violations else 0)
