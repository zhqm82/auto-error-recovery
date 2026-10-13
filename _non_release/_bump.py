# -*- coding: utf-8 -*-
"""版本号递增工具（两阶段 + 幂等 + 命中数校验 + 可续跑）—— auto-error-recovery

为什么要有这个文件：
    本项目每发一个版本，都要把「版本号」和「测试项数」改到 **8 个文件、约 20 处**地方
    （SKILL.md / RELEASE.md / CHANGELOG 索引 / version_notes.md / 5 个脚本的说明文字）。
    此前每轮都是**临时写个脚本、改完就删**，下次再重写一遍。
    本文件把它固定下来，并且做到三件之前没做的事：

      1. **幂等**：已经改过的地方会被跳过，重复运行不会把内容改坏；
      2. **命中数校验**：每一处替换都要求「恰好命中 N 次」，
         一旦某个文件的写法变了（多一处/少一处），立刻停下报错，
         而不是「改了一半、静默继续」——那才是最难查的错误；
      3. **两阶段（P4-1 新增）**：先**只读预检全部规则**，**有任何一处不过就零写入退出**；
         全部通过才进入写入阶段。这样「某处锚点失配」不会再留下**半改状态**。

为什么必须两阶段（P4-1 · 事故背景，2026-10-10）：
    原实现是「边预检边写盘、出错即 break」。听起来是 fail-fast，实则**前面已写盘**——
    v1.10.0 升级时就踩中：`RELEASE.md` 的锚点失配，而此时 `SKILL.md` 已被改成新版本，
    其余文件未改，留下**半改状态**（版本号改了一半的文件比不改更难查）。
    两阶段把「预检」与「写入」彻底分开：预检不过 → 一个字节都不动。

可续跑（`--from-version` / `--from-baseline`）：
    即便两阶段，若**进程在写入阶段被强杀**，仍可能留下半改状态。
    此时**不能**直接重跑 —— 因为「当前版本」是从 `SKILL.md` 读的，它已被改成新版本，
    工具会判定 `fv == tv`（新版本与当前版本相同）而拒绝。
    故新增 `--from-version` / `--from-baseline`：**显式给出旧值**，工具据此重建全部规则，
    已改过的处（幂等）自动跳过、未改过的处补齐 —— 即「续跑」：

        python -B _non_release/_bump.py --to 1.10.0 --baseline 490 \\
            --from-version 1.9.10 --from-baseline 483

用法（在工作目录根运行）：

    # 先看会改什么，不动文件（= 阶段 1 预检）
    python -B _non_release/_bump.py --to 1.7.3 --baseline 361 --dry-run

    # 真改
    python -B _non_release/_bump.py --to 1.7.3 --baseline 361

    # 顺带把「基线拆解」那句补上新版本的一段
    python -B _non_release/_bump.py --to 1.7.3 --baseline 361 \\
        --breakdown "v1.7.3 xxx修复再新增 7 项"

本工具**只改「版本号 + 项数」这类机械内容**。以下需要人工补，工具不会碰：
    · CHANGELOG.md 的新版本小节正文
    · RELEASE.md 里的功能描述

运行结束会打印一份「还需人工处理」的清单。
"""

import argparse
import datetime
import io
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_ROOT = os.path.dirname(HERE)
# --root 可指向**另一份副本**：用于在不碰真包的前提下测试本工具。
ROOT = DEFAULT_ROOT
SKILL = os.path.join(ROOT, "auto-error-recovery")

SCRIPTS = ["auto_fix.py", "error_analyzer.py", "error_logger.py",
           "knowledge_base.py", "self_review.py"]


def read(path):
    """读文件：把行尾统一成 \n 方便匹配，**同时返回原始行尾类型**。

    ⚠️ 必须显式处理行尾：若直接用文本模式读、再文本模式写，
    Python 的「通用换行」会把 CRLF 读成 LF，写回时就**把整个文件的行尾换掉**——
    git diff 会显示「整个文件都改了」，真实改动被淹没。本项目对此有硬纪律：
    SKILL.md / RELEASE.md / test/run_all.py 是 CRLF，其余是 LF。
    """
    with io.open(path, "rb") as f:
        raw = f.read()
    _c, _l = raw.count(b"\r\n"), raw.count(b"\n")
    # v1.7.3 修复：原判据是 `b"\r\n" in raw`（**全文只要有一个 CRLF 就算 CRLF**）——
    # 一个混行尾文件（例如合并残留）会被**整体**改写成 CRLF，触发
    # 「整个文件都改了」的假 diff。现改为三态判定：纯 CRLF / 纯 LF / 混合。
    # 混合时**直接报错**，而不是猜一种 —— 猜错就静默改坏行尾。
    if _c == _l and _c > 0:
        crlf = True
    elif _c == 0:
        crlf = False
    else:
        raise SystemExit(
            "ERROR: %s 是**混合行尾**（CRLF %d / LF %d）——本工具拒绝改写，"
            "请先统一行尾再运行。" % (path, _c, _l))
    return raw.decode("utf-8").replace("\r\n", "\n"), crlf


