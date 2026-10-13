# -*- coding: utf-8 -*-
"""复核 58a 的载体抽取（与套件里同一逻辑，文件式避免 shell 转义干扰）。"""
import os
import re

SKILL_DIR = "auto-error-recovery"
SCRIPTS = os.path.join(SKILL_DIR, "scripts")


def rd(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def ver(p, pat):
    m = re.search(pat, rd(p), re.M)
    return m.group(1) if m else None


ssot = ver(os.path.join(SKILL_DIR, "SKILL.md"), r"^version:\s*([0-9.]+)\s*$")
print("SSOT =", ssot)
car = {
    "SKILL.md 正文版本行": ver(os.path.join(SKILL_DIR, "SKILL.md"),
                           r"> \*\*版本 ([0-9.]+)（正式发布版）\*\*"),
    "SKILL.md 当前为": ver(os.path.join(SKILL_DIR, "SKILL.md"),
                        r"当前为 \*\*`([0-9.]+)`\*\*。"),
    "RELEASE.md 版本行": ver(os.path.join(SKILL_DIR, "RELEASE.md"),
                          r"> \*\*版本 `([0-9.]+)`（正式发布版）\*\*"),
    "RELEASE.md 版本号单元": ver(os.path.join(SKILL_DIR, "RELEASE.md"),
                            r"\| \*\*版本号\*\* \| `([0-9.]+)`（正式发布版） \|"),
    "CHANGELOG 索引首行": ver(os.path.join(SKILL_DIR, "CHANGELOG.md"),
                          r"\[v([0-9.]+)\]\(#v[0-9]+\) \|"),
    "version_notes 正式发布版": ver(os.path.join(SKILL_DIR, "references", "version_notes.md"),
                                r"正式发布版 `([0-9.]+)`"),
}
for fn in sorted(os.listdir(SCRIPTS)):
    if fn.endswith(".py"):
        v = ver(os.path.join(SCRIPTS, fn), r"auto-error-recovery ([0-9.]+) · ")
        if v is not None:
            car["scripts/" + fn] = v

bad = {k: v for k, v in car.items() if v != ssot}
for k, v in car.items():
    print("  %-26s %-8s %s" % (k, v, "OK" if v == ssot else "❌"))
print(">>>", "✅ 全部一致" if (ssot and not bad) else "❌ mismatch=%s" % bad)
