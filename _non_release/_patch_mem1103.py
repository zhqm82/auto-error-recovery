# -*- coding: utf-8 -*-
"""把 v1.10.3 重构轮的结果写进 MEMORY.md。"""
import io
import os

P = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                 ".workbuddy-ai", "memory", "MEMORY.md")


def read(p):
    with io.open(p, encoding="utf-8", newline="") as f:
        raw = f.read()
    assert "\r\n" not in raw, "MEMORY.md 应为 LF"
    return raw


def write(p, s):
    with io.open(p, "w", encoding="utf-8", newline="") as f:
        f.write(s)


def sub(s, old, new, label, count=1):
    n = s.count(old)
    assert n == count, "[%s] 锚点命中 %d，期望 %d" % (label, n, count)
    return s.replace(old, new, count)


s = read(P)

# 1) 版本
s = sub(s, "- **当前版本 `1.10.2`**（SSOT = `SKILL.md` frontmatter `version`，SemVer 三段式）；断言基线 **495/495**。",
        "- **当前版本 `1.10.3`**（SSOT = `SKILL.md` frontmatter `version`，SemVer 三段式）；断言基线 **495/495**。",
        "version")

# 2) 设计纪律：补两条本轮教训
OLD = "⚠️ **改 `SKILL.md` 必须升版**；纯文档修正（不改 `SKILL.md`）无需升版。"
NEW = ("⚠️ **改 `SKILL.md` 必须升版**；纯文档修正（不改 `SKILL.md`）无需升版。\n"
       "- ⚠️ **「装置没报错」≠「覆盖了」**（v1.10.3 实证）：`sibling_module` 的「`sys.path` 去重插入」\n"
       "  在 **CLI 下不可观测**（每次调用都是新进程，插一次与插两次无差别）→ **差分装置对它必然不敏感**。\n"
       "  → **判据必须落在它声称守护的那一层**：这条纪律要的是**进程内状态**，故单独写进程内判据\n"
       "  （连调两次数 `sys.path` 出现次数；注入后报 `BEFORE=1 AFTER=3`）。\n"
       "- ⚠️ **注入/变异类脚本必须「每处注入后立即还原 + 校验 md5」**（v1.10.3 事故）：把还原留到脚本末尾\n"
       "  → 脚本被 SIGTERM 杀掉 = **还原不发生** → 真脚本残留注入（`error_logger` 登记表漏掉 `stats`）。\n"
       "  **靠「跑完必对快照做 md5」发现**。另：给真脚本做注入前必须先 `copytree` 快照。")
s = sub(s, OLD, NEW, "discipline")

# 3) 口径集中台账：补本轮新出口
s = sub(s, "｜`nonneg_int`/`JsonArgumentParser`/`bare_invocation`｜`FILE_TEXT_ENCODING`。",
        "｜`nonneg_int`/`JsonArgumentParser`/`bare_invocation`｜`FILE_TEXT_ENCODING`｜**`sibling_module`**（同目录兄弟脚本懒导入 + `sys.path` 去重插入；v1.10.3 收敛 7 处样板）。\n"
        "**命令内辅助出口**：`error_logger._records_since`（「读全部 + `--since` 过滤」；v1.10.3 收敛 3 处）。",
        "ledger")

# 4) 产物
s = sub(s, "**当前产物**：`auto-error-recovery.zip`（14 条目 / 195429 B / MD5 `a1d1d34a369e38cebc6ed5b129a3df39`）。dist：`dist/auto-error-recovery-1.10.2.zip`（20 文件）。",
        "**当前产物**：`auto-error-recovery.zip`（14 条目 / 196276 B / MD5 `2b340c2aafa4bab65ebda1653f42e017` / `1.10.3`）。dist：`dist/auto-error-recovery-1.10.3.zip`（20 文件 / sha256 `965a4b218dfc71b8`）。\n"
        "⚠️ **`_verify_zip.py` 的官方校验器候选路径**（2026-10-13 修）：原**只写 1 条**（`AppData\\Local\\Programs\\WorkBuddyAI`），\n"
        "本机应用实际在 `C:\\Program Files\\WorkBuddyAI` → 恒 FAIL（24/25）。现按「`WORKBUDDY_HOME` 环境变量 > 常见安装根」展开候选。\n"
        "**教训：注释里声明「按候选列表探测」不等于列表真的有内容 —— 声明的意图要与实现一致。**",
        "artifacts")

# 5) 进度
s = sub(s, "｜v1.10.2 版本号梳理 + `58a` 均已完成** ✅ —— **路线图可做项已全部闭环**，**仅剩 L-1 跨平台实测**（环境受限：本机 Windows only）。",
        "｜v1.10.2 版本号梳理 + `58a` 均已完成** ✅ —— **路线图可做项已全部闭环**，**仅剩 L-1 跨平台实测**（环境受限：本机 Windows only）。\n"
        "**v1.10.3 纯重构（行为零变更，基线仍 495）**：三处形态级重复收敛（`sys.path` 守卫 7→1 / `--since` 过滤 3→1 / 分派链 32 分支→3 张表）+ 5 处死导入清除。\n"
        "验证 = **41 条 CLI 差分逐字节一致** + **495/495** + **3 处注入反向证明**。常驻装置：`_non_release/_diff_check.py`（差分）、`_refactor_revproof.py`（注入）。\n"
        "⚠️ **待办（本轮列出、未做）**：给 `sibling_module` 加**结构锁**（`59a` 元守卫：全库不得再有**函数内**裸 `sys.path.insert`，\n"
        "模块级守卫因 `common` 尚未可导入而豁免）—— 需基线 495→496 + 4 处文档同步。",
        "progress")

write(P, s)
print("✓ MEMORY.md 已更新到 v1.10.3")