def write(path, text, crlf):
    """按**原始行尾**写回（crlf=True 就把 \n 还原成 \r\n）。"""
    out = text.replace("\n", "\r\n") if crlf else text
    with io.open(path, "wb") as f:
        f.write(out.encode("utf-8"))


def detect_current():
    """从 SKILL.md 读出「当前版本」和「当前测试项数」，省得手工输入。"""
    s, _crlf = read(os.path.join(SKILL, "SKILL.md"))
    m = re.search(r"^version:\s*(\d+\.\d+\.\d+)\s*$", s, re.M)
    b = re.search(r"当前基线：\*\*(\d+) 项断言\*\*", s)
    if not m or not b:
        raise SystemExit("ERROR: 无法从 SKILL.md 读出当前版本或基线数")
    return m.group(1), b.group(1)


def build_rules(fv, tv, bf, bt, dt):
    """返回 [(相对路径, 旧文本, 新文本, 期望命中数), ...]。"""
    rules = []

    # ---- SKILL.md ----
    rules += [
        ("SKILL.md", "version: %s\n" % fv, "version: %s\n" % tv, 1),
        ("SKILL.md", "> **版本 %s（正式发布版）** ｜ 最后更新 " % fv,
         "> **版本 %s（正式发布版）** ｜ 最后更新 " % tv, 1),
        ("SKILL.md", "当前为 **`%s`**。" % fv, "当前为 **`%s`**。" % tv, 1),
        ("SKILL.md", "当前基线：**%s 项断言**" % bf,
         "当前基线：**%s 项断言**" % bt, 1),
    ]

    # ---- RELEASE.md ----
    rules += [
        ("RELEASE.md", "> **版本 `%s`（正式发布版）**" % fv,
         "> **版本 `%s`（正式发布版）**" % tv, 1),
        # v1.10.2 补：技能信息表的「版本号」单元。此前**未被本工具覆盖**，
        # 于是一路停在 `1.0.0`，与同文件顶部的版本声明**直接矛盾**（版本号梳理时发现）。
        ("RELEASE.md", "| **版本号** | `%s`（正式发布版） |" % fv,
         "| **版本号** | `%s`（正式发布版） |" % tv, 1),
        ("RELEASE.md", "# 应输出 %s/%s checks passed" % (bf, bf),
         "# 应输出 %s/%s checks passed" % (bt, bt), 1),
        ("RELEASE.md", "**%s 项（" % bf, "**%s 项（" % bt, 1),
        ("RELEASE.md", "- **稳定**：%s 项确定性断言全绿" % bf,
         "- **稳定**：%s 项确定性断言全绿" % bt, 1),
        ("RELEASE.md", "==== %s/%s checks passed ====" % (bf, bf),
         "==== %s/%s checks passed ====" % (bt, bt), 1),
        ("RELEASE.md", "确认 `%s/%s`" % (bf, bf), "确认 `%s/%s`" % (bt, bt), 1),
        ("RELEASE.md", "输出 %s/%s、退出码 0" % (bf, bf),
         "输出 %s/%s、退出码 0" % (bt, bt), 1),
    ]

    # ---- references/version_notes.md ----
    rules += [
        ("references/version_notes.md", "**正式发布版 `%s`**" % fv,
         "**正式发布版 `%s`**" % tv, 1),
    ]

    # ---- 5 个脚本的说明文字 ----
    for s in SCRIPTS:
        rules.append(("scripts/" + s,
                      "auto-error-recovery %s · " % fv,
                      "auto-error-recovery %s · " % tv, 1))
    for s in SCRIPTS:
        # 有的写「包版本为 X，」有的写「与包版本 X 不对应，」
        rules.append(("scripts/" + s, "包版本为 %s，" % fv, "包版本为 %s，" % tv, None))
        rules.append(("scripts/" + s, "与包版本 %s 不对应" % fv,
                      "与包版本 %s 不对应" % tv, None))

    return rules, dt


def build_breakdown_rules(breakdown):
    """返回 [(相对路径, 结尾锚点), ...]（未给 --breakdown 时为空）。"""
    if not breakdown:
        return []
    return [("SKILL.md", "），按来源版本分组："),
            ("RELEASE.md", "）** |")]


