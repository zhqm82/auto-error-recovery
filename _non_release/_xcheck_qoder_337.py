# -*- coding: utf-8 -*-
"""交叉核验：下游 337/218 的覆盖边界 + 我们 58a 的覆盖边界（只读）。"""
import os
import re

Q = r"C:\Users\steven\Desktop\qoder auto-error-recovery\auto-error-recovery"
O = r"C:\Users\steven\Desktop\auto-error-recovery\auto-error-recovery"


def rd(root, rel):
    with open(os.path.join(root, *rel.split("/")), "rb") as f:
        return f.read().decode("utf-8", errors="replace").replace("\r\n", "\n")


print("=" * 68)
print("① 下游 337 的 5 条指针模式 —— 逐个实测能否命中")
P337 = [
    ("SKILL.md", r"版本 (\d+\.\d+\.\d+)（正式发布版）"),
    ("SKILL.md", r"为 \*\*SSOT\*\*（当前 \*\*`(\d+\.\d+\.\d+)`\*\*）"),
    ("RELEASE.md", r"\*\*版本 `(\d+\.\d+\.\d+)`（正式发布版）\*\*"),
    ("CHANGELOG.md", r"^> \| \*\*正式发布版\*\* \| \*\*`(\d+\.\d+\.\d+)`\*\*"),
    ("references/version_notes.md", r"\*\*正式发布版 `(\d+\.\d+\.\d+)`\*\*"),
]
for rel, pat in P337:
    m = re.search(pat, rd(Q, rel), re.M if pat.startswith("^") else 0)
    print("  %-28s %-8s %s" % (rel, (m.group(1) if m else None), pat[:44]))

print()
print("② 下游文档里所有「（当前 `X.Y.Z`）」形式的**现状声明** —— 是否都被 337 覆盖？")
covered = set()
for rel, pat in P337:
    covered.add(rel)
for rel in ("SKILL.md", "RELEASE.md", "CHANGELOG.md", "references/version_notes.md"):
    for i, ln in enumerate(rd(Q, rel).split("\n"), 1):
        for m in re.finditer(r"（当前\s*`?(\d+\.\d+\.\d+)`?\s*）", ln):
            print("  %s:%d  「（当前 %s）」  %s" % (rel, i, m.group(1), ln.strip()[:78]))
            if rel == "RELEASE.md":
                print("        ↳ 337 对 RELEASE.md 只钉 `**版本 X（正式发布版）**` → **本条不在守卫范围** ⚠️")

print()
print("=" * 68)
print("③ 我们 58a 的覆盖边界：脚本 docstring 是**可选**加入的吗？")
src = rd(O, "test/run_all.py")
i = src.find("for _fn58 in sorted(os.listdir(SCRIPTS))")
print("  58a 片段：")
for ln in src[i:i + 420].split("\n")[:8]:
    print("    " + ln)
print("  ↳ `if _v58 is not None:` → 脚本**没写版本号就不会进载体表** → 全部脚本都丢版本号时 58a 仍绿 ⚠️")
print("  ↳ 下游 218 对应做法：`len(_decl218) >= 5`（**要求至少 5 个模块确实带着版本号**）")
