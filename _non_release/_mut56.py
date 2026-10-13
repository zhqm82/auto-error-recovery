#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v1.10.0（P3-1 reclaim）的反向证明：7 变异 × 全套件。

用法：python _non_release/_mut56.py --mut M80 | --restore | --list
"""
import argparse
import hashlib
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = os.path.join(REPO, "auto-error-recovery", "scripts")
CM = os.path.join(S, "common.py")
EL = os.path.join(S, "error_logger.py")

MUTATIONS = {
    # ── M80：命名范围闸放宽到也认 `.aer.lock` → 56b 应转红（活锁被列入）
    "M80": (CM, [
        ('    ("tmp", re.compile(r"^[^/\\\\]+\\.tmp$")),',
         '    ("tmp", re.compile(r"^[^/\\\\]+\\.(tmp|lock)$")),'),
    ], "56b", "命名闸放宽到 .lock → 56b 应转红（活锁被列入）"),

    # ── M81：去掉「--yes 必须带 --category」的闸门 → 56c 应转红
    "M81": (EL, [
        ('    if args.yes and not wanted:',
         '    if False and args.yes and not wanted:   # MUTANT M81'),
    ], "56c", "去掉 --yes 必须带 --category 的闸门 → 56c 应转红"),

    # ── M82：载荷里带上文件内容 → 56d 应转红（canary 泄露）
    "M82": (CM, [
        ('            items.append({"category": cat, "name": rel, "bytes": size, "path": p})',
         '            items.append({"category": cat, "name": rel, "bytes": size, "path": p,\n'
         '                          "content": open(p, encoding="utf-8",\n'
         '                                          errors="replace").read()[:200]})   # MUTANT M82'),
    ], "56d", "载荷带上文件内容 → 56d 应转红（canary 泄露）"),

    # ── M83：去掉 tmp 的孤儿宽限期（新鲜 tmp 也照删）→ 56f 应转红
    "M83": (CM, [
        ('            if cat == "tmp" and age < _reclaim_tmp_grace():',
         '            if False and cat == "tmp" and age < _reclaim_tmp_grace():   # MUTANT M83'),
    ], "56f", "去掉 tmp 宽限期 → 56f 应转红（新鲜 tmp 被误删）"),

    # ── M84：去掉「非普通文件」这一档（目录也进清单）→ 56g 应转红
    "M84": (CM, [
        ('                if not os.path.isfile(p):\n'
         '                    unreadable.append({"scope": scope, "name": rel, "error": "不是普通文件"})\n'
         '                    continue\n',
         ''),
    ], "56g", "去掉非普通文件档 → 56g 应转红（目录不再进 unreadable）"),

    # ── M85：命名闸的 quarantine 正则丢掉 `-lines` 锚点 → 56e 应转红
    "M85": (CM, [
        ('    ("quarantine", re.compile(r"^[^/\\\\]+\\.corrupt-lines$")),',
         '    ("quarantine", re.compile(r"^[^/\\\\]+\\.corrupt")),'),
    ], "56e", "quarantine 正则丢锚点 → 56e 应转红（.corrupt 被误判成 quarantine）"),

    # ── M86：**两道闸门一起拆** → 裸 `reclaim`（无 --category、无 --yes）也照删 → 56c 应转红
    # ⚠️ 初版只把 `wanted` 填满、却**仍走 `return`** —— 语义没变，56c 照绿。
    # 那是「变异没生效」的典型：锚点命中了，**行为没变**。
    # 且「默认只盘点」实际由**两道独立闸门**共同保护（无类别 → 盘点分支；无 --yes → 预览分支），
    # 故只拆一道不够，必须两道一起拆才谈得上「破坏了这条性质」。
    "M86": (EL, [
        ('    if not wanted:\n'
         '        payload["removed"] = []\n'
         '        payload["hint"] = ("未删除任何文件。确认要收哪一类后加 --category（可重复）与 --yes，"\n'
         '                           "例如 reclaim --category quarantine tmp --yes。")\n'
         '        print(json.dumps(payload, ensure_ascii=False, indent=2))\n'
         '        return\n',
         '    if not wanted:\n'
         '        wanted = list(RECLAIM_CATEGORIES)   # MUTANT M86a\n'),
        ('    if not args.yes or args.dry_run:',
         '    if args.dry_run:   # MUTANT M86b'),
    ], "56c", "两道闸门一起拆 → 裸 reclaim 也照删 → 56c 应转红"),
}

BAK = ".bak56"


def md5_of(p):
    with open(p, "rb") as f:
        return hashlib.md5(f.read()).hexdigest()


def apply_mutation(mid):
    path, subs, expect, desc = MUTATIONS[mid]
    bak = path + BAK
    if not os.path.exists(bak):
        with open(path, "rb") as f:
            data = f.read()
        with open(bak, "wb") as f:
            f.write(data)
    raw = open(path, "rb").read().decode("utf-8")
    crlf = raw.count("\r\n") > 0
    s = raw.replace("\r\n", "\n")
    before = md5_of(path)
    for old, new in subs:
        n = s.count(old)
        assert n == 1, "MUTANT %s: anchor want 1 got %d :: %r" % (mid, n, old[:70])
        s = s.replace(old, new, 1)
    open(path, "wb").write((s.replace("\n", "\r\n") if crlf else s).encode("utf-8"))
    print("MUTATED %s :: %s\n  file=%s\n  before=%s\n  after =%s\n  expect red: %s"
          % (mid, desc, os.path.relpath(path, REPO), before, md5_of(path), expect))
    return 0


def restore():
    any_done = False
    for path in (CM, EL):
        bak = path + BAK
        if os.path.exists(bak):
            with open(bak, "rb") as f:
                data = f.read()
            with open(path, "wb") as f:
                f.write(data)
            os.remove(bak)
            print("RESTORED %s md5=%s" % (os.path.relpath(path, REPO), md5_of(path)))
            any_done = True
    if not any_done:
        print("nothing to restore")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mut")
    ap.add_argument("--restore", action="store_true")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    if a.list:
        for k, v in MUTATIONS.items():
            print("%-4s → %-8s %s" % (k, v[2], v[3]))
        return 0
    if a.restore:
        return restore()
    if a.mut:
        if a.mut not in MUTATIONS:
            print("unknown %r" % a.mut)
            return 2
        return apply_mutation(a.mut)
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