def apply_rule(path, old, new, expect, dry):
    """返回 (状态, 说明)。状态 ∈ {changed, skipped, error}。"""
    text, crlf = read(path)
    # 幂等：新内容已在、旧内容已不在 → 说明改过了，跳过
    if new in text and old not in text:
        return "skipped", "已改过"
    n = text.count(old)
    if n == 0:
        # 允许「本文件不含该模式」（例如脚本里两种写法只出现一种）
        if expect is None:
            return "skipped", "本文件无此写法"
        return "error", "找不到要改的内容（期望 %d 处，实际 0 处）" % expect
    if expect is not None and n != expect:
        return "error", "命中 %d 处，但期望 %d 处" % (n, expect)
    if not dry:
        write(path, text.replace(old, new), crlf)
    return "changed", "%d 处" % n


def print_manual_todo():
    print()
    print("还需人工处理（本工具不碰）：")
    print("  1. CHANGELOG.md —— 版本索引行 + 新版本小节正文")
    print("  2. RELEASE.md  —— 若本版有功能变化，更新功能描述")
    print("  3. 跑 test/run_all.py 确认全绿（元断言 #18 会校验 SKILL.md 声明的项数）")
    print("  4. python _pack_skill.py && python _verify_zip.py")
    print("  5. python -B _non_release/_pack_dist.py")
    print("  6. 同步本地安装（约定例外 1）")


