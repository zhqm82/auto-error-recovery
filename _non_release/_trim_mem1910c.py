"""v1.9.10：压 MEMORY.md 的「硬约束」「进化进度与待办」「上架打包规范」三段。"""
import os

P = os.path.join(".workbuddy-ai", "memory", "MEMORY.md")
s = open(P, encoding="utf-8", newline="").read()
before = len(s.encode("utf-8"))


def swap(sec, new, label):
    global s
    a = s.index(sec)
    b = s.index("\n## ", a + 5)
    s = s[:a] + new + s[b + 1:]
    print("  %s 已替换" % label)


swap("## 硬约束（任何改动都不得违反）", """## 硬约束（任何改动都不得违反）
1. **版本号正常递增**：新增功能 minor、纯缺陷修复 patch。
   - SSOT = `SKILL.md` frontmatter `version`；其余引用须一致，**不得出现第二种写法**。
   - ⚠️ 正文/代码中作为**数值**的 `1.0`（如 `decay_weight` 回落值）**不是版本号，不得改**；
     历史标记（如「v1.0.0 修复（M-4）」）也不得改。
   - 升版清单（8 文件 ~24 处）：`SKILL.md`（frontmatter + 正文 + 基线数 + 拆解段）、
     `RELEASE.md`（6 处断言数 + 拆解段）、`CHANGELOG.md`（索引行 + 新小节）、
     `references/version_notes.md`、5 个脚本 docstring。
     → `python -B _non_release/_bump.py --to <ver> --baseline <n> [--breakdown "…"]`（幂等 + 命中数校验）；
     ⚠️ 它**拒绝同版本**，只想改基线数时须手工改。
2. **断言套件基线 483/483**（`python test/run_all.py`），必须全绿。
3. 每次行为变更必须**双向锁死**（正向：注入缺陷→转红）+ **反向证明**（还原后逐字节一致）。
   ⚠️ **反向证明必须真的跑** —— 它已多次证伪我声称「已锁死」的断言；绿着的断言可能是装饰品。
4. **行尾约定**：**CRLF** = `test/run_all.py` / `SKILL.md` / `RELEASE.md`；**LF** = 其余。
   新增文件须登记进 `_verify_zip.py` 的 `_EOL_EXPECT`。
   ⚠️ 给 LF 文件追加**必须 `newline=""`**；批量改 CRLF 须**先归一化再匹配、写回还原**。
5. **`#18` 是文档漂移元断言**：只校验总数一致，不校验拆解算式。
   增删断言后须同步 4 处文档；同步前 `#18` 必红（设计如此）。
6. `AER_DATA_DIR` 只被套件 `run()` 的子进程环境设置，进程内 import 不设。
7. **镜像目录同时是回滚基准**：保留上次验收快照，可直接全量 diff（无需 git）。**只在验收通过后才同步。**
""", "硬约束")

swap("## 进化进度与待办", """## 进化进度与待办
**功能路线图 `EVOLUTION_ROADMAP.md` 的 D1–D6 已全部闭环**（仅作历史参考）。
**当前待办 = `_non_release/TODO_ROADMAP_2026-10-08.md`（唯一权威）**：
**P1-1~P1-3（v1.9.5）｜P2-1（v1.9.6）｜P2-3 逐行精读 3/3（v1.9.7–1.9.9）｜P2-2（v1.9.10）均已完成** ✅
→ 剩余 **P3-1 `reclaim` 命令**（minor 升版）｜L-1 跨平台（环境受限）｜A-1 对方 8 条实锤复核。

逐版本细节见 `CHANGELOG.md`（**唯一权威**），此处只留拐点：
`1.0.0` 定版 → `1.1.0`~`1.7.3` 度量/脱敏/护栏/报告/审计 → `1.8.x` 有损解码与写出消毒 →
`1.9.0` 并发压测 → `1.9.1` 静默失败一族 → `1.9.2` 全项目逐行审计（两层矩阵探针）→
`1.9.3` 「显式 0」族 + 读侧静默 → `1.9.4` 下游分支第十七轮移植（stdout 契约 / archive 账面 / 轮转三档 / 路径提取）→
`1.9.5`~`1.9.6` 路线图 P1 三件套 + P2-1 裁决（有损检测删载体表 → 整条递归扫）→
`1.9.7`~`1.9.9` **P2-3 逐行精读三份大文件** → `1.9.10` P2-2 写侧脏记录类级普查。
断言轨迹：`276 → … → 462 → 469 → 477 → 483`。
""", "进化进度")

swap("## 上架打包规范（官方权威，勿再猜）", """## 上架打包规范（官方权威，勿再猜）
**唯一强制文件 = `SKILL.md`**；官方校验器只查其存在 + frontmatter 含 `name`/`description`；
`name` 须 hyphen-case；`description` 不得含尖括号。
**⚠️ 市场包 = 严格最小集（14 文件）**：只含 `SKILL.md` + `references/` + `scripts/` + `templates/`。
→ 工程文件不进包：`CHANGELOG.md`/`RELEASE.md`/`LICENSE.txt`/`test/*.py`（登记在 `_pack_skill.py`
的 `SOURCE_ONLY`）。→ **`SKILL.md` 必须自包含**（不得引用包外文件）。
**⚠️ 平台级要求**（`quick_validate.py` 不查，上传时报错）：`version` 必须 SemVer 三段式。
- **不需要** icon/图像、`plugin.json`（属 plugin 层）、`requirements.txt`（零第三方依赖）。
- **zip arcname**：`file.relative_to(skill_path.parent)` → 含顶层技能目录名。
- 权威来源：`.../skills/skill-creator/scripts/{package_skill,quick_validate}.py` + `open.workbuddy.cn/docs/skill`

**常驻工具（项目根，不入交付包）**：`_pack_skill.py`（市场包 14 项 + 结构闸门 + SemVer）、
`_verify_zip.py`（**25 项**合规）、`_non_release/_pack_dist.py`（全源包 **20 文件**）、
`_non_release/_bump.py`（版本与基线递增，**拒绝同版本**）。
**上架前必做**：`python _pack_skill.py` → `python _verify_zip.py`，须 **25/25**。
**当前产物**：`auto-error-recovery.zip`（14 条目 / 188654 B / MD5 `b8a2f35f7636a5e62073ab8184102722` / `1.9.10`）。
确定性构建（固定时间戳）—— MD5 只取决于内容。dist：`dist/auto-error-recovery-1.9.10.zip`（20 文件 / sha256 `9f952e02f3a023f2`）。
""", "上架打包规范")

open(P, "w", encoding="utf-8", newline="").write(s)
print("MEMORY.md: %d -> %d (%+d)" % (before, len(s.encode("utf-8")), len(s.encode("utf-8")) - before))
