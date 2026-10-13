# -*- coding: utf-8 -*-
"""A-2 修复：BOM 读路径（单一出口）+ md 点名重复 + docstring 漂移。

纪律：精确锚点替换 + 命中数校验 + 净变化上下界自检。
"""
import io
import os

SK = "auto-error-recovery"


def load(rel):
    p = os.path.join(SK, rel)
    with io.open(p, "r", encoding="utf-8", newline="") as f:
        s = f.read()
    assert "\r\n" not in s, "%s 应为 LF" % rel
    return p, s


def save(p, s):
    with io.open(p, "w", encoding="utf-8", newline="") as f:
        f.write(s)


def rep(s, old, new, label, expect=1):
    n = s.count(old)
    assert n == expect, "[%s] 锚点命中 %d（期望 %d）" % (label, n, expect)
    return s.replace(old, new, 1)


changed = []

# ─────────────────────────────────────────────────────────────
# 1) common.py：新增单一出口常量 + 两处读法 + docstring
# ─────────────────────────────────────────────────────────────
p, s = load("scripts/common.py")
b0 = len(s)

s = rep(
    s,
    "import uuid\n\n# 根因六分类",
    "import uuid\n"
    "\n"
    "# 读「本工具自己的数据文件」的统一编码（v1.10.1 · A-2）：\n"
    "# `utf-8-sig` 对**无 BOM 文件与 `utf-8` 完全等价**，但对带 BOM 的文件会**剥掉 BOM**——\n"
    "# 否则 `json.loads` 见到首字符 `\\ufeff` 直接抛，表现为「知识库整库不可见 / 日志首行被隔离」。\n"
    "# 触发场景：用户在 Windows 记事本（默认「UTF-8 带 BOM」）编辑过数据文件后保存。\n"
    "# 所有「读文件字节 → 解析」处一律用它；元守卫 `57d` 禁止再用裸 `utf-8`。\n"
    "FILE_TEXT_ENCODING = \"utf-8-sig\"\n"
    "\n"
    "# 根因六分类",
    "common-const",
)

s = rep(
    s,
    '                    line = raw.decode("utf-8").strip()',
    '                    line = raw.decode(FILE_TEXT_ENCODING).strip()',
    "read_records-strict",
)
s = rep(
    s,
    '                    quarantine_corrupt_line(p, raw.decode("utf-8", errors="replace").strip())',
    '                    quarantine_corrupt_line(p, raw.decode(FILE_TEXT_ENCODING, errors="replace").strip())',
    "read_records-fallback",
)

# docstring 漂移
OLD_DOC = ("    ⚠️ 当前**尚未接到任何命令的 payload 上**（只有 `read_records` 的 stderr 点名）。\n"
           "    原因：8 个只读巡检命令各自内联构造 payload，逐个接线**只接一部分**就正是\n"
           "    「只修一个入口 = 同一缺陷类复发」——本仓库已因此复发 6 次。\n"
           "    要接就接全，而「接全」需要先把 payload 构造收敛成单一出口（另一轮的工作）。\n"
           "    本函数先落在这里，是为了让那轮接线有一个现成的单一出口可用。\n")
NEW_DOC = ("    已接入 **13 处**出口（v1.9.5 的 P1-1：8 个只读巡检命令 + 报告三格式正文自证），\n"
           "    以及 `report --output` 落盘的 md/html/json 正文（对方 F10 的修法）。\n"
           "    （本 docstring 原写「尚未接到任何命令的 payload 上」——那是**接线之前**的状态，\n"
           "    与实现矛盾，v1.10.1 · A-2 一并同步。）\n")
s = rep(s, OLD_DOC, NEW_DOC, "read_failure_note-doc")

save(p, s)
changed.append(("scripts/common.py", b0, len(s)))

# ─────────────────────────────────────────────────────────────
# 2) knowledge_base.py
# ─────────────────────────────────────────────────────────────
p, s = load("scripts/knowledge_base.py")
b0 = len(s)
s = rep(s,
        "    bare_invocation,      # 裸调用的统一出口（v1.9.4）\n",
        "    bare_invocation,      # 裸调用的统一出口（v1.9.4）\n"
        "    FILE_TEXT_ENCODING,   # 读数据文件的统一编码（v1.10.1 · A-2：剥 BOM）\n",
        "kb-import")