def main():
    ap = argparse.ArgumentParser(description="版本号递增（两阶段 + 幂等 + 命中数校验 + 可续跑）")
    ap.add_argument("--to", required=True, help="新版本号，如 1.7.3")
    ap.add_argument("--baseline", required=True, help="新的测试项数，如 361")
    ap.add_argument("--breakdown", default="",
                    help="追加到「基线拆解」句尾的一段，如 'v1.7.3 xxx再新增 7 项'")
    ap.add_argument("--dry-run", action="store_true",
                    help="只做阶段 1 预检，不动文件")
    # ---- 续跑：显式给出旧值（上次升级中途中断时用）----
    ap.add_argument("--from-version", dest="from_version", default=None,
                    help="续跑用：旧版本号。给出后允许 fv==tv（半改状态恢复）")
    ap.add_argument("--from-baseline", dest="from_baseline", default=None,
                    help="续跑用：旧项数。通常与 --from-version 一起给")
    ap.add_argument("--root", default=DEFAULT_ROOT,
                    help="技能所在的工作目录（默认本仓库根）；指向副本可用于测试")
    args = ap.parse_args()

    # --root 生效：**必须放在校验之前**。
    # ⚠️ 这段曾被我一次「清理坏替换」的编辑误删，导致「在副本上测试」实际改了真包
    #    （把版本号改成了 1.7.3）。教训：改完必须**验证参数真的生效**，
    #    而不是假定「我写了它就生效」。
    global ROOT, SKILL
    ROOT = os.path.abspath(args.root)
    SKILL = os.path.join(ROOT, "auto-error-recovery")

    # --root 生效（放在校验之前）
    if not re.match(r"^\d+\.\d+\.\d+$", args.to):
        raise SystemExit("ERROR: --to 必须是三段式版本号，如 1.7.3（不能写 1.7 或 1）")
    if not args.baseline.isdigit():
        raise SystemExit("ERROR: --baseline 必须是整数")
    if args.from_version is not None and not re.match(r"^\d+\.\d+\.\d+$", args.from_version):
        raise SystemExit("ERROR: --from-version 必须是三段式版本号，如 1.9.10")
    if args.from_baseline is not None and not args.from_baseline.isdigit():
        raise SystemExit("ERROR: --from-baseline 必须是整数")

    fv, bf = detect_current()
    # 续跑：显式给出的旧值**优先于**自动探测
    if args.from_version is not None:
        fv = args.from_version
    if args.from_baseline is not None:
        bf = args.from_baseline

    tv, bt = args.to, args.baseline
    dt = datetime.datetime.now().strftime("%Y-%m-%d")

    if fv == tv and args.from_version is None and args.from_baseline is None:
        raise SystemExit(
            "ERROR: 新版本 %s 与当前版本相同。\n"
            "       若这是**续跑**（上次升级中途中断：SKILL.md 已升、其余文件未升），\n"
            "       请显式给出旧值：--from-version <旧版本> --from-baseline <旧项数>。" % tv)

    # ⚠️ 第一行就打印「要改哪个目录」，并标注是否为真包。
    # 为什么必须有：本工具曾因 --root 未生效，在「以为在改副本」的情况下
    # **直接改了真包**（版本号被误升到 1.7.3）。看不清目标目录是那次事故的直接成因。
    is_real = os.path.abspath(ROOT) == os.path.abspath(DEFAULT_ROOT)
    print("目标目录: %s%s" % (ROOT, "   ← 【真包】" if is_real else "   （副本）"))
    print("版本   : %s → %s" % (fv, tv))
    print("项数   : %s → %s" % (bf, bt))
    print("日期   : %s" % dt)
    if args.from_version is not None or args.from_baseline is not None:
        print("模式   : 续跑（--from-version=%s / --from-baseline=%s）"
              % (args.from_version, args.from_baseline))
    print()

    rules, _ = build_rules(fv, tv, bf, bt, dt)
    bd_rules = build_breakdown_rules(args.breakdown)

    # ---------- 阶段 1/2：预检（只读，收集**全部**错误，不写盘）----------
    print("阶段 1/2：预检（只读，不写盘）")
    plan = []
    pre_stats = {"changed": 0, "skipped": 0, "error": 0}
    errors = []
    for rel, old, new, expect in rules:
        path = os.path.join(SKILL, rel)
        if not os.path.exists(path):
            pre_stats["error"] += 1
            errors.append("%s: 文件不存在" % rel)
            print("  [错] %-34s 文件不存在" % rel)
            continue
        st, msg = apply_rule(path, old, new, expect, dry=True)
        pre_stats[st] += 1
        if st != "error":
            plan.append((rel, old, new, expect))
        mark = {"changed": "改", "skipped": "跳", "error": "错"}[st]
        print("  [%s] %-34s %s" % (mark, rel + " | " + old[:22].replace("\n", "\\n"), msg))
        if st == "error":
            errors.append("%s: %s" % (rel, msg))
    for rel, tail in bd_rules:
        path = os.path.join(SKILL, rel)
        if not os.path.exists(path):
            pre_stats["error"] += 1
            errors.append("%s: 文件不存在" % rel)
            print("  [错] %-34s 文件不存在" % rel)
            continue
        text, _crlf = read(path)
        if args.breakdown in text:
            pre_stats["skipped"] += 1
            print("  [跳] %-34s 已含该拆解段" % rel)
            continue
        if text.find(tail) < 0:
            pre_stats["error"] += 1
            errors.append("%s: 找不到拆解句结尾 %r" % (rel, tail))
            print("  [错] %-34s 找不到结尾锚点" % rel)
            continue
        pre_stats["changed"] += 1
        print("  [改] %-34s 追加拆解段" % rel)

    if errors:
        print()
        print("⚠️ 预检发现 %d 处错误 —— **未写入任何文件**（两阶段：预检不过则零改动）。"
              % len(errors))
        print("   请修正下列问题后重跑：")
        for e in errors:
            print("   - %s" % e)
        return 1

    if args.dry_run:
        print()
        print("预检通过：改 %d 处，跳过 %d 处，出错 0 处（试运行，未改动任何文件）"
              % (pre_stats["changed"], pre_stats["skipped"]))
        print_manual_todo()
        return 0

    # ---------- 阶段 2/2：写入 ----------
    print()
    print("阶段 2/2：写入（预检已全部通过）")
    stats = {"changed": 0, "skipped": 0, "error": 0}
    for rel, old, new, expect in plan:
        path = os.path.join(SKILL, rel)
        st, msg = apply_rule(path, old, new, expect, dry=False)
        stats[st] += 1
        mark = {"changed": "改", "skipped": "跳", "error": "错"}[st]
        print("  [%s] %-34s %s" % (mark, rel + " | " + old[:22].replace("\n", "\\n"), msg))
    for rel, tail in bd_rules:
        path = os.path.join(SKILL, rel)
        text, crlf = read(path)
        if args.breakdown in text:
            stats["skipped"] += 1
            print("  [跳] %-34s 已含该拆解段" % rel)
            continue
        i = text.find(tail)
        if i < 0:
            # 阶段 1 已校验过；走到这里说明阶段 1 与阶段 2 之间文件被外部改动。
            stats["error"] += 1
            print("  [错] %-34s 找不到结尾锚点（预检后被外部改动？）" % rel)
            continue
        # 在结尾前插入「，<新拆解>」（若已是中文顿号结尾则用逗号）
        write(path, text[:i] + "，" + args.breakdown + text[i:], crlf)
        stats["changed"] += 1
        print("  [改] %-34s 追加拆解段" % rel)

    print()
    print("结果：改 %d 处，跳过 %d 处，出错 %d 处"
          % (stats["changed"], stats["skipped"], stats["error"]))
    print_manual_todo()

    if stats["error"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
