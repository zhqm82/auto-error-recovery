# -*- coding: utf-8 -*-
"""只读扫描：下游分支 `qoder auto-error-recovery` 的版本载体与漂移。

用法：
    python _non_release/_scan_qoder_ver.py --carriers      # 版本载体清单
    python _non_release/_scan_qoder_ver.py --semantic      # 按语义类别扫陈旧引用
    python _non_release/_scan_qoder_ver.py --all
"""
import argparse
import os
import re

SKILL = r"C:\Users\steven\Desktop\qoder auto-error-recovery\auto-error-recovery"


def rd(rel):
    p = os.path.join(SKILL, rel)
    with open(p, "rb") as f:
        raw = f.read()
    return raw.decode("utf-8", errors="replace").replace("\r\n", "\n")


def ver(rel, pat):
    m = re.search(pat, rd(rel), re.M)
    return m.group(1) if m else None


CARRIERS = [
    ("SKILL.md frontmatter（SSOT）", "SKILL.md", r"^version:\s*([0-9.]+)\s*$"),
    ("SKILL.md 正文版本行", "SKILL.md", r"> \*\*版本 ([0-9.]+)（正式发布版）\*\*"),
    ("SKILL.md 当前为", "SKILL.md", r"当前为 \*\*`([0-9.]+)`\*\*。"),
    ("RELEASE.md 版本行", "RELEASE.md", r"> \*\*版本 `([0-9.]+)`（正式发布版）\*\*"),
    ("RELEASE.md 版本号单元", "RELEASE.md", r"\| \*\*版本号\*\* \| `([0-9.]+)`（正式发布版） \|"),
    ("CHANGELOG 索引首行", "CHANGELOG.md", r"\[v([0-9.]+)\]\(#v[0-9]+\) \|"),
    ("version_notes 正式发布版", "references/version_notes.md", r"正式发布版 `([0-9.]+)`"),
]

# 语义类别 → 探测模式（「说的是过去还是现在」）
SEMANTIC = [
    ("现状声明", r"本技能\s*`?[0-9.]+`?\s*为正式发布版|版本号[^\n]{0,12}[0-9.]+"),
    ("政策陈述", r"固定版本号|不随迭代|不递增|不再递增|冻结"),
    ("操作指令", r"用\s*`?[0-9.]+`?\s*版覆盖|请用\s*`?[0-9.]+`?|以\s*`?[0-9.]+`?\s*发布"),
    ("验收清单", r"- \[ \][^\n]{0,80}[0-9]+\.[0-9]+\.[0-9]+"),
    ("章节标题", r"^#{2,4}\s[^\n]*[0-9]+\.[0-9]+\.[0-9]+"),
]


def carriers():
    ssot = ver("SKILL.md", r"^version:\s*([0-9.]+)\s*$")
    print("下游 SSOT（SKILL.md frontmatter）= %s" % ssot)
    print()
    bad = {}
    rows = []
    for label, rel, pat in CARRIERS:
        v = ver(rel, pat)
        rows.append((label, v))
        if label.endswith("（SSOT）"):
            continue
        if v is None:
            bad[label] = "（无此载体）"
        elif v != ssot:
            bad[label] = v
    for label, v in rows:
        mark = "OK" if (label.endswith("（SSOT）") or v == ssot) else ("（无）" if v is None else "❌ 漂移")
        print("  %-28s %-8s %s" % (label, v, mark))
    for fn in sorted(os.listdir(os.path.join(SKILL, "scripts"))):
        if fn.endswith(".py"):
            v = ver("scripts/" + fn, r"auto-error-recovery ([0-9.]+) · ")
            if v is not None:
                print("  %-28s %-8s %s" % ("scripts/" + fn, v, "OK" if v == ssot else "❌ 漂移"))
                if v != ssot:
                    bad["scripts/" + fn] = v
    print()
    print(">>> 漂移项:", bad if bad else "无")
    return ssot, bad


def semantic(ssot):
    print("=== 按语义类别扫（判据：这句话说的是过去还是现在）===")
    files = ["SKILL.md", "RELEASE.md", "CHANGELOG.md", "references/version_notes.md"]
    hits = 0
    for rel in files:
        try:
            lines = rd(rel).split("\n")
        except OSError:
            continue
        for i, ln in enumerate(lines, 1):
            for cat, pat in SEMANTIC:
                if re.search(pat, ln):
                    if ssot and ssot in ln:
                        continue  # 当前版本，正常
                    print("  [%s] %s:%d  %s" % (cat, rel, i, ln.strip()[:118]))
                    hits += 1
                    break
    print()
    print(">>> 命中 %d 处（需人工判「过去 / 现在」）" % hits)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--carriers", action="store_true")
    ap.add_argument("--semantic", action="store_true")
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    ssot = None
    if a.all or a.carriers:
        ssot, _ = carriers()
    if a.all or a.semantic:
        if ssot is None:
            ssot = ver("SKILL.md", r"^version:\s*([0-9.]+)\s*$")
        semantic(ssot)
    if not (a.all or a.carriers or a.semantic):
        ap.print_help()


if __name__ == "__main__":
    main()
