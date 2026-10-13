# -*- coding: utf-8 -*-
"""#5：版本历史从 description 迁到 CHANGELOG.md，description 只留能力与触发纪律。"""
import io
import os
import re

SKILL_DIR = r"C:\Users\steven\.workbuddy\skills\auto-error-recovery"
P = os.path.join(SKILL_DIR, "SKILL.md")
src = io.open(P, encoding="utf-8").read()


def get_field(text, prefix):
    for ln in text.split("\n"):
        if ln.startswith(prefix) and ln.rstrip().endswith('"'):
            return ln[len(prefix):].rstrip()[:-1]  # 去掉首尾引号
    raise SystemExit("FIELD NOT FOUND: %s" % prefix)


zh = get_field(src, "description_zh: ")
en = get_field(src, "description_en: ")

# 历史文本的起点标记（版本历史从这里开始，之前是能力描述）
ZH_MARK = "1.4.0 新增"
EN_MARK = "New in 1.4.0"
if zh.count(ZH_MARK) != 1:
    raise SystemExit("ANCHOR FAIL zh mark count=%d" % zh.count(ZH_MARK))
if en.count(EN_MARK) != 1:
    raise SystemExit("ANCHOR FAIL en mark count=%d" % en.count(EN_MARK))

zh_head = zh.split(ZH_MARK)[0].strip()
zh_hist = ZH_MARK + zh.split(ZH_MARK)[1]
en_head = en.split(EN_MARK)[0].strip()
en_hist = EN_MARK + en.split(EN_MARK)[1]

print("zh: 总 %d 字符 -> 能力 %d / 历史 %d" % (len(zh), len(zh_head), len(zh_hist)))
print("en: 总 %d 字符 -> 能力 %d / 历史 %d" % (len(en), len(en_head), len(en_hist)))

# --- 新的 description：能力 + 触发 + 铁律（参照豆包版 197 字符的量级）---
NEW_ZH = (zh_head +
          "铁律：会话开始先跑 preflight 与 blind-spots；出错先记录再修复、不许跳过；"
          "交付前必须走自检清单。")
NEW_EN = (en_head +
          "Iron rules: run preflight and blind-spots at session start; "
          "always record an error before fixing it; run the checklist before delivering.")


def set_field(text, prefix, newval):
    lines = text.split("\n")
    hit = -1
    for i, ln in enumerate(lines):
        if ln.startswith(prefix) and ln.rstrip().endswith('"'):
            if hit >= 0:
                raise SystemExit("MULTI %s" % prefix)
            hit = i
    if hit < 0:
        raise SystemExit("NOT FOUND %s" % prefix)
    lines[hit] = prefix + '"' + newval + '"'
    return "\n".join(lines)


src = set_field(src, "description_zh: ", NEW_ZH)
src = set_field(src, "description_en: ", NEW_EN)

# --- 版本 / 基线 ---
def sub1(text, old, new, tag):
    n = text.count(old)
    if n != 1:
        raise SystemExit("ANCHOR FAIL [%s]: count=%d" % (tag, n))
    return text.replace(old, new, 1)


src = sub1(src, "version: 1.9.8", "version: 1.9.9", "version")
src = sub1(src, "> 版本 1.9.8 ｜ 最后更新 2026-09-18",
           "> 版本 1.9.9 ｜ 最后更新 2026-09-18", "header")
src = sub1(src, "当前基线：**166 项断言**。", "当前基线：**171 项断言**。", "baseline")

io.open(P, "w", encoding="utf-8", newline="\n").write(src)
print("\nSKILL.md 已更新：version=1.9.9, 基线=171")
print("新 description_zh 长度: %d（原 %d）" % (len(NEW_ZH), len(zh)))

# --- CHANGELOG.md ---
V199 = """## v1.9.9

借鉴豆包版（0.7.0）后落地的四项改进：

- **命令包装器 `scripts/aer_wrap.py`**：执行命令，非零退出时**自动**记录到错误库，
  并原样透传 stdout/stderr 与退出码。闭环第一步「捕获并记录」此前完全依赖使用者自觉，
  忘了跑 log 后面七步全是空谈；现在「命令失败」这件事本身就触发记录。
  支持 `--no-log`（预期内的失败不记账）、`--timeout`（超时可配，默认 300 秒）。
  刻意复用 `error_logger.cmd_log` 全链路（重复检测 / 自动归因 / 知识库回溯），
  而不是像豆包版那样在包装器内复制一份指纹实现。
- **路径解析函数化**：新增 `common.error_log_path()` / `archive_log_path()` /
  `kb_path()` / `reports_dir()`，取代 `LOG_DIR = data_dir()` 这类模块级固化常量。
  固化会让「先设 AER_DATA_DIR 还是先 import」变成无人声明的隐式依赖
  （v1.9.7 曾因此只能靠护栏兜底）。15c 的护栏相应升级为验证「不固化」这一属性本身。
- **记录构造单一出口**：新增 `common.make_record()`，收敛 error_logger 里
  log / feedback / self-review 三处重复字段表。此前新增字段要改三处，
  漏一处就造成同类记录字段不齐（v1.7.0 才发现 feedback 长期缺 severity/project）。
- **损坏留证统一出口**：新增 `common.backup_corrupt()`，把 knowledge_base 里
  内联的 `.corrupt` 改名逻辑收进来（此前只覆盖知识库一处）。
- **description 瘦身**：版本历史迁出到本文件。

"""

CHANGELOG = """# 变更记录

> 本文件记录 auto-error-recovery 的版本演进。
>
> **能力与触发条件只写在 `SKILL.md` 的 `description` 字段**——那里是模型判断
> 「要不要启用本技能」时唯一会读到的东西。把版本历史堆进去会把触发信号稀释掉：
> 迁移前 `description_zh` 已达 **9163 字符**，而豆包版只有 197 字符，相差 46 倍。
> 历史变更放这里，需要时再查。

""" + V199 + "## 历史（自 description_zh 迁移）\n\n" + zh_hist + "\n"

with io.open(os.path.join(SKILL_DIR, "CHANGELOG.md"), "w",
             encoding="utf-8", newline="\n") as f:
    f.write(CHANGELOG)
print("CHANGELOG.md 已生成（%d 字符）" % len(CHANGELOG))