s = rep(s,
        '            kb = json.loads(f.read().decode("utf-8", errors="replace"))',
        '            kb = json.loads(f.read().decode(FILE_TEXT_ENCODING, errors="replace"))',
        "kb-load_kb")
s = rep(s,
        '        text = f.read().decode("utf-8-sig", errors="replace")',
        '        text = f.read().decode(FILE_TEXT_ENCODING, errors="replace")',
        "kb-csv-import")
save(p, s)
changed.append(("scripts/knowledge_base.py", b0, len(s)))

# ─────────────────────────────────────────────────────────────
# 3) error_logger.py
# ─────────────────────────────────────────────────────────────
p, s = load("scripts/error_logger.py")
b0 = len(s)
s = rep(s,
        "    extract_file_path,    # 路径提取单一出口（v1.9.4：与 error_analyzer 共用一份判据）\n",
        "    extract_file_path,    # 路径提取单一出口（v1.9.4：与 error_analyzer 共用一份判据）\n"
        "    FILE_TEXT_ENCODING,   # 读数据文件的统一编码（v1.10.1 · A-2：剥 BOM）\n",
        "el-import")
s = rep(s,
        '            for ln in f.read().decode("utf-8", errors="replace").splitlines():',
        '            for ln in f.read().decode(FILE_TEXT_ENCODING, errors="replace").splitlines():',
        "el-archived_count")
s = rep(s,
        '                            f.read().decode("utf-8", errors="replace").splitlines()',
        '                            f.read().decode(FILE_TEXT_ENCODING, errors="replace").splitlines()',
        "el-archive-read")
save(p, s)
changed.append(("scripts/error_logger.py", b0, len(s)))

# ─────────────────────────────────────────────────────────────
# 4) self_review.py：导入 + 降级读 + md 去重
# ─────────────────────────────────────────────────────────────
p, s = load("scripts/self_review.py")
b0 = len(s)
s = rep(s,
        "    read_failure_note, # 「记录读不了」的机器可读告警（v1.9.5）\n",
        "    read_failure_note, # 「记录读不了」的机器可读告警（v1.9.5）\n"
        "    FILE_TEXT_ENCODING,  # 读数据文件的统一编码（v1.10.1 · A-2：剥 BOM）\n",
        "sr-import")
s = rep(s,
        '            kb = json.loads(f.read().decode("utf-8", errors="replace"))',
        '            kb = json.loads(f.read().decode(FILE_TEXT_ENCODING, errors="replace"))',
        "sr-fallback-kb")

OLD_MD = ('        L.append(f"- 🛑 **记录读不了**：{d[\'records_unreadable\']}（{d.get(\'read_error\', \'\')}）。"\n'
          '                 f"本报告里的「0 条」**不代表没有记录**，而是读不到。{d.get(\'read_error_hint\', \'\')}")')
NEW_MD = ('        # ⚠️ 只印 `read_error_hint`（它已含「「0 条」不代表没有记录」整句 + 可执行的下一步），\n'
          '        # **不再**在它前面再拼一遍本地自拟的同义句 —— 否则同一件事印两遍（对方 F8 的形态；\n'
          '        # 实测 md 里该句出现 2 次而 html/json 各 1 次）。v1.10.1 · A-2。\n'
          '        L.append(f"- 🛑 **记录读不了**：{d[\'records_unreadable\']}（{d.get(\'read_error\', \'\')}）。"\n'
          '                 f"{d.get(\'read_error_hint\', \'\')}")')
s = rep(s, OLD_MD, NEW_MD, "sr-md-dedup")
save(p, s)
changed.append(("scripts/self_review.py", b0, len(s)))

print("=== 净变化 ===")
for rel, a, b in changed:
    print("  %-30s %d -> %d (%+d)" % (rel, a, b, b - a))
print("✅ A-2 修复已应用")
